"""Ledger /move through the real request handler: form, review, confirm (ledger, Omeka, Windmill faked)."""
from __future__ import annotations

import json
import sys
import threading
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

ROW = {"id": 7, "game_key": "blade-2-01a2383a", "status": "complete", "omeka_item_id": 28222,
       "omeka_media_id": 44883, "disc_contents_media_id": None, "source_path": "/x/Blade2NS", "file_count": 2,
       "total_bytes": 1850603, "created_at": datetime(2026, 12, 2, tzinfo=timezone.utc), "inventory_json": {},
       "updated_at": datetime(2026, 12, 2, tzinfo=timezone.utc)}
ITEMS = {28222: {"o:title": "Blade 2", "o:is_public": False},
         44530: {"o:title": "Blade II The Return of Evil", "o:is_public": False}}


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

    bags = {28222: [{**ROW, "game_key": "blade-2-01a17f8b"}], 44530: []}
    runs = []
    monkeypatch.setattr(app, "fetch_item", lambda connect, key: dict(ROW) if key == ROW["game_key"] else None)
    monkeypatch.setattr(app, "fetch_item_json", ITEMS.get)
    monkeypatch.setattr(app.package_move, "bags_on_item", lambda connect, item_id, key: bags.get(item_id, []))

    def run(ops, path, args):
        runs.append((path, args))
        return 0, json.dumps({"moved": args["game_key"], "from_item": 28222, "to_item": int(args["to_item"]),
                              "new_media": 48588, "new_media_public": False})

    monkeypatch.setattr(app, "run_script_via_windmill", run)
    marked = []
    monkeypatch.setattr(app.HIDDEN_PACKAGES, "mark_private", marked.append)
    server = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}", bags, runs, marked
    server.shutdown()
    sys.modules.pop("app", None)


def _get(url):
    try:
        with urllib.request.urlopen(url) as r:
            return r.status, r.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()


def _post(url, fields):
    data = urllib.parse.urlencode(fields).encode()
    with urllib.request.urlopen(urllib.request.Request(url, data=data)) as r:
        return r.read().decode()


def test_form_review_confirm(ledger) -> None:
    base, _, runs, marked = ledger
    status, page = _get(f"{base}/move?key=blade-2-01a2383a")
    assert status == 200 and 'name="to_item"' in page
    review = _post(f"{base}/move", {"key": "blade-2-01a2383a", "to_item": "ark:/78322/44530"})
    assert "Move this package?" in review and "Blade II The Return of Evil" in review and not runs
    done = _post(f"{base}/move", {"key": "blade-2-01a2383a", "to_item": "44530", "from_item": "28222",
                                  "confirmed": "yes"})
    assert "<h2>Moved</h2>" in done
    assert runs == [("f/hitsave/move_package_to_item",
                     {"game_key": "blade-2-01a2383a", "to_item": "44530", "allow_empty_source": False})]
    assert marked == [48588]


def test_unknown_package_is_404(ledger) -> None:
    status, page = _get(f"{ledger[0]}/move?key=nope")
    assert status == 404 and "no package with that key" in page


def test_bad_target_shows_the_form_again(ledger) -> None:
    base, _, runs, _ = ledger
    page = _post(f"{base}/move", {"key": "blade-2-01a2383a", "to_item": "28222"})
    assert "already on item 28222" in page and 'name="to_item"' in page and not runs


def test_empty_source_needs_the_tick(ledger) -> None:
    base, bags, runs, _ = ledger
    bags[28222] = []
    fields = {"key": "blade-2-01a2383a", "to_item": "44530", "from_item": "28222", "confirmed": "yes"}
    page = _post(f"{base}/move", fields)
    assert "Tick the box" in page and 'name="allow_empty_source"' in page and not runs
    _post(f"{base}/move", {**fields, "allow_empty_source": "yes"})
    assert runs[0][1]["allow_empty_source"] is True
