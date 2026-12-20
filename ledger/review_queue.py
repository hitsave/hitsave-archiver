"""Review queue: hidden catalog records of complete packages, one at a time, to check and publish."""
from __future__ import annotations

import html
import threading
import time
from typing import Any, Callable
from urllib.parse import urlencode

from correct_review import FIELDS, current_values, moby_links
from damaged_panel import render_damaged_panel_bags
from package_review import bag_folder, bag_line
from formatting import ark_url, item_href, moby_badge, status_badge
from site_ui import render_page_shell

ConnectFn = Callable[[], Any]
MOBY_FILTERS = {"ok": "MobyGames match", "ambiguous": "ambiguous match", "no_match": "no MobyGames match"}
DESCRIPTION_MAX = 6000


class HiddenItems:
    """Ids of hidden Omeka items, cached; the ledger updates it itself when it publishes or hides."""

    def __init__(
        self,
        fetch: Callable[[], "set[int] | None"],
        *,
        ttl: float = 600,
        clock: Callable[[], float] = time.monotonic,
        spawn: Callable[[Callable[[], None]], None] | None = None,
    ) -> None:
        self._fetch = fetch
        self._ttl = ttl
        self._clock = clock
        self._spawn = spawn  # None: refresh inline (tests); app passes a thread starter
        self._ids: set[int] | None = None
        self._loaded_at = 0.0
        self._lock = threading.Lock()
        self._refreshing = False

    def _refresh(self) -> None:
        fresh = None
        try:
            fresh = self._fetch()
        finally:  # an exception must not leave _refreshing set, or no refresh would ever start again
            with self._lock:
                self._refreshing = False
                self._loaded_at = self._clock()  # a failed refresh waits a full ttl too, keeping the last good set
                if fresh is not None:
                    self._ids = set(fresh)

    def warm(self) -> None:
        """Start the first load now (at app start), so no request has to wait for the Omeka listing."""
        with self._lock:
            if self._ids is not None or self._refreshing:
                return
            self._refreshing = True
        if self._spawn is not None:
            self._spawn(self._refresh)
        else:
            self._refresh()

    def refresh_now(self) -> None:
        """Reload in the calling thread, unless a load is already running."""
        with self._lock:
            if self._refreshing:
                return
            self._refreshing = True
        self._refresh()

    def run_refresher(
        self,
        interval: float,
        *,
        sleep: Callable[[float], None] = time.sleep,
        should_stop: Callable[[], bool] = lambda: False,
    ) -> None:
        """Reload every `interval` seconds, forever (the app runs this in a daemon thread).

        Keep `interval` below the ttl: then pages always find a fresh list and never start a reload
        themselves. The ttl stays as the fallback if this loop ever stops.
        """
        while not should_stop():
            sleep(interval)
            try:
                self.refresh_now()
            except Exception:  # noqa: BLE001 - keep the loop alive; the last good list stays in use
                pass

    @property
    def loading(self) -> bool:
        """True while the first load is still running: nothing to show yet, but nothing has failed."""
        with self._lock:
            return self._ids is None and self._refreshing

    def ids(self) -> set[int] | None:
        with self._lock:
            stale = self._ids is None or self._clock() - self._loaded_at >= self._ttl
            start = stale and not self._refreshing
            if start:
                self._refreshing = True
            have = self._ids is not None
        if start:
            if have and self._spawn is not None:
                self._spawn(self._refresh)
            else:
                self._refresh()
        with self._lock:
            return set(self._ids) if self._ids is not None else None

    def mark_public(self, item_id: int) -> None:
        with self._lock:
            if self._ids is not None:
                self._ids.discard(int(item_id))

    def mark_private(self, item_id: int) -> None:
        with self._lock:
            if self._ids is not None:
                self._ids.add(int(item_id))


