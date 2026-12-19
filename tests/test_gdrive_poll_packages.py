"""The Drive sweep's package filter (the Python inside gdrive-redump-poll-packages.sh)."""

import json
import re
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/remote-intake/gdrive-redump-poll-packages.sh"


def _filter_source() -> str:
    match = re.search(r"python3 - <<'PY' \"\$POLL_JSON\"\n(.*?)\nPY\n", SCRIPT.read_text(), re.S)
    assert match, "heredoc not found in gdrive-redump-poll-packages.sh"
    return match.group(1)


def _run(tmp_path, packages):
    poll = tmp_path / "poll.json"
    poll.write_text(json.dumps({"packages": packages}))
    code = tmp_path / "filter.py"
    code.write_text(_filter_source())
    return subprocess.run(
        [sys.executable, "-I", str(code), str(poll)], capture_output=True, text=True, check=True
    )


def test_every_lane_is_passed_on(tmp_path):
    packages = [
        {"id": "a", "name": "A", "lane": "redump", "ready_slug": "redump-a"},
        {"id": "b", "name": "B", "lane": "no-intro", "ready_slug": "nointro-b"},
        {"id": "c", "name": "C", "lane": "others", "ready_slug": "others-c"},
        {"id": "d", "name": "Guild Saga", "lane": "press-material", "ready_slug": "press-guild-saga"},
    ]
    out = _run(tmp_path, packages).stdout.splitlines()
    assert out == [
        "a\tredump\tredump-a",
        "b\tno-intro\tnointro-b",
        "c\tothers\tothers-c",
        "d\tpress-material\tpress-guild-saga",
    ]


def test_press_lane_slug_fallback(tmp_path):
    out = _run(tmp_path, [{"id": "d", "name": "Chime Flat", "lane": "press-material"}]).stdout
    assert out == "d\tpress-material\tpress-chime-flat\n"


def test_unknown_lane_warns(tmp_path):
    res = _run(tmp_path, [{"id": "e", "name": "X", "lane": "mystery", "ready_slug": "m-x"}])
    assert res.stdout == ""
    assert "unknown lane 'mystery'" in res.stderr
