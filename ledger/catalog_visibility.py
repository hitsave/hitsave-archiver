"""Omeka visibility toggle (wraps scripts/set-omeka-visibility.py)."""
from __future__ import annotations

import subprocess
from pathlib import Path

from catalog_correct import parse_omeka_item_id

SCRIPT = Path("/app/scripts/set-omeka-visibility.py")


def run_visibility(omeka_ref: str, *, is_public: bool, game_key: str | None = None) -> tuple[int, str]:
    """Publish or hide an item and all its bags, or with game_key only that bag's package."""
    import os

    if parse_omeka_item_id(omeka_ref) is None:
        return 1, f"Invalid omeka_ref: {omeka_ref!r}"
    if not SCRIPT.is_file():
        return 1, f"Missing {SCRIPT}"
    flag = "--public" if is_public else "--private"
    env = os.environ.copy()
    env.setdefault("HITSAVE_CONFIG_ROOT", "/config")
    env.setdefault("PYTHONPATH", "/app/scripts")
    cmd = ["python", str(SCRIPT), "--omeka-ref", omeka_ref.strip(), flag]
    if game_key:
        cmd += ["--game-key", game_key]
    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        timeout=120,
        env=env,
    )
    out = (proc.stdout or "") + (proc.stderr or "")
    return proc.returncode, out.strip()
