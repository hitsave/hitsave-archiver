"""Windmill API client (job list + run script by path)."""
from __future__ import annotations

import json
from typing import Any
from urllib.parse import urljoin

import requests


def read_token_file(path: str) -> str | None:
    p = path.strip()
    if not p:
        return None
    try:
        from pathlib import Path

        text = Path(p).read_text(encoding="utf-8").strip()
        return text or None
    except OSError:
        return None


def windmill_api_settings(ops: dict[str, Any]) -> dict[str, str] | None:
    wm = ops.get("windmill") or {}
    if not isinstance(wm, dict):
        wm = {}
    ui = (ops.get("windmill_ui_url") or wm.get("ui_public_url") or "").strip().rstrip("/")
    workspace = (wm.get("workspace") or ops.get("windmill_workspace") or "").strip()
    api_base = (wm.get("api_url") or "").strip().rstrip("/")
    if not api_base and ui:
        api_base = f"{ui}/api"
    token_file = (wm.get("token_file") or ops.get("windmill_token_file") or "").strip()
    token = read_token_file(token_file) if token_file else None
    if not workspace or not api_base:
        return None
    return {
        "ui_base": ui or api_base.removesuffix("/api"),
        "api_base": api_base,
        "workspace": workspace,
        "token": token or "",
    }


def windmill_script_ui_url(ui_base: str, script_path: str) -> str:
    path = script_path.strip().lstrip("/")
    return f"{ui_base.rstrip('/')}/scripts/get/{path}"


def windmill_job_ui_url(ui_base: str, job_id: str) -> str:
    return f"{ui_base.rstrip('/')}/run/{job_id}"


def fetch_completed_jobs(
    *,
    api_base: str,
    workspace: str,
    token: str,
    per_page: int = 25,
) -> tuple[list[dict[str, Any]], str | None]:
    if not token:
        return [], "Windmill API token not configured (set ops.windmill.token_file)"
    url = urljoin(
        f"{api_base.rstrip('/')}/",
        f"w/{workspace}/jobs/completed/list",
    )
    try:
        resp = requests.get(
            url,
            params={"per_page": per_page, "page": 1},
            headers={"Authorization": f"Bearer {token}"},
            timeout=8,
        )
        resp.raise_for_status()
        data = resp.json()
    except requests.RequestException as exc:
        return [], str(exc)
    if isinstance(data, list):
        rows = data
    elif isinstance(data, dict):
        rows = data.get("jobs") or data.get("data") or []
    else:
        rows = []
    jobs: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        jid = row.get("id") or row.get("job") or ""
        script_path = row.get("script_path") or row.get("path") or row.get("flow_path") or ""
        kind = row.get("job_kind") or row.get("kind") or ""
        jobs.append(
            {
                "id": jid,
                "path": script_path or row.get("flow_path") or "—",
                "kind": kind,
                "success": row.get("success"),
                # When it ran. Windmill creates each scheduled job when the previous run starts,
                # so created_at is one schedule interval early (30 min for the intake sweep).
                "started_at": row.get("started_at") or row.get("created_at") or "",
                "duration_ms": row.get("duration_ms"),
            }
        )
    return jobs, None


def correct_catalog_script_path(ops: dict[str, Any]) -> str:
    wm = ops.get("windmill") or {}
    if not isinstance(wm, dict):
        wm = {}
    explicit = (wm.get("correct_catalog_script") or "").strip()
    if explicit:
        return explicit
    scripts = wm.get("scripts") if isinstance(wm.get("scripts"), dict) else {}
    for key in ("Catalog correction", "Catalog correction (Windmill)"):
        path = scripts.get(key)
        if path:
            return str(path).strip()
    return "f/hitsave/correct_catalog_item"


def windmill_job_wait_timeout_seconds(ops: dict[str, Any]) -> int:
    wm = ops.get("windmill") or {}
    if not isinstance(wm, dict):
        wm = {}
    raw = wm.get("job_wait_timeout_seconds", 900)
    try:
        sec = int(raw)
    except (TypeError, ValueError):
        sec = 900
    return max(30, min(sec, 3600))


def _format_job_result_body(body: Any) -> str:
    if body is None:
        return "(no output)"
    if isinstance(body, str):
        text = body.strip()
        try:
            parsed = json.loads(text)  # a bash script's result: its last stdout line, often JSON
        except ValueError:
            return text or "(no output)"
        return json.dumps(parsed, indent=2, ensure_ascii=False) if isinstance(parsed, (dict, list)) else text
    if isinstance(body, (dict, list)):
        return json.dumps(body, indent=2)
    return str(body)


def run_script_by_path_wait_result(
    *,
    api_base: str,
    workspace: str,
    token: str,
    script_path: str,
    args: dict[str, Any],
    timeout_seconds: int,
) -> tuple[int, str]:
    """Run Windmill script synchronously; return (exit_code, log text)."""
    path = script_path.strip().lstrip("/")
    url = urljoin(
        f"{api_base.rstrip('/')}/",
        f"w/{workspace}/jobs/run_wait_result/p/{path}",
    )
    try:
        resp = requests.post(
            url,
            json=args,
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
            },
            timeout=timeout_seconds,
        )
    except requests.Timeout:
        return 1, f"Windmill job timed out after {timeout_seconds}s (increase ops.windmill.job_wait_timeout_seconds)."
    except requests.RequestException as exc:
        return 1, f"Windmill API request failed: {exc}"

    if resp.ok:
        return 0, _format_job_result_body(resp.json() if resp.content else None)

    detail = resp.text.strip()[:4000] or resp.reason
    try:
        err_json = resp.json()
        if isinstance(err_json, dict):
            detail = err_json.get("error") or err_json.get("message") or json.dumps(err_json, indent=2)
    except ValueError:
        pass
    return 1, f"Windmill job failed (HTTP {resp.status_code}): {detail}"


