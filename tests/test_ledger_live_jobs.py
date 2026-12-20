"""Live job status: step lines, the polled payload, the finished job's outcome (ledger/live_jobs.py)."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ledger"))

import live_jobs  # noqa: E402
from job_steps import Steps  # noqa: E402
from windmill_client import job_outcome  # noqa: E402

LOG = "noise\nSTEP 1/3 Reading the catalog record\nmore noise\nSTEP 2/3 Updating the record in Omeka\n"


def test_steps_print_parseable_lines(capsys) -> None:
    s = Steps(2)
    s.step("One")
    s.step("Two <b>")
    steps, total = live_jobs.parse_steps(capsys.readouterr().out)
    assert steps == ["One", "Two <b>"] and total == 2


def test_running_shows_current_step_and_ticks() -> None:
    assert live_jobs.status_text(LOG, done=False, ok=None) == "Step 2 of 3: Updating the record in Omeka"
    html = live_jobs.steps_html(LOG, done=False, ok=None)
    assert '<li class="done">' in html and '<li class="current">' in html


def test_failed_marks_last_step_and_escapes() -> None:
    html = live_jobs.steps_html(LOG + "STEP 3/3 <script>\n", done=True, ok=False)
    assert '<li class="failed">' in html and "&lt;script&gt;" in html and "The job failed." in html


def test_no_steps_yet() -> None:
    assert live_jobs.status_text("", done=False, ok=None) == "Starting…"


def _job(finish):
    return live_jobs.LiveJob(job_id="j", script_path="f/x", title="t", finish=finish)


def test_poll_finishes_once_and_payload_carries_page() -> None:
    calls = []

    def finish(code, log):
        calls.append((code, log))
        return live_jobs.Outcome(page=b"<main>done</main>")

    job = _job(finish)
    upd = lambda jid, off: {"completed": True, "new_logs": LOG[off:], "log_offset": len(LOG)}  # noqa: E731
    info = lambda jid: {"success": True, "result": '{"a": 1}'}  # noqa: E731
    for _ in range(2):
        live_jobs.poll(job, update=upd, info=info, outcome_of=job_outcome)
    assert len(calls) == 1 and calls[0][0] == 0
    data = live_jobs.status_payload(job, page_url="/jobs/j")
    assert data["done"] and data["ok"] and data["page"] == "<main>done</main>"


def test_poll_waits_while_running() -> None:
    job = _job(lambda c, l: live_jobs.Outcome(page=b""))
    live_jobs.poll(job, update=lambda jid, off: {"completed": False, "new_logs": "STEP 1/2 A\n", "log_offset": 11},
                   info=lambda jid: None, outcome_of=job_outcome)
    data = live_jobs.status_payload(job, page_url="/jobs/j")
    assert not data["done"] and "Step 1 of 2: A" in data["steps_html"] and job.log_offset == 11


def test_failed_job_outcome_and_redirect_payload() -> None:
    job = _job(lambda code, log: live_jobs.Outcome(redirect="/item/x?notice=fail"))
    live_jobs.poll(job, update=lambda jid, off: {"completed": True, "new_logs": "", "log_offset": 0},
                   info=lambda jid: {"success": False, "result": {"error": {"message": "boom"}}, "logs": "tail"},
                   outcome_of=job_outcome)
    data = live_jobs.status_payload(job, page_url="/jobs/j")
    assert data["ok"] is False and data["redirect"] == "/item/x?notice=fail"


def test_job_outcome_texts() -> None:
    assert job_outcome({"success": True, "result": '{"moved": "k"}'}) == (0, '{\n  "moved": "k"\n}')
    code, text = job_outcome({"success": False, "result": {"error": {"message": "boom"}}, "logs": "a\nb",
                              "script_path": "f/x"}, ui_base="https://wm")
    assert code == 1 and "boom" in text and text.endswith("Script: https://wm/scripts/get/f/x")
