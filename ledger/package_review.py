"""Review > New packages: new bags held for review on items that are already public.

A bag attached to a public item that already has a bag is created as a private package
(scripts/omeka_attach_existing.new_bag_is_public). It shows here until someone publishes it
(only that package goes public) or rejects it (only that bag is quarantined; the item and its
other bags stay as they are).
"""
from __future__ import annotations

import html
from typing import Any, Callable
from urllib.parse import urlencode

from damaged_panel import render_damaged_panel
from formatting import ark_url, item_href
from site_ui import render_page_shell

ConnectFn = Callable[[], Any]
REJECT_REASON = "package_rejected"

# A held bag: complete, its package private, its item public with another complete bag. It can be the
# item's oldest bag, when that one was released from quarantine (release.py).
_HELD = (
    "status = 'complete' AND omeka_media_id = ANY(%s) AND NOT (omeka_item_id = ANY(%s))"
    " AND omeka_item_id IN (SELECT f.omeka_item_id FROM game_ingest f"
    " WHERE f.status = 'complete' GROUP BY f.omeka_item_id HAVING count(*) > 1)"
)


def held_count(connect: ConnectFn, hidden_items: set[int], hidden_media: set[int]) -> int:
    if not hidden_media:
        return 0
    with connect() as conn:
        with conn.cursor() as cur:
            cur.execute(f"SELECT count(*) FROM game_ingest WHERE {_HELD}", (sorted(hidden_media), sorted(hidden_items)))
            return int(cur.fetchone()[0])


def next_held(
    connect: ConnectFn, hidden_items: set[int], hidden_media: set[int], *, after: int = 0
) -> dict[str, Any] | None:
    """The next held bag after ledger row `after`, wrapping round to the first."""
    if not hidden_media:
        return None
    args = (sorted(hidden_media), sorted(hidden_items))
    with connect() as conn:
        with conn.cursor() as cur:
            for start in ((after, 0) if after else (0,)):
                cur.execute(f"SELECT * FROM game_ingest WHERE {_HELD} AND id > %s ORDER BY id LIMIT 1", args + (start,))
                row = cur.fetchone()
                if row is not None:
                    return dict(zip([d[0] for d in cur.description], row))
    return None


def other_bags(connect: ConnectFn, item_id: int, row_id: int) -> list[dict[str, Any]]:
    """The item's other complete bags, oldest first (for the "already on this item" list)."""
    return [b for b in bags_on_item(connect, item_id) if int(b["id"]) != int(row_id)]


def bags_on_item(connect: ConnectFn, item_id: int) -> list[dict[str, Any]]:
    """Every complete bag on the item, oldest first, with what the review cards show of it."""
    with connect() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, game_key, source_path, file_count, total_bytes, created_at, inventory_json"
                " FROM game_ingest WHERE omeka_item_id = %s AND status = 'complete' ORDER BY id",
                (item_id,),
            )
            cols = [d[0] for d in cur.description]
            return [dict(zip(cols, r)) for r in cur.fetchall()]


def parse_after(qs: dict[str, list[str]]) -> int:
    try:
        return max(0, int((qs.get("after") or ["0"])[0]))
    except ValueError:
        return 0


def queue_href(after: int = 0) -> str:
    return "/review/packages" + (f"?{urlencode({'after': after})}" if after else "")


# --- rendering -------------------------------------------------------------------------------

_INTRO = (
    "<p>New packages added to records that are already public. Each stays hidden until you publish it; "
    "the record and its other packages stay as they are. Reject a package that doesn't belong: that "
    "quarantines only this package.</p>"
)


def bag_size(n: Any) -> str:
    try:
        b = int(n or 0)
    except (TypeError, ValueError):
        return "—"
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if b < 1000 or unit == "TB":
            return f"{b:,} {unit}" if unit == "B" else f"{b:.1f} {unit}"
        b /= 1000
    return "—"


def bag_folder(row: dict[str, Any]) -> str:
    path = str(row.get("source_path") or "").rstrip("/")
    return path.rsplit("/", 1)[-1] if path else "—"


def bag_date(value: Any) -> str:
    return value.strftime("%-d %b %Y") if hasattr(value, "strftime") else str(value or "—")


def bag_line(row: dict[str, Any]) -> str:
    return (
        f'<a href="{html.escape(item_href(str(row.get("game_key") or "")))}">{html.escape(bag_folder(row))}</a>'
        f" · added {html.escape(bag_date(row.get('created_at')))}"
        f" · {int(row.get('file_count') or 0):,} files · {html.escape(bag_size(row.get('total_bytes')))}"
    )


