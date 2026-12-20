"""Manual quarantine form (wraps scripts/curation-quarantine-omeka.py)."""
from __future__ import annotations

import html
import json
import subprocess
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

from catalog_correct import ledger_hint_for_omeka, parse_omeka_item_id
from formatting import item_href
from notice import back_link, local_or_empty
from package_review import ConnectFn, bag_date, bag_folder, bag_size

SCRIPT = Path("/app/scripts/curation-quarantine-omeka.py")

BLOCK_REASONS = (
    ("curation_review", "curation_review (generic staff review)"),
    ("manual_quarantine", "manual_quarantine (operator decision)"),
    ("hash_named_images", "hash_named_images (MD5-style filenames)"),
    ("booru_tagged_filenames", "booru_tagged_filenames (booru-style names)"),
    ("not_press_material", "not_press_material (not press-kit material)"),
)

FILES_SHOWN = 3


def _field(form: dict[str, list[str]], name: str) -> str:
    return (form.get(name) or [""])[0].strip()


# --- which packages --------------------------------------------------------------------------

def packages_to_quarantine(connect: ConnectFn, omeka_ref: str) -> list[dict[str, Any]]:
    """The item's packages that aren't quarantined yet, oldest first."""
    item_id = parse_omeka_item_id(omeka_ref) if omeka_ref else None
    if item_id is None:
        return []
    with connect() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, game_key, status, source_path, file_count, total_bytes, created_at, inventory_json"
                " FROM game_ingest WHERE omeka_item_id = %s AND status <> 'quarantine' ORDER BY id",
                (item_id,),
            )
            cols = [d[0] for d in cur.description]
            return [dict(zip(cols, r)) for r in cur.fetchall()]


def _ticked(form: dict[str, list[str]]) -> set[str]:
    return {v.strip() for v in form.get("package") or [] if v.strip()}


def _package_choice(form: dict[str, list[str]], packages: list[dict[str, Any]]) -> tuple[list[str], str]:
    """(game_keys to quarantine, error). No keys and no error: the record has no package left."""
    ticked = _ticked(form)
    keys = [str(p["game_key"]) for p in packages]
    if ticked - set(keys):
        return [], "A package you chose isn't on this record, or is already quarantined. Choose again."
    if ticked:
        return [k for k in keys if k in ticked], ""
    if len(keys) > 1:
        return [], "This record has several packages. Tick the ones to quarantine."
    return keys, ""


def _package_text(p: dict[str, Any]) -> str:
    """Folder, date, size and first files: two packages of one game often share a folder name."""
    count = int(p.get("file_count") or 0)
    inventory = p.get("inventory_json")
    files = (inventory.get("files") or []) if isinstance(inventory, dict) else []
    names = [str(f.get("path") or "").rsplit("/", 1)[-1] for f in files[:FILES_SHOWN] if isinstance(f, dict)]
    listed = html.escape(", ".join(n for n in names if n))
    if listed and len(files) > FILES_SHOWN:
        listed += ", …"
    return (
        f"<strong>{html.escape(bag_folder(p))}</strong> · added {html.escape(bag_date(p.get('created_at')))}"
        f" · {count:,} file{'' if count == 1 else 's'} · {html.escape(bag_size(p.get('total_bytes')))}"
        + (f'<br><span class="muted">{listed}</span>' if listed else "")
        + f"<br><code>{html.escape(str(p.get('game_key') or ''))}</code>"
    )


def _package_options(form: dict[str, list[str]], packages: list[dict[str, Any]]) -> str:
    """Checkboxes for a record with several packages. Nothing is ticked beforehand."""
    if len(packages) < 2:
        return ""
    ticked = _ticked(form)
    options = ""
    for p in packages:
        key = str(p["game_key"])
        checked = " checked" if key in ticked else ""
        options += (
            f'<p><label><input type="checkbox" name="package" value="{html.escape(key)}"{checked}> '
            f"{_package_text(p)}</label></p>"
        )
    return (
        "<fieldset><legend>Packages to quarantine (required)</legend>"
        f'{options}<p class="muted">To quarantine the whole record, tick all {len(packages)} packages.</p></fieldset>'
    )


# --- form ------------------------------------------------------------------------------------

def validate_quarantine_form(
    form: dict[str, list[str]], *, is_post: bool, packages: list[dict[str, Any]] | None = None
) -> tuple[dict[str, Any], list[str]]:
    errors: list[str] = []
    omeka_ref = _field(form, "omeka_ref")
    if not omeka_ref:
        errors.append("Omeka item id or URL is required.")
    elif parse_omeka_item_id(omeka_ref) is None:
        errors.append("Could not parse Omeka item id from omeka_ref.")

    reason = _field(form, "block_reason") or "curation_review"
    note = _field(form, "note")
    if not note:
        errors.append("Curation note is required (why this is quarantined).")
    game_keys, package_error = _package_choice(form, packages or [])
    if package_error:
        errors.append(package_error)

    values = {
        "omeka_ref": omeka_ref,
        "block_reason": reason,
        "note": note,
        "game_keys": game_keys,
    }
    return values, errors


