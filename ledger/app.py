#!/usr/bin/env python3
"""HitSave Ledger: preservation ledger dashboard, health, Windmill ops, catalog correction."""
from __future__ import annotations

import html
import json
import os
import re
import sys
import threading
from datetime import datetime, timezone
from typing import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse

import psycopg
import yaml

from catalog_correct import (
    correct_get,
    correct_post,
    ledger_hint_for_omeka,
    parse_omeka_item_id,
    run_correction,
)
from catalog_quarantine import SCRIPT as QUARANTINE_SCRIPT
from catalog_quarantine import (
    needs_confirmation as needs_quarantine_confirmation,
    packages_to_quarantine,
    render_quarantine_page,
    run_quarantine,
    validate_and_argv as validate_quarantine_argv,
)
from package_review import (
    REJECT_REASON,
    bags_on_item,
    held_count,
    next_held,
    other_bags,
    parse_after,
    queue_href as package_queue_href,
    render_package_review_empty,
    render_package_review_page,
    render_package_review_unavailable,
    tab_links as review_tab_links,
)
from catalog_visibility import run_visibility
from publication import record_published
from release import audit_release, check_release, finish_release
import live_jobs
from ledger_health import fetch_attention_rows, fetch_health_summary
from intake_failures import load_failures, render_intake_failures
from item_page import fetch_item, fetch_second_copy, render_item_not_found, render_item_page, row_links
from omeka_status import (
    fetch_item_is_public,
    fetch_item_json,
    fetch_private_item_ids,
    fetch_private_package_media_ids,
)

sys.path.insert(0, str(Path("/app/scripts")))
from ledger_health_report import (  # noqa: E402
    ledger_attention_count,
    ledger_search,
    ledger_search_count,
)
from filters import filter_banner, flag_chip, parse_filters, status_chip  # noqa: E402
from restore_panel import Store as RestoreStore  # noqa: E402
from restore_panel import handle_restore_post, render_restore_panel, render_restores_page  # noqa: E402
from formatting import error_cell, fmt_ts, item_href, moby_badge, problem_text, status_badge
from notice import local_or_empty, render_notice, safe_return_path, visibility_message, with_notice
from disc_contents_review import pending as disc_contents_pending
from disc_contents_review import recent as disc_contents_recent
from disc_contents_review import render_disc_contents_page, run_decision
from review_queue import (
    HiddenItems,
    parse_item,
    parse_queue_args,
    queue_counts,
    render_review_empty,
    render_review_page,
    render_review_loading,
    render_review_unavailable,
    row_to_review,
)
from site_ui import render_page_shell, set_current_notice, set_current_user
from pagination import (
    ledger_pagination_config,
    parse_page,
    parse_per_page,
    render_pagination_bar,
    total_pages,
)
from table_sort import parse_sort_params, sort_header_link
from windmill_client import (
    correct_catalog_script_path,
    fetch_completed_jobs,
    job_info,
    job_outcome,
    job_update,
    move_package_script_path,
    release_package_script_path,
    start_script_job,
    windmill_api_settings,
    windmill_job_ui_url,
)
import item_packages
import package_move


def _config_path() -> Path:
    """Private operator file (hitsave-archiver-config/ledger.yaml). Old status-web names still work."""
    for env in ("HITSAVE_LEDGER_CONFIG", "HITSAVE_STATUS_WEB_CONFIG"):
        if os.environ.get(env):
            return Path(os.environ[env])
    for cand in ("/run/hitsave/ledger.yaml", "/config/ledger.yaml", "/config/status-web.yaml"):
        if Path(cand).is_file():
            return Path(cand)
    return Path("/run/hitsave/ledger.yaml")


CONFIG = yaml.safe_load(_config_path().read_text())
DB = yaml.safe_load(Path(CONFIG["database"]["config_file"]).read_text())["postgres"]
_server = CONFIG.get("server") or {}
HOST = str(_server.get("host") or "0.0.0.0").strip() or "0.0.0.0"
PORT = int(_server.get("port") or 8090)
_LOGS = CONFIG.get("logs") or {}
GENERATED_DIR = Path((_LOGS.get("generated_dir") or "/archiver/.generated").strip())
# Only behind oauth2-proxy (no published port): trust its X-Forwarded-Email / X-Forwarded-User.
TRUST_FORWARDED_USER = bool(_server.get("trust_forwarded_user"))
# Emails that may start, approve and cancel Glacier restores, and release packages from quarantine.
# Empty: nobody can.
RESTORE_ADMINS = {str(e).strip().lower() for e in ((CONFIG.get("restore") or {}).get("admins") or []) if str(e).strip()}


def forwarded_user(headers) -> str:
    """Signed-in user as passed by oauth2-proxy, or '' when not trusted / not present."""
    if not TRUST_FORWARDED_USER:
        return ""
    for name in ("X-Forwarded-Email", "X-Forwarded-Preferred-Username", "X-Forwarded-User"):
        val = (headers.get(name) or "").strip()
        if val:
            return val[:200]
    return ""


def audit(action: str, user: str, **fields: str) -> None:
    """One line per state-changing action in the container log."""
    parts = " ".join(f"{k}={v!r}" for k, v in fields.items())
    print(f"{datetime.now().isoformat(timespec='seconds')} action={action} user={user or '-'} {parts}", flush=True)


def _tag_note(form: dict[str, list[str]], field: str, user: str) -> None:
    """Append '(by user)' to a free-text note that ends up in the package / catalog record."""
    if not user:
        return
    val = (form.get(field) or [""])[0].strip()
    if val and not val.endswith(f"(by {user})"):
        form[field] = [f"{val} (by {user})"]


