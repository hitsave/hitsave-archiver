"""Move a package to another catalog record: form → review → run.

The item page links here ("Move to another item…") for a complete package. The review step shows
both records and what each keeps; confirming runs the Windmill job f/hitsave/move_package_to_item
(scripts/move_package_to_item.py --execute). The bag on Wasabi does not change.
"""
from __future__ import annotations

import html
import json
from typing import Any, Callable

from catalog_correct import parse_omeka_item_id
from catalog_quarantine import _package_text
from formatting import ark_url, item_href
from live_jobs import STATUS_ELEMENT
from package_review import ConnectFn

FetchItem = Callable[[int], "dict | None"]


def _field(form: dict[str, list[str]], name: str) -> str:
    return (form.get(name) or [""])[0].strip()


def bags_on_item(connect: ConnectFn, item_id: int, exclude_key: str) -> list[dict[str, Any]]:
    """The item's other packages (complete or quarantined ledger rows), oldest first."""
    with connect() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, game_key, status, source_path, file_count, total_bytes, created_at, inventory_json,"
                " omeka_media_id FROM game_ingest WHERE omeka_item_id = %s AND game_key <> %s"
                " AND status IN ('complete', 'quarantine') ORDER BY id",
                (item_id, exclude_key),
            )
            cols = [d[0] for d in cur.description]
            return [dict(zip(cols, r)) for r in cur.fetchall()]


def new_bag_is_public(target_public: bool | None, target_bags: list[dict[str, Any]]) -> bool:
    """Same rule as registration (scripts/omeka_attach_existing.new_bag_is_public): private on a
    private item; held for review on a public item that already has a package."""
    return bool(target_public) and not target_bags


def needs_confirmation(form: dict[str, list[str]]) -> bool:
    """The move runs only on the POST from the review screen."""
    return _field(form, "confirmed") != "yes"


def package_errors(row: dict[str, Any]) -> list[str]:
    """Why this package can't be moved at all ([] when it can)."""
    errors: list[str] = []
    status = str(row.get("status") or "")
    if status != "complete":
        errors.append(f"Only complete packages can be moved; this one is {status or 'unknown'}.")
    if not row.get("omeka_item_id") or not row.get("omeka_media_id"):
        errors.append("This package has no catalog record yet.")
    if row.get("disc_contents_media_id"):
        errors.append("This package has disc-contents media; moving those isn't supported yet.")
    return errors


def check_move(
    row: dict[str, Any] | None,
    form: dict[str, list[str]],
    *,
    fetch_item: FetchItem,
) -> tuple[int | None, dict | None, list[str]]:
    """(target item id, its Omeka JSON, errors) for the package and the target the form names."""
    if row is None:
        return None, None, ["There's no package with that key."]
    errors = package_errors(row)
    ref = _field(form, "to_item")
    target_id = parse_omeka_item_id(ref) if ref else None
    if not ref:
        errors.append("Enter the Omeka item id or link of the record to move the package to.")
    elif target_id is None:
        errors.append(f"Couldn't read an item id from {ref!r}. Use the number, or the item's ARK or Omeka link.")
    elif row.get("omeka_item_id") and int(row["omeka_item_id"]) == target_id:
        errors.append(f"The package is already on item {target_id}.")
    target = None
    if target_id is not None and not errors:
        target = fetch_item(target_id)
        if target is None:
            errors.append(f"Couldn't read Omeka item {target_id}. Check the id, or try again if Omeka is down.")
    from_item = _field(form, "from_item")
    if from_item and row.get("omeka_item_id") and from_item != str(row["omeka_item_id"]):
        errors.append("The package moved to another record since you opened this page. Start again.")
    return target_id, target, errors


def script_args(game_key: str, target_id: int, *, allow_empty_source: bool) -> dict[str, Any]:
    """Arguments of the Windmill job f/hitsave/move_package_to_item."""
    return {"game_key": game_key, "to_item": str(target_id), "allow_empty_source": allow_empty_source}


def parse_result(log: str) -> dict[str, Any] | None:
    """The job's summary ({"moved": …, "new_media": …}), from the result the Windmill client returns."""
    text = (log or "").split("\n\nScript: ", 1)[0].strip()
    try:
        data = json.loads(text)
    except ValueError:
        return None
    return data if isinstance(data, dict) and data.get("moved") else None


# --- rendering -------------------------------------------------------------------------------

def _record(item_id: int | None, item: dict | None, *, admin_base: str, site_base: str) -> str:
    if not item_id:
        return "—"
    title = html.escape(str((item or {}).get("o:title") or "(title unknown)"))
    public = (item or {}).get("o:is_public")
    state = "public" if public is True else "private" if public is False else "visibility unknown"
    admin = html.escape(f"{admin_base}/item/{item_id}/show")
    ark = html.escape(ark_url(site_base, item_id))
    return (f'<strong>{title}</strong> · item {item_id} · {state} · <a href="{admin}" target="_blank" '
            f'rel="noopener">Omeka admin ↗</a> · <a href="{ark}" target="_blank" rel="noopener">Public page ↗</a>')


def _bag_list(bags: list[dict[str, Any]], empty: str) -> str:
    if not bags:
        return f"<p>{empty}</p>"
    return '<ul class="plain">' + "".join(f"<li>{_package_text(b)}</li>" for b in bags) + "</ul>"


def _errors(errors: list[str]) -> str:
    if not errors:
        return ""
    return '<div class="errors"><ul>' + "".join(f"<li>{html.escape(e)}</li>" for e in errors) + "</ul></div>"