def parse_queue_args(qs: dict[str, list[str]]) -> tuple[str, int]:
    moby = (qs.get("moby") or [""])[0].strip()
    if moby not in MOBY_FILTERS:
        moby = ""
    try:
        after = max(0, int((qs.get("after") or ["0"])[0]))
    except ValueError:
        after = 0
    return moby, after


def parse_item(qs: dict[str, list[str]]) -> int:
    """The Omeka item a link back to one record names, or 0."""
    try:
        return max(0, int((qs.get("item") or ["0"])[0]))
    except ValueError:
        return 0


# An item can hold several bags (one ledger row each): queue each item once, through its oldest bag.
# The subquery finds every item's oldest bag in one pass. Don't tie it to the outer row
# (f.omeka_item_id = game_ingest.omeka_item_id): Postgres then scans the table once per record.
# Quarantined bags count when choosing the oldest one, so quarantining one bag of a record that keeps
# a complete bag leaves the record in the same view and place. A record needs a complete bag to be
# queued: publishing it never includes a quarantined bag.
_BASE = (
    "id IN (SELECT min(f.id) FROM game_ingest f"
    " WHERE f.status IN ('complete', 'quarantine') AND f.omeka_item_id = ANY(%s)"
    " GROUP BY f.omeka_item_id HAVING bool_or(f.status = 'complete'))"
)


def queue_counts(connect: ConnectFn, hidden: set[int]) -> dict[str, int]:
    with connect() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"SELECT moby_status, count(*) FROM game_ingest WHERE {_BASE} GROUP BY moby_status",
                (sorted(hidden),),
            )
            rows = cur.fetchall()
    counts = {(m or "(none)"): int(n) for m, n in rows}
    counts[""] = sum(counts.values())
    return counts


def next_in_queue(connect: ConnectFn, hidden: set[int], *, moby: str = "", after: int = 0) -> dict[str, Any] | None:
    if not hidden:
        return None
    where = _BASE + (" AND moby_status = %s" if moby else "")
    base_args: tuple = (sorted(hidden),) + ((moby,) if moby else ())
    with connect() as conn:
        with conn.cursor() as cur:
            for start in ((after, 0) if after else (0,)):
                cur.execute(
                    f"SELECT * FROM game_ingest WHERE {where} AND id > %s ORDER BY id LIMIT 1",
                    base_args + (start,),
                )
                row = cur.fetchone()
                if row is not None:
                    return dict(zip([d[0] for d in cur.description], row))
    return None


def row_to_review(
    connect: ConnectFn, hidden: set[int], *, moby: str = "", after: int = 0, item: int = 0
) -> dict[str, Any] | None:
    """The named item's row while it is in the queue, else the next one in the view.

    The item is looked up without the `moby` filter: correcting a record's MobyGames link changes its
    match status, so the link back to it must still find it after it left that view."""
    if item and item in hidden:
        with connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"SELECT * FROM game_ingest WHERE {_BASE} AND omeka_item_id = %s LIMIT 1",
                    (sorted(hidden), item),
                )
                row = cur.fetchone()
                if row is not None:
                    return dict(zip([d[0] for d in cur.description], row))
    return next_in_queue(connect, hidden, moby=moby, after=after)


# --- rendering -------------------------------------------------------------------------------

def _queue_href(moby: str = "", after: int = 0, item: int = 0) -> str:
    pairs = (("moby", moby), ("after", str(after) if after else ""), ("item", str(item) if item else ""))
    params = {k: v for k, v in pairs if v}
    return "/review" + (f"?{urlencode(params)}" if params else "")


def _chips(counts: dict[str, int], moby: str) -> str:
    out = []
    for key, label in (("", "all hidden"), *MOBY_FILTERS.items()):
        cls = "chip chip-active" if key == moby else "chip"
        out.append(
            f'<a class="{cls}" href="{html.escape(_queue_href(key))}"><strong>{counts.get(key, 0)}</strong>'
            f"{html.escape(label)}</a>"
        )
    return f'<div class="summary">{"".join(out)}</div>'