def _omeka_link_bases(cfg: dict) -> tuple[str, str]:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from config_require import require_dict, require_str

    omeka = require_dict(cfg, "omeka", where="ledger.yaml")
    if omeka.get("public_admin_base") and omeka.get("public_site_base"):
        return (
            require_str(omeka, "public_admin_base", where="ledger.yaml omeka").rstrip("/"),
            require_str(omeka, "public_site_base", where="ledger.yaml omeka").rstrip("/"),
        )
    base = require_str(omeka, "public_url", where="ledger.yaml omeka").rstrip("/")
    slug = require_str(omeka, "site_slug", where="ledger.yaml omeka").strip("/")
    return f"{base}/admin", f"{base}/s/{slug}"


ADMIN, SITE = _omeka_link_bases(CONFIG)


HIDDEN_REFRESH_S = 300
HIDDEN = HiddenItems(
    fetch_private_item_ids,
    spawn=lambda fn: threading.Thread(target=fn, daemon=True).start(),
)
# Hidden package media: on a public item, a new bag held for review (Review > New packages).
HIDDEN_PACKAGES = HiddenItems(
    fetch_private_package_media_ids,
    spawn=lambda fn: threading.Thread(target=fn, daemon=True).start(),
)

# Windmill jobs started from a button and followed live next to it (live_jobs.py).
LIVE = live_jobs.Registry()
_JOB_ID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


def _ops() -> dict:
    return CONFIG.get("ops") or {}


def live_script_paths() -> set[str]:
    """The only Windmill jobs /jobs/<id> shows: the ones the ledger's buttons start."""
    return {correct_catalog_script_path(_ops()), move_package_script_path(_ops()), release_package_script_path(_ops())}


def _windmill_ui() -> str:
    return (windmill_api_settings(_ops()) or {}).get("ui_base") or ""


def start_live_job(script_path: str, args: dict, *, title: str,
                   finish: Callable[[int, str], live_jobs.Outcome]) -> tuple[live_jobs.LiveJob | None, str]:
    job_id, error = start_script_job(_ops(), script_path, args)
    if job_id is None:
        return None, error
    job = live_jobs.LiveJob(job_id=job_id, script_path=script_path, title=title, finish=finish)
    LIVE.add(job)
    return job, ""


def follow_live_job(job: live_jobs.LiveJob) -> None:
    live_jobs.poll(job, update=lambda jid, off: job_update(_ops(), jid, off),
                   info=lambda jid: job_info(_ops(), jid),
                   outcome_of=lambda info: job_outcome(info, ui_base=_windmill_ui()))


def orphan_job(job_id: str) -> live_jobs.LiveJob | None:
    """A ledger-started job this process doesn't know (started before a restart), rebuilt from Windmill."""
    info = job_info(_ops(), job_id)
    if not info or str(info.get("script_path") or "") not in live_script_paths():
        return None
    job = live_jobs.LiveJob(job_id=job_id, script_path=str(info["script_path"]),
                            title=f"Windmill job {info['script_path']}",
                            finish=lambda code, log: live_jobs.Outcome(page=None, ok=code == 0))
    job.log = str(info.get("logs") or "")
    if info.get("type") == "CompletedJob":
        code, _ = job_outcome(info, ui_base=_windmill_ui())
        job.outcome = live_jobs.Outcome(page=None, ok=code == 0)
    return job


def render_package_review(qs: dict[str, list[str]]) -> bytes:
    """Review > New packages: the next new bag held for review on a public item."""
    hidden_items, hidden_media = HIDDEN.ids(), HIDDEN_PACKAGES.ids()
    if hidden_items is None or hidden_media is None:
        return render_package_review_unavailable(
            loading=HIDDEN.loading or HIDDEN_PACKAGES.loading, status_config=CONFIG
        )
    after = parse_after(qs)
    row = next_held(connect, hidden_items, hidden_media, after=after)
    if row is None:
        return render_package_review_empty(status_config=CONFIG)
    item = fetch_item_json(int(row["omeka_item_id"]))
    return render_package_review_page(
        row=row,
        item=item,
        others=other_bags(connect, int(row["omeka_item_id"]), int(row["id"])),
        left=held_count(connect, hidden_items, hidden_media),
        status_config=CONFIG,
        admin_base=ADMIN,
        site_base=SITE,
    )


def held_packages_count() -> int | None:
    hidden_items, hidden_media = HIDDEN.ids(), HIDDEN_PACKAGES.ids()
    if hidden_items is None or hidden_media is None:
        return None
    return held_count(connect, hidden_items, hidden_media)


def render_review(qs: dict[str, list[str]]) -> bytes | str:
    """The review queue page, or a redirect path when the shown record turned out to be public."""
    hidden = HIDDEN.ids()
    if hidden is None:
        if HIDDEN.loading:
            return render_review_loading(status_config=CONFIG)
        return render_review_unavailable(status_config=CONFIG)
    moby, after = parse_queue_args(qs)
    counts = queue_counts(connect, hidden)
    row = row_to_review(connect, hidden, moby=moby, after=after, item=parse_item(qs))
    if row is None:
        return render_review_empty(
            counts=counts, moby=moby, status_config=CONFIG,
            tabs=review_tab_links(held_packages_count(), active="records"),
        )
    item = fetch_item_json(int(row["omeka_item_id"]))
    if item is not None and item.get("o:is_public") is True:
        # Published elsewhere since the hidden list was read: drop it and move on.
        HIDDEN.mark_public(int(row["omeka_item_id"]))
        params = {k: v for k, v in (("moby", moby), ("after", str(row["id"]))) if v}
        return "/review?" + urlencode(params)
    return render_review_page(
        row=row, item=item, counts=counts, moby=moby, status_config=CONFIG, admin_base=ADMIN, site_base=SITE,
        tabs=review_tab_links(held_packages_count(), active="records"),
        bags=bags_on_item(connect, int(row["omeka_item_id"])),
        quarantined=[r for r in item_packages.packages_on_item(connect, int(row["omeka_item_id"]))
                     if r.get("status") == "quarantine"],
    )


