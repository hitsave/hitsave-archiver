"""Item page: Packages on this record (ledger/item_packages.py) and POST /item/packages/visibility."""
from __future__ import annotations

import sys
import threading
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ledger"))

import item_packages  # noqa: E402

DAY = datetime(2026, 12, 20, tzinfo=timezone.utc)


def _row(rid, key, status="complete", media=None, **kw):
    return {"id": rid, "game_key": key, "status": status, "omeka_item_id": 27044, "omeka_media_id": media,
            "disc_contents_media_id": None, "source_path": f"/data/press-material/X/{key}", "file_count": 28,
            "total_bytes": 44_515_231, "created_at": DAY, "block_reason": kw.get("block_reason"),
            "package_storage_prefix": f"press-material/A/{key}", "aip_uploaded_at": DAY}


OLD = _row(1, "alice-old", "quarantine", None, block_reason="not_press_material")
NEW = _row(2, "alice-new", "complete", 48589)
LIVE = _row(3, "alice-live", "complete", 50000)
BUSY = _row(4, "alice-busy", "uploading_package", None)


def test_states() -> None:
    assert item_packages.package_state(OLD, set()) == "quarantine"
    assert item_packages.package_state(NEW, {48589}) == "hidden"
    assert item_packages.package_state(LIVE, {48589}) == "public"
    assert item_packages.package_state(LIVE, None) == "unknown"
    assert item_packages.package_state(BUSY, set()) == "other"


def test_panel_lists_every_package_with_its_action() -> None:
    html = item_packages.render_packages_panel(
        [OLD, NEW, LIVE, BUSY], item_id=27044, current_key="alice-new", hidden_media={48589},
        item_public=True, is_admin=True)
    assert "Item 27044 holds 4 packages" in html
    rows = {k: html.split(f'data-key="{k}"', 1)[1].split("</tr>", 1)[0] for k in ("alice-old", "alice-new",
                                                                                  "alice-live", "alice-busy")}
    assert "not_press_material" in rows["alice-old"] and "Release from quarantine" in rows["alice-old"]
    assert ">Publish</button>" in rows["alice-new"] and "(this page)" in rows["alice-new"]
    assert ">Hide</button>" in rows["alice-live"] and "Publish</button>" not in rows["alice-live"]
    assert "package=alice-live" in rows["alice-live"] and "/quarantine?omeka_ref=27044" in rows["alice-live"]
    assert "uploading_package" in rows["alice-busy"] and "<button" not in rows["alice-busy"]


def test_panel_notes_hidden_record_and_unread_omeka() -> None:
    html = item_packages.render_packages_panel([NEW], item_id=27044, current_key="alice-new", hidden_media=None,
                                               item_public=False, is_admin=False)
    assert "The record itself is hidden" in html and "couldn" in html
    assert ">Publish</button>" in html and ">Hide</button>" in html


def test_panel_escapes_and_is_empty_without_rows() -> None:
    evil = _row(9, "k<script>", "complete", 1)
    html = item_packages.render_packages_panel([evil], item_id=1, current_key="x", hidden_media=set(),
                                               item_public=True, is_admin=False)
    assert "<script>" not in html and "k&lt;script&gt;" in html
    assert item_packages.render_packages_panel([], item_id=1, current_key="x", hidden_media=set(),
                                               item_public=True, is_admin=False) == ""


@pytest.mark.parametrize("form,why", [
    ({"game_key": ["alice-new"], "is_public": ["true"]}, "Missing"),
    ({"omeka_ref": ["27044"], "game_key": ["nope"], "is_public": ["true"]}, "isn't on item 27044"),
    ({"omeka_ref": ["99"], "game_key": ["alice-new"], "is_public": ["true"]}, "isn't on item 99"),
    ({"omeka_ref": ["27044"], "game_key": ["alice-old"], "is_public": ["true"]}, "Only a complete package"),
    ({"omeka_ref": ["27044"], "game_key": ["alice-new"], "is_public": ["maybe"]}, "Missing"),
])
def test_check_refuses(form, why) -> None:
    rows = {r["game_key"]: r for r in (OLD, NEW)}
    row, _, _, error = item_packages.check_package_visibility(form, fetch_row=rows.get)
    assert row is None and why in error


def test_check_accepts() -> None:
    form = {"omeka_ref": ["https://archive.hitsave.org/ark:/78322/27044"], "game_key": ["alice-new"],
            "is_public": ["false"]}
    row, item_id, make_public, error = item_packages.check_package_visibility(form, fetch_row={"alice-new": NEW}.get)
    assert (row["game_key"], item_id, make_public, error) == ("alice-new", 27044, False, "")


# --- the route, through the real request handler ---------------------------------------------

@pytest.fixture()
def ledger(tmp_path, monkeypatch):
    (tmp_path / "db.yaml").write_text("postgres: {host: 127.0.0.1, port: 1, database: x, user: x, password: x}\n")
    (tmp_path / "ledger.yaml").write_text(
        f"database: {{config_file: {tmp_path / 'db.yaml'}}}\n"
        "omeka: {public_admin_base: 'https://o/admin', public_site_base: 'https://o'}\n"
    )
    monkeypatch.setenv("HITSAVE_LEDGER_CONFIG", str(tmp_path / "ledger.yaml"))
    for p in (str(ROOT / "ledger"), str(ROOT / "scripts")):
        monkeypatch.syspath_prepend(p)
    sys.modules.pop("app", None)
    import app

    rows = {r["game_key"]: dict(r) for r in (OLD, NEW, LIVE)}
    runs, audits = [], []
    monkeypatch.setattr(app, "fetch_item", lambda connect, key: rows.get(key))
    monkeypatch.setattr(app, "run_visibility", lambda ref, *, is_public, game_key=None:
                        runs.append((ref, is_public, game_key)) or (0, "{}"))
    monkeypatch.setattr(app, "audit", lambda action, user, **kw: audits.append((action, kw)))
    marked = []
    monkeypatch.setattr(app.HIDDEN_PACKAGES, "mark_public", lambda m: marked.append(("public", m)))
    monkeypatch.setattr(app.HIDDEN_PACKAGES, "mark_private", lambda m: marked.append(("private", m)))
    server = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}", runs, audits, marked
    server.shutdown()
    sys.modules.pop("app", None)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _post(url, fields):
    opener = urllib.request.build_opener(_NoRedirect)
    try:
        opener.open(urllib.request.Request(url, data=urllib.parse.urlencode(fields).encode()))
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get("Location", "")
    raise AssertionError("expected a redirect")


def test_publish_one_package(ledger) -> None:
    base, runs, audits, marked = ledger
    code, loc = _post(f"{base}/item/packages/visibility", {"omeka_ref": "27044", "game_key": "alice-new",
                                                           "is_public": "true", "return_to": "/item?key=alice-new"})
    assert code == 303 and loc.startswith("/item?key=alice-new") and "Published" in urllib.parse.unquote(loc)
    assert runs == [("27044", True, "alice-new")] and marked == [("public", 48589)]
    assert audits[0][0] == "publish-package"


def test_hide_one_package_and_refuse_quarantined(ledger) -> None:
    base, runs, _, marked = ledger
    _post(f"{base}/item/packages/visibility", {"omeka_ref": "27044", "game_key": "alice-live", "is_public": "false"})
    assert runs == [("27044", False, "alice-live")] and marked == [("private", 50000)]
    code, loc = _post(f"{base}/item/packages/visibility", {"omeka_ref": "27044", "game_key": "alice-old",
                                                           "is_public": "true", "return_to": "https://evil/x"})
    assert code == 303 and loc.startswith("/item?key=alice-old") and len(runs) == 1
