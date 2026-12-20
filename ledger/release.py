"""Release one package from quarantine (item page, admins only).

Staff quarantine packages that are already stored and catalogued; those can go back to `complete`.
Intake also uses the status `quarantine`, for packages it blocked (a virus, filenames against the
content policy) and never stored. Those can't be released: there is nothing on Wasabi to go back to.

Quarantine deletes a package's Omeka media, so a release runs the Windmill job
f/hitsave/release_quarantined_package (scripts/release_quarantined_package.py): it attaches new media
for the bag, sets the row back to `complete` and checks every rule below again.

A release never publishes anything. The package stays hidden in Omeka until someone reviews it.
"""
from __future__ import annotations

import html
import json
from typing import Any, Callable

from live_jobs import STATUS_ELEMENT

NEVER_RELEASE = "virus_detected"


def releasable(row: dict[str, Any]) -> bool:
    return (
        row.get("status") == "quarantine"
        and bool(row.get("aip_uploaded_at"))
        and bool(row.get("omeka_item_id"))
        and row.get("block_reason") != NEVER_RELEASE
    )


def parse_release_result(log: str) -> dict[str, Any] | None:
    """The job's summary ({"game_key": …, "media": …}), from the result the Windmill client returns."""
    text = (log or "").split("\n\nScript: ", 1)[0].strip()
    try:
        data = json.loads(text)
    except ValueError:
        return None
    return data if isinstance(data, dict) and data.get("media") else None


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
        f'<button type="submit" data-live-job="Releasing…">Release from quarantine</button>{STATUS_ELEMENT}</form>'
    )


def check_release(
    form: dict[str, list[str]], *, is_admin: bool, fetch_row: Callable[[str], dict[str, Any] | None]
) -> tuple[dict[str, Any] | None, str]:
    """(the ledger row to release, "") or (None, why not)."""
    game_key = (form.get("game_key") or [""])[0].strip()
    if not is_admin:
        return None, "Only an admin can release a package from quarantine."
    row = fetch_row(game_key) if game_key else None
    if row is None:
        return None, "No package in the ledger has that game key."
    if not releasable(row):
        return None, "This package can't be released: it isn't quarantined, or the archive never stored it."
    return row, ""


def finish_release(
    row: dict[str, Any], code: int, log: str, *, fetch_is_public: Callable[[int], bool | None]
) -> tuple[str, str, dict[str, Any] | None]:
    """The release job's outcome: (notice kind, message, {item_id, media_id, is_public} or None)."""
    summary = parse_release_result(log) if code == 0 else None
    if summary is None:
        tail = " ".join((log or "").split())[-300:]
        return "fail", f"The release job failed, so the package is still in quarantine. {tail}", None
    item_id = int(row["omeka_item_id"])
    is_public = fetch_is_public(item_id)
    released = {"item_id": item_id, "media_id": int(summary["media"]), "is_public": is_public}
    return "ok", release_message(is_public), released


def audit_release(row: dict[str, Any], audit: Callable[..., None]) -> None:
    # The job clears the reason and note in the ledger; the log keeps them.
    audit(game_key=str(row["game_key"]), block_reason=str(row.get("block_reason") or ""),
          note=str(row.get("error_message") or ""))


def handle_release(
    form: dict[str, list[str]],
    *,
    is_admin: bool,
    fetch_row: Callable[[str], dict[str, Any] | None],
    fetch_is_public: Callable[[int], bool | None],
    audit: Callable[..., None],
    run_release: Callable[[str], tuple[int, str]],
) -> tuple[str, str, dict[str, Any] | None]:
    """Check, audit, run the job and wait: (notice kind, message, released package or None)."""
    row, error = check_release(form, is_admin=is_admin, fetch_row=fetch_row)
    if row is None:
        return "fail", error, None
    audit_release(row, audit)
    code, log = run_release(str(row["game_key"]))
    return finish_release(row, code, log, fetch_is_public=fetch_is_public)