def connect():
    return psycopg.connect(
        host=DB["host"],
        port=int(DB.get("port", 5432)),
        dbname=DB["database"],
        user=DB["user"],
        password=DB["password"],
    )


def fetch_summary() -> list[tuple[str, int]]:
    with connect() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT status, COUNT(*)::int
                FROM game_ingest
                GROUP BY status
                ORDER BY status
                """
            )
            return list(cur.fetchall())


def fetch_ledger_page(
    q: str,
    *,
    page: int,
    per_page: int,
    sort: str,
    sort_dir: str,
    filters: dict[str, str] | None = None,
) -> tuple[list[dict], int, int, int]:
    """Return (rows, total_matching, effective_page, attention_count)."""
    f = filters or {}
    with connect() as conn:
        total = ledger_search_count(conn, q, status=f.get("status", ""), flag=f.get("flag", ""))
        pages = total_pages(total, per_page)
        eff_page = parse_page(str(page), total_pages=pages)
        rows = ledger_search(
            conn,
            q,
            limit=per_page,
            offset=(eff_page - 1) * per_page,
            log=False,
            sort=sort,
            sort_dir=sort_dir,
            status=f.get("status", ""),
            flag=f.get("flag", ""),
        )
        attention = ledger_attention_count(conn)
    return rows, total, eff_page, attention


def _render_attention_table(
    rows: list[dict],
    *,
    sort: str,
    sort_dir: str,
    base_path: str = "/health",
) -> str:
    extra: dict[str, str] = {}
    headers = "".join(
        [
            sort_header_link(
                label="Game key",
                col="game_key",
                base_path=base_path,
                current_sort=sort,
                current_dir=sort_dir,
                extra=extra,
            ),
            sort_header_link(
                label="Status",
                col="status",
                base_path=base_path,
                current_sort=sort,
                current_dir=sort_dir,
                extra=extra,
            ),
            sort_header_link(
                label="Error",
                col="error_message",
                base_path=base_path,
                current_sort=sort,
                current_dir=sort_dir,
                extra=extra,
                th_class="col-error",
            ),
            sort_header_link(
                label="Block reason",
                col="block_reason",
                base_path=base_path,
                current_sort=sort,
                current_dir=sort_dir,
                extra=extra,
            ),
            '<th class="col-links">Omeka</th>',
            sort_header_link(
                label="Updated",
                col="updated_at",
                th_class="col-time",
                base_path=base_path,
                current_sort=sort,
                current_dir=sort_dir,
                extra=extra,
            ),
        ]
    )
    trs = []
    for row in rows:
        key_cell, actions = row_links(
            str(row.get("game_key") or ""), row.get("omeka_item_id"), admin_base=ADMIN, site_base=SITE
        )
        trs.append(
            "<tr>"
            f"<td>{key_cell}</td>"
            f"<td>{status_badge(row.get('status'))}</td>"
            f'<td class="col-error">{error_cell(row.get("error_message"))}</td>'
            f"<td>{html.escape(str(row.get('block_reason') or ''))}</td>"
            f'<td class="col-links">{actions}</td>'
            f'<td class="col-time">{html.escape(fmt_ts(row.get("updated_at")))}</td>'
            "</tr>"
        )
    return f"""
<div class="table-wrap"><table><thead><tr>
{headers}
</tr></thead><tbody>
{''.join(trs) if trs else '<tr><td colspan="6">Nothing needs attention</td></tr>'}
</tbody></table></div>"""


def list_generated_logs() -> list[Path]:
    if not GENERATED_DIR.is_dir():
        return []
    logs = [p for p in GENERATED_DIR.iterdir() if p.is_file() and p.suffix == ".log"]
    logs.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return logs[:30]


def render_ledger(
    q: str = "",
    *,
    sort: str = "updated_at",
    sort_dir: str = "desc",
    page: int = 1,
    per_page: int | None = None,
    filters: dict[str, str] | None = None,
) -> bytes:
    filters = filters or {}
    pag_cfg = ledger_pagination_config(CONFIG)
    pp = per_page if per_page is not None else int(pag_cfg["default_per_page"])
    pp = parse_per_page(str(pp), pag_cfg)
    rows, total, page, attention_n = fetch_ledger_page(
        q, page=page, per_page=pp, sort=sort, sort_dir=sort_dir, filters=filters
    )
    summary = fetch_summary()
    chips = "".join(
        status_chip(st or "", n, active=filters.get("status") == st) for st, n in summary
    )
    if summary:
        chips += flag_chip("attention", attention_n, active=filters.get("flag") == "attention")
    nav_extra: dict[str, str] = {"sort": sort, "dir": sort_dir, "per_page": str(pp), **filters}
    if q.strip():
        nav_extra["q"] = q
    sort_extra = {**nav_extra, "page": "1"}
    ledger_headers = "".join(
        [
            sort_header_link(
                label="Game key",
                col="game_key",
                base_path="/",
                current_sort=sort,
                current_dir=sort_dir,
                extra=sort_extra,
            ),
            sort_header_link(
                label="Status",
                col="status",
                base_path="/",
                current_sort=sort,
                current_dir=sort_dir,
                extra=sort_extra,
            ),
            sort_header_link(
                label="Moby",
                col="moby_status",
                base_path="/",
                current_sort=sort,
                current_dir=sort_dir,
                extra=sort_extra,
            ),
            sort_header_link(
                label="Moby title",
                col="moby_title",
                base_path="/",
                current_sort=sort,
                current_dir=sort_dir,
                extra=sort_extra,
            ),
            '<th class="col-links">Omeka</th>',
            sort_header_link(
                label="Error",
                col="error_message",
                base_path="/",
                current_sort=sort,
                current_dir=sort_dir,
                extra=sort_extra,
                th_class="col-error",
            ),
            sort_header_link(
                label="Updated",
                col="updated_at",
                th_class="col-time",
                base_path="/",
                current_sort=sort,
                current_dir=sort_dir,
                extra=sort_extra,
            ),
        ]
    )
    trs = []
    for row in rows:
        key_cell, actions = row_links(
            str(row.get("game_key") or ""), row.get("omeka_item_id"), admin_base=ADMIN, site_base=SITE
        )
        trs.append(
            "<tr>"
            f"<td>{key_cell}</td>"
            f"<td>{status_badge(row.get('status'))}</td>"
            f"<td>{moby_badge(row.get('moby_status'))}</td>"
            f"<td>{html.escape(str(row.get('moby_title') or ''))}</td>"
            f'<td class="col-links">{actions}</td>'
            f'<td class="col-error">{error_cell(problem_text(row))}</td>'
            f'<td class="col-time">{html.escape(fmt_ts(row.get("updated_at")))}</td>'
            "</tr>"
        )
    pp_opts = list(pag_cfg["per_page_options"])  # type: ignore[arg-type]
    pagination_html = render_pagination_bar(
        base_path="/",
        page=page,
        per_page=pp,
        total_rows=total,
        extra=nav_extra,
        per_page_options=pp_opts,
    )
    inner = f"""
