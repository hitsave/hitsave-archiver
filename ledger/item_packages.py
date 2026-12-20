"""Item page: every package on the package's catalog record, with its state and per-package actions.

A record (Omeka item) can hold several packages, one ledger row each. This panel lists them all, so
staff can publish, hide, quarantine or release one package without finding it in a queue.
Publishing or hiding runs scripts/set-omeka-visibility.py --game-key, the same change as
Review → New packages: only that package's media changes, not the record or its other packages.
"""
from __future__ import annotations

import html
import json
from typing import Any, Callable
from urllib.parse import urlencode

from formatting import item_href, status_badge
from package_review import bag_date, bag_folder, bag_size
from release import release_html

ConnectFn = Callable[[], Any]


def packages_on_item(connect: ConnectFn, item_id: int) -> list[dict[str, Any]]:
    """Every ledger row on the item, any status, oldest first."""
    with connect() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, game_key, status, block_reason, omeka_item_id, omeka_media_id, disc_contents_media_id,"
                " source_path, file_count, total_bytes, created_at, package_storage_prefix, aip_uploaded_at"
                " FROM game_ingest WHERE omeka_item_id = %s ORDER BY id",
                (item_id,),
            )
            cols = [d[0] for d in cur.description]
            return [dict(zip(cols, r)) for r in cur.fetchall()]


def package_state(row: dict[str, Any], hidden_media: set[int] | None) -> str:
    """public, hidden, quarantine, unknown (Omeka unread) or other (not registered, still in progress)."""
    status = str(row.get("status") or "")
    if status == "quarantine":
        return "quarantine"
    media = row.get("omeka_media_id")
    if status != "complete" or not media:
        return "other"
    if hidden_media is None:
        return "unknown"
    return "hidden" if int(media) in hidden_media else "public"


_STATE_BADGE = {
    "public": '<span class="badge badge-ok">Public</span>',
    "hidden": '<span class="badge badge-neutral">Hidden</span>',
    "unknown": '<span class="badge badge-warn">Unknown</span>',
}


def _visibility_form(item_id: int, row: dict[str, Any], *, make_public: bool, return_to: str) -> str:
    folder = bag_folder(row)
    question = (f"Publish the package {folder} on the public site?" if make_public
                else f"Hide the package {folder} from the public site?")
    verb = "Publish" if make_public else "Hide"
    return (
        '<form method="post" action="/item/packages/visibility" class="inline-form" '
        f'onsubmit="return confirm({html.escape(json.dumps(question))})">'
        f'<input type="hidden" name="omeka_ref" value="{item_id}">'
        f'<input type="hidden" name="game_key" value="{html.escape(str(row["game_key"]))}">'
        f'<input type="hidden" name="is_public" value="{"true" if make_public else "false"}">'
        f'<input type="hidden" name="return_to" value="{html.escape(return_to)}">'
        f'<button type="submit" class="{"" if make_public else "btn-secondary"}" '
        f'data-busy="{"Publishing…" if make_public else "Hiding…"}">{verb}</button></form>'
    )


def _actions(item_id: int, row: dict[str, Any], state: str, *, return_to: str, is_admin: bool) -> str:
    key = str(row["game_key"])
    quarantine = html.escape("/quarantine?" + urlencode({"omeka_ref": str(item_id), "package": key}))
    q_link = f'<a class="link-danger" href="{quarantine}">Quarantine…</a>'
    if state == "quarantine":
        return release_html(row, is_admin=is_admin)
    if state == "public":
        return _visibility_form(item_id, row, make_public=False, return_to=return_to) + " " + q_link
    if state == "hidden":
        return _visibility_form(item_id, row, make_public=True, return_to=return_to) + " " + q_link
    if state == "unknown":
        return (_visibility_form(item_id, row, make_public=True, return_to=return_to) + " "
                + _visibility_form(item_id, row, make_public=False, return_to=return_to) + " " + q_link)
    return '<span class="muted">—</span>'


def render_packages_panel(
    rows: list[dict[str, Any]],
    *,
    item_id: int,
    current_key: str,
    hidden_media: set[int] | None,
    item_public: bool | None,
    is_admin: bool,
) -> str:
    """The "Packages on this record" panel. Empty when the record has no ledger rows."""
    if not rows:
        return ""
    return_to = item_href(current_key)
    trs = []
    for row in rows:
        key = str(row["game_key"])
        state = package_state(row, hidden_media)
        if state == "quarantine":
            badge = (status_badge("quarantine")
                     + f' <code>{html.escape(str(row.get("block_reason") or "no reason recorded"))}</code>')
        elif state == "other":
            badge = status_badge(row.get("status"))
        else:
            badge = _STATE_BADGE[state]
        here = ' <span class="muted">(this page)</span>' if key == current_key else ""
        trs.append(
            f'<tr data-key="{html.escape(key)}"><td><a href="{html.escape(item_href(key))}">'
            f"{html.escape(bag_folder(row))}</a>{here}"
            f'<div class="muted"><code>{html.escape(key)}</code></div></td>'
            f"<td>{html.escape(bag_date(row.get('created_at')))}</td>"
            f'<td class="num">{int(row.get("file_count") or 0):,} · {html.escape(bag_size(row.get("total_bytes")))}</td>'
            f"<td>{badge}</td>"
            f'<td class="actions-cell">{_actions(item_id, row, state, return_to=return_to, is_admin=is_admin)}</td></tr>'
        )
    notes = []
    if item_public is False:
        notes.append("The record itself is hidden, so none of its packages shows on the public site until "
                     "the record is published.")
    if hidden_media is None:
        notes.append("The ledger couldn't read from Omeka which packages are hidden, so their state shows as Unknown.")
    note_html = "".join(f'<p class="muted">{html.escape(n)}</p>' for n in notes)
    count = f"{len(rows)} package{'' if len(rows) == 1 else 's'}"
    return f"""<div class="panel" id="packages"><h2>Packages on this record</h2>
<p class="muted">Item {item_id} holds {count}. Publish or hide changes only that package; the record and its other packages stay as they are.</p>
{note_html}<div class="table-wrap"><table class="packages-table"><thead><tr>
<th scope="col">Package</th><th scope="col">Added</th><th scope="col" class="num">Files · size</th><th scope="col">State</th><th scope="col">Actions</th>
</tr></thead><tbody>{"".join(trs)}</tbody></table></div></div>"""


def check_package_visibility(
    form: dict[str, list[str]], *, fetch_row: Callable[[str], dict[str, Any] | None]
) -> tuple[dict[str, Any] | None, int | None, bool, str]:
    """(ledger row, item id, make_public, "") for a valid publish/hide request, or (None, None, False, why not)."""
    from catalog_correct import parse_omeka_item_id

    key = (form.get("game_key") or [""])[0].strip()
    item_id = parse_omeka_item_id((form.get("omeka_ref") or [""])[0].strip())
    flag = (form.get("is_public") or [""])[0].strip().lower()
    if item_id is None or not key or flag not in ("true", "false"):
        return None, None, False, "Missing item, package or visibility."
    row = fetch_row(key)
    if row is None or int(row.get("omeka_item_id") or 0) != item_id:
        return None, None, False, f"That package isn't on item {item_id}."
    if str(row.get("status") or "") != "complete" or not row.get("omeka_media_id"):
        return None, None, False, "Only a complete package in the catalog can be published or hidden."
    return row, item_id, flag == "true", ""
