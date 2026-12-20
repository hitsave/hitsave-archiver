"""Releasing a package from quarantine: admins only, only packages the archive stored, via a Windmill job."""
from __future__ import annotations

import importlib.util
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ledger"))
sys.path.insert(0, str(ROOT / "scripts"))

from item_page import render_item_page  # noqa: E402
from release import handle_release, parse_release_result, releasable, release_message  # noqa: E402

KEY = "battletoads-01"
WHEN = datetime(2026, 12, 2, tzinfo=timezone.utc)
JOB_OK = json.dumps({"game_key": KEY, "item": 700, "media": 4242, "new_media": True, "item_public": False},
                    indent=2) + "\n\nScript: https://windmill/scripts/get/x"


def _row(**over) -> dict:
    row = {
        "id": 7, "game_key": KEY, "status": "quarantine", "block_reason": "not_press_material",
        "error_message": "Fan art (by someone)", "aip_uploaded_at": WHEN, "updated_at": WHEN,
        "omeka_item_id": 700, "omeka_media_id": None, "moby_title": "Battletoads",
    }
    row.update(over)
    return row


NOT_RELEASABLE = [
    {"status": "complete"},
    {"aip_uploaded_at": None},  # blocked at intake, never stored
    {"omeka_item_id": None},
    {"block_reason": "virus_detected"},
]


def _release(row, *, is_admin=True, is_public=False, job=(0, JOB_OK)):
    log, jobs = [], []

    def run_release(key):
        jobs.append(key)
        return job

    result = handle_release(
        {"game_key": [KEY]}, is_admin=is_admin, fetch_row=lambda key: row,
        fetch_is_public=lambda item_id: is_public, audit=lambda **fields: log.append(fields),
        run_release=run_release,
    )
    return result, jobs, log


def test_releasable_needs_a_stored_and_catalogued_package() -> None:
    assert releasable(_row())
    assert releasable(_row(block_reason=None))
    assert releasable(_row(omeka_media_id=905))  # quarantined before quarantine deleted media
    for over in NOT_RELEASABLE:
        assert not releasable(_row(**over)), over


def test_admin_release_runs_the_job_and_the_log_keeps_the_reason() -> None:
    (kind, msg, released), jobs, log = _release(_row())
    assert jobs == [KEY]
    assert kind == "ok" and "still hidden" in msg and "Hidden records" in msg
    assert released == {"item_id": 700, "media_id": 4242, "is_public": False}
    assert log == [{"game_key": KEY, "block_reason": "not_press_material", "note": "Fan art (by someone)"}]


def test_failed_job_leaves_the_package_in_quarantine() -> None:
    for job in ((1, "Windmill job failed: can't release battletoads-01"), (0, "not json")):
        (kind, msg, released), _, _ = _release(_row(), job=job)
        assert kind == "fail" and "still in quarantine" in msg and released is None


def test_others_cannot_release_even_by_posting_the_form() -> None:
    (kind, msg, released), jobs, log = _release(_row(), is_admin=False)
    assert kind == "fail" and "Only an admin" in msg and released is None
    assert jobs == [] and log == []


@pytest.mark.parametrize("over", NOT_RELEASABLE)
def test_packages_that_cannot_be_released_are_refused(over) -> None:
    (kind, _, released), jobs, log = _release(_row(**over))
    assert kind == "fail" and released is None and jobs == [] and log == []


def test_unknown_package_is_refused() -> None:
    (kind, _, _), jobs, _ = _release(None)
    assert kind == "fail" and jobs == []


def test_job_result_parsing() -> None:
    assert parse_release_result(JOB_OK)["media"] == 4242
    assert parse_release_result("") is None
    assert parse_release_result('{"game_key": "x"}') is None


def test_script_refuses_what_the_ledger_refuses() -> None:
    spec = importlib.util.spec_from_file_location("rqp", ROOT / "scripts" / "release_quarantined_package.py")
    rqp = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rqp)
    assert rqp.release_problems(_row()) == []
    for over in NOT_RELEASABLE:
        assert rqp.release_problems(_row(**over)), over
    assert rqp.release_problems(None)


def test_message_says_where_the_package_waits() -> None:
    assert "Hidden records" in release_message(False)
    assert "New packages" in release_message(True)
    assert "Look for it in Review" in release_message(None)


def _page(row, *, is_admin: bool) -> str:
    return render_item_page(
        row, admin_base="https://a/admin", site_base="https://a", is_public=False, status_config={}, is_admin=is_admin
    ).decode()


def test_item_page_shows_the_button_to_admins_only() -> None:
    page = _page(_row(), is_admin=True)
    assert 'action="/quarantine/release"' in page and f'name="game_key" value="{KEY}"' in page
    assert "/visibility" not in page  # released first, then reviewed
    page = _page(_row(), is_admin=False)
    assert "/quarantine/release" not in page and "ask an admin" in page


def test_item_page_has_no_button_for_packages_that_cannot_be_released() -> None:
    for over in NOT_RELEASABLE:
        assert "/quarantine/release" not in _page(_row(**over), is_admin=True), over