<div class="summary">{chips or '<span class="muted">No ledger rows yet.</span>'}</div>
{filter_banner(filters)}
<form class="search-form" method="get"><input type="search" name="q" value="{html.escape(q)}"
placeholder="Words from the title, e.g. famitsu wave dvd 2008">
{"".join(f'<input type="hidden" name="{k}" value="{html.escape(v)}">' for k, v in filters.items())}
<input type="hidden" name="sort" value="{html.escape(sort)}">
<input type="hidden" name="dir" value="{html.escape(sort_dir)}">
<input type="hidden" name="page" value="1">
<input type="hidden" name="per_page" value="{pp}">
<button type="submit">Search</button></form>
<p class="muted">Every word must appear somewhere in the row, in any order; case, dashes and
punctuation don't matter. Searches game key, source path, status, Moby status/title/id, block reason,
error text, ingest kind, Wasabi prefixes, dump class/system/category and Omeka item/media id.</p>
{pagination_html}
<div class="table-wrap"><table><thead><tr>
{ledger_headers}
</tr></thead><tbody>
{''.join(trs) if trs else '<tr><td colspan="7">No rows</td></tr>'}
</tbody></table></div>
{pagination_html}"""
    return render_page_shell(
        title="Ledger", active="ledger", inner=inner, status_config=CONFIG
    )


def render_health(*, sort: str = "updated_at", sort_dir: str = "desc") -> bytes:
    summary = fetch_health_summary(connect)
    by_status = summary.get("by_status") or {}
    failed_n = summary.get("failed_or_error_message") or 0
    missing_omeka = summary.get("complete_missing_omeka_item_id") or 0
    status_chips = "".join(
        status_chip(str(st), n, active=False)
        for st, n in sorted(by_status.items(), key=lambda x: str(x[0]))
    )
    damaged_n = summary.get("damaged_files") or 0
    flag_chips = (
        flag_chip("failed_or_error", failed_n)
        + flag_chip("no_omeka", missing_omeka)
        + flag_chip("damaged", damaged_n)
        + flag_chip("no_second_copy", summary.get("complete_without_second_copy") or 0)
    )
    rows = fetch_attention_rows(connect, sort=sort, sort_dir=sort_dir)
    with connect() as conn:
        attention_total = ledger_attention_count(conn)
    intake_open, intake_resolved, intake_here = load_failures(connect)
    if intake_here:
        flag_chips += (
            f'<a class="chip chip-warn" href="#intake-failures"><strong>{len(intake_open)}</strong>'
            "intake failures</a>"
        )
    if attention_total > len(rows):
        attention_heading = f"Attention queue (showing {len(rows)} of {attention_total})"
    else:
        attention_heading = f"Attention queue ({attention_total})"
    inner = f"""
<p>Same flags as Windmill <code>ledger_health_flags</code> / <code>ledger_health_attention</code>.</p>
<h2>By status</h2>
<div class="summary">{status_chips or '<span class="muted">Empty ledger.</span>'}</div>
<h2>Flags</h2>
<div class="summary">{flag_chips}</div>
<h2>{attention_heading}</h2>
<p>Failed packages, complete packages without a catalog record, and anything else with an error.
Quarantined packages aren't listed: the <code>quarantine</code> status chip shows them. <a href="/?flag=attention">See all {attention_total} on the Ledger</a>, where you can search
and page through them.</p>
{_render_attention_table(rows, sort=sort, sort_dir=sort_dir)}
<h2 id="intake-failures">Intake failures{f' ({len(intake_open)})' if intake_here else ''}</h2>
{render_intake_failures(intake_open, intake_resolved, available=intake_here)}"""
    return render_page_shell(
        title="Ledger health", active="health", inner=inner, status_config=CONFIG
    )


def render_ops() -> bytes:
    settings = windmill_api_settings(CONFIG.get("ops") or {})
    note_parts: list[str] = []
    jobs_html = ""
    if settings:
        ui = settings["ui_base"]
        jobs, err = fetch_completed_jobs(
            api_base=settings["api_base"],
            workspace=settings["workspace"],
            token=settings["token"],
        )
        if err:
            note_parts.append(f'<p class="err">Windmill API: {html.escape(err)}</p>')
        trs = []
        for row in jobs:
            jid = row.get("id") or ""
            path = html.escape(str(row.get("path") or "—"))
            if jid and ui:
                path = (
                    f'<a href="{html.escape(windmill_job_ui_url(ui, str(jid)))}" '
                    f'target="_blank" rel="noopener">{path}</a>'
                )
            ok = row.get("success")
            if ok is True:
                state = '<span class="badge badge-ok">ok</span>'
            elif ok is False:
                state = '<span class="badge badge-fail">failed</span>'
            else:
                state = html.escape("—")
            trs.append(
                "<tr>"
                f"<td>{path}</td>"
                f"<td>{state}</td>"
                f"<td>{html.escape(fmt_ts(row.get('started_at') or ''))}</td>"
                f"<td><code>{html.escape(str(jid))}</code></td>"
                "</tr>"
            )
        jobs_html = f"""
