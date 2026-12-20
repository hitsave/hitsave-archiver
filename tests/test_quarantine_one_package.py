"""Quarantining some packages of a record: the form asks which, and publishing leaves them hidden."""
from __future__ import annotations

import datetime as dt
import html
import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "ledger"))

import catalog_quarantine as cq  # noqa: E402


def _script(name: str):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), ROOT / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _package(key: str, files: list[str], size: int) -> dict:
    return {
        "id": 1, "game_key": key, "status": "complete", "source_path": "/data/B/Battletoads",
        "file_count": len(files), "total_bytes": size, "created_at": dt.datetime(2026, 10, 27),
        "inventory_json": {"files": [{"path": f"data/Battletoads/{f}"} for f in files]},
    }


FAN_ART = _package("battletoads-old", ["drawing <1>.jpg"], 182908)
PRESS_KIT = _package("battletoads-new", ["Logo.png", "KeyArt.png", "Large.png", "Small.png"], 86542127)
SCANS = _package("battletoads-scans", ["scan1.tif"], 5000)
BOTH = [FAN_ART, PRESS_KIT]
THREE = [FAN_ART, PRESS_KIT, SCANS]
HINT = {"game_key": "battletoads-old", "omeka_item_id": 700, "moby_title": "Battletoads", "status": "complete"}


@pytest.fixture(autouse=True)
def _script_exists(monkeypatch, tmp_path) -> None:
    script = tmp_path / "curation-quarantine-omeka.py"
    script.write_text("")
    monkeypatch.setattr(cq, "SCRIPT", script)


def _form(*ticked: str) -> dict[str, list[str]]:
    form = {"omeka_ref": ["700"], "block_reason": ["not_press_material"], "note": ["Fan art"]}
    return {**form, "package": list(ticked)} if ticked else form


def _argv(form, packages):
    argv, errors, _ = cq.validate_and_argv(form, is_post=True, packages=packages)
    return argv, errors


# --- the form ----------------------------------------------------------------------------------

def test_form_lists_the_packages_and_ticks_nothing() -> None:
    page = cq.render_quarantine_page(form={"omeka_ref": ["700"]}, hint=HINT, packages=BOTH).decode()
    assert page.count('type="checkbox" name="package"') == 2
    assert '" checked>' not in page
    assert "tick all 2 packages" in page
    assert "1 file " in page and "4 files" in page
    assert "drawing &lt;1&gt;.jpg" in page and "Logo.png, KeyArt.png, Large.png, …" in page


def test_form_keeps_the_ticks_after_an_error() -> None:
    form = _form("battletoads-old", "battletoads-scans")
    page = cq.render_quarantine_page(form=form, hint=HINT, packages=THREE).decode()
    assert page.count('" checked>') == 2
    assert 'value="battletoads-old" checked' in page and 'value="battletoads-scans" checked' in page


def test_form_asks_nothing_extra_for_a_single_package() -> None:
    page = cq.render_quarantine_page(form={"omeka_ref": ["700"]}, hint=HINT, packages=[PRESS_KIT]).decode()
    assert 'name="package"' not in page


def test_form_is_gone_after_a_successful_quarantine() -> None:
    done = cq.render_quarantine_page(form=_form(), hint=HINT, packages=BOTH, result=(0, "ok")).decode()
    assert "Quarantined" in done and 'name="note"' not in done
    failed = cq.render_quarantine_page(form=_form(), hint=HINT, packages=BOTH, result=(1, "boom")).decode()
    assert 'name="note"' in failed


# --- what runs ---------------------------------------------------------------------------------

def test_several_packages_need_a_choice() -> None:
    argv, errors = _argv(_form(), BOTH)
    assert argv is None and "Tick the ones" in errors[0]


def test_one_package_runs_by_game_key() -> None:
    argv, errors = _argv(_form("battletoads-old"), BOTH)
    assert not errors
    assert argv[2:4] == ["--game-key", "battletoads-old"] and argv[4] == "--reason"


def test_several_packages_go_in_one_run() -> None:
    argv, errors = _argv(_form("battletoads-scans", "battletoads-old"), THREE)
    assert not errors
    assert argv[2:6] == ["--game-key", "battletoads-old", "--game-key", "battletoads-scans"]
    assert argv[6] == "--reason"


def test_package_that_is_not_on_the_record_is_refused() -> None:
    for packages in (BOTH, [PRESS_KIT], []):
        argv, errors = _argv(_form("other-game"), packages)
        assert argv is None and "isn't on this record" in errors[0]
    argv, errors = _argv(_form("battletoads-old", "other-game"), BOTH)  # one good tick doesn't help
    assert argv is None and "isn't on this record" in errors[0]


def test_the_only_package_left_runs_by_game_key() -> None:
    # By item, the script would overwrite the reason on packages that are already quarantined.
    argv, errors = _argv(_form(), [PRESS_KIT])
    assert not errors and argv[2:4] == ["--game-key", "battletoads-new"]


