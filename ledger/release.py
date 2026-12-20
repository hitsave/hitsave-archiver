"""Release one package from quarantine (item page, admins only).

Staff quarantine packages that are already stored and catalogued; those can go back to `complete`.
Intake also uses the status `quarantine`, for packages it blocked (a virus, filenames against the
content policy) and never stored. Those can't be released: there is nothing on Wasabi to go back to.

A release never publishes anything. The package stays hidden in Omeka until someone reviews it.
"""
from __future__ import annotations

import html
import json
from typing import Any, Callable

ConnectFn = Callable[[], Any]
NEVER_RELEASE = "virus_detected"

# Checked again in the UPDATE, so a page opened earlier can't release something else.
_RELEASABLE = (
    "status = 'quarantine' AND aip_uploaded_at IS NOT NULL"
    " AND omeka_item_id IS NOT NULL AND omeka_media_id IS NOT NULL"
    " AND block_reason IS DISTINCT FROM %s"
)


def releasable(row: dict[str, Any]) -> bool:
    return (
        row.get("status") == "quarantine"
        and bool(row.get("aip_uploaded_at"))
        and bool(row.get("omeka_item_id"))
        and bool(row.get("omeka_media_id"))
        and row.get("block_reason") != NEVER_RELEASE
    )


def release_package(connect: ConnectFn, game_key: str) -> bool:
    """Set the package back to complete and clear its quarantine reason and note. False: not releasable."""
    with connect() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE game_ingest SET status = 'complete', block_reason = NULL, error_message = NULL,"
                f" updated_at = NOW() WHERE game_key = %s AND {_RELEASABLE}",
                (game_key, NEVER_RELEASE),
            )
            return cur.rowcount == 1


def release_message(is_public: bool | None) -> str:
    """Where the released package waits for review, by whether its record is public."""
    where = {
        False: "Its record is in Review, under Hidden records.",
        True: "It's in Review, under New packages.",
    }.get(is_public, "Look for it in Review.")
    return f"Released from quarantine. The package is still hidden from the public site. {where}"


def release_html(row: dict[str, Any], *, is_admin: bool) -> str:
    """The release button for an admin, or why there isn't one."""
    if not releasable(row):
        return (
            "<p>This package can't be released here: the archive never stored it, or the catalog record "
            "doesn't hold it.</p>"
        )
    if not is_admin:
        return "<p>To release it, ask an admin.</p>"
    question = "Release this package from quarantine? It stays hidden from the public site until someone publishes it."
    return (
        '<form method="post" action="/quarantine/release" class="inline-form" '
        f'onsubmit="return confirm({html.escape(json.dumps(question))})">'
        f'<input type="hidden" name="game_key" value="{html.escape(str(row.get("game_key") or ""))}">'
        '<button type="submit" data-busy="Releasing…">Release from quarantine</button></form>'
    )


def handle_release(
    form: dict[str, list[str]],
    *,
    is_admin: bool,
    connect: ConnectFn,
    fetch_row: Callable[[str], dict[str, Any] | None],
    fetch_is_public: Callable[[int], bool | None],
    audit: Callable[..., None],
    refresh_uris: Callable[[int], bool] | None = None,
) -> tuple[str, str, dict[str, Any] | None]:
    """(notice kind, message, {item_id, media_id, is_public} of the released package or None)."""
    game_key = (form.get("game_key") or [""])[0].strip()
    if not is_admin:
        return "fail", "Only an admin can release a package from quarantine.", None
    row = fetch_row(game_key) if game_key else None
    if row is None:
        return "fail", "No package in the ledger has that game key.", None
    if not releasable(row) or not release_package(connect, game_key):
        return "fail", "This package can't be released: it isn't quarantined, or the archive never stored it.", None
    # The reason and note are gone from the ledger now; the log keeps them.
    audit(game_key=game_key, block_reason=str(row.get("block_reason") or ""), note=str(row.get("error_message") or ""))
    item_id = int(row["omeka_item_id"])
    is_public = fetch_is_public(item_id)
    released = {"item_id": item_id, "media_id": int(row["omeka_media_id"]), "is_public": is_public}
    msg = release_message(is_public)
    # The record's staff s3:// list names complete packages only; put this one back on it.
    if refresh_uris is not None and not refresh_uris(item_id):
        msg += (
            f" The record's staff s3:// list wasn't updated: ask an admin to run"
            f" item_staff_uris.py --item {item_id}."
        )
    return "ok", msg, released