def move_package_script_path(ops: dict[str, Any]) -> str:
    wm = ops.get("windmill") or {}
    if not isinstance(wm, dict):
        wm = {}
    return (wm.get("move_package_script") or "").strip() or "f/hitsave/move_package_to_item"


def release_package_script_path(ops: dict[str, Any]) -> str:
    wm = ops.get("windmill") or {}
    if not isinstance(wm, dict):
        wm = {}
    return (wm.get("release_package_script") or "").strip() or "f/hitsave/release_quarantined_package"


def run_correction_via_windmill(
    ops: dict[str, Any],
    script_args: dict[str, Any],
) -> tuple[int, str]:
    return run_script_via_windmill(ops, correct_catalog_script_path(ops), script_args)


def run_script_via_windmill(
    ops: dict[str, Any],
    script_path: str,
    script_args: dict[str, Any],
) -> tuple[int, str]:
    """Run a Windmill script and wait: (0, its result) or (1, why it failed). Adds the script's link."""
    settings = windmill_api_settings(ops)
    if not settings:
        return (
            1,
            "Windmill is not configured. Set ops.windmill.workspace and ops.windmill_ui_url "
            "(or ops.windmill.api_url) in ledger.yaml.",
        )
    token = settings.get("token") or ""
    if not token:
        return (
            1,
            "Windmill API token missing. Set ops.windmill.token_file to a readable bearer token.",
        )
    timeout = windmill_job_wait_timeout_seconds(ops)
    code, log = run_script_by_path_wait_result(
        api_base=settings["api_base"],
        workspace=settings["workspace"],
        token=token,
        script_path=script_path,
        args=script_args,
        timeout_seconds=timeout,
    )
    ui = settings.get("ui_base") or ""
    if ui:
        log = (
            f"{log}\n\nScript: {windmill_script_ui_url(ui, script_path)}"
            if log
            else f"Script: {windmill_script_ui_url(ui, script_path)}"
        )
    return code, log


# --- jobs the ledger starts and follows (ledger/live_jobs.py) ----------------------------------

def _api(ops: dict[str, Any]) -> tuple[dict[str, str] | None, str]:
    settings = windmill_api_settings(ops)
    if not settings:
        return None, ("Windmill is not configured. Set ops.windmill.workspace and ops.windmill_ui_url "
                      "(or ops.windmill.api_url) in ledger.yaml.")
    if not settings.get("token"):
        return None, "Windmill API token missing. Set ops.windmill.token_file to a readable bearer token."
    return settings, ""


def start_script_job(ops: dict[str, Any], script_path: str, args: dict[str, Any]) -> tuple[str | None, str]:
    """Queue a Windmill script without waiting: (job id, "") or (None, why it couldn't start)."""
    settings, err = _api(ops)
    if settings is None:
        return None, err
    path = script_path.strip().lstrip("/")
    url = urljoin(f"{settings['api_base'].rstrip('/')}/", f"w/{settings['workspace']}/jobs/run/p/{path}")
    try:
        resp = requests.post(url, json=args, timeout=20,
                             headers={"Authorization": f"Bearer {settings['token']}"})
    except requests.RequestException as exc:
        return None, f"Windmill API request failed: {exc}"
    if not resp.ok:
        return None, f"Windmill didn't start the job (HTTP {resp.status_code}): {resp.text.strip()[:500]}"
    job_id = resp.text.strip().strip('"')
    return (job_id, "") if job_id else (None, "Windmill started no job (empty answer).")


def _get_job_json(ops: dict[str, Any], path: str) -> dict[str, Any] | None:
    settings, _ = _api(ops)
    if settings is None:
        return None
    url = urljoin(f"{settings['api_base'].rstrip('/')}/", f"w/{settings['workspace']}/{path}")
    try:
        resp = requests.get(url, timeout=10, headers={"Authorization": f"Bearer {settings['token']}"})
    except requests.RequestException:
        return None
    if not resp.ok:
        return None
    try:
        body = resp.json()
    except ValueError:
        return None
    return body if isinstance(body, dict) else None


def job_update(ops: dict[str, Any], job_id: str, log_offset: int) -> dict[str, Any] | None:
    """{running, completed, new_logs, log_offset}: the job's log since log_offset. None: unreadable."""
    return _get_job_json(ops, f"jobs_u/getupdate/{job_id}?log_offset={int(log_offset)}")


def job_info(ops: dict[str, Any], job_id: str) -> dict[str, Any] | None:
    """The job: script_path, success, result, logs, … (queued or completed). None: unreadable."""
    return _get_job_json(ops, f"jobs_u/get/{job_id}")


def job_outcome(info: dict[str, Any], *, ui_base: str = "") -> tuple[int, str]:
    """(0, result) or (1, why it failed) for a completed job, like run_script_via_windmill returns."""
    path = str(info.get("script_path") or "")
    link = f"\n\nScript: {windmill_script_ui_url(ui_base, path)}" if ui_base and path else ""
    if info.get("success"):
        return 0, _format_job_result_body(info.get("result")) + link
    result = info.get("result")
    error = result.get("error") if isinstance(result, dict) else None
    message = (error.get("message") if isinstance(error, dict) else None) or _format_job_result_body(result)
    tail = "\n".join((info.get("logs") or "").strip().splitlines()[-20:])
    return 1, f"Windmill job failed: {message}\n\n{tail}".rstrip() + link
