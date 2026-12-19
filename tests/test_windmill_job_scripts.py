"""Every script a Windmill job runs from /app/scripts is in the image or mounted from the checkout.

The ingest-worker Dockerfile copies an explicit list of scripts into the ingest-worker and
omeka-catalog images. A job that runs a script missing from that list fails with "No such file"
unless it mounts the checkout's scripts/ itself (-v "$ARCHIVER_HOST_PATH/scripts:/app/scripts:ro").
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
JOBS = sorted((ROOT / "windmill_ops/wmill/f/hitsave").glob("*.sh"))
SCRIPT_RE = re.compile(r"/app/scripts/([A-Za-z0-9_.-]+\.py)")
MOUNT_RE = re.compile(r"scripts:/app/scripts")


def _image_scripts() -> set[str]:
    text = (ROOT / "ingest-worker/Dockerfile").read_text(encoding="utf-8")
    return set(re.findall(r"\bscripts/([A-Za-z0-9_.-]+\.py)\b", text))


def test_jobs_found() -> None:
    assert JOBS


def test_job_scripts_are_in_the_image_or_mounted() -> None:
    in_image = _image_scripts()
    missing = []
    for job in JOBS:
        text = job.read_text(encoding="utf-8")
        if MOUNT_RE.search(text):
            continue
        missing += [f"{job.name}: {s}" for s in SCRIPT_RE.findall(text) if s not in in_image]
    assert not missing, "add these to the COPY list in ingest-worker/Dockerfile, or mount scripts/: " + ", ".join(missing)