def needs_confirmation(form: dict[str, list[str]]) -> bool:
    """Quarantine runs only on the second POST, from the confirm screen."""
    return _field(form, "confirmed") != "yes"


def _render_confirm(
    form: dict[str, list[str]], hint: dict[str, Any] | None, packages: list[dict[str, Any]]
) -> str:
    reason = _field(form, "block_reason") or "curation_review"
    reason_label = dict(BLOCK_REASONS).get(reason, reason)
    game_keys, _ = _package_choice(form, packages)
    chosen = [p for p in packages if str(p["game_key"]) in game_keys]
    kept = [p for p in packages if p not in chosen and p.get("status") == "complete"]
    if hint:
        key = str(hint.get("game_key") or "")
        # The hint is the record's oldest package: name it only when the list below doesn't name packages.
        key_html = "" if chosen else f"<code>{html.escape(key)}</code> · status {html.escape(str(hint.get('status') or ''))} · "
        record = (
            f"<p><strong>{html.escape(str(hint.get('moby_title') or key))}</strong><br>"
            f"{key_html}Omeka item {html.escape(str(hint.get('omeka_item_id') or ''))}</p>"
        )
        cancel = item_href(key)
    else:
        record = (
            '<div class="errors"><p>No ledger row has this Omeka item '
            f"(<code>{html.escape(_field(form, 'omeka_ref'))}</code>). Check the id before you go on.</p></div>"
        )
        cancel = "/quarantine?" + urlencode({"omeka_ref": _field(form, "omeka_ref")})
    listing = ""
    if chosen:
        items = "".join(f"<li>{_package_text(p)}</li>" for p in chosen)
        listing = f'<p>This quarantines:</p><ul class="plain">{items}</ul>'
    if kept:
        one = len(chosen) == 1
        heading = "Quarantine this package?" if one else f"Quarantine these {len(chosen)} packages?"
        only = "Only this package is removed" if one else f"Only these {len(chosen)} packages are removed"
        rest = "its other package stay" if len(kept) == 1 else f"its other {len(kept)} packages stay"
        effect = f"{only} from the catalog record. The record and {rest} as they are."
    else:
        heading = "Quarantine this record?"
        effect = ("The catalog record disappears from the public site, and its packages are removed "
                  "from it.")
    hidden = "".join(
        f'<input type="hidden" name="{name}" value="{html.escape(_field(form, name))}">'
        for name in ("omeka_ref", "block_reason", "note")
    ) + f'<input type="hidden" name="return_to" value="{html.escape(local_or_empty(_field(form, "return_to")))}">'
    # Also for a record's only package: one added before the second POST must not be caught with it.
    hidden += "".join(f'<input type="hidden" name="package" value="{html.escape(k)}">' for k in game_keys)
    cancel = local_or_empty(_field(form, "return_to")) or cancel
    return f"""<div class="panel panel-danger">
<h2>{heading}</h2>
{record}
{listing}
<p>Reason: <code>{html.escape(reason_label)}</code></p>
<p>Note: {html.escape(_field(form, "note"))}</p>
<p>{effect} The archive stops processing what you quarantine. The packages stay on Wasabi, and
a release puts them back on the record. Only an admin can release something from quarantine.</p>
<form method="post" action="/quarantine">
{hidden}
<input type="hidden" name="confirmed" value="yes">
<div class="actions"><button type="submit" class="btn-danger" data-busy="Quarantining…">Yes, quarantine</button>
<a href="{html.escape(cancel)}">Cancel</a></div>
</form></div>"""


def build_argv(values: dict[str, Any]) -> list[str]:
    # By package, the script hides the item only when no other complete package is left on it. All
    # packages go in one run, so it counts what is left after the whole choice.
    target = [arg for key in values.get("game_keys") or [] for arg in ("--game-key", key)]
    if not target:
        target = ["--omeka-ref", values["omeka_ref"]]
    return [
        "python",
        str(SCRIPT),
        *target,
        "--reason",
        values["block_reason"],
        values["note"],
    ]


def validate_and_argv(
    form: dict[str, list[str]], *, is_post: bool, packages: list[dict[str, Any]] | None = None
) -> tuple[list[str] | None, list[str], dict[str, Any]]:
    values, errors = validate_quarantine_form(form, is_post=is_post, packages=packages)
    if errors:
        return None, errors, values
    if not SCRIPT.is_file():
        errors.append(f"Quarantine script not found at {SCRIPT} (check compose mounts).")
        return None, errors, values
    return build_argv(values), errors, values


def run_quarantine(argv: list[str]) -> tuple[int, str]:
    import os

    env = os.environ.copy()
    env.setdefault("HITSAVE_CONFIG_ROOT", "/config")
    env.setdefault("PYTHONPATH", "/app/scripts")
    proc = subprocess.run(
        argv,
        capture_output=True,
        text=True,
        timeout=300,
        env=env,
    )
    out = (proc.stdout or "") + (proc.stderr or "")
    return proc.returncode, out.strip()


