#!/usr/bin/env python3
"""Move one package (a bag's omeka_dip_package media) from its Omeka item to another item.

For a bag that registration attached to the wrong item, e.g. a folder matched by title to another
game. The bag on Wasabi does not change; only its catalog record does:

1. Back up both items and the package media as JSON (--backup-dir, default /backups).
2. Attach a new package media for the bag to the target item. Its visibility follows the same
   rule as registration (omeka_attach_existing.new_bag_is_public): private on a private item, and
   held for review (Review > New packages) on a public item that already has a bag.
3. Point the ledger row at the target item and the new media; a publication row of the old item
   that named this bag moves to one of the old item's remaining bags.
4. Delete the old package media. That removes only the Omeka record: package media store no file.
5. Rewrite the staff s3:// URIs (dcterms:relation) of both items from the ledger.
6. Check both items against their backups: only o:media and the URI property may differ.

Refused: quarantined or incomplete rows, bags with disc-contents media (dumps), and a move that
leaves the old item with no package unless --allow-empty-source. Titles, descriptions and other
values are not changed on either item; fix those with a catalog correction.

Dry run unless --execute. Run in the omeka-catalog service with a writable folder for the backups
(the ledger runs it through the Windmill job f/hitsave/move_package_to_item, which mounts one):

    docker compose run --rm -T --no-deps -v "$HOST_OUTPUT/omeka-register/package-moves:/backups" \\
      --entrypoint python omeka-catalog \\
      /app/scripts/move_package_to_item.py --game-key KEY --to-item ID [--execute]
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
CONFIG_ROOT = Path("/config")

# Keys that may differ between an item and its backup after a move, besides the URI property.
# Omeka derives o:primary_media and thumbnail_display_urls from the media list: removing the record's
# thumbnail media changes them.
VOLATILE_KEYS = {"o:media", "o:modified", "@context", "o:primary_media", "thumbnail_display_urls"}


def item_diff(before: dict, after: dict, *, allowed: set[str]) -> list[str]:
    """Keys whose values changed between two item bodies, minus the allowed ones."""
    keys = (set(before) | set(after)) - allowed - VOLATILE_KEYS
    return sorted(k for k in keys if before.get(k) != after.get(k))


def media_prefix(media: dict) -> str:
    return str((media.get("data") or {}).get("package_storage_prefix") or "").strip("/")


def check_source_media(media: dict, *, item_id: int, prefix: str, ingester: str) -> None:
    """The ledger's media is this bag's package media on the source item, with no stored file."""
    mid = media.get("o:id")
    if media.get("o:ingester") != ingester and media.get("o:renderer") != ingester:
        raise SystemExit(f"media {mid} is not an {ingester} media")
    if int((media.get("o:item") or {}).get("o:id") or 0) != item_id:
        raise SystemExit(f"media {mid} is not on item {item_id}")
    if media_prefix(media) != prefix.strip("/"):
        raise SystemExit(f"media {mid} points at {media_prefix(media)!r}, the ledger at {prefix!r}")
    if media.get("o:original_url") or media.get("o:has_original"):
        raise SystemExit(f"media {mid} has a stored file; deleting it would delete that file")


def plan_move(row: dict, *, to_item: int, source_bags: list[str], allow_empty_source: bool) -> None:
    """Refuse moves the script does not support (raises SystemExit)."""
    key = row["game_key"]
    if row["status"] != "complete":
        raise SystemExit(f"{key}: status is {row['status']}; only complete packages move")
    if not row.get("omeka_item_id") or not row.get("omeka_media_id"):
        raise SystemExit(f"{key}: the ledger names no Omeka item and media")
    if int(row["omeka_item_id"]) == to_item:
        raise SystemExit(f"{key}: already on item {to_item}")
    if not row.get("package_storage_prefix"):
        raise SystemExit(f"{key}: the ledger has no package_storage_prefix")
    if row.get("disc_contents_media_id"):
        raise SystemExit(f"{key}: has disc-contents media {row['disc_contents_media_id']}; not supported")
    if not source_bags and not allow_empty_source:
        raise SystemExit(
            f"{key}: item {row['omeka_item_id']} would have no package left; "
            "pass --allow-empty-source to move it anyway"
        )


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--game-key", required=True, help="The ledger row (package) to move")
    ap.add_argument("--to-item", required=True, type=int, help="The Omeka item to move it to")
    ap.add_argument("--execute", action="store_true", help="Make the change (default: print the plan)")
    ap.add_argument("--allow-empty-source", action="store_true",
                    help="Allow leaving the old item with no package")
    ap.add_argument("--backup-dir", type=Path, default=Path("/backups"),
                    help="Writable folder for the JSON backups (mount one: omeka-catalog has no other)")
    args = ap.parse_args()

    from omeka_key_redaction import install_omeka_key_redaction

    install_omeka_key_redaction()
    import psycopg
    import requests

    import omeka_attach_existing as attach_existing
    from dip_mount_preflight import assert_bagit_external_dip_available
    from omeka_catalog_common import load_register_dip_omeka_api
    from omeka_dip_media import other_bags_on_item
    from omeka_external_dip import attach_external_dip_media, resolve_bagit_external_dip
    from omeka_staff_metadata import (
        apply_item_aip_uri,
        load_omeka_catalog_config,
        require_external_dip_config,
        require_omeka_api_config,
    )
    from package_lock import ledger_lock
    from yaml_config import load_yaml

    reg = load_register_dip_omeka_api()
    ingest_cfg = load_yaml(CONFIG_ROOT / "preservation" / "ingest.yaml")
    catalog_cfg = load_omeka_catalog_config(CONFIG_ROOT)
    api_cfg = require_omeka_api_config(catalog_cfg)
    dip_cfg = require_external_dip_config(catalog_cfg)
    uri_property = str((catalog_cfg.get("aip_wasabi") or {}).get("uri_property") or "dcterms:relation")
    creds = load_yaml(CONFIG_ROOT / str(api_cfg["credentials_file"]).removeprefix("config/"))
    base = api_cfg["base_url"]
    db = load_yaml(Path(ingest_cfg["database"]["config_file"]))["postgres"]
    http = requests.Session()
    hdr = {"Accept": "application/ld+json", "Content-Type": "application/json"}

    def connect():
        return psycopg.connect(host=db["host"], port=int(db.get("port", 5432)), dbname=db["database"],
                               user=db["user"], password=db["password"])

    def get(path: str) -> dict:
        r = http.get(reg.api_url(base, path, creds), headers=hdr, timeout=120)
        if not r.ok:
            raise SystemExit(f"GET {path} failed ({r.status_code}): {r.text[:300]}")
        return r.json()

    def read_row(conn) -> dict:
        cur = conn.execute(
            "SELECT id, game_key, ingest_kind, status, package_storage_prefix, omeka_item_id, "
            "omeka_media_id, total_bytes, disc_contents_media_id FROM game_ingest WHERE game_key = %s",
            (args.game_key,),
        )
        rec = cur.fetchone()
        if not rec:
            raise SystemExit(f"no ledger row for {args.game_key}")
        return dict(zip([d.name for d in cur.description], rec))

    def bag_keys_on(conn, item_id: int) -> list[str]:
        cur = conn.execute(
            "SELECT game_key FROM game_ingest WHERE omeka_item_id = %s AND game_key <> %s "
            "AND status IN ('complete', 'quarantine') ORDER BY id",
            (item_id, args.game_key),
        )
        return [r[0] for r in cur.fetchall()]

    with ledger_lock(args.game_key):
        with connect() as conn:
            row = read_row(conn)
            source = int(row["omeka_item_id"] or 0)
            source_bags = bag_keys_on(conn, source) if source else []
            plan_move(row, to_item=args.to_item, source_bags=source_bags,
                      allow_empty_source=args.allow_empty_source)
            target_others = other_bags_on_item(conn, args.to_item, args.game_key)
            target_bags = bag_keys_on(conn, args.to_item)

        old_media_id = int(row["omeka_media_id"])
        src_item, dst_item, old_media = get(f"items/{source}"), get(f"items/{args.to_item}"), get(f"media/{old_media_id}")
        check_source_media(old_media, item_id=source, prefix=row["package_storage_prefix"],
                           ingester=dip_cfg["dip_ingester"])
        bag_public = attach_existing.new_bag_is_public(bool(dst_item.get("o:is_public")), target_others)
        plan = {
            "game_key": args.game_key,
            "package": row["package_storage_prefix"],
            "from_item": {"id": source, "title": src_item.get("o:title"), "public": src_item.get("o:is_public"),
                          "bags_left": source_bags},
            "to_item": {"id": args.to_item, "title": dst_item.get("o:title"), "public": dst_item.get("o:is_public"),
                        "bags_already": target_bags},
            "old_media": old_media_id,
            "new_media_public": bag_public,
            "held_for_review": bool(dst_item.get("o:is_public")) and not bag_public,
            "execute": args.execute,
        }
        print(json.dumps(plan, indent=2))
        if not args.execute:
            print("dry run: nothing changed (pass --execute)")
            return

        from job_steps import Steps

        steps = Steps(6)
        steps.step("Backing up both records")
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        backup = args.backup_dir / f"{stamp}-{args.game_key}"
        backup.mkdir(parents=True, exist_ok=True)
        for name, body in (("source-item", src_item), ("target-item", dst_item), ("old-media", old_media)):
            (backup / f"{name}.json").write_text(json.dumps(body, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"backups: {backup}")

        steps.step(f"Attaching the package to item {args.to_item}")
        assert_bagit_external_dip_available(
            ingest_cfg=ingest_cfg, catalog_cfg=catalog_cfg, config_root=CONFIG_ROOT,
            package_storage_prefix=row["package_storage_prefix"], ingest_kind=row["ingest_kind"],
        )
        dip = resolve_bagit_external_dip(args.game_key, ingest_cfg, dip_storage=dip_cfg["dip_storage"])
        new_media_id = attach_external_dip_media(
            http, base, creds, item_id=args.to_item, s3_uri=str(dip["s3_uri"]),
            package_storage_prefix=str(dip["package_storage_prefix"]), dip_storage=str(dip["dip_storage"]),
            ingester=dip_cfg["dip_ingester"], is_public=bag_public,
            package_bytes=int(row["total_bytes"] or 0), sha256="", api_url=reg.api_url,
        )
        print(f"new package media {new_media_id} on item {args.to_item}")
        done = [f"attached media {new_media_id} to item {args.to_item}"]

        steps.step("Updating the ledger")
        try:
            with connect() as conn:
                n = conn.execute(
                    "UPDATE game_ingest SET omeka_item_id = %s, omeka_media_id = %s, updated_at = NOW() "
                    "WHERE id = %s AND omeka_item_id = %s AND omeka_media_id = %s",
                    (args.to_item, new_media_id, row["id"], source, old_media_id),
                ).rowcount
                if n != 1:
                    raise RuntimeError(f"ledger update touched {n} rows; expected 1 (row changed meanwhile?)")
                keep = conn.execute(
                    "SELECT id FROM game_ingest WHERE omeka_item_id = %s AND status = 'complete' ORDER BY id LIMIT 1",
                    (source,),
                ).fetchone()
                conn.execute(
                    "UPDATE publication SET game_ingest_id = %s WHERE omeka_item_id = %s AND game_ingest_id = %s",
                    (keep[0] if keep else None, source, row["id"]),
                )
        except Exception:
            http.delete(reg.api_url(base, f"media/{new_media_id}", creds), headers=hdr, timeout=120)
            print(f"ledger update failed; removed media {new_media_id} again", file=sys.stderr)
            raise
        done.append(f"ledger row {row['id']} now on item {args.to_item}, media {new_media_id}")

        try:
            steps.step(f"Removing it from item {source}")
            # Omeka can answer 500 after a successful delete; the GET below is the check.
            http.delete(reg.api_url(base, f"media/{old_media_id}", creds), headers=hdr, timeout=120)
            gone = http.get(reg.api_url(base, f"media/{old_media_id}", creds), headers=hdr, timeout=120)
            if gone.status_code != 404:
                raise RuntimeError(f"media {old_media_id} still exists ({gone.status_code})")
            done.append(f"deleted media {old_media_id} from item {source}")

            steps.step("Updating both records' storage addresses")
            apply_item_aip_uri(http, base, creds, args.game_key, args.to_item, ingest_cfg=ingest_cfg,
                               config_root=CONFIG_ROOT, api=reg.OmekaItemApi)
            if source_bags:
                apply_item_aip_uri(http, base, creds, source_bags[0], source, ingest_cfg=ingest_cfg,
                                   config_root=CONFIG_ROOT, api=reg.OmekaItemApi)
            else:
                body = get(f"items/{source}")
                rows = [r for r in body.get(uri_property) or [] if str(r.get("@id") or "").rstrip("/") !=
                        str(dip["s3_uri"]).rstrip("/")]
                reg.patch_item_rdf_values(http, base, creds, source, {uri_property: rows}, item_body=body)
            done.append("staff URIs rewritten on both items")

            steps.step("Checking both records")
            problems = []
            for name, item_id, before in (("source", source, src_item), ("target", args.to_item, dst_item)):
                after = get(f"items/{item_id}")
                (backup / f"{name}-item-after.json").write_text(
                    json.dumps(after, indent=2, ensure_ascii=False), encoding="utf-8")
                # apply_item_aip_uri may also hide bibo:uri values (filter_bibo_uri_public).
                changed = item_diff(before, after, allowed={uri_property, "bibo:uri"})
                if changed:
                    problems.append(f"item {item_id} changed beyond the move: {changed}")
            on_target = [int(m["o:id"]) for m in get(f"items/{args.to_item}").get("o:media") or []]
            on_source = [int(m["o:id"]) for m in get(f"items/{source}").get("o:media") or []]
            if new_media_id not in on_target:
                problems.append(f"media {new_media_id} is not on item {args.to_item}")
            if old_media_id in on_source:
                problems.append(f"media {old_media_id} is still on item {source}")
            if problems:
                raise RuntimeError("; ".join(problems) + f" (backups in {backup})")
        except Exception:
            print("partly done: " + "; ".join(done), file=sys.stderr)
            raise

        # One line: Windmill reports a bash job's last stdout line as its result (the ledger reads it).
        print(json.dumps({"moved": args.game_key, "from_item": source, "to_item": args.to_item,
                          "old_media": old_media_id, "new_media": new_media_id,
                          "new_media_public": bag_public, "backups": str(backup)}))


if __name__ == "__main__":
    main()
