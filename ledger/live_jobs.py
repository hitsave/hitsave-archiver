"""Windmill jobs that a ledger button starts, followed live next to that button.

A button with data-live-job sends its form in the background (LIVE_SCRIPT). The ledger starts the
Windmill job without waiting for it and answers 202 with a status URL: the asynchronous
request-reply pattern. The page polls that URL, shows the job's steps in the form's role="status"
element and, when the job ends, swaps in the result page. Jobs announce their steps with log lines
`STEP <n>/<total> <text>` (scripts/job_steps.py).

Without JavaScript the form posts normally, and the ledger redirects to /jobs/<id>: a page that
refreshes itself until the job ends, then shows the same result.

The ledger keeps what it needs to render a result (the item, the changes, …) in memory. After a
restart it still shows a job's steps and outcome from Windmill, without the detailed result page.
"""
from __future__ import annotations

import html
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable

STEP_RE = re.compile(r"^STEP (\d+)/(\d+) (.+?)\s*$", re.M)
KEEP_SECONDS = 24 * 3600
POLL_MS = 1500


@dataclass
class Outcome:
    """What the finished job shows: a result page, or a redirect (with a notice) to another page."""

    page: bytes | None = None
    redirect: str | None = None
    ok: bool = True


@dataclass
class LiveJob:
    job_id: str
    script_path: str
    title: str
    finish: Callable[[int, str], Outcome]
    created: float = field(default_factory=time.time)
    log: str = ""
    log_offset: int = 0
    outcome: Outcome | None = None
    lock: threading.Lock = field(default_factory=threading.Lock)


class Registry:
    """The jobs this ledger process started, by Windmill job id. Forgets them after a day."""

    def __init__(self) -> None:
        self._jobs: dict[str, LiveJob] = {}
        self._lock = threading.Lock()

    def add(self, job: LiveJob) -> None:
        with self._lock:
            cutoff = time.time() - KEEP_SECONDS
            for key in [k for k, j in self._jobs.items() if j.created < cutoff]:
                del self._jobs[key]
            self._jobs[job.job_id] = job

    def get(self, job_id: str) -> LiveJob | None:
        with self._lock:
            return self._jobs.get(job_id)


def parse_steps(log: str) -> tuple[list[str], int]:
    """The step texts announced so far, in order, and the announced total (0: none yet)."""
    seen: dict[int, str] = {}
    total = 0
    for m in STEP_RE.finditer(log or ""):
        seen[int(m.group(1))] = m.group(3)
        total = int(m.group(2))
    return [seen[n] for n in sorted(seen)], total


def status_text(log: str, *, done: bool, ok: bool | None) -> str:
    steps, total = parse_steps(log)
    if done:
        return "Done." if ok else "The job failed."
    if not steps:
        return "Starting…"
    return f"Step {len(steps)} of {max(total, len(steps))}: {steps[-1]}"


def steps_html(log: str, *, done: bool, ok: bool | None) -> str:
    """The step list for the status element: finished steps ticked, the current one marked."""
    steps, _ = parse_steps(log)
    items = []
    for i, text in enumerate(steps):
        last = i == len(steps) - 1
        if not last or (done and ok):
            mark, cls = "✓", "done"
        elif done:
            mark, cls = "✗", "failed"
        else:
            mark, cls = "…", "current"
        items.append(f'<li class="{cls}"><span aria-hidden="true">{mark}</span> {html.escape(text)}</li>')
    listing = f'<ol class="job-steps">{"".join(items)}</ol>' if items else ""
    return f'<p class="job-status-line">{html.escape(status_text(log, done=done, ok=ok))}</p>{listing}'


def poll(job: LiveJob, *, update: Callable[[str, int], dict | None], info: Callable[[str], dict | None],
         outcome_of: Callable[[dict], tuple[int, str]]) -> None:
    """Read the job's new log lines; when it has ended, render its outcome once."""
    with job.lock:
        if job.outcome is not None:
            return
        upd = update(job.job_id, job.log_offset)
        if not upd:
            return
        job.log += str(upd.get("new_logs") or "")
        job.log_offset = int(upd.get("log_offset") or job.log_offset)
        if not upd.get("completed"):
            return
        done = info(job.job_id)
        if done is None:
            return
        code, text = outcome_of(done)
        try:
            job.outcome = job.finish(code, text)
        except Exception as exc:  # noqa: BLE001 - the job ran; still show that it ended
            job.outcome = Outcome(page=None, ok=False, redirect=None)
            job.log += f"\n(The ledger couldn't show the result: {exc})\n{text}"
        job.outcome.ok = job.outcome.ok and code == 0