class _Conn:
    """Answers _fetch_rows from {game_key: (item, media)}."""

    def __init__(self, bags):
        self.bags = bags

    def cursor(self):
        return self

    def execute(self, sql, args):
        self.rows = [(k, *self.bags[k]) for k in self.bags if k in args[0]]

    def fetchall(self):
        return self.rows

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_script_takes_several_packages_and_refuses_an_unknown_one() -> None:
    q = _script("curation-quarantine-omeka")
    conn = _Conn({"old": (700, 701), "new": (700, 905), "scans": (700, 906)})
    rows = q._fetch_rows(conn, game_keys=["old", "scans"], omeka_item_id=None)
    assert rows == [("old", 700, 701), ("scans", 700, 906)]
    assert q.omeka_ids_to_hide(rows, keep_items=frozenset({700})) == [("media", 701), ("media", 906)]
    with pytest.raises(SystemExit, match="Unknown game_key: gone"):
        q._fetch_rows(conn, game_keys=["old", "gone"], omeka_item_id=None)


def test_quarantine_deletes_package_media_but_hides_a_disc_with_contents() -> None:
    q = _script("curation-quarantine-omeka")
    rows = [("old", 700, 701), ("disc", 700, 906), ("never-attached", 700, None)]
    assert q.media_actions(rows) == ([("old", 701), ("disc", 906)], [])
    assert q.media_actions(rows, disc_keys=frozenset({"disc"})) == ([("old", 701)], [906])


class _Resp:
    def __init__(self, status: int, body: dict | None = None):
        self.status_code, self.body = status, body or {}

    def json(self):
        return self.body

    def raise_for_status(self):
        assert self.status_code < 400


class _Http:
    def __init__(self, after_delete: int):
        self.after_delete, self.calls, self.deleted = after_delete, [], False

    def get(self, url, **kw):
        self.calls.append(("GET", url))
        return _Resp(self.after_delete if self.deleted else 200, {"o:id": 701})

    def delete(self, url, **kw):
        self.calls.append(("DELETE", url))
        self.deleted = True
        return _Resp(500)  # Omeka can answer 500 after a successful delete


def test_delete_media_backs_up_then_checks_it_is_gone(tmp_path) -> None:
    q = _script("curation-quarantine-omeka")
    http = _Http(after_delete=404)
    q.delete_media(http, "https://o/api", {}, 701, api_url=lambda b, p, c: f"{b}/{p}", backup_dir=tmp_path)
    assert http.calls == [("GET", "https://o/api/media/701"), ("DELETE", "https://o/api/media/701"),
                          ("GET", "https://o/api/media/701")]
    assert '"o:id": 701' in (tmp_path / "media-701.json").read_text()
    with pytest.raises(RuntimeError, match="still exists"):
        q.delete_media(_Http(after_delete=200), "https://o/api", {}, 701, api_url=lambda b, p, c: f"{b}/{p}",
                       backup_dir=None)


# --- confirm -----------------------------------------------------------------------------------

def _confirm(form, packages) -> str:
    return html.unescape(cq.render_quarantine_page(form=form, hint=HINT, confirm=True, packages=packages).decode())


def test_confirm_names_only_the_chosen_package() -> None:
    page = _confirm(_form("battletoads-new"), BOTH)
    assert "Quarantine this package?" in page
    assert 'name="package" value="battletoads-new"' in page
    assert "KeyArt.png" in page
    assert "drawing <1>.jpg" not in page and "<code>battletoads-old</code>" not in page
    assert "The record and its other package stay as they are" in page


def test_confirm_several_packages() -> None:
    page = _confirm(_form("battletoads-old", "battletoads-scans"), THREE)
    assert "Quarantine these 2 packages?" in page
    assert "Only these 2 packages are removed from the catalog record" in page
    assert 'name="package" value="battletoads-old"' in page and 'name="package" value="battletoads-scans"' in page
    assert "KeyArt.png" not in page
    assert "The record and its other package stay as they are" in page


def test_confirm_every_package_takes_the_whole_record() -> None:
    page = _confirm(_form("battletoads-old", "battletoads-new"), BOTH)
    assert "Quarantine this record?" in page
    assert "The catalog record disappears from the public site, and its packages are removed" in page
    assert page.count('type="hidden" name="package"') == 2
    assert "drawing <1>.jpg" in page and "KeyArt.png" in page


def test_confirm_pins_the_only_package() -> None:
    page = _confirm(_form(), [PRESS_KIT])
    assert "Quarantine this record?" in page and 'name="package" value="battletoads-new"' in page


# --- publishing --------------------------------------------------------------------------------

ROWS = [("old", 701, "quarantine"), ("new", 905, "complete")]


def test_publishing_a_record_leaves_quarantined_packages_hidden() -> None:
    vis = _script("set-omeka-visibility")
    bags = vis.bags_to_change(ROWS, is_public=True)
    assert vis.resources_to_update(700, bags) == [("items", 700), ("media", 905)]


def test_hiding_a_record_hides_every_package() -> None:
    vis = _script("set-omeka-visibility")
    assert vis.bags_to_change(ROWS, is_public=False) == [("old", 701), ("new", 905)]


def test_a_quarantined_package_cannot_be_published() -> None:
    vis = _script("set-omeka-visibility")
    with pytest.raises(SystemExit, match="old is quarantined"):
        vis.bags_to_change(ROWS, is_public=True, game_key="old")
    with pytest.raises(SystemExit, match="Every package"):
        vis.bags_to_change(ROWS[:1], is_public=True)
    assert vis.bags_to_change(ROWS, is_public=True, game_key="new") == [("new", 905)]
