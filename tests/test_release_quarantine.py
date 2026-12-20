"""Releasing a package from quarantine: admins only, and only packages the archive stored."""
from __future__ import annotations

import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ledger"))

from item_page import render_item_page  # noqa: E402
from release import handle_release, releasable, release_message, release_package  # noqa: E402

KEY = "battletoads-01"
WHEN = datetime(2026, 12, 2, tzinfo=timezone.utc)


def _row(**over) -> dict:
    row = {
        "id": 7, "game_key": KEY, "status": "quarantine", "block_reason": "not_press_material",
        "error_message": "Fan art (by someone)", "aip_uploaded_at": WHEN, "updated_at": WHEN,
        "omeka_item_id": 700, "omeka_media_id": 905, "moby_title": "Battletoads",
    }
    row.update(over)
    return row


NOT_RELEASABLE = [
    {"status": "complete"},
    {"aip_uploaded_at": None},  # blocked at intake, never stored
    {"omeka_item_id": None},
    {"omeka_media_id": None},
    {"block_reason": "virus_detected"},
]


class _Conn:
    def __init__(self, rowcount: int = 1):
        self.rowcount = rowcount
        self.queries: list[tuple] = []

    def cursor(self):
        return self

    def execute(self, sql, args):
        self.queries.append((sql, args))

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _release(row, *, is_admin=True, rowcount=1, is_public=False, refresh_uris=None):
    conn, log = _Conn(rowcount), []
    result = handle_release(
        {"game_key": [KEY]}, is_admin=is_admin, connect=lambda: conn, fetch_row=lambda key: row,
        fetch_is_public=lambda item_id: is_public, audit=lambda **fields: log.append(fields),
        refresh_uris=refresh_uris,
    )
    return result, conn, log


def test_release_rebuilds_the_records_staff_uris() -> None:
    items = []
    (kind, msg, _), _, _ = _release(_row(), refresh_uris=lambda item_id: items.append(item_id) or True)
    assert kind == "ok" and items == [700] and "s3://" not in msg
    (kind, msg, _), _, _ = _release(_row(), refresh_uris=lambda item_id: False)
    assert kind == "ok" and "item_staff_uris.py --item 700" in msg


def test_refused_release_does_not_touch_the_record() -> None:
    items = []
    _release(_row(), is_admin=False, refresh_uris=items.append)
    _release(_row(), rowcount=0, refresh_uris=items.append)
    assert items == []


def test_releasable_needs_a_stored_and_catalogued_package() -> None:
    assert releasable(_row())
    assert releasable(_row(block_reason=None))
    for over in NOT_RELEASABLE:
        assert not releasable(_row(**over)), over


def test_update_repeats_every_check() -> None:
    conn = _Conn()
    assert release_package(lambda: conn, KEY) is True
    sql, args = conn.queries[0]
    assert "SET status = 'complete', block_reason = NULL, error_message = NULL" in sql
    for check in ("status = 'quarantine'", "aip_uploaded_at IS NOT NULL", "omeka_item_id IS NOT NULL",
                  "omeka_media_id IS NOT NULL", "block_reason IS DISTINCT FROM %s"):
        assert check in sql
    assert args == (KEY, "virus_detected")
    assert release_package(lambda: _Conn(rowcount=0), KEY) is False


def test_admin_releases_and_the_log_keeps_the_reason() -> None:
    (kind, msg, released), _, log = _release(_row())
    assert kind == "ok" and "still hidden" in msg and "Hidden records" in msg
    assert released == {"item_id": 700, "media_id": 905, "is_public": False}
    assert log == [{"game_key": KEY, "block_reason": "not_press_material", "note": "Fan art (by someone)"}]


def test_others_cannot_release_even_by_posting_the_form() -> None:
    (kind, msg, released), conn, log = _release(_row(), is_admin=False)
    assert kind == "fail" and "Only an admin" in msg and released is None
    assert conn.queries == [] and log == []


@pytest.mark.parametrize("over", NOT_RELEASABLE)
def test_packages_that_cannot_be_released_are_refused(over) -> None:
    (kind, _, released), conn, log = _release(_row(**over))
    assert kind == "fail" and released is None and conn.queries == [] and log == []


def test_unknown_package_and_lost_race_are_refused() -> None:
    (kind, _, _), _, _ = _release(None)
    assert kind == "fail"
    (kind, _, released), _, log = _release(_row(), rowcount=0)
    assert kind == "fail" and released is None and log == []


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
