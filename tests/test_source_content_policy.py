#!/usr/bin/env python3
"""Unit tests for press-material content policy."""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from source_content_policy import (  # noqa: E402
    BooruFilenameRules,
    ContentPolicyError,
    check_source_content_policy,
    is_booru_tagged_filename,
    is_hash_named_image_filename,
)

RULES = BooruFilenameRules()


def test_booru_wallpaper_export_detected() -> None:
    name = "128425__amatsuka_haruka__baby_princess__by_jirou__wallpaper.jpg"
    assert is_booru_tagged_filename(name, rules=RULES)


def test_booru_multi_tag_without_wallpaper_suffix() -> None:
    name = "214885__-__bungaku_shoujo__hinosaka_nano__seifuku__takeoka_miho__wallpaper.jpg"
    assert is_booru_tagged_filename(name, rules=RULES)


def test_press_kit_names_not_flagged() -> None:
    rules = RULES
    for name in (
        "screenshot_01.jpg",
        "Logo_Final.png",
        "fact-sheet.pdf",
        "Baby_Princess_key_art.jpg",
        "128425_cover.jpg",
    ):
        assert not is_booru_tagged_filename(name, rules=rules)


def test_mangled_non_ascii_names_not_flagged() -> None:
    # Japanese file names whose characters were replaced with underscores (Killer is Dead,
    # Valkyrie Crusade press kits). Runs of underscores are not booru tags.
    for name in (
        "001___-___R__s.jpg",
        "480______c__g_____en.jpg",
        "480__________en.jpg",
        "3_____-__________j_____h_____f_____r_en.jpg",
        "480__________wallpaper.jpg",
    ):
        assert not is_booru_tagged_filename(name, rules=RULES), name


def test_booru_names_with_short_tags_still_flagged() -> None:
    for name in (
        "47796__-__fue__game_cg__rococo_works__volume7.jpg",
        "170591__-__devil__oki_kiki__sumaga__tail__torn_clothes__tsuji_santa__wallpaper__wings.jpg",
    ):
        assert is_booru_tagged_filename(name, rules=RULES), name


def test_enforce_blocks_folder(tmp_path: Path) -> None:
    folder = tmp_path / "game"
    folder.mkdir()
    (folder / "999__tag_a__tag_b__tag_c__wallpaper.jpg").write_bytes(b"x")
    cfg = {"content_policy": {"enforce": True, "blockers": {"booru_tagged_filenames": {"enabled": True}}}}
    try:
        check_source_content_policy(folder, cfg)
        raise AssertionError("expected ContentPolicyError")
    except ContentPolicyError as e:
        assert e.code == "booru_tagged_filenames"
        assert len(e.matches) == 1


def test_hash_named_avatar_style_wallpaper() -> None:
    assert is_hash_named_image_filename("8fa9e6b3c06dcf6e3bca8a0f821d6324.jpg")


def test_hash_named_blocks_single_image_sip(tmp_path: Path) -> None:
    folder = tmp_path / "Avatar_The_Last_Airbender"
    folder.mkdir()
    (folder / "8fa9e6b3c06dcf6e3bca8a0f821d6324.jpg").write_bytes(b"x")
    cfg = {
        "content_policy": {
            "enforce": True,
            "blockers": {
                "booru_tagged_filenames": {"enabled": False},
                "hash_named_images": {"enabled": True},
            },
        }
    }
    try:
        check_source_content_policy(folder, cfg)
        raise AssertionError("expected ContentPolicyError")
    except ContentPolicyError as e:
        assert e.code == "hash_named_images"


def test_one_hash_named_image_blocks_a_mixed_folder(tmp_path: Path) -> None:
    # Owner rule (2026-12-02): no press kit has an MD5-named file, so one is enough.
    folder = tmp_path / "game"
    folder.mkdir()
    (folder / "8fa9e6b3c06dcf6e3bca8a0f821d6324.jpg").write_bytes(b"x")
    (folder / "fact_sheet.pdf").write_bytes(b"x")
    (folder / "50936.jpg").write_bytes(b"x")
    cfg = {
        "content_policy": {
            "enforce": True,
            "blockers": {"hash_named_images": {"enabled": True}},
        }
    }
    with pytest.raises(ContentPolicyError) as exc:
        check_source_content_policy(folder, cfg)
    assert exc.value.code == "hash_named_images"
    assert exc.value.matches == ["8fa9e6b3c06dcf6e3bca8a0f821d6324.jpg"]


def test_hash_named_thumbnails_in_small_folder_pass(tmp_path: Path) -> None:
    # Owner rule (2026-12-06): a Small/ folder holds thumbnails of the kit's images.
    folder = tmp_path / "game"
    (folder / "Screenshots").mkdir(parents=True)
    (folder / "Screenshots" / "battle_01.png").write_bytes(b"x")
    for small in (folder / "Small", folder / "Art" / "small"):
        small.mkdir(parents=True)
        (small / "8fa9e6b3c06dcf6e3bca8a0f821d6324.jpg").write_bytes(b"x")
    cfg = {"content_policy": {"enforce": True, "blockers": {"hash_named_images": {"enabled": True}}}}
    check_source_content_policy(folder, cfg)


def test_hash_named_image_outside_small_still_blocks(tmp_path: Path) -> None:
    folder = tmp_path / "game"
    (folder / "Small").mkdir(parents=True)
    (folder / "Small" / "8fa9e6b3c06dcf6e3bca8a0f821d6324.jpg").write_bytes(b"x")
    (folder / "Wallpapers").mkdir()
    (folder / "Wallpapers" / "0b61ad78d437a7bf64bb4bc2ed9f505e.gif").write_bytes(b"x")
    cfg = {"content_policy": {"enforce": True, "blockers": {"hash_named_images": {"enabled": True}}}}
    with pytest.raises(ContentPolicyError) as exc:
        check_source_content_policy(folder, cfg)
    assert exc.value.matches == ["Wallpapers/0b61ad78d437a7bf64bb4bc2ed9f505e.gif"]


def test_folder_named_small_at_root_is_scanned(tmp_path: Path) -> None:
    # Only folders inside the SIP count: a kit whose own folder is called "Small" is still checked.
    folder = tmp_path / "Small"
    folder.mkdir()
    (folder / "8fa9e6b3c06dcf6e3bca8a0f821d6324.jpg").write_bytes(b"x")
    cfg = {"content_policy": {"enforce": True, "blockers": {"hash_named_images": {"enabled": True}}}}
    with pytest.raises(ContentPolicyError):
        check_source_content_policy(folder, cfg)


def test_press_kit_without_hash_names_passes(tmp_path: Path) -> None:
    folder = tmp_path / "game"
    folder.mkdir()
    (folder / "fact_sheet.pdf").write_bytes(b"x")
    (folder / "cover_art_final.jpg").write_bytes(b"x")
    (folder / "0001.jpg").write_bytes(b"x")
    cfg = {"content_policy": {"enforce": True, "blockers": {"hash_named_images": {"enabled": True}}}}
    check_source_content_policy(folder, cfg)


def test_enforce_false_warns_only(capsys) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp) / "game"
        folder.mkdir()
        (folder / "999__tag_a__tag_b__tag_c__wallpaper.jpg").write_bytes(b"x")
        cfg = {"content_policy": {"enforce": False, "blockers": {"booru_tagged_filenames": {"enabled": True}}}}
        check_source_content_policy(folder, cfg)
        out = capsys.readouterr().out
        assert "warn only" in out
