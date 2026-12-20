#!/usr/bin/env python3
"""Staff curation: quarantine packages in the ledger and take them out of the Omeka catalog.

Each package's Omeka media is deleted (the bag stays on Wasabi; scripts/release_quarantined_package.py
attaches new media). A record left with no package is hidden; one that keeps packages gets its staff
s3:// list rebuilt."""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

try:
    import psycopg
    import requests
except ImportError as e:
    print(e, file=sys.stderr)
    sys.exit(1)

REPO_ROOT = Path(__file__).resolve().parents[1]
CONFIG_ROOT = Path(__import__("os").environ.get("HITSAVE_CONFIG_ROOT", str(REPO_ROOT / "config")))
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from omeka_catalog_common import load_register_dip_omeka_api, set_resource_public  # noqa: E402
from yaml_config import load_yaml  # noqa: E402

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


def _ledger_connect(register_api, ingest_cfg):
    db_cfg = load_yaml(Path(ingest_cfg["database"]["config_file"]))["postgres"]
    return register_api.pg_connect(db_cfg)


def _fetch_rows(
    conn, *, game_keys: list[str] | None, omeka_item_id: int | None
) -> list[tuple[str, int | None, int | None]]:
    """Ledger rows to quarantine, oldest first: the bags named by game_key, or every bag on an item."""
    with conn.cursor() as cur:
        if omeka_item_id is not None:
            cur.execute(
                """
                SELECT game_key, omeka_item_id, omeka_media_id
                FROM game_ingest
                WHERE omeka_item_id = %s
                ORDER BY id
                """,
                (omeka_item_id,),
            )
        else:
            cur.execute(
                """
                SELECT game_key, omeka_item_id, omeka_media_id
                FROM game_ingest
                WHERE game_key = ANY(%s)
                ORDER BY id
                """,
                (list(game_keys or []),),
            )
        rows = cur.fetchall()
    if omeka_item_id is not None and not rows:
        raise SystemExit(f"No ledger row for omeka_item_id={omeka_item_id}")
    unknown = sorted(set(game_keys or []) - {r[0] for r in rows})
    if unknown:
        raise SystemExit(f"Unknown game_key: {', '.join(unknown)}")
    return [(r[0], r[1], r[2]) for r in rows]


def omeka_ids_to_hide(
    rows: list[tuple[str, int | None, int | None]], *, keep_items: frozenset[int] = frozenset()
) -> list[tuple[str, int]]:
    """Each item once, then each bag's package media once.

    Items in keep_items stay as they are: quarantining some bags of an item that still has other
    complete bags hides only those bags' packages (e.g. a rejected new bag held for review)."""
    items = list(dict.fromkeys(int(r[1]) for r in rows if r[1] and int(r[1]) not in keep_items))
    media = list(dict.fromkeys(int(r[2]) for r in rows if r[2]))
    return [("items", i) for i in items] + [("media", m) for m in media]


def media_actions(
    rows: list[tuple[str, int | None, int | None]], *, disc_keys: frozenset[str] = frozenset()
) -> tuple[list[tuple[str, int]], list[int]]:
    """(game_key, media id) pairs to delete from Omeka, and media ids to hide instead.

    A quarantined package's media goes: the bag stays on Wasabi and a release attaches new media.
    A disc with a disc-contents package keeps its media, hidden, because a release can't rebuild
    the contents package."""
    delete = [(r[0], int(r[2])) for r in rows if r[2] and r[0] not in disc_keys]
    hide = [int(r[2]) for r in rows if r[2] and r[0] in disc_keys]
    return delete, hide


def _disc_package_keys(conn, rows: list[tuple[str, int | None, int | None]]) -> frozenset[str]:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT game_key FROM game_ingest WHERE game_key = ANY(%s) AND disc_contents_media_id IS NOT NULL",
            ([r[0] for r in rows],),
        )
        return frozenset(r[0] for r in cur.fetchall())


def delete_media(session, base: str, creds: dict, media_id: int, *, api_url, backup_dir: Path | None) -> None:
    """Delete one Omeka media record, after saving its JSON to backup_dir when given. Raises unless
    a GET afterwards answers 404."""
    hdr = {"Accept": "application/ld+json"}
    url = api_url(base, f"media/{media_id}", creds)
    if backup_dir is not None:
        resp = session.get(url, headers=hdr, timeout=120)
        resp.raise_for_status()
        backup_dir.mkdir(parents=True, exist_ok=True)
        (backup_dir / f"media-{media_id}.json").write_text(
            json.dumps(resp.json(), indent=2, ensure_ascii=False), encoding="utf-8")
    # Omeka can answer 500 after a successful delete; the GET below is the check.
    session.delete(url, headers=hdr, timeout=120)
    gone = session.get(url, headers=hdr, timeout=120)
    if gone.status_code != 404:
        raise RuntimeError(f"media {media_id} still exists ({gone.status_code})")