def tab_links(held: int | None, *, active: str) -> str:
    """Links between the two review queues (records, packages)."""
    held_label = f"New packages ({held})" if held is not None else "New packages"
    links = (("records", "/review", "Hidden records"), ("packages", "/review/packages", held_label))
    out = [
        f'<a class="chip{" chip-active" if key == active else ""}" href="{href}">{html.escape(label)}</a>'
        for key, href, label in links
    ]
    return f'<div class="summary">{"".join(out)}</div>'


def render_package_review_page(
    *,
    row: dict[str, Any],
    item: dict | None,
    others: list[dict[str, Any]],
    left: int,
    status_config: dict,
    admin_base: str,
    site_base: str,
) -> bytes:
    rid = int(row["id"])
    item_id = int(row["omeka_item_id"])
    media_id = int(row["omeka_media_id"])
    key = str(row.get("game_key") or "")
    title = ""
    if item is not None:
        title = str(item.get("o:title") or "")
    title = title or key
    admin_media = html.escape(f"{admin_base}/media/{media_id}/show")
    admin_item = html.escape(f"{admin_base}/item/{item_id}/show")
    public = html.escape(ark_url(site_base, item_id))
    # The correction's result page links back to this same package (the queue starts after rid - 1).
    correct_href = "/correct?" + urlencode({"omeka_ref": str(item_id), "return_to": queue_href(rid - 1)})
    other_list = "".join(f"<li>{bag_line(o)}</li>" for o in others) or "<li class=\"muted\">none</li>"
    inner = f"""{_INTRO}
{tab_links(left, active="packages")}
<div class="panel review-card">
<p class="muted">{left} left</p>
<h2>{html.escape(title)}</h2>
<p>Omeka item {item_id} · <a href="{public}" target="_blank" rel="noopener">Public page ↗</a>
 (shows only published packages) · <a href="{admin_item}" target="_blank" rel="noopener">Omeka admin ↗</a></p>
<table class="kv review-kv"><tbody>
<tr><th scope="row">New package</th><td>{bag_line(row)}<br>
<a href="{admin_media}" target="_blank" rel="noopener">See this package in the Omeka admin ↗</a></td></tr>
<tr><th scope="row">Already public</th><td><ul class="plain">{other_list}</ul></td></tr>
</tbody></table>
{render_damaged_panel(row, is_public=False)}
<form method="post" action="/review/packages/publish" class="actions review-actions">
<input type="hidden" name="omeka_ref" value="{item_id}">
<input type="hidden" name="game_key" value="{html.escape(key)}">
<input type="hidden" name="after" value="{rid}">
<button type="submit" data-busy="Publishing…" accesskey="p">Publish package and next</button>
<a class="btn btn-secondary" href="{html.escape(queue_href(rid))}" accesskey="s">Skip</a>
<a href="{html.escape(correct_href)}">Correct the record…</a>
</form>
<details class="reject">
<summary class="link-danger">Reject this package…</summary>
<form method="post" action="/review/packages/reject" class="actions">
<input type="hidden" name="omeka_ref" value="{item_id}">
<input type="hidden" name="game_key" value="{html.escape(key)}">
<input type="hidden" name="after" value="{rid}">
<label>Why it doesn't belong (required)<br><input type="text" name="note" required size="60"></label>
<button type="submit" class="btn-danger" data-busy="Rejecting…">Quarantine this package</button>
</form>
</details>
</div>"""
    return render_page_shell(title="Review new packages", active="review", inner=inner, status_config=status_config)


def render_package_review_empty(*, status_config: dict) -> bytes:
    inner = f"""{_INTRO}
{tab_links(0, active="packages")}
<div class="panel"><p>No new packages waiting for review.</p></div>"""
    return render_page_shell(title="Review new packages", active="review", inner=inner, status_config=status_config)


def render_package_review_unavailable(*, loading: bool, status_config: dict) -> bytes:
    msg = (
        "The ledger is still loading the list of hidden packages from Omeka. Reload this page in a minute."
        if loading
        else "Couldn't get the list of hidden packages from Omeka. Try again in a minute; if it keeps failing, ask an admin."
    )
    cls = "notice" if loading else "notice notice-fail"
    inner = f'{_INTRO}\n{tab_links(None, active="packages")}\n<div class="{cls}" role="status">{html.escape(msg)}</div>'
    return render_page_shell(title="Review new packages", active="review", inner=inner, status_config=status_config)