<div class="table-wrap"><table><thead><tr><th>Script / flow</th><th>Success</th><th>Started</th><th>Job id</th></tr></thead><tbody>
{''.join(trs) if trs else '<tr><td colspan="4">No completed jobs returned.</td></tr>'}
</tbody></table></div>"""
    else:
        note_parts.append(
            '<p class="muted">Configure <code>ops.windmill.workspace</code> and '
            "<code>ops.windmill_ui_url</code> in ledger.yaml for API job history.</p>"
        )
    inner = f"""
<p>Recent completed jobs from Windmill (when API token is mounted). Mutating runs stay in Windmill.</p>
{''.join(note_parts)}
{jobs_html}"""
    return render_page_shell(
        title="Windmill runs", active="ops", inner=inner, status_config=CONFIG
    )


def render_logs() -> bytes:
    logs = list_generated_logs()
    lis = []
    for path in logs:
        mtime = fmt_ts(datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc))
        lis.append(f"<li><code>{html.escape(path.name)}</code> — {html.escape(mtime)}</li>")
    inner = f"""
<p>Log files under <code>{html.escape(str(GENERATED_DIR))}</code> (newest first, max 30).</p>
<ul class="log-list">{''.join(lis) if lis else '<li class="muted">No .log files or directory not mounted.</li>'}</ul>"""
    return render_page_shell(
        title="Batch log files", active="logs", inner=inner, status_config=CONFIG
    )


class Handler(BaseHTTPRequestHandler):
    def _read_form(self) -> dict[str, list[str]]:
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length).decode("utf-8") if length else ""
        return parse_qs(raw, keep_blank_values=True)

    def _send_html(self, data: bytes, *, status: int = 200, refresh: int | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        if refresh:
            self.send_header("Refresh", str(refresh))
        self.end_headers()
        self.wfile.write(data)

    def _send_json(self, obj: dict, *, status: int = 200) -> None:
        data = json.dumps(obj).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _redirect(self, location: str) -> None:
        self.send_response(303)
        self.send_header("Location", location)
        self.end_headers()

    def _answer_started(self, job: live_jobs.LiveJob) -> None:
        """202 with the status URL for the page's script, or a redirect to the job page without one."""
        page_url = f"/jobs/{job.job_id}"
        if self.headers.get("X-Live-Job"):
            self._send_json({"status_url": f"{page_url}/status", "page_url": page_url}, status=202)
        else:
            self._redirect(page_url)

    def _job_routes(self, path: str) -> bool:
        """GET /jobs/<id> (the job's page) and /jobs/<id>/status (what the page polls). True: handled."""
        parts = path.split("/")
        if len(parts) not in (3, 4) or parts[1] != "jobs" or (len(parts) == 4 and parts[3] != "status"):
            return False
        job_id = parts[2]
        job = LIVE.get(job_id) if _JOB_ID.match(job_id) else None
        if job is None and _JOB_ID.match(job_id):
            job = orphan_job(job_id)
        if job is None:
            if len(parts) == 4:
                self._send_json({"error": "unknown job"}, status=404)
            else:
                self._send_html(render_page_shell(title="Job not found", active="ops", status_config=CONFIG,
                                                  inner="<p>The ledger didn't start a job with that id.</p>"),
                                status=404)
            return True
        follow_live_job(job)
        page_url = f"/jobs/{job.job_id}"
        if len(parts) == 4:
            self._send_json(live_jobs.status_payload(job, page_url=page_url))
            return True
        out = job.outcome
        if out is not None and out.redirect:
            self._redirect(out.redirect)
        elif out is not None and out.page is not None:
            self._send_html(out.page)
        else:
            ui = _windmill_ui()
            inner = live_jobs.plain_job_html(
                title=job.title, log=job.log, done=out is not None, ok=out.ok if out else None,
                result="", windmill_link=windmill_job_ui_url(ui, job.job_id) if ui else "")
            # Without JavaScript this page refreshes itself until the job ends.
            self._send_html(render_page_shell(title=job.title, active="ops", inner=inner, status_config=CONFIG),
                            refresh=None if out is not None else 2)
        return True

    def do_GET(self) -> None:
        set_current_user(forwarded_user(self.headers))
        parsed = urlparse(self.path)
        set_current_notice(render_notice(parse_qs(parsed.query)))
        path = parsed.path.rstrip("/") or "/"
        if path.startswith("/jobs/") and self._job_routes(path):
            return
        if path == "/healthz":
            body = b"ok\n"
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if path in ("/", "/index.html"):
            qs = parse_qs(parsed.query)
            q = qs.get("q", [""])[0]
            sort, sort_dir = parse_sort_params(
                qs.get("sort", [""])[0],
                qs.get("dir", [""])[0],
            )
            pag_cfg = ledger_pagination_config(CONFIG)
            per_page = parse_per_page(qs.get("per_page", [""])[0], pag_cfg)
            try:
                page = int(qs.get("page", ["1"])[0])
            except ValueError:
                page = 1
            self._send_html(
                render_ledger(
                    q,
                    sort=sort,
                    sort_dir=sort_dir,
                    page=page,
                    per_page=per_page,
                    filters=parse_filters(qs),
                )
            )
            return
        if path == "/health":
            qs = parse_qs(parsed.query)
            sort, sort_dir = parse_sort_params(
                qs.get("sort", [""])[0],
                qs.get("dir", [""])[0],
            )
            self._send_html(render_health(sort=sort, sort_dir=sort_dir))
            return
        if path == "/failures":
            self.send_response(301)
            self.send_header("Location", "/health")
            self.end_headers()
            return
        if path == "/disc-contents":
            self._send_html(
                render_disc_contents_page(
                    rows=disc_contents_pending(connect), decided=disc_contents_recent(connect),
                    status_config=CONFIG, admin_base=ADMIN,
                )
            )
            return
        if path == "/review/packages":
            self._send_html(render_package_review(parse_qs(parsed.query)))
            return
        if path == "/review":
            page = render_review(parse_qs(parsed.query))
            if isinstance(page, str):
                self.send_response(303)
                self.send_header("Location", page)
                self.end_headers()
            else:
                self._send_html(page)
            return
        if path == "/item":
            game_key = (parse_qs(parsed.query).get("key") or [""])[0]
            row = fetch_item(connect, game_key) if game_key else None
            if row is None:
                self._send_html(render_item_not_found(game_key, status_config=CONFIG), status=404)
                return
            item_id = row.get("omeka_item_id")
            is_public = fetch_item_is_public(int(item_id)) if item_id else None
            second_copy = fetch_second_copy(connect, int(row["id"])) if row.get("status") == "complete" else None
            restore_html = ""
            is_admin = forwarded_user(self.headers).lower() in RESTORE_ADMINS
            if row.get("status") == "complete":
                restore_html = render_restore_panel(
                    RestoreStore(connect).panel_state(int(row["id"])), game_key=game_key,
                    is_admin=is_admin, has_copy=second_copy is not None,
                    total_bytes=int(row.get("total_bytes") or 0),
                )
            packages_html = ""
            record_complete = 0
            if item_id:
                on_item = item_packages.packages_on_item(connect, int(item_id))
                record_complete = sum(1 for r in on_item if r.get("status") == "complete")
                packages_html = item_packages.render_packages_panel(
                    on_item, item_id=int(item_id),
                    current_key=game_key, hidden_media=HIDDEN_PACKAGES.ids(), item_public=is_public,
                    is_admin=is_admin,
                )
            self._send_html(
                render_item_page(
                    row, admin_base=ADMIN, site_base=SITE, is_public=is_public, status_config=CONFIG,
                    second_copy=second_copy, restore_panel=restore_html, is_admin=is_admin,
                    packages_panel=packages_html, record_complete_packages=record_complete,
                )
            )
            return
        if path == "/restores":
            requests, reports = RestoreStore(connect).overview()
            self._send_html(render_restores_page(requests=requests, reports=reports, status_config=CONFIG))
            return
        if path == "/ops":
            self._send_html(render_ops())
            return
        if path == "/runs":
            self.send_response(301)
            self.send_header("Location", "/ops")
            self.end_headers()
            return
        if path == "/logs":
            self._send_html(render_logs())
            return
        if path == "/correct":
            qs = parse_qs(parsed.query, keep_blank_values=True)
            self._send_html(
                correct_get(
                    qs,
                    fetch_item=fetch_item_json,
                    hint_for=lambda ref: ledger_hint_for_omeka(connect, ref),
                    status_config=CONFIG,
                )
            )
            return
        if path == "/quarantine":
            form = parse_qs(parsed.query, keep_blank_values=True)
            omeka_ref = (form.get("omeka_ref") or [""])[0]
            hint = ledger_hint_for_omeka(connect, omeka_ref) if omeka_ref else None
            self._send_html(
                render_quarantine_page(
                    form=form, hint=hint, is_post=False, status_config=CONFIG,
                    packages=packages_to_quarantine(connect, omeka_ref),
                ),
            )
            return
        if path == "/move":
            game_key = (parse_qs(parsed.query).get("key") or [""])[0]
            row = fetch_item(connect, game_key) if game_key else None
            errors = package_move.package_errors(row) if row else []
            self._send_html(
                package_move.render_move_page(row=row, errors=errors, status_config=CONFIG),
                status=200 if row else 404,
            )
            return
        if path == "/visibility":
            self.send_response(405)
            self.end_headers()
            return
        self.send_response(404)
        self.end_headers()

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/")
        form = self._read_form()
        user = forwarded_user(self.headers)
        set_current_user(user)
        set_current_notice("")
        if path == "/correct":
            if (form.get("step") or [""])[0] == "apply":
                _tag_note(form, "correction_summary", user)
            ref = (form.get("omeka_ref") or [""])[0].strip()

            def start(args: dict, finish: Callable[[int, str], bytes]):
                job, error = start_live_job(
                    correct_catalog_script_path(_ops()), args, title=f"Correcting item {ref}",
                    finish=lambda code, log: live_jobs.Outcome(page=finish(code, log), ok=code == 0))
                return job if job is not None else finish(1, error)

            result = correct_post(
                form,
                fetch_item=fetch_item_json,
                hint_for=lambda ref: ledger_hint_for_omeka(connect, ref),
                run=lambda args: run_correction(_ops(), args),
                audit=lambda ref: audit("correct", user, omeka_ref=ref),
                status_config=CONFIG,
                start=start,
            )
            if isinstance(result, live_jobs.LiveJob):
                self._answer_started(result)
            else:
                self._send_html(result)
            return
        if path == "/quarantine":
            confirming = needs_quarantine_confirmation(form)
            if not confirming:
                _tag_note(form, "note", user)
            omeka_ref = (form.get("omeka_ref") or [""])[0].strip()
            packages = packages_to_quarantine(connect, omeka_ref)
            argv, errors, values = validate_quarantine_argv(form, is_post=True, packages=packages)
            hint = ledger_hint_for_omeka(connect, omeka_ref)
            result = None
            if not errors and argv and confirming:
                self._send_html(
                    render_quarantine_page(
                        form=form, hint=hint, is_post=True, status_config=CONFIG, confirm=True,
                        packages=packages,
                    ),
                )
                return
            if not errors and argv:
                audit("quarantine", user, omeka_ref=omeka_ref, packages=", ".join(values.get("game_keys") or []))
                result = run_quarantine(argv)
                if result[0] != 0:
                    errors.append("Quarantine script exited with an error (see output below).")
            self._send_html(
                render_quarantine_page(
                    form=form,
                    hint=hint,
                    errors=errors,
                    result=result,
                    is_post=True,
                    status_config=CONFIG,
                    packages=packages,
                ),
            )
            return
        if path == "/move":
            game_key = (form.get("key") or [""])[0].strip()
            row = fetch_item(connect, game_key) if game_key else None
            target_id, target_item, errors = package_move.check_move(row, form, fetch_item=fetch_item_json)
            page = dict(row=row, form=form, target_id=target_id, admin_base=ADMIN, site_base=SITE,
                        status_config=CONFIG)
            if errors or row is None or target_id is None:
                self._send_html(package_move.render_move_page(errors=errors, **page))
                return
            source_id = int(row["omeka_item_id"])
            source_bags = package_move.bags_on_item(connect, source_id, game_key)
            review = dict(
                source_item=fetch_item_json(source_id), target_item=target_item, source_bags=source_bags,
                target_bags=package_move.bags_on_item(connect, target_id, game_key),
            )
            allow_empty = (form.get("allow_empty_source") or [""])[0] == "yes"
            if package_move.needs_confirmation(form) or (not source_bags and not allow_empty):
                if not package_move.needs_confirmation(form):
                    errors = [f"Item {source_id} would have no package left. Tick the box to move it anyway."]
                self._send_html(package_move.render_move_page(errors=errors, review=review, **page))
                return
            audit("move-package", user, game_key=game_key, from_item=str(source_id), to_item=str(target_id))

            def finish_move(code: int, log: str) -> live_jobs.Outcome:
                summary = package_move.parse_result(log) if code == 0 else None
                if summary and not summary.get("new_media_public"):
                    # Reach the review queues now, not at the next reload of the hidden lists.
                    HIDDEN_PACKAGES.mark_private(int(summary["new_media"]))
                return live_jobs.Outcome(page=package_move.render_move_page(result=(code, log), **page),
                                         ok=code == 0)

            job, error = start_live_job(
                move_package_script_path(_ops()),
                package_move.script_args(game_key, target_id, allow_empty_source=allow_empty),
                title=f"Moving a package to item {target_id}", finish=finish_move)
            if job is None:
                self._send_html(finish_move(1, error).page)
            else:
                self._answer_started(job)
            return
        if path == "/quarantine/release":
            game_key = (form.get("game_key") or [""])[0].strip()
            back = item_href(game_key) if game_key else "/"
            row, error = check_release(form, is_admin=user.lower() in RESTORE_ADMINS,
                                       fetch_row=lambda key: fetch_item(connect, key))
            if row is None:
                self._redirect(with_notice(back, "fail", error))
                return
            audit_release(row, lambda **fields: audit("release-quarantine", user, **fields))

            def finish_rel(code: int, log: str) -> live_jobs.Outcome:
                kind, msg, released = finish_release(row, code, log, fetch_is_public=fetch_item_is_public)
                if released is not None:
                    # Reach the review queues now, not at the next reload of the hidden lists.
                    if released["is_public"] is False:
                        HIDDEN.mark_private(released["item_id"])
                    HIDDEN_PACKAGES.mark_private(released["media_id"])
                return live_jobs.Outcome(redirect=with_notice(back, kind, msg), ok=kind == "ok")

            job, error = start_live_job(release_package_script_path(_ops()), {"game_key": game_key},
                                        title=f"Releasing {game_key}", finish=finish_rel)
            if job is None:
                self._redirect(finish_rel(1, error).redirect)
            else:
                self._answer_started(job)
            return
        if path == "/disc-contents/decide":
            game_key = (form.get("game_key") or [""])[0].strip()
            display = (form.get("display") or [""])[0].strip()
            code, output = run_decision(game_key, display, user)
            audit("disc-contents-" + display, user, game_key=game_key, exit=str(code))
            if code == 0:
                kind = "ok"
                msg = f"{game_key}: disc contents {'published' if display == 'public' else 'kept private'}."
            else:
                print(output, flush=True)
                kind, msg = "fail", f"{game_key}: couldn't save the decision ({output.splitlines()[-1] if output else 'error'})."
            self.send_response(303)
            self.send_header("Location", with_notice("/disc-contents", kind, msg))
            self.end_headers()
            return
        if path == "/item/packages/visibility":
            row, item_id, make_public, error = item_packages.check_package_visibility(
                form, fetch_row=lambda key: fetch_item(connect, key))
            asked_key = (form.get("game_key") or [""])[0].strip()
            back = local_or_empty((form.get("return_to") or [""])[0]) or (item_href(asked_key) if asked_key else "/")
            if row is None:
                self._redirect(with_notice(back, "fail", error))
                return
            game_key = str(row["game_key"])
            code, output = run_visibility(str(item_id), is_public=make_public, game_key=game_key)
            audit("publish-package" if make_public else "hide-package", user, omeka_ref=str(item_id),
                  game_key=game_key, exit=str(code))
            if code == 0:
                # Reach the panel and the review queue now, not at the next reload of the hidden list.
                media = int(row["omeka_media_id"])
                HIDDEN_PACKAGES.mark_public(media) if make_public else HIDDEN_PACKAGES.mark_private(media)
                kind = "ok"
                msg = (f"Published the package {game_key}." if make_public
                       else f"Hid the package {game_key} from the public site.")
            else:
                print(output, flush=True)
                kind = "fail"
                msg = (f"Couldn't {'publish' if make_public else 'hide'} the package. "
                       + (output.splitlines()[-1] if output else "See the ledger log."))
            self._redirect(with_notice(back, kind, msg))
            return
        if path in ("/review/packages/publish", "/review/packages/reject"):
            omeka_ref = (form.get("omeka_ref") or [""])[0].strip()
            game_key = (form.get("game_key") or [""])[0].strip()
            note = " ".join((form.get("note") or [""])[0].split())
            after = parse_after(form)
            publish = path.endswith("/publish")
            if parse_omeka_item_id(omeka_ref) is None or not game_key:
                code, output = 1, "Missing item or package."
            elif publish:
                code, output = run_visibility(omeka_ref, is_public=True, game_key=game_key)
                audit("publish-package", user, omeka_ref=omeka_ref, game_key=game_key, exit=str(code))
            elif not note:
                code, output = 1, "Say why the package doesn't belong."
            else:
                code, output = run_quarantine(
                    ["python", str(QUARANTINE_SCRIPT), "--game-key", game_key, "--reason", REJECT_REASON, note]
                )
                audit("reject-package", user, omeka_ref=omeka_ref, game_key=game_key, exit=str(code))
            if code == 0:
                HIDDEN_PACKAGES.refresh_now()
                kind = "ok"
                msg = f"Published the new package on item {omeka_ref}." if publish else f"Quarantined the package {game_key}."
                nxt = after
            else:
                print(output, flush=True)
                kind, msg = "fail", ("Couldn't publish the package." if publish else "Couldn't reject the package.") + (
                    f" {output}" if output.startswith(("Missing", "Say why")) else " See the ledger log."
                )
                nxt = max(0, after - 1)  # show the same package again
            self.send_response(303)
            self.send_header("Location", with_notice(package_queue_href(nxt), kind, msg))
            self.end_headers()
            return
        if path == "/review/publish":
            omeka_ref = (form.get("omeka_ref") or [""])[0].strip()
            moby, after = parse_queue_args(form)
            item_id = parse_omeka_item_id(omeka_ref)
            if item_id is None:
                code, output = 1, f"Invalid omeka_ref: {omeka_ref!r}"
            else:
                code, output = run_visibility(omeka_ref, is_public=True)
                audit("publish", user, omeka_ref=omeka_ref, exit=str(code), via="review")
            if code == 0 and item_id is not None:
                HIDDEN.mark_public(item_id)
                record_published(connect, item_id, user or "-")
                nxt = after
            else:
                print(output, flush=True)
                nxt = max(0, after - 1)  # show the same record again
            kind, msg = visibility_message(omeka_ref, True, code, output)
            params = {k: v for k, v in (("moby", moby), ("after", str(nxt) if nxt else "")) if v}
            self.send_response(303)
            self.send_header("Location", with_notice("/review?" + urlencode(params), kind, msg))
            self.end_headers()
            return
        if path.startswith("/restore/"):
            game_key, kind, msg = handle_restore_post(
                path, form, user, store=RestoreStore(connect), admins=RESTORE_ADMINS,
            )
            audit("restore-" + path.removeprefix("/restore/"), user, game_key=game_key, outcome=kind,
                  request_id=(form.get("request_id") or [""])[0], report_id=(form.get("report_id") or [""])[0])
            back = item_href(game_key) if game_key else "/restores"
            self.send_response(303)
            self.send_header("Location", with_notice(back, kind, msg))
            self.end_headers()
            return
        if path == "/visibility":
            omeka_ref = (form.get("omeka_ref") or [""])[0].strip()
            is_public_raw = (form.get("is_public") or [""])[0].strip().lower()
            is_public = is_public_raw in ("true", "1", "yes", "on")
            if omeka_ref:
                code, output = run_visibility(omeka_ref, is_public=is_public)
                audit("publish" if is_public else "hide", user, omeka_ref=omeka_ref, exit=str(code))
                if code != 0:
                    print(output, flush=True)
                elif (item_id := parse_omeka_item_id(omeka_ref)) is not None:
                    (HIDDEN.mark_public if is_public else HIDDEN.mark_private)(item_id)
                    if is_public:
                        record_published(connect, item_id, user or "-")
                kind, msg = visibility_message(omeka_ref, is_public, code, output)
            else:
                kind, msg = "fail", "No Omeka item given."
            back = safe_return_path(
                (form.get("return_to") or [""])[0], self.headers.get("Referer") or ""
            )
            self.send_response(303)
            self.send_header("Location", with_notice(back, kind, msg))
            self.end_headers()
            return
        self.send_response(404)
        self.end_headers()

    def log_message(self, fmt: str, *args) -> None:
        return


if __name__ == "__main__":
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    server.daemon_threads = True
    HIDDEN.warm()  # the first Omeka listing can take ~40 s, longer than oauth2-proxy's 30 s upstream timeout
    # Reload every 5 minutes, inside the 10-minute ttl, so new hidden records reach /review without a
    # page load having to start the reload (and get the old list).
    threading.Thread(target=HIDDEN.run_refresher, args=(HIDDEN_REFRESH_S,), daemon=True).start()
    HIDDEN_PACKAGES.warm()
    threading.Thread(target=HIDDEN_PACKAGES.run_refresher, args=(HIDDEN_REFRESH_S,), daemon=True).start()
    server.serve_forever()