def _items_with_other_bags(conn, rows: list[tuple[str, int | None, int | None]]) -> frozenset[int]:
    """Items that keep at least one complete bag outside these rows."""
    keys = [r[0] for r in rows]
    items = sorted({int(r[1]) for r in rows if r[1]})
    if not items:
        return frozenset()
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT DISTINCT omeka_item_id FROM game_ingest
            WHERE omeka_item_id = ANY(%s) AND status = 'complete' AND NOT (game_key = ANY(%s))
            """,
            (items, keys),
        )
        return frozenset(int(r[0]) for r in cur.fetchall())


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    id_group = parser.add_mutually_exclusive_group(required=True)
    id_group.add_argument(
        "--game-key",
        action="append",
        help="Ledger game_key (full package_id). Repeat it to quarantine several packages",
    )
    id_group.add_argument(
        "--omeka-item-id",
        type=int,
        help="Resolve game_key from game_ingest.omeka_item_id (e.g. ARK name segment)",
    )
    id_group.add_argument(
        "--omeka-ref",
        help="Omeka item id or public/admin URL containing /item/<id> (same as catalog correction)",
    )
    parser.add_argument(
        "--reason",
        default="curation_review",
        help="Ledger block_reason code (e.g. hash_named_images, booru_tagged_filenames)",
    )
    parser.add_argument(
        "--backup-dir",
        type=Path,
        help="Save each deleted media record's JSON here first. A release rebuilds the media from the "
        "bag, so the ledger runs without one",
    )
    parser.add_argument(
        "note",
        nargs="+",
        help="Human-readable curation note (required)",
    )
    args = parser.parse_args()
    note = " ".join(args.note).strip()
    if not note:
        raise SystemExit("Curation note is required.")

    omeka_item_id = args.omeka_item_id
    if args.omeka_ref:
        omeka_item_id = parse_omeka_item_id(args.omeka_ref)

    register_api = load_register_dip_omeka_api()
    api_cfg = load_yaml(CONFIG_ROOT / "omeka-catalog.yaml")["api"]
    cred_path = CONFIG_ROOT / api_cfg["credentials_file"]
    if cred_path.parts and cred_path.parts[0] == "config":
        cred_path = CONFIG_ROOT / Path(*cred_path.parts[1:])
    creds = load_yaml(cred_path)
    ingest_cfg = load_yaml(CONFIG_ROOT / "preservation/ingest.yaml")

    session = requests.Session()
    base = api_cfg["base_url"]

    conn = _ledger_connect(register_api, ingest_cfg)
    try:
        rows = _fetch_rows(
            conn,
            game_keys=args.game_key,
            omeka_item_id=omeka_item_id,
        )
        # By game_key: an item that keeps other complete bags stays as it is.
        keep_items = _items_with_other_bags(conn, rows) if args.game_key else frozenset()
        disc_keys = _disc_package_keys(conn, rows)
        with conn.cursor() as cur:
            for game_key, _, _ in rows:
                cur.execute(
                    """
                    UPDATE game_ingest
                    SET status = 'quarantine',
                        block_reason = %s,
                        error_message = %s,
                        updated_at = NOW()
                    WHERE game_key = %s
                    """,
                    (args.reason, note, game_key),
                )
        conn.commit()
    finally:
        conn.close()

    to_delete, to_hide = media_actions(rows, disc_keys=disc_keys)
    hidden: list[int] = []
    items = [rid for resource, rid in omeka_ids_to_hide(rows, keep_items=keep_items) if resource == "items"]
    for resource, rid in [("items", i) for i in items] + [("media", m) for m in to_hide]:
        set_resource_public(
            session,
            base,
            creds,
            resource,
            rid,
            is_public=False,
            api=register_api,
        )
        hidden.append(rid)

    deleted: list[int] = []
    conn = _ledger_connect(register_api, ingest_cfg)
    try:
        for game_key, media_id in to_delete:
            try:
                delete_media(session, base, creds, media_id, api_url=register_api.api_url,
                             backup_dir=args.backup_dir)
            except Exception as e:  # noqa: BLE001 - keep the package off the public site anyway
                print(f"could not delete media {media_id} ({e}); hiding it instead", file=sys.stderr)
                set_resource_public(session, base, creds, "media", media_id, is_public=False, api=register_api)
                hidden.append(media_id)
                continue
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE game_ingest SET omeka_media_id = NULL, updated_at = NOW()"
                    " WHERE game_key = %s AND omeka_media_id = %s",
                    (game_key, media_id),
                )
            conn.commit()
            deleted.append(media_id)
    finally:
        conn.close()

    # A record that keeps other packages stays visible, so its staff s3:// list must stop naming the
    # quarantined ones. A record hidden as a whole keeps its list.
    rebuilt: list[int] = []
    if keep_items:
        from item_staff_uris import refresh_item_staff_uris

        conn = _ledger_connect(register_api, ingest_cfg)
        try:
            for item_id in sorted(keep_items):
                if refresh_item_staff_uris(session, base, creds, item_id, conn=conn, ingest_cfg=ingest_cfg,
                                           config_root=CONFIG_ROOT, api=register_api.OmekaItemApi):
                    rebuilt.append(item_id)
        finally:
            conn.close()

    print(
        json.dumps(
            {
                "game_keys": [r[0] for r in rows],
                "ledger_status": "quarantine",
                "block_reason": args.reason,
                "error_message": note,
                "omeka_hidden_ids": hidden,
                "omeka_items_hidden": items,
                "omeka_items_kept": sorted(keep_items),
                "omeka_media_deleted": deleted,
                "staff_uris_rebuilt_on_items": rebuilt,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    from omeka_key_redaction import install_omeka_key_redaction

    install_omeka_key_redaction()
    main()