_INTRO = (
    "<p>Complete packages whose catalog record is still hidden, oldest first. Check each record, "
    "then publish it, or correct or quarantine it first. Skipped records come round again.</p>"
)


def _value(text: str) -> str:
    return html.escape(text) if text else '<span class="muted">—</span>'


def _moby_title_block(row: dict[str, Any], cur: dict[str, str], item_id: int, here: str) -> str:
    """The ledger's MobyGames title, with a button to use it when it differs from the catalog title.

    The button opens the catalog correction's check page with only the title changed, so the
    write still goes through the correction (full-item PATCH, stale-value check, Wasabi update)."""
    moby_title = str(row.get("moby_title") or "").strip()
    if not moby_title:
        return ""
    label = f'<div class="muted">MobyGames title: {html.escape(moby_title)}</div>'
    if row.get("moby_status") not in ("ok", "incomplete") or " ".join(moby_title.split()) == " ".join(
        cur["title"].split()
    ):
        return label

    def hidden(name: str, value: str) -> str:
        return f'<input type="hidden" name="{name}" value="{html.escape(value)}">'

    fields = [hidden("omeka_ref", str(item_id))]
    fields += [hidden(f, moby_title if f == "title" else cur.get(f, "")) for f in FIELDS]
    fields += [hidden(f"orig_{f}", cur.get(f, "")) for f in FIELDS]
    fields += [
        hidden("correction_summary", "Title changed to the MobyGames title."),
        hidden("return_to", here),
        hidden("execute", "true"),
    ]
    return f"""{label}
<form method="post" action="/correct" class="moby-title-form">
{''.join(fields)}
<button type="submit" name="step" value="review" class="btn-secondary">Change title to MobyGames title…</button>
</form>"""


def _links(text: str) -> list[tuple[str, str]]:
    try:
        return moby_links(text)
    except ValueError:
        return []


def _packages_block(bags: list[dict[str, Any]] | None, quarantined: list[dict[str, Any]] | None = None) -> str:
    """The record's packages, when it has more than one: publishing makes the complete ones public and
    leaves quarantined ones out."""
    bags, quarantined = bags or [], quarantined or []
    out = ""
    if len(bags) >= 2:
        lines = "".join(f"<li>{bag_line(b)}</li>" for b in bags)
        out = (f'<p><strong>{len(bags)} packages</strong> on this record. '
               f'Publishing makes all of them public.</p><ul class="plain">{lines}</ul>')
    if quarantined:
        n = len(quarantined)
        lines = "".join(
            f'<li><a href="{html.escape(item_href(str(q.get("game_key") or "")))}">{html.escape(bag_folder(q))}</a>'
            f' · <code>{html.escape(str(q.get("block_reason") or "no reason recorded"))}</code></li>'
            for q in quarantined)
        what = "1 quarantined package" if n == 1 else f"{n} quarantined packages"
        out += (f"<p>This record also has <strong>{what}</strong>. Publishing leaves "
                f'{"it" if n == 1 else "them"} out.</p><ul class="plain">{lines}</ul>')
    return f'<div class="review-packages">{out}</div>' if out else ""