def _page_title(form: dict[str, list[str]], packages: list[dict[str, Any]]) -> str:
    game_keys, _ = _package_choice(form, packages)
    kept = [p for p in packages if str(p["game_key"]) not in game_keys and p.get("status") == "complete"]
    if game_keys and kept:
        return "Quarantine a package" if len(game_keys) == 1 else "Quarantine packages"
    return "Quarantine a catalog record"


def result_summary(log: str) -> str:
    """One sentence on what curation-quarantine-omeka.py did, from the JSON it prints; "" if unreadable."""
    try:
        data = json.loads((log or "").strip())
    except ValueError:
        return ""
    if not isinstance(data, dict):
        return ""
    keys = [str(k) for k in data.get("game_keys") or []]
    what = "1 package" if len(keys) == 1 else f"{len(keys)} packages"
    hidden = ", ".join(str(i) for i in data.get("omeka_items_hidden") or [])
    kept = ", ".join(str(i) for i in data.get("omeka_items_kept") or [])
    sentence = f"Quarantined {what}."
    if kept:
        sentence += f" Catalog record {kept} keeps its other packages, and whether it is public didn't change."
    if hidden:
        sentence += f" Catalog record {hidden} is now hidden from the public site."
    return sentence


def render_quarantine_page(
    *,
    form: dict[str, list[str]] | None = None,
    hint: dict[str, Any] | None = None,
    errors: list[str] | None = None,
    result: tuple[int, str] | None = None,
    is_post: bool = False,
    status_config: dict | None = None,
    confirm: bool = False,
    packages: list[dict[str, Any]] | None = None,
) -> bytes:
    """`packages`: the item's packages that aren't quarantined yet (packages_to_quarantine)."""
    form = form or {}
    errors = errors or []
    packages = packages or []
    if confirm:
        from site_ui import render_page_shell

        return render_page_shell(
            title=_page_title(form, packages),
            active="quarantine",
            inner=_render_confirm(form, hint, packages),
            status_config=status_config or {},
        )

    def val(name: str, default: str = "") -> str:
        if name in form:
            return html.escape(_field(form, name))
        if name == "omeka_ref" and hint and hint.get("omeka_item_id"):
            return html.escape(str(hint["omeka_item_id"]))
        if name == "block_reason" and default:
            return html.escape(default)
        return html.escape(default)

    selected_reason = _field(form, "block_reason") or "curation_review"
    reason_options = ""
    for code, label in BLOCK_REASONS:
        sel = " selected" if code == selected_reason else ""
        reason_options += f'<option value="{html.escape(code)}"{sel}>{html.escape(label)}</option>'

    err_block = ""
    if errors:
        err_block = (
            '<div class="errors"><ul>'
            + "".join(f"<li>{html.escape(e)}</li>" for e in errors)
            + "</ul></div>"
        )

    result_block = ""
    if result is not None:
        code, log = result
        cls = "ok" if code == 0 else "fail"
        summary = result_summary(log) if code == 0 else ""
        output = html.escape(log or "(no output)")
        body = (f"<p>{html.escape(summary)}</p><details><summary>Script output</summary><pre>{output}</pre></details>"
                if summary else f"<pre>{output}</pre>")
        result_block = f"""<div class="result {cls}">
<h2>{'Quarantined' if code == 0 else f'Failed (exit {code})'}</h2>
{body}
</div>"""
        if code == 0 and back_link(_field(form, "return_to")):
            result_block += f'<p class="actions-row">{back_link(_field(form, "return_to"))}</p>'

    hint_block = ""
    if hint:
        hint_block = f"""<p class="hint">Ledger: <code>{html.escape(str(hint.get('game_key') or ''))}</code>
 — status {html.escape(str(hint.get('status') or ''))}
 — {html.escape(str(hint.get('moby_title') or ''))}</p>"""

    form_block = f"""<form method="post" action="/quarantine">
<input type="hidden" name="return_to" value="{html.escape(local_or_empty(_field(form, "return_to")))}">
<label class="field">Omeka item id or URL <span class="hint-inline">(required)</span>
<input type="text" name="omeka_ref" value="{val('omeka_ref')}" required></label>
{_package_options(form, packages)}
<label class="field">block_reason
<select name="block_reason">{reason_options}</select></label>
<label class="field">Curation note <span class="hint-inline">(required)</span>
<textarea name="note" required>{val('note')}</textarea></label>
<div class="actions"><button type="submit" class="btn-danger">Quarantine…</button></div>
</form>"""
    if result is not None and result[0] == 0:
        form_block = ""  # done: a filled-in form here would invite quarantining the next package too

    from site_ui import render_page_shell

    inner = f"""<div class="panel">
<p>Takes a package, or a whole record, out of the public archive and records why. You'll be asked to
confirm first.</p>
{hint_block}
{err_block}
{result_block}
{form_block}</div>"""
    cfg = status_config or {}
    return render_page_shell(
        title="Quarantine catalog item",
        active="quarantine",
        inner=inner,
        status_config=cfg,
    )
