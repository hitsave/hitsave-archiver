"""Item-level actions reach every bag on an item (an item can hold several, one ledger row each)."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))


def _script(name: str):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), ROOT / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_visibility_sets_the_item_once_and_every_bags_media() -> None:
    vis = _script("set-omeka-visibility")
    rows = [("first-01", 701), ("current-01", 905), ("no-media-yet", None)]
    assert vis.resources_to_update(700, rows) == [("items", 700), ("media", 701), ("media", 905)]
    assert vis.resources_to_update(700, [("only", 701), ("dup", 701)]) == [("items", 700), ("media", 701)]


def test_quarantine_hides_each_item_and_media_once() -> None:
    q = _script("curation-quarantine-omeka")
    rows = [("first-01", 700, 701), ("current-01", 700, 905), ("unregistered", None, None)]
    assert q.omeka_ids_to_hide(rows) == [("items", 700), ("media", 701), ("media", 905)]