def render_review_page(
    *,
    row: dict[str, Any],
    item: dict | None,
    counts: dict[str, int],
    moby: str,
    status_config: dict,
    admin_base: str,
    site_base: str,
    tabs: str = "",
    bags: list[dict[str, Any]] | None = None,
    quarantined: list[dict[str, Any]] | None = None,
) -> bytes:
    """`bags`: every complete bag on the item (package_review.bags_on_item), oldest first.
    `quarantined`: the item's quarantined bags, which publishing leaves out."""
    rid = int(row["id"])
    item_id = int(row["omeka_item_id"])
    key = str(row.get("game_key") or "")
    here = _queue_href(moby, rid - 1, item_id)  # come back to this record after correcting it
    back = urlencode({"omeka_ref": str(item_id), "return_to": here})
    admin = html.escape(f"{admin_base}/item/{item_id}/show")
    public = html.escape(ark_url(site_base, item_id))
    if item is not None:
        cur = current_values(item)
        desc = cur["description"]
        if len(desc) > DESCRIPTION_MAX:
            desc = desc[:DESCRIPTION_MAX] + "…"
        moby_link = " · ".join(
            f'{html.escape(label) + ": " if label else ""}<a href="{html.escape(url)}" target="_blank" '
            f'rel="noopener">{html.escape(url)} ↗</a>'
            for label, url in _links(cur["moby_url"])
        ) or '<span class="muted">none</span>'
        title = cur["title"] or key
        details = f"""<table class="kv review-kv"><tbody>
<tr><th scope="row">MobyGames</th><td>{moby_badge(row.get("moby_status"))} {moby_link}
{_moby_title_block(row, cur, item_id, here)}</td></tr>
<tr><th scope="row">Developers</th><td>{_value(cur["developer"])}</td></tr>
<tr><th scope="row">Publishers</th><td>{_value(cur["publisher"])}</td></tr>
<tr><th scope="row">Description</th><td><div class="review-desc">{_value(desc)}</div></td></tr>
</tbody></table>"""
    else:
        title = str(row.get("moby_title") or key)
        details = (
            '<div class="notice notice-fail" role="status">Couldn\'t read this record from Omeka just now, '
            "so its current details aren't shown. Open it in the Omeka admin, or skip it and come back.</div>"
        )
    left = counts.get(moby, 0)
    inner = f"""{tabs}{_INTRO}
{_chips(counts, moby)}
<div class="panel review-card">
<p class="muted">{left} left in this view</p>
<h2>{html.escape(title)}</h2>
<p><a href="{html.escape(item_href(key))}"><code>{html.escape(key)}</code></a> · {status_badge(row.get("status"))}
 · Omeka item {item_id} · <a href="{public}" target="_blank" rel="noopener">Public page ↗</a>
 · <a href="{admin}" target="_blank" rel="noopener">Omeka admin ↗</a></p>
{details}
{_packages_block(bags, quarantined)}
{render_damaged_panel_bags(bags or [row], is_public=False, labels=[bag_folder(b) for b in (bags or [row])])}
<form method="post" action="/review/publish" class="actions review-actions">
<input type="hidden" name="omeka_ref" value="{item_id}">
<input type="hidden" name="moby" value="{html.escape(moby)}">
<input type="hidden" name="after" value="{rid}">
<button type="submit" data-busy="Publishing…" accesskey="p">Publish and next</button>
<a class="btn btn-secondary" href="{html.escape(_queue_href(moby, rid))}" accesskey="s">Skip</a>
<a href="{html.escape('/correct?' + back)}">Correct…</a>
<a class="link-danger" href="{html.escape('/quarantine?' + back)}">Quarantine…</a>
</form>
</div>"""
    return render_page_shell(title="Review hidden records", active="review", inner=inner, status_config=status_config)


def render_review_empty(*, counts: dict[str, int], moby: str, status_config: dict, tabs: str = "") -> bytes:
    inner = f"""{tabs}{_INTRO}
{_chips(counts, moby)}
<div class="panel"><p>Nothing left to review in this view.</p></div>"""
    return render_page_shell(title="Review hidden records", active="review", inner=inner, status_config=status_config)


def render_review_loading(*, status_config: dict) -> bytes:
    inner = (
        _INTRO
        + '<div class="notice" role="status">The ledger is still loading the list of hidden items from Omeka. '
        "Reload this page in a minute.</div>"
    )
    return render_page_shell(title="Review hidden records", active="review", inner=inner, status_config=status_config)


def render_review_unavailable(*, status_config: dict) -> bytes:
    inner = (
        _INTRO
        + '<div class="notice notice-fail" role="status">Couldn\'t get the list of hidden items from Omeka. '
        "Try again in a minute; if it keeps failing, ask an admin.</div>"
    )
    return render_page_shell(title="Review hidden records", active="review", inner=inner, status_config=status_config)
