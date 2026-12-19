"""move_package_to_item.py: which moves it refuses, the media check, and the item diff."""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

_SPEC = importlib.util.spec_from_file_location(
    "move_package_to_item", Path(__file__).resolve().parents[1] / "scripts/move_package_to_item.py"
)
mv = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(mv)

PREFIX = "press-material/B/blade-2-01a2383a-0230-715f-8491-782ee6fb38c3"
ROW = {"game_key": "blade-2-01a2383a", "status": "complete", "omeka_item_id": 28222,
       "omeka_media_id": 44883, "package_storage_prefix": PREFIX, "disc_contents_media_id": None}


def test_plan_accepts_a_normal_move() -> None:
    mv.plan_move(ROW, to_item=44530, source_bags=["blade-2-01a17f8b"], allow_empty_source=False)


@pytest.mark.parametrize("change, message", [
    ({"status": "quarantine"}, "only complete packages move"),
    ({"omeka_media_id": None}, "names no Omeka item"),
    ({"package_storage_prefix": None}, "no package_storage_prefix"),
    ({"disc_contents_media_id": 9}, "disc-contents"),
])
def test_plan_refuses(change, message) -> None:
    with pytest.raises(SystemExit, match=message):
        mv.plan_move({**ROW, **change}, to_item=44530, source_bags=["x"], allow_empty_source=False)


def test_plan_refuses_same_item() -> None:
    with pytest.raises(SystemExit, match="already on item"):
        mv.plan_move(ROW, to_item=28222, source_bags=["x"], allow_empty_source=False)


def test_plan_refuses_emptying_the_source_unless_allowed() -> None:
    with pytest.raises(SystemExit, match="no package left"):
        mv.plan_move(ROW, to_item=44530, source_bags=[], allow_empty_source=False)
    mv.plan_move(ROW, to_item=44530, source_bags=[], allow_empty_source=True)


MEDIA = {"o:id": 44883, "o:ingester": "omeka_dip_package", "o:renderer": "omeka_dip_package",
         "o:item": {"o:id": 28222}, "o:original_url": None, "data": {"package_storage_prefix": PREFIX}}


def test_media_check_passes() -> None:
    mv.check_source_media(MEDIA, item_id=28222, prefix=PREFIX, ingester="omeka_dip_package")


@pytest.mark.parametrize("change, message", [
    ({"o:ingester": "upload", "o:renderer": "file"}, "not an omeka_dip_package"),
    ({"o:item": {"o:id": 1}}, "not on item 28222"),
    ({"data": {"package_storage_prefix": "press-material/B/other"}}, "points at"),
    ({"o:original_url": "https://x/original/a.jpg"}, "stored file"),
])
def test_media_check_refuses(change, message) -> None:
    with pytest.raises(SystemExit, match=message):
        mv.check_source_media({**MEDIA, **change}, item_id=28222, prefix=PREFIX, ingester="omeka_dip_package")


def test_item_diff_ignores_media_and_allowed_keys() -> None:
    before = {"o:title": "Blade 2", "o:media": [{"o:id": 1}, {"o:id": 2}],
              "dcterms:relation": [{"@id": "s3://a/"}, {"@id": "s3://b/"}], "dcterms:title": [{"@value": "Blade 2"}]}
    after = {**before, "o:media": [{"o:id": 1}], "dcterms:relation": [{"@id": "s3://a/"}],
             "o:modified": {"@value": "now"}}
    assert mv.item_diff(before, after, allowed={"dcterms:relation"}) == []


def test_item_diff_reports_lost_values() -> None:
    before = {"dcterms:title": [{"@value": "Blade 2"}], "dcterms:identifier": [{"@value": "ark:/78322/28222"}]}
    after = {"dcterms:title": [{"@value": "Blade 2"}]}
    assert mv.item_diff(before, after, allowed={"dcterms:relation"}) == ["dcterms:identifier"]
