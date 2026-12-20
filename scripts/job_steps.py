"""Progress lines for ledger-started Windmill jobs.

The ledger shows a job's progress next to the button that started it, from lines of the form
`STEP <n>/<total> <text>` in the job's log (ledger/live_jobs.py parses them). Each line is flushed at
once: Python buffers stdout when it isn't a terminal, and the ledger reads the log while the job runs.
"""
from __future__ import annotations


class Steps:
    """Announce the steps of one run. total is the number of step() calls the run will make."""

    def __init__(self, total: int) -> None:
        self.total = max(1, int(total))
        self.n = 0

    def step(self, text: str) -> None:
        self.n += 1
        print(f"STEP {min(self.n, self.total)}/{self.total} {text}", flush=True)