def _form(row: dict[str, Any], form: dict[str, list[str]], errors: list[str]) -> str:
    key = html.escape(str(row.get("game_key") or ""))
    return f"""{_errors(errors)}
<form method="post" action="/move">
<input type="hidden" name="key" value="{key}">
<label class="field">Move it to (Omeka item id, ARK or Omeka link) <span class="hint-inline">(required)</span>
<input type="text" name="to_item" value="{html.escape(_field(form, 'to_item'))}" required></label>
<div class="actions"><button type="submit">Review the move…</button>
<a href="{html.escape(item_href(str(row.get('game_key') or '')))}">Cancel</a></div>
</form>"""


def _review(
    row: dict[str, Any], *, target_id: int, source_item: dict | None, target_item: dict | None,
    source_bags: list[dict[str, Any]], target_bags: list[dict[str, Any]], admin_base: str, site_base: str,
    errors: list[str],
) -> str:
    key = str(row.get("game_key") or "")
    source_id = int(row["omeka_item_id"])
    public = new_bag_is_public((target_item or {}).get("o:is_public"), target_bags)
    if public:
        visibility = "The package will be public, like the record it moves to."
    elif (target_item or {}).get("o:is_public"):
        visibility = ("The package will be private and held for review in Review → New packages, because "
                      "the record it moves to is public and already has a package.")
    else:
        visibility = "The package will be private, like the record it moves to."
    empty = ""
    if not source_bags:
        empty = ("<p><strong>Item {0} will have no package left.</strong> Its record stays, empty.</p>"
                 '<p><label><input type="checkbox" name="allow_empty_source" value="yes"> '
                 "Move it anyway and leave item {0} without a package</label></p>").format(source_id)
    return f"""{_errors(errors)}
<div class="panel panel-danger">
<h2>Move this package?</h2>
<ul class="plain"><li>{_package_text(row)}</li></ul>
<h3>From</h3>
<p>{_record(source_id, source_item, admin_base=admin_base, site_base=site_base)}</p>
{_bag_list(source_bags, "It keeps no other package.") if source_bags else ""}
<h3>To</h3>
<p>{_record(target_id, target_item, admin_base=admin_base, site_base=site_base)}</p>
{_bag_list(target_bags, "It has no package yet.")}
<p>{visibility}</p>
<p>The bag on Wasabi doesn't change. Titles and descriptions don't change either: if either record
needs new ones afterwards, use Correct metadata on it.</p>
<form method="post" action="/move">
<input type="hidden" name="key" value="{html.escape(key)}">
<input type="hidden" name="to_item" value="{target_id}">
<input type="hidden" name="from_item" value="{source_id}">
<input type="hidden" name="confirmed" value="yes">
{empty}
<div class="actions"><button type="submit" class="btn-danger" data-live-job="Moving…">Yes, move it</button>
<a href="{html.escape(item_href(key))}">Cancel</a></div>
{STATUS_ELEMENT}
</form></div>"""


def _result(row: dict[str, Any], code: int, log: str, *, target_id: int | None) -> str:
    key = str(row.get("game_key") or "")
    summary = parse_result(log) if code == 0 else None
    if summary:
        held = "" if summary.get("new_media_public") else " The package is private."
        head = (f"<h2>Moved</h2><p>The package is on item {int(summary['to_item'])} now (media "
                f"{int(summary['new_media'])}); item {int(summary['from_item'])} no longer has it.{held}</p>")
    elif code == 0:
        head = f"<h2>Moved</h2><p>The job finished; check item {target_id}.</p>"
    else:
        head = ("<h2>The move failed</h2><p>Part of it may have run: the output below says what. Ask an admin "
                "to check both records before you try again.</p>")
    cls = "ok" if code == 0 else "fail"
    return f"""<div class="result {cls}">{head}
<pre>{html.escape(log or "(no output)")}</pre></div>
<p class="actions-row"><a href="{html.escape(item_href(key))}">Back to the package</a></p>"""


def render_move_page(
    *,
    row: dict[str, Any] | None,
    form: dict[str, list[str]] | None = None,
    errors: list[str] | None = None,
    review: dict[str, Any] | None = None,
    result: tuple[int, str] | None = None,
    target_id: int | None = None,
    admin_base: str = "",
    site_base: str = "",
    status_config: dict | None = None,
) -> bytes:
    """One of: the form (no `review`, no `result`), the review screen, or the job's result.

    `review`: source_item, target_item (Omeka JSON), source_bags, target_bags (bags_on_item).
    """
    from site_ui import render_page_shell

    form = form or {}
    errors = errors or []
    if row is None:
        inner = _errors(errors or ["There's no package with that key."]) + '<p><a href="/">← Back to the ledger</a></p>'
    elif result is not None:
        inner = _result(row, result[0], result[1], target_id=target_id)
    elif review is not None and target_id is not None:
        inner = _review(row, target_id=target_id, admin_base=admin_base, site_base=site_base,
                        errors=errors, **review)
    else:
        intro = ("<p>Moves this package to another catalog record, for a package that was attached to the "
                 "wrong game. You'll see both records before anything changes.</p>")
        inner = f'<div class="panel">{intro}<ul class="plain"><li>{_package_text(row)}</li></ul>' \
                f"{_form(row, form, errors)}</div>"
    return render_page_shell(title="Move package", active="ledger", inner=inner, status_config=status_config or {})

