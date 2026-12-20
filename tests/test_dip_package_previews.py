"""Preview generation tolerates unreadable payload images."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from PIL import Image

# Scripts live on path in CI via package layout; import from repo root.
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from dip_package_previews import (  # noqa: E402
    _apply_pillow_pixel_limit,
    _write_grid_thumb,
    write_hitsave_previews,
)


def _write_min_jpeg(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (32, 32), color=(128, 64, 32)).save(path, "JPEG")


def test_apply_pillow_pixel_limit_from_config() -> None:
    prior = Image.MAX_IMAGE_PIXELS
    try:
        _apply_pillow_pixel_limit({"max_image_pixels": 536_870_912})
        assert Image.MAX_IMAGE_PIXELS == 536_870_912
        _apply_pillow_pixel_limit({"max_image_pixels": 0})
        assert Image.MAX_IMAGE_PIXELS is None
    finally:
        Image.MAX_IMAGE_PIXELS = prior


def test_truncated_jpeg_skips_grid_thumb_without_raising(tmp_path: Path) -> None:
    good = tmp_path / "data" / "ok.jpg"
    bad = tmp_path / "data" / "trunc.jpg"
    _write_min_jpeg(good)
    _write_min_jpeg(bad)
    raw = bad.read_bytes()
    bad.write_bytes(raw[: max(1, len(raw) // 4)])

    dest = tmp_path / "metadata" / "hitsave" / "thumbnails" / "grid" / "f0.jpg"
    assert _write_grid_thumb(bad, dest, 64, 80) is False
    assert not dest.is_file()


def test_write_hitsave_previews_completes_with_one_bad_image(tmp_path: Path) -> None:
    good = tmp_path / "data" / "ok.jpg"
    bad = tmp_path / "data" / "trunc.jpg"
    _write_min_jpeg(good)
    _write_min_jpeg(bad)
    raw = bad.read_bytes()
    bad.write_bytes(raw[: max(1, len(raw) // 4)])

    manifest = write_hitsave_previews(tmp_path, package_id="test-pkg")
    assert manifest is not None
    assert "f0" in manifest["gallery_file_keys"]
    assert "f1" in manifest["gallery_file_keys"]
    manifest_path = tmp_path / "metadata" / "hitsave" / "preview-manifest.json"
    assert manifest_path.is_file()


def _scan_cfg(**over) -> dict:
    cfg = {
        "gallery_max_bytes": 1000,          # tiny: any real PNG is "too big" for a normal gallery image
        "max_image_pixels": 536_870_912,
        "browse_preview_max_bytes_per_image": 10485760,
        "collage_min_images": 4,
        "collage_max_images": 8,
        "grid_thumbnail_max_edge": 64,
        "grid_jpeg_quality": 80,
        "display_max_edge": 200,
        "display_jpeg_quality": 80,
        "scan_dir_names": ["Scans"],
        "scan_extensions": ["tif", "tiff"],
        "scan_max_bytes": 2147483648,
        "browse_canvas": {"medium": [64, 48], "square": [40, 40]},
        "gallery_mime_types": ["image/jpeg", "image/png"],
        "gallery_extensions": ["jpg", "jpeg", "png"],
    }
    cfg.update(over)
    return cfg


def _noisy_png(path: Path, size: tuple[int, int]) -> None:
    import os

    path.parent.mkdir(parents=True, exist_ok=True)
    Image.frombytes("RGB", size, os.urandom(size[0] * size[1] * 3)).save(path, "PNG")


def test_large_scans_get_display_and_grid_and_file_info(tmp_path: Path) -> None:
    _noisy_png(tmp_path / "data" / "game" / "Scans" / "0001.png", (900, 600))
    _noisy_png(tmp_path / "data" / "game" / "cover.png", (900, 600))   # not a scan, over the cap
    (tmp_path / "data" / "game" / "game.xci").write_bytes(b"x" * 10)

    manifest = write_hitsave_previews(tmp_path, package_id="pkg", config=_scan_cfg())

    assert manifest is not None
    keys = manifest["gallery_file_keys"]
    assert len(keys) == 1
    key = keys[0]
    assert manifest["files"][key]["path"] == "data/game/Scans/0001.png"
    assert manifest["files"][key]["scan"] is True
    assert manifest["files"][key]["size"] > 1000
    display = Image.open(tmp_path / manifest["display"][key])
    grid = Image.open(tmp_path / manifest["grid"][key])
    assert max(display.size) == 200 and display.format == "JPEG"
    assert max(grid.size) == 64


def test_scan_folder_match_is_case_insensitive_and_images_only(tmp_path: Path) -> None:
    _noisy_png(tmp_path / "data" / "g" / "scans" / "a.png", (50, 50))
    (tmp_path / "data" / "g" / "scans" / "notes.txt").write_text("hi")
    manifest = write_hitsave_previews(tmp_path, package_id="pkg", config=_scan_cfg())
    assert manifest is not None
    assert [v["path"] for v in manifest["files"].values()] == ["data/g/scans/a.png"]


def test_small_images_still_gallery_without_scan_flag(tmp_path: Path) -> None:
    _write_min_jpeg(tmp_path / "data" / "menu.jpg")
    manifest = write_hitsave_previews(tmp_path, package_id="pkg", config=_scan_cfg(gallery_max_bytes=10_000_000))
    assert manifest is not None
    (info,) = manifest["files"].values()
    assert info["scan"] is False and manifest["display"]


def test_refresh_skips_bags_with_non_payload_previews() -> None:
    import importlib

    pytest = importlib.import_module("pytest")
    pytest.importorskip("psycopg")
    from refresh_bag_previews_wasabi import foreign_preview_keys

    assert foreign_preview_keys(None) == []
    assert foreign_preview_keys({"grid": {"f6": "x", "f7": "y"}, "gallery_file_keys": ["f6", "f7"]}) == []
    assert foreign_preview_keys({"grid": {"menu": "x"}, "gallery_file_keys": ["menu"]}) == ["menu"]


def test_tiff_next_to_iso_is_a_scan(tmp_path: Path) -> None:
    import os

    path = tmp_path / "data" / "redump-x" / "img112.tif"
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.frombytes("RGB", (900, 600), os.urandom(900 * 600 * 3)).save(path, "TIFF")
    (tmp_path / "data" / "redump-x" / "disc.iso").write_bytes(b"x" * 10)
    manifest = write_hitsave_previews(tmp_path, package_id="pkg", config=_scan_cfg())  # tif not a gallery type
    assert manifest is not None
    (key,) = manifest["gallery_file_keys"]
    assert manifest["files"][key] == {"path": "data/redump-x/img112.tif", "size": path.stat().st_size, "scan": True}
    assert Image.open(tmp_path / manifest["display"][key]).format == "JPEG"


def test_refresh_merges_menu_previews_with_scans() -> None:
    import importlib

    importlib.import_module("pytest").importorskip("psycopg")
    from refresh_bag_previews_wasabi import merge_foreign_previews

    old = {"grid": {"menu": "metadata/hitsave/thumbnails/grid/menu.jpg"}, "gallery_file_keys": ["menu"],
           "browse": {"medium": "metadata/hitsave/browse-medium.png"}}
    new = {"grid": {"f4": "g4", "f5": "g5"}, "display": {"f4": "d4", "f5": "d5"},
           "files": {"f4": {"path": "data/x/img124.tif", "size": 1, "scan": True}},
           "gallery_file_keys": ["f4", "f5"], "browse": {"medium": "new-collage.png"}}
    merged = merge_foreign_previews(old, new, ["menu"])
    assert merged["gallery_file_keys"] == ["menu", "f4", "f5"]
    assert merged["grid"]["menu"] == "metadata/hitsave/thumbnails/grid/menu.jpg" and merged["grid"]["f4"] == "g4"
    assert merged["display"] == {"f4": "d4", "f5": "d5"}
    assert merged["browse"] == old["browse"] and merged["files"] == new["files"]


def test_display_never_upscales_small_images(tmp_path: Path) -> None:
    _noisy_png(tmp_path / "data" / "g" / "Scans" / "small.png", (150, 100))
    manifest = write_hitsave_previews(tmp_path, package_id="pkg", config=_scan_cfg())
    (key,) = manifest["gallery_file_keys"]
    assert Image.open(tmp_path / manifest["display"][key]).size == (150, 100)   # display edge 200
    assert Image.open(tmp_path / manifest["grid"][key]).size == (64, 43)


def test_dvd_menu_goes_first_and_keeps_scans(tmp_path: Path) -> None:
    from dip_package_previews import add_dvd_menu_preview

    _noisy_png(tmp_path / "data" / "dvd" / "img124.tif", (300, 200))
    (tmp_path / "data" / "dvd" / "disc.iso").write_bytes(b"x")
    payload = write_hitsave_previews(tmp_path, package_id="pkg", config=_scan_cfg())
    menu = tmp_path / "menu_preview.jpg"
    Image.new("RGB", (720, 480), (10, 20, 30)).save(menu, "JPEG")
    merged = add_dvd_menu_preview(tmp_path, menu_jpg=menu, package_id="pkg", payload_manifest=payload,
                                  config=_scan_cfg())
    scan_key = payload["gallery_file_keys"][0]
    assert merged["gallery_file_keys"] == ["menu", scan_key]
    assert merged["display"]["menu"] == "metadata/hitsave/display/menu.jpg"
    assert merged["files"][scan_key]["scan"] is True
    assert merged["browse"]["medium"] == "metadata/hitsave/browse-medium.png"
    on_disk = json.loads((tmp_path / "metadata/hitsave/preview-manifest.json").read_text())
    assert on_disk == merged


def test_dvd_menu_without_payload_previews(tmp_path: Path) -> None:
    from dip_package_previews import add_dvd_menu_preview

    menu = tmp_path / "menu_preview.jpg"
    Image.new("RGB", (720, 480)).save(menu, "JPEG")
    merged = add_dvd_menu_preview(tmp_path, menu_jpg=menu, package_id="pkg", payload_manifest=None,
                                  config=_scan_cfg())
    assert merged["gallery_file_keys"] == ["menu"] and "files" not in merged


def test_contact_sheet_takes_the_menu_slot_with_its_kind(tmp_path: Path) -> None:
    from dip_package_previews import add_dvd_menu_preview

    sheet = tmp_path / "contact_sheet.jpg"
    Image.new("RGB", (1280, 720), (40, 50, 60)).save(sheet, "JPEG")
    merged = add_dvd_menu_preview(tmp_path, menu_jpg=sheet, package_id="pkg", payload_manifest=None,
                                  config=_scan_cfg(), kind="contact_sheet")
    assert merged["gallery_file_keys"] == ["menu"] and merged["dvd_menu_kind"] == "contact_sheet"
    assert Image.open(tmp_path / merged["display"]["menu"]).size == (1280, 720)
    plain = add_dvd_menu_preview(tmp_path / "m", menu_jpg=sheet, package_id="pkg", payload_manifest=None,
                                 config=_scan_cfg())
    assert "dvd_menu_kind" not in plain  # a menu: the viewer's default label


def test_refresh_keeps_the_contact_sheet_kind() -> None:
    import importlib

    importlib.import_module("pytest").importorskip("psycopg")
    from refresh_bag_previews_wasabi import merge_foreign_previews

    old = {"grid": {"menu": "g/menu.jpg"}, "gallery_file_keys": ["menu"], "dvd_menu_preview": True,
           "dvd_menu_kind": "contact_sheet"}
    new = {"grid": {"f4": "g4"}, "gallery_file_keys": ["f4"]}
    merged = merge_foreign_previews(old, new, ["menu"])
    assert merged["dvd_menu_kind"] == "contact_sheet" and merged["gallery_file_keys"] == ["menu", "f4"]


def _write_pdf(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (300, 400), color=(20, 120, 200)).save(path, "PDF")


needs_pdftoppm = pytest.mark.skipif(shutil.which("pdftoppm") is None, reason="poppler-utils not installed")


@needs_pdftoppm
def test_pdf_only_package_gets_first_page_thumb_and_browse(tmp_path: Path) -> None:
    _write_pdf(tmp_path / "data" / "Press Release.pdf")
    manifest = write_hitsave_previews(tmp_path, package_id="pdf-pkg")
    assert manifest is not None
    assert manifest["document_file_keys"] == ["f0"]
    assert manifest["gallery_file_keys"] == []  # a PDF page is never a gallery image
    assert (tmp_path / manifest["grid"]["f0"]).is_file()
    assert set(manifest["browse"]) == {"medium", "square"}


@needs_pdftoppm
def test_pdf_page_next_to_images_keeps_image_browse(tmp_path: Path) -> None:
    _write_min_jpeg(tmp_path / "data" / "a.jpg")
    _write_pdf(tmp_path / "data" / "b.pdf")
    manifest = write_hitsave_previews(tmp_path, package_id="mixed-pkg")
    assert manifest["gallery_file_keys"] == ["f0"]
    assert manifest["document_file_keys"] == ["f1"]
    assert set(manifest["grid"]) == {"f0", "f1"}


def test_pdf_pages_off_leaves_pdf_only_package_without_previews(tmp_path: Path) -> None:
    _write_pdf(tmp_path / "data" / "manual.pdf")
    assert write_hitsave_previews(tmp_path, package_id="dump-pkg", pdf_pages=False) is None


def test_unrenderable_pdf_gives_no_previews(tmp_path: Path) -> None:
    bad = tmp_path / "data" / "broken.pdf"
    bad.parent.mkdir(parents=True)
    bad.write_bytes(b"%PDF-1.4 not really a pdf")
    assert write_hitsave_previews(tmp_path, package_id="bad-pdf") is None
    assert not list((tmp_path / "metadata").rglob("*.jpg"))
