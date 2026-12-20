"""A fake of the Windmill job API the ledger uses for live jobs (start, log updates, finished job)."""
from __future__ import annotations

import json
import uuid


class FakeWindmill:
    """Each started job runs to the end at once: it logs `steps` and returns `result(path, args)`."""

    def __init__(self, result, *, steps=("Doing the thing",), success=True):
        self.result, self.steps, self.success = result, steps, success
        self.runs: list[tuple[str, dict]] = []
        self.jobs: dict[str, dict] = {}

    def install(self, monkeypatch, app) -> None:
        monkeypatch.setattr(app, "start_script_job", self.start)
        monkeypatch.setattr(app, "job_update", lambda ops, jid, off: self.update(jid, off))
        monkeypatch.setattr(app, "job_info", lambda ops, jid: self.jobs.get(jid))

    def start(self, ops, path, args):
        self.runs.append((path, args))
        jid = str(uuid.uuid4())
        n = len(self.steps)
        logs = "".join(f"STEP {i}/{n} {s}\n" for i, s in enumerate(self.steps, 1))
        result = self.result(path, args)
        self.jobs[jid] = {"type": "CompletedJob", "script_path": path, "success": self.success,
                          "result": json.dumps(result) if self.success else {"error": {"message": result}},
                          "logs": logs}
        return jid, ""

    def update(self, jid, off):
        logs = self.jobs[jid]["logs"]
        return {"completed": True, "running": False, "new_logs": logs[off:], "log_offset": len(logs)}