def status_payload(job: LiveJob, *, page_url: str) -> dict[str, Any]:
    """The JSON the page polls."""
    out = job.outcome
    done = out is not None
    ok = out.ok if out else None
    data: dict[str, Any] = {"done": done, "steps_html": steps_html(job.log, done=done, ok=ok)}
    if out is not None:
        data["ok"] = out.ok
        if out.redirect:
            data["redirect"] = out.redirect
        elif out.page is not None:
            data["page"] = out.page.decode("utf-8")
        else:
            data["redirect"] = page_url  # no result page: show the plain job page
    return data


def plain_job_html(*, title: str, log: str, done: bool, ok: bool | None, result: str, windmill_link: str) -> str:
    """Body of /jobs/<id> when the ledger has no result page for the job (restart, or rendering failed)."""
    parts = [f'<div class="job-status" role="status">{steps_html(log, done=done, ok=ok)}</div>']
    if done:
        parts.append(f"<pre>{html.escape(result)}</pre>")
    if windmill_link:
        parts.append(f'<p><a href="{html.escape(windmill_link)}" target="_blank" rel="noopener">'
                     f"Open the job in Windmill ↗</a></p>")
    return f'<div class="panel"><h2>{html.escape(title)}</h2>{"".join(parts)}</div>'


STATUS_ELEMENT = '<div class="job-status" data-job-status role="status" aria-live="polite"></div>'

# Sends a data-live-job form in the background and follows the job (see the module docstring).
# The status element is in the page before it changes, and focus stays put until the result page
# replaces the form (WCAG 4.1.3; W3C technique ARIA22).
LIVE_SCRIPT = """<script>
document.addEventListener("submit", function (e) {
  var form = e.target, b = e.submitter;
  if (e.defaultPrevented || !b || !b.hasAttribute("data-live-job") || !window.fetch) return;
  var box = form.querySelector("[data-job-status]");
  if (!box) return;
  e.preventDefault();
  var data = new FormData(form);
  if (b.name) data.append(b.name, b.value);
  var buttons = form.querySelectorAll("button"), label = b.textContent;
  buttons.forEach(function (x) { x.disabled = true; });
  b.textContent = b.getAttribute("data-live-job") || "Working…";
  box.setAttribute("role", "status");
  box.innerHTML = '<p class="job-status-line">Starting…</p>';
  function swap(page) {
    var doc = new DOMParser().parseFromString(page, "text/html"), main = doc.querySelector("main");
    if (!main) { document.open(); document.write(page); document.close(); return; }
    document.querySelector("main").replaceWith(main);
    document.title = doc.title;
    var h = main.querySelector("h1");
    if (h) { h.tabIndex = -1; h.focus(); }
  }
  function fail(msg) {
    box.setAttribute("role", "alert");
    box.textContent = msg;
    b.textContent = label;
    buttons.forEach(function (x) { x.disabled = false; });
  }
  function follow(statusUrl, pageUrl, misses) {
    fetch(statusUrl, {credentials: "same-origin", headers: {"Accept": "application/json"}})
      .then(function (r) { if (!r.ok) throw r; return r.json(); })
      .then(function (s) {
        box.innerHTML = s.steps_html;
        if (!s.done) { setTimeout(function () { follow(statusUrl, pageUrl, 0); }, %(poll)d); return; }
        if (s.redirect) { location.href = s.redirect; return; }
        history.replaceState(null, "", pageUrl);
        swap(s.page);
      })
      .catch(function () {
        if (misses >= 5) { location.href = pageUrl; return; }
        setTimeout(function () { follow(statusUrl, pageUrl, misses + 1); }, 4000);
      });
  }
  fetch(form.action, {method: "POST", body: new URLSearchParams(data), credentials: "same-origin",
                      headers: {"X-Live-Job": "1"}})
    .then(function (r) {
      if (r.status === 202) return r.json().then(function (j) { follow(j.status_url, j.page_url, 0); });
      return r.text().then(swap);
    })
    .catch(function () {
      fail("The ledger didn't answer, so nothing was started. Try again in a minute.");
    });
});
</script>""" % {"poll": POLL_MS}
