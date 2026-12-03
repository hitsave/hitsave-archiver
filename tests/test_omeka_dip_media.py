#!/usr/bin/env python3
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from omeka_dip_media import media_is_dip_package, other_bags_on_item, pick_dip_media_id  # noqa: E402


def test_dip_package_renderer() -> None:
    body = {"o:renderer": "omeka_dip_package", "o:media_type": "application/vnd.omeka.dip-package"}
    assert media_is_dip_package(body, dip_ingester="omeka_dip_package")


def test_wasabi_s3_prefix_counts_as_dip() -> None:
    body = {
        "o:renderer": "omeka_dip_package",
        "data": {
            "package_storage_prefix": "press-material/F/game-id",
            "dip_storage": "wasabi-s3",
        },
    }
    assert media_is_dip_package(body, dip_ingester="omeka_dip_package")


def test_png_is_not_dip() -> None:
    body = {
        "o:renderer": "file",
        "o:media_type": "image/png",
        "data": {"original_filename": "cover.png"},
    }
    assert not media_is_dip_package(body, dip_ingester="omeka_dip_package")


def test_non_dip_file_media_not_dip() -> None:
    body = {
        "o:renderer": "file",
        "o:media_type": "application/octet-stream",
        "data": {"original_filename": "notes.bin"},
    }
    assert not media_is_dip_package(body, dip_ingester="omeka_dip_package")


DIP = "omeka_dip_package"


def _pkg(mid: int, prefix: str = "") -> dict:
    data = {"package_storage_prefix": prefix, "dip_storage": "wasabi-s3"} if prefix else {}
    return {"o:id": mid, "o:renderer": DIP, "data": data}


def _pick(media, **kw):
    return pick_dip_media_id(media, dip_ingester=DIP, **kw)


def test_pick_with_no_bag_details_on_one_package_item() -> None:
    # Older items: one package, maybe a local DIP without a prefix, nobody else owns it.
    assert _pick([_pkg(7)]) == 7
    assert _pick([_pkg(7, "press-material/A/old/")], package_storage_prefix="press-material/A/new") == 7


def test_pick_this_bags_package_on_a_two_bag_item() -> None:
    media = [_pkg(7, "press-material/A/first"), _pkg(9, "press-material/C/second/")]
    assert _pick(media, ledger_media_id=9) == 9
    assert _pick(media, package_storage_prefix="/press-material/C/second") == 9
    assert _pick(media, package_storage_prefix="press-material/A/first") == 7


def test_pick_never_takes_another_rows_package() -> None:
    media = [_pkg(7, "press-material/A/first")]
    assert _pick(media, package_storage_prefix="press-material/C/second", others=({7}, set())) is None
    assert _pick(media, package_storage_prefix="press-material/C/second",
                 others=(set(), {"press-material/A/first"})) is None
    # Two packages and neither is ours: no guessing.
    assert _pick([_pkg(7, "a/x"), _pkg(9, "b/y")], package_storage_prefix="c/z") is None


def test_pick_ignores_disc_contents() -> None:
    assert _pick([_pkg(5, "disc-contents/x")], package_storage_prefix="disc-contents/x") is None
    assert _pick([_pkg(5, "disc-contents/x"), _pkg(7, "dumps/x")], ledger_media_id=5) == 7


class _Cursor:
    def __init__(self, rows: list[tuple]) -> None:
        self.rows = rows
        self.sql = ""

    def __enter__(self) -> "_Cursor":
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def execute(self, sql: str, params: tuple) -> None:
        self.sql = sql

    def fetchall(self) -> list[tuple]:
        return self.rows


class _Conn:
    def __init__(self, rows: list[tuple]) -> None:
        self.cur = _Cursor(rows)

    def cursor(self) -> _Cursor:
        return self.cur


def test_quarantined_rows_still_own_their_package() -> None:
    # 2026-12-03, item 32814: a quarantined Representation_Copies bag kept its hidden media, and
    # the Current bag for the same game stopped with "a bag that no ledger row owns".
    conn = _Conn([(32815, "press-material/G/growlanser-heritage-of-war-01a1ff92/")])
    media_ids, prefixes = other_bags_on_item(conn, 32814, "growlanser-heritage-of-war-01a23c78")
    assert media_ids == {32815}
    assert "status IN ('complete', 'quarantine')" in conn.cur.sql
