"""Ledger /move: which packages may move, the review screen, and reading the job's result."""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ledger"))

import package_move as pm  # noqa: E402
from item_page import render_item_page  # noqa: E402
from windmill_client import move_package_script_path  # noqa: E402

ADMIN = "https://archive.hitsave.org/admin"
SITE = "https://archive.hitsave.org/s/hitsave"


def _row(**over):
    row = {"id": 7, "game_key": "blade-2-01a2383a", "status": "complete", "omeka_item_id": 28222,
           "omeka_media_id": 44883, "disc_contents_media_id": None,
           "source_path": "/data/press-material/Current/GamespJP/Blade2NS", "file_count": 2,
           "total_bytes": 1850603, "created_at": datetime(2026, 12, 2, tzinfo=timezone.utc),
           "inventory_json": {"files": [{"path": "data/Blade2NS/blade_ii_the_return_of_evil_main_title_image.jpg"}]},
           "updated_at": datetime(2026, 12, 2, tzinfo=timezone.utc)}
    row.update(over)
    return row


TARGET = {"o:id": 44530, "o:title": "Blade II The Return of Evil", "o:is_public": False}
fetch = {44530: TARGET}.get


def test_check_accepts_id_ark_and_link() -> None:
    for ref in ("44530", "https://archive.hitsave.org/ark:/78322/44530", f"{ADMIN}/item/44530"):
        target_id, item, errors = pm.check_move(_row(), {"to_item": [ref]}, fetch_item=fetch)
        assert (target_id, item, errors) == (44530, TARGET, []), ref


def test_check_refuses() -> None:
    cases = [
        (_row(status="quarantine"), "44530", "Only complete packages"),
        (_row(disc_contents_media_id=5), "44530", "disc-contents"),
        (_row(omeka_media_id=None), "44530", "no catalog record"),
        (_row(), "", "Enter the Omeka item id"),
        (_row(), "Blade II", "Couldn't read an item id"),
        (_row(), "28222", "already on item 28222"),
        (_row(), "99999", "Couldn't read Omeka item 99999"),
    ]
    for row, ref, message in cases:
        _, _, errors = pm.check_move(row, {"to_item": [ref]}, fetch_item=fetch)
        assert any(message in e for e in errors), (ref, errors)


def test_check_notices_a_move_made_meanwhile() -> None:
    _, _, errors = pm.check_move(_row(omeka_item_id=1), {"to_item": ["44530"], "from_item": ["28222"]},
                                 fetch_item=fetch)
    assert any("since you opened this page" in e for e in errors)


def test_no_package_row() -> None:
    assert pm.check_move(None, {}, fetch_item=fetch)[2] == ["There's no package with that key."]


def test_visibility_rule_matches_registration() -> None:
    assert pm.new_bag_is_public(True, []) is True
    assert pm.new_bag_is_public(True, [{"game_key": "x"}]) is False
    assert pm.new_bag_is_public(False, []) is False


def test_confirmation_and_args() -> None:
    assert pm.needs_confirmation({}) and not pm.needs_confirmation({"confirmed": ["yes"]})
    assert pm.script_args("k", 44530, allow_empty_source=False) == {
        "game_key": "k", "to_item": "44530", "allow_empty_source": False}
    assert move_package_script_path({}) == "f/hitsave/move_package_to_item"


def test_parse_result_reads_the_windmill_log() -> None:
    summary = {"moved": "k", "from_item": 28222, "to_item": 44530, "old_media": 44883, "new_media": 48588,
               "new_media_public": False, "backups": "/backups/x"}
    log = json.dumps(summary, indent=2) + "\n\nScript: https://windmill/scripts/get/f/hitsave/move_package_to_item"
    assert pm.parse_result(log) == summary
    assert pm.parse_result("Windmill job failed (HTTP 500): boom") is None


def _review(**over):
    review = dict(source_item={"o:title": "Blade 2", "o:is_public": False}, target_item=TARGET,
                  source_bags=[_row(game_key="blade-2-01a17f8b", source_path="/x/Blade_2")], target_bags=[])
    review.update(over)
    return pm.render_move_page(row=_row(), review=review, target_id=44530, admin_base=ADMIN, site_base=SITE,
                               form={"to_item": ["44530"]}).decode()


def test_review_shows_both_records_and_carries_the_form() -> None:
    page = _review()
    assert "Move this package?" in page and "Blade II The Return of Evil" in page and "Blade 2" in page
    assert 'name="confirmed" value="yes"' in page and 'name="from_item" value="28222"' in page
    assert 'name="to_item" value="44530"' in page and "blade-2-01a17f8b" in page
    assert "will be private" in page and "allow_empty_source" not in page


def test_review_asks_before_leaving_the_source_empty() -> None:
    assert 'name="allow_empty_source"' in _review(source_bags=[])


def test_review_says_when_the_package_is_held() -> None:
    page = _review(target_item={**TARGET, "o:is_public": True}, target_bags=[_row(game_key="other")])
    assert "held for review" in page


def test_result_pages() -> None:
    log = json.dumps({"moved": "k", "from_item": 28222, "to_item": 44530, "new_media": 48588,
                      "new_media_public": False})
    ok = pm.render_move_page(row=_row(), result=(0, log), target_id=44530).decode()
    assert "<h2>Moved</h2>" in ok and "item 44530 now" in ok
    bad = pm.render_move_page(row=_row(), result=(1, "boom"), target_id=44530).decode()
    assert "The move failed" in bad and "boom" in bad


def test_form_page_escapes_and_links_back() -> None:
    page = pm.render_move_page(row=_row(), form={"to_item": ['"><x>']}).decode()
    assert 'name="key" value="blade-2-01a2383a"' in page and "&quot;&gt;&lt;x&gt;" in page
    assert "/item?key=blade-2-01a2383a" in page


def test_item_page_links_complete_packages_only() -> None:
    def page(**over):
        return render_item_page(_row(**over), admin_base=ADMIN, site_base=SITE, is_public=False,
                                status_config={}).decode()
    assert "/move?key=blade-2-01a2383a" in page()
    assert "/move?" not in page(status="quarantine", block_reason="x")
    assert "/move?" not in page(disc_contents_media_id=5)
