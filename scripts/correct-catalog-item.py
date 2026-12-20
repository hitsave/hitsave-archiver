#!/usr/bin/env python3
"""Apply optional Omeka catalog corrections for one item (by Omeka id or URL).

Items without a ledger row (catalogued by hand) can be corrected too, except --clear-moby-url,
which needs the ledger; they have no package on Wasabi to update."""
from __future__ import annotations

import argparse
import importlib.util
import json
import re
import sys
from datetime import date
from pathlib import Path
from typing import Any

try:
    import requests
except ImportError as e:
    print(e, file=sys.stderr)
    sys.exit(1)

REPO_ROOT = Path(__file__).resolve().parents[1]
CONFIG_ROOT = Path(__import__("os").environ.get("HITSAVE_CONFIG_ROOT", str(REPO_ROOT / "config")))
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from moby_omeka_fields import moby_bibo_uri_rows, parse_moby_links, public_bibo_uri_rows_without_moby  # noqa: E402
from moby_web_search import moby_game_id_from_url  # noqa: E402
from omeka_catalog_common import load_register_dip_omeka_api  # noqa: E402
from press_material_description import press_material_description  # noqa: E402
from yaml_config import load_yaml  # noqa: E402

register_api = load_register_dip_omeka_api()


def _patch_wasabi_module():
    path = REPO_ROOT / "scripts" / "patch-press-catalog-omeka-and-bag.py"
    spec = importlib.util.spec_from_file_location("patch_press_catalog_omeka_and_bag", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot load {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

# Admin/public item URLs, or the item's ARK (ark:/78322/<id>: the ARK number is the item id).
_ITEM_ID_RE = re.compile(r"(?:/item/|\bark:/?78322/)(\d+)(?:[/?#]|$)")


def parse_omeka_item_id(ref: str) -> int:
    raw = ref.strip()
    if raw.isdigit():
        return int(raw)
    m = _ITEM_ID_RE.search(raw)
    if m:
        return int(m.group(1))
    raise SystemExit(
        f"Could not parse Omeka item id from {ref!r} (use numeric id, a URL containing /item/<id>, or an ark:/78322/<id> link)"
    )


def _parse_json_field(raw: object) -> dict | list | None:
    if raw is None:
        return None
    if isinstance(raw, str):
        return json.loads(raw) if raw.strip() else None
    return raw


def _rights_rows_without_moby(item_body: dict) -> list[dict]:
    rows: list[dict] = []
    for row in item_body.get("dcterms:rights") or []:
        text = str(row.get("@value") or "")
        if "mobygames" in text.casefold():
            continue
        rows.append(dict(row))
    return rows


def _split_names(value: str | None) -> list[str] | None:
    if value is None:
        return None
    parts = [p.strip() for p in re.split(r"[,;]", str(value)) if p.strip()]
    return parts or None


def _ledger_rows_by_omeka_item_id(item_id: int, *, required: bool = True) -> list[dict]:
    """Every ledger row (bag) on the item, oldest first. An item can hold several bags."""
    ingest_cfg = load_yaml(CONFIG_ROOT / "preservation/ingest.yaml")
    db_cfg = load_yaml(Path(ingest_cfg["database"]["config_file"]))["postgres"]
    conn = register_api.pg_connect(db_cfg)
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT game_key, omeka_item_id, package_storage_prefix, aip_wasabi_prefix,
                       title_slug, sort_letter, inventory_json, ingest_kind
                FROM game_ingest
                WHERE omeka_item_id = %s
                ORDER BY id
                """,
                (item_id,),
            )
            rows = cur.fetchall()
    finally:
        conn.close()
    if not rows:
        if not required:
            return []
        raise SystemExit(f"No ledger row for omeka_item_id={item_id}")
    cols = [
        "game_key",
        "omeka_item_id",
        "package_storage_prefix",
        "aip_wasabi_prefix",
        "title_slug",
        "sort_letter",
        "inventory_json",
        "ingest_kind",
    ]
    return [dict(zip(cols, row)) for row in rows]


def _public_moby_uri(item_body: dict) -> str | None:
    for row in item_body.get("bibo:uri") or []:
        uri = (row.get("@id") or "").strip()
        if uri.startswith("s3://"):
            continue
        if "mobygames.com" in uri.casefold():
            return uri
    for row in item_body.get("bibo:uri") or []:
        uri = (row.get("@id") or "").strip()
        if uri and not uri.startswith("s3://"):
            return uri
    return None


def _catalog_title(item_body: dict) -> str:
    t = register_api.omeka_item_catalog_title(item_body)
    if t:
        return t.strip()
    ot = (item_body.get("o:title") or "").strip()
    if ot:
        return ot
    return ""


def _omeka_session() -> tuple[requests.Session, str, dict]:
    api_cfg = load_yaml(CONFIG_ROOT / "omeka-catalog.yaml")["api"]
    cred_rel = Path(api_cfg["credentials_file"])
    if cred_rel.parts and cred_rel.parts[0] == "config":
        cred_rel = Path(*cred_rel.parts[1:])
    creds = load_yaml(CONFIG_ROOT / cred_rel)
    return requests.Session(), api_cfg["base_url"], creds


def _fetch_item(session: requests.Session, base: str, creds: dict, item_id: int) -> dict:
    get_url = register_api.api_url(base, f"items/{item_id}", creds)
    resp = session.get(get_url, headers={"Accept": "application/ld+json"}, timeout=120)
    if not resp.ok:
        raise RuntimeError(f"GET item {item_id} failed ({resp.status_code}): {resp.text[:800]}")
    return resp.json()


def _reset_ledger_moby_match(game_key: str) -> None:
    ingest_cfg = load_yaml(CONFIG_ROOT / "preservation/ingest.yaml")
    db_cfg = load_yaml(Path(ingest_cfg["database"]["config_file"]))["postgres"]
    conn = register_api.pg_connect(db_cfg)
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE game_ingest
                SET moby_game_id = NULL,
                    moby_title = NULL,
                    moby_status = 'no_match',
                    block_reason = 'moby_catalog_cleared',
                    metadata_json = NULL,
                    updated_at = NOW()
                WHERE game_key = %s
                """,
                (game_key,),
            )
        conn.commit()
    finally:
        conn.close()


def moby_game_for_url(url: str) -> dict:
    """What the ledger keeps for a MobyGames match (title, developers, publishers, release date),
    for the game at *url*, picked as at ingest. Raises on API errors."""
    from moby_resolve import MobyClient, load_mobygames_config, moby_credentials_path

    game_id = moby_game_id_from_url(url)
    if game_id is None:
        raise ValueError(f"no MobyGames game id in {url!r}")
    moby_cfg = load_mobygames_config(CONFIG_ROOT)
    client = MobyClient(moby_cfg, moby_credentials_path(CONFIG_ROOT, moby_cfg))
    result = client.resolve_by_id(game_id)
    if result.status == "error" or not result.metadata_json:
        raise RuntimeError((result.metadata_json or {}).get("error") or result.block_reason or "moby_api_error")
    return result.metadata_json


def lookup_moby_game(url: str) -> dict | None:
    """moby_game_for_url, or None (reported on stderr) when the lookup fails."""
    try:
        return moby_game_for_url(url)
    except Exception as exc:  # noqa: BLE001 - the URL correction itself still goes ahead
        print(json.dumps({"moby_lookup": "failed; developers, publishers and the ledger match left unchanged",
                          "error": f"{type(exc).__name__}: {exc}"}), file=sys.stderr)
        return None


def merge_moby_games(games: list[dict]) -> dict | None:
    """One match from several MobyGames pages (one per version of the game): the first page's
    game, with every page's developers and publishers, in order and without repeats."""
    if not games:
        return None
    merged = dict(games[0])
    for role in ("developers", "publishers"):
        names: list[str] = []
        for game in games:
            names += [n for n in game.get(role) or [] if n not in names]
        if names:
            merged[role] = names
    return merged


def names_from_moby(
    game: dict | None,
    *,
    developers: list[str] | None,
    publishers: list[str] | None,
    clear_developer: bool,
    clear_publisher: bool,
) -> tuple[list[str] | None, list[str] | None]:
    """Fill developers/publishers the form left alone with the ones MobyGames lists for the new
    game. Names typed (or cleared) in the form win. A role MobyGames doesn't list, or a failed
    lookup (game is None), leaves the item's current names in place."""
    want_dev = developers is None and not clear_developer
    want_pub = publishers is None and not clear_publisher
    if game is None or not (want_dev or want_pub):
        return developers, publishers
    found: dict[str, list[str]] = {}
    for want, role in ((want_dev, "developers"), (want_pub, "publishers")):
        if not want:
            continue
        if names := list(game.get(role) or []):
            found[role] = names
        else:
            print(json.dumps({"moby_companies": f"MobyGames lists no {role} for this game; {role} left unchanged"}),
                  file=sys.stderr)
    if found:
        print(json.dumps({"moby_companies": found}, indent=2, ensure_ascii=False))
    return found.get("developers", developers), found.get("publishers", publishers)


def _set_ledger_moby_match(game_key: str, game: dict) -> None:
    """Point the ledger's MobyGames match at the corrected game. A MobyGames block reason goes;
    any other (a quarantine) stays."""
    ingest_cfg = load_yaml(CONFIG_ROOT / "preservation/ingest.yaml")
    db_cfg = load_yaml(Path(ingest_cfg["database"]["config_file"]))["postgres"]
    conn = register_api.pg_connect(db_cfg)
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE game_ingest
                SET moby_game_id = %s,
                    moby_title = %s,
                    moby_status = 'ok',
                    block_reason = CASE WHEN block_reason LIKE 'moby%%' THEN NULL ELSE block_reason END,
                    metadata_json = %s::jsonb,
                    updated_at = NOW()
                WHERE game_key = %s
                """,
                (int(game["moby_game_id"]), game.get("moby_title"), json.dumps(game), game_key),
            )
        conn.commit()
    finally:
        conn.close()


def apply_omeka_corrections(
    *,
    item_id: int,
    title: str | None,
    moby_url: str | None,
    clear_moby_url: bool,
    description: str | None,
    developers: list[str] | None,
    publishers: list[str] | None,
    clear_developer: bool,
    clear_publisher: bool,
    donors: list[str] | None = None,
    clear_donor: bool = False,
    alternative_titles: list[str] | None = None,
    clear_alternative_title: bool = False,
) -> dict[str, Any]:
    session, base, creds = _omeka_session()
    item_body = _fetch_item(session, base, creds, item_id)
    updates: dict[str, list] = {}

    if title is not None:
        title_pid = register_api.resolve_property_id(session, base, creds, "dcterms:title")
        updates["dcterms:title"] = [register_api.literal_value(title_pid, title)]

    if clear_alternative_title:
        updates["dcterms:alternative"] = []
    elif alternative_titles is not None:
        alternative_pid = register_api.resolve_property_id(session, base, creds, "dcterms:alternative")
        updates["dcterms:alternative"] = [
            register_api.literal_value(alternative_pid, name) for name in alternative_titles
        ]

    if description is not None:
        desc_pid = register_api.resolve_property_id(session, base, creds, "dcterms:description")
        updates["dcterms:description"] = [register_api.literal_value(desc_pid, description)]

    if clear_moby_url:
        kept = public_bibo_uri_rows_without_moby(item_body)
        updates["bibo:uri"] = kept if kept else []
        updates["dcterms:date"] = []
        updates["dcterms:rights"] = _rights_rows_without_moby(item_body)
    elif moby_url is not None:
        bibo_pid = register_api.resolve_property_id(session, base, creds, "bibo:uri")
        updates["bibo:uri"] = moby_bibo_uri_rows(
            item_body, moby_url.strip(), bibo_pid, register_api.uri_value
        )

    if clear_publisher:
        updates["dcterms:publisher"] = []
    elif publishers is not None:
        publisher_pid = register_api.resolve_property_id(session, base, creds, "dcterms:publisher")
        updates["dcterms:publisher"] = [
            register_api.literal_value(publisher_pid, name) for name in publishers
        ]

    if clear_donor:
        updates["dcterms:provenance"] = []
    elif donors is not None:
        provenance_pid = register_api.resolve_property_id(session, base, creds, "dcterms:provenance")
        updates["dcterms:provenance"] = [
            register_api.literal_value(provenance_pid, name) for name in donors
        ]

    if clear_developer:
        updates["dcterms:creator"] = []
    elif developers is not None:
        creator_pid = register_api.resolve_property_id(session, base, creds, "dcterms:creator")
        updates["dcterms:creator"] = [
            register_api.literal_value(creator_pid, name) for name in developers
        ]

    if not updates:
        raise SystemExit("No Omeka field updates to apply")

    register_api.patch_item_rdf_values(
        session, base, creds, item_id, updates, item_body=item_body
    )

    if title is not None:
        patch_url = register_api.api_url(base, f"items/{item_id}", creds)
        title_patch = session.patch(
            patch_url,
            headers={"Accept": "application/ld+json", "Content-Type": "application/json"},
            json={"o:title": title},
            timeout=120,
        )
        if not title_patch.ok:
            raise RuntimeError(
                f"o:title PATCH failed ({title_patch.status_code}): {title_patch.text[:800]}"
            )

    patched = sorted(updates) + (["o:title"] if title is not None else [])
    return {"omeka_item_id": item_id, "patched_properties": patched}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--omeka-ref",
        required=True,
        help="Omeka item id or public/admin/site URL containing /item/<id>",
    )
    parser.add_argument("--title")
    parser.add_argument(
        "--alternative-title",
        action="append",
        metavar="TITLE",
        help="Other name people search for (dcterms:alternative). Repeat it for several; a comma is part "
        "of the title. Replaces the alternative titles already on the item",
    )
    parser.add_argument(
        "--clear-alternative-title",
        action="store_true",
        help="Clear all dcterms:alternative values on the item",
    )
    parser.add_argument(
        "--moby-url",
        help="MobyGames game page URLs (public bibo:uri), one per line, each optionally labelled "
        "(\"Wii: https://…\"). They replace the item's MobyGames links. Also sets dcterms:creator and dcterms:publisher "
        "to the game's developers and publishers on MobyGames, unless --developer / --publisher "
        "(or their --clear- flags) are given",
    )
    parser.add_argument(
        "--clear-moby-url",
        action="store_true",
        help="Remove Moby catalog from Omeka: Moby bibo:uri, reset description to press-kit "
        "text (unless --description is set), strip Moby dcterms:rights and release date, "
        "clear dcterms:creator and dcterms:publisher unless --developer / --publisher is set",
    )
    parser.add_argument("--description")
    parser.add_argument("--developer", help="One name or comma-separated list (dcterms:creator)")
    parser.add_argument(
        "--clear-developer",
        action="store_true",
        help="Clear all dcterms:creator values on the item",
    )
    parser.add_argument("--publisher", help="One name or comma-separated list (dcterms:publisher)")
    parser.add_argument(
        "--clear-publisher",
        action="store_true",
        help="Clear all dcterms:publisher values on the item",
    )
    parser.add_argument(
        "--donor", help="Who donated the physical item: one name or comma-separated list (dcterms:provenance)"
    )
    parser.add_argument(
        "--clear-donor",
        action="store_true",
        help="Clear all dcterms:provenance values on the item",
    )
    parser.add_argument(
        "--reset-ledger-moby",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="When --clear-moby-url, clear ledger Moby match fields (default: on)",
    )
    parser.add_argument(
        "--former-title",
        help="Previous catalog title (for bag notes; default: current Omeka title before patch)",
    )
    parser.add_argument("--correction-summary", help="Human note stored in submission.json catalog_notes")
    parser.add_argument(
        "--execute",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Upload revised bag metadata to Wasabi when title or Moby URL changes (default: on)",
    )
    args = parser.parse_args()

    developers = _split_names(args.developer) if args.developer is not None else None
    publishers = _split_names(args.publisher) if args.publisher is not None else None
    donors = _split_names(args.donor) if args.donor is not None else None
    title = (args.title or "").strip() or None
    alternative_titles = [t.strip() for t in args.alternative_title or [] if t.strip()] or None
    moby_url = (args.moby_url or "").strip() or None
    try:
        moby_links = parse_moby_links(moby_url or "")
    except ValueError as exc:
        raise SystemExit(f"--moby-url: {exc}") from None
    # The first link is the record's main MobyGames game: the ledger match and the bags name it.
    first_moby_url = moby_links[0][1] if moby_links else None
    description: str | None = None
    if args.description is not None:
        description = (args.description or "").strip()

    clear_flags = (
        args.clear_moby_url,
        args.clear_developer,
        args.clear_publisher,
        args.clear_donor,
        args.clear_alternative_title,
    )
    correction_inputs = [
        title,
        moby_url,
        description if args.description is not None else None,
        developers,
        publishers,
        donors,
        alternative_titles,
    ]
    if not any(v is not None for v in correction_inputs) and not any(clear_flags):
        raise SystemExit(
            "Provide at least one correction field "
            "(--title, --alternative-title, --moby-url, --description, --developer, --publisher, --donor, "
            "or --clear-moby-url / --clear-developer / --clear-publisher / --clear-donor "
            "/ --clear-alternative-title)"
        )
    if args.clear_moby_url and moby_url is not None:
        raise SystemExit("Use either --moby-url or --clear-moby-url, not both")
    if args.clear_donor and donors is not None:
        raise SystemExit("Use either --donor or --clear-donor, not both")
    if args.clear_alternative_title and alternative_titles is not None:
        raise SystemExit("Use either --alternative-title or --clear-alternative-title, not both")

    item_id = parse_omeka_item_id(args.omeka_ref)
    # Only removing a MobyGames match needs the ledger (press-kit text, match reset).
    ledgers = _ledger_rows_by_omeka_item_id(item_id, required=args.clear_moby_url)
    # The item's press-kit text comes from its oldest bag.
    ledger = ledgers[0] if ledgers else None

    from job_steps import Steps

    looks_up_moby = moby_url is not None and not args.clear_moby_url
    sets_match = bool(ledgers) and (looks_up_moby or (args.clear_moby_url and args.reset_ledger_moby))
    patches_bags = bool(ledgers) and (title is not None or moby_url is not None or args.clear_moby_url)
    steps = Steps(2 + looks_up_moby + sets_match + patches_bags)

    steps.step("Reading the catalog record")
    session, base, creds = _omeka_session()
    item_before = _fetch_item(session, base, creds, item_id)
    former_title = (args.former_title or "").strip() or _catalog_title(item_before)

    if args.clear_moby_url and args.description is None:
        inventory = _parse_json_field(ledger.get("inventory_json"))
        if not isinstance(inventory, dict):
            inventory = {}
        catalog_title = title or _catalog_title(item_before)
        description = press_material_description(catalog_title, inventory)

    clear_developer = args.clear_developer or (
        args.clear_moby_url and args.developer is None
    )
    clear_publisher = args.clear_publisher or (
        args.clear_moby_url and args.publisher is None
    )

    moby_game = None
    if moby_url is not None and not args.clear_moby_url:
        steps.step("Looking up the MobyGames page" if len(moby_links) == 1 else
                   f"Looking up {len(moby_links)} MobyGames pages")
        moby_game = merge_moby_games([g for _, url in moby_links if (g := lookup_moby_game(url)) is not None])
        if moby_game is not None:
            moby_game = {**moby_game, "moby_url": first_moby_url, "moby_match_source": "staff_correction"}
        developers, publishers = names_from_moby(
            moby_game, developers=developers, publishers=publishers,
            clear_developer=clear_developer, clear_publisher=clear_publisher,
        )

    steps.step("Updating the record in Omeka")
    summary = apply_omeka_corrections(
        item_id=item_id,
        title=title,
        moby_url=moby_url,
        clear_moby_url=args.clear_moby_url,
        description=description,
        developers=developers,
        publishers=publishers,
        clear_developer=clear_developer,
        clear_publisher=clear_publisher,
        donors=donors,
        clear_donor=args.clear_donor,
        alternative_titles=alternative_titles,
        clear_alternative_title=args.clear_alternative_title,
    )

    print(json.dumps(summary, indent=2))
    if developers is not None:
        summary["developers"] = developers
    if publishers is not None:
        summary["publishers"] = publishers
    if clear_developer:
        summary["developers"] = []
    if clear_publisher:
        summary["publishers"] = []

    if sets_match:
        steps.step("Updating the ledger's MobyGames match")
    for row in ledgers if moby_game is not None else []:
        _set_ledger_moby_match(str(row["game_key"]), moby_game)
        match = {"game_key": row["game_key"], "moby_game_id": moby_game["moby_game_id"],
                 "moby_title": moby_game.get("moby_title")}
        summary.setdefault("ledger_moby_match", []).append(match)
        print(json.dumps({"ledger_moby_match": match}, indent=2))
    if moby_url is not None and moby_game is None:
        summary["moby_lookup"] = "failed; developers, publishers and the ledger match left unchanged"

    for row in ledgers if args.clear_moby_url and args.reset_ledger_moby else []:
        _reset_ledger_moby_match(str(row["game_key"]))
        summary.setdefault("ledger_moby_reset", []).append(row["game_key"])
        print(
            json.dumps(
                {"ledger_moby_reset": True, "game_key": row["game_key"]},
                indent=2,
            )
        )

    if patches_bags:
        n = len(ledgers)
        steps.step(f"Updating the catalog copy in {'the package' if n == 1 else f'{n} packages'} on Wasabi")
    summary["wasabi"] = _sync_bags(args, ledgers, item_before, title=title, moby_url=first_moby_url,
                                   former_title=former_title)
    # Windmill returns a bash script's last stdout line as the job result: keep this one line, last.
    print(json.dumps(summary, ensure_ascii=False))


def _sync_bags(args, ledgers: list[dict], item_before: dict, *, title, moby_url, former_title) -> list[dict] | str:
    """Patch every bag on the item; return what happened, for the job result."""
    if title is None and moby_url is None and not args.clear_moby_url:
        return "not needed: title and MobyGames link unchanged"
    if not ledgers:
        reason = "skipped: no ledger row, so no package on Wasabi"
        print(json.dumps({"wasabi_bag": reason}), file=sys.stderr)
        return reason
    bag_title = title or _catalog_title(item_before)
    bag_moby = "" if args.clear_moby_url else (moby_url or _public_moby_uri(item_before) or "")
    if not bag_moby and not args.clear_moby_url:
        reason = "skipped: no MobyGames or reference URI on the item; pass --moby-url to update the package"
        print(json.dumps({"wasabi_bag": reason}), file=sys.stderr)
        return reason
    if args.clear_moby_url:
        default = f"removed MobyGames catalog link; former title “{former_title}”."
    else:
        default = f"former title “{former_title}”; reference {bag_moby}."
    summary = (args.correction_summary or "").strip() or (
        f"Catalog correction ({date.today().isoformat()}): {default}"
    )
    patch_mod = _patch_wasabi_module()
    done = []
    # Every bag on the item carries the item's catalog record: patch each one.
    for row in ledgers:
        ingest_kind = str(row.get("ingest_kind") or "press_material").strip() or "press_material"
        patch_mod.patch_wasabi_bag(
            ledger=row,
            title=bag_title,
            reference_uri=bag_moby,
            former_title=former_title,
            correction_summary=summary,
            execute=args.execute,
            ingest_kind=ingest_kind,
        )
        done.append({"game_key": row["game_key"], "status": "uploaded" if args.execute else "dry run"})
    return done


if __name__ == "__main__":
    from omeka_key_redaction import install_omeka_key_redaction

    install_omeka_key_redaction()
    main()
