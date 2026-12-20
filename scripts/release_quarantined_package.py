#!/usr/bin/env python3
"""Release one package from quarantine: back to `complete`, with package media on its catalog record.

Quarantine deletes a package's Omeka media; the bag stays on Wasabi. A release attaches new package
media for that bag to the same record, private until someone publishes it, sets the ledger row back
to `complete` (clearing the reason and note) and rebuilds the record's staff s3:// list. Media that
still exists (a disc with a disc-contents package, or a package quarantined before quarantine deleted
media) is kept as it is.

A dry run prints the plan. The ledger runs it through the Windmill job
f/hitsave/release_quarantined_package with --execute.

Usage (in the omeka-catalog image):
  python /app/scripts/release_quarantined_package.py --game-key <key> [--execute]
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
CONFIG_ROOT = Path(os.environ.get("HITSAVE_CONFIG_ROOT", str(REPO_ROOT / "config")))
sys.path.insert(0, str(REPO_ROOT / "scripts"))

NEVER_RELEASE = "virus_detected"


def release_problems(row: dict | None) -> list[str]:
    """Why this ledger row can't be released; empty when it can. Same rules as the ledger's button."""
    if row is None:
        return ["no ledger row for this game_key"]
    problems = []
    if row.get("status") != "quarantine":
        problems.append(f"status is {row.get('status')!r}, not 'quarantine'")
    if not row.get("aip_uploaded_at"):
        problems.append("the archive never stored this package (blocked at intake)")
    if not row.get("omeka_item_id"):
        problems.append("the package has no catalog record")
    if row.get("block_reason") == NEVER_RELEASE:
        problems.append("a package quarantined for a virus is never released")
    return problems


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--game-key", required=True, help="The quarantined ledger package")
    parser.add_argument("--execute", action="store_true", help="Release it (default: print the plan only)")
    args = parser.parse_args()

    from omeka_key_redaction import install_omeka_key_redaction

    install_omeka_key_redaction()
    import psycopg
    import requests

    from dip_mount_preflight import assert_bagit_external_dip_available
    from item_staff_uris import refresh_item_staff_uris
    from omeka_catalog_common import load_register_dip_omeka_api
    from omeka_external_dip import attach_external_dip_media, resolve_bagit_external_dip
    from omeka_staff_metadata import (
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
    creds = load_yaml(CONFIG_ROOT / str(api_cfg["credentials_file"]).removeprefix("config/"))
    base = api_cfg["base_url"]
    db = load_yaml(Path(ingest_cfg["database"]["config_file"]))["postgres"]
    http = requests.Session()
    hdr = {"Accept": "application/ld+json"}

    def connect():
        return psycopg.connect(host=db["host"], port=int(db.get("port", 5432)), dbname=db["database"],
                               user=db["user"], password=db["password"])

    with ledger_lock(args.game_key):
        with connect() as conn:
            cur = conn.execute(
                "SELECT game_key, status, aip_uploaded_at, omeka_item_id, omeka_media_id, block_reason, "
                "package_storage_prefix, ingest_kind, total_bytes FROM game_ingest WHERE game_key = %s",
                (args.game_key,),
            )
            rec = cur.fetchone()
            row = dict(zip([d.name for d in cur.description], rec)) if rec else None
        problems = release_problems(row)
        if problems:
            raise SystemExit(f"can't release {args.game_key}: {'; '.join(problems)}")

        item_id = int(row["omeka_item_id"])
        item = http.get(reg.api_url(base, f"items/{item_id}", creds), headers=hdr, timeout=120)
        if not item.ok:
            raise SystemExit(f"can't read item {item_id} ({item.status_code})")
        old_media = int(row["omeka_media_id"] or 0)
        if old_media and http.get(reg.api_url(base, f"media/{old_media}", creds), headers=hdr,
                                  timeout=120).status_code == 404:
            old_media = 0
        plan = {"game_key": args.game_key, "item": item_id, "item_public": bool(item.json().get("o:is_public")),
                "keeps_media": old_media or None, "attaches_new_media": not old_media, "execute": args.execute}
        if not args.execute:
            print(json.dumps(plan, indent=2))
            print("dry run: nothing changed (pass --execute)")
            return

        from job_steps import Steps

        steps = Steps(3)
        media_id = old_media
        steps.step(f"Putting the package back on item {item_id}" if not media_id else
                   f"Keeping the package's media on item {item_id}")
        if not media_id:
            assert_bagit_external_dip_available(
                ingest_cfg=ingest_cfg, catalog_cfg=catalog_cfg, config_root=CONFIG_ROOT,
                package_storage_prefix=row["package_storage_prefix"], ingest_kind=row["ingest_kind"],
            )
            dip = resolve_bagit_external_dip(args.game_key, ingest_cfg, dip_storage=dip_cfg["dip_storage"])
            media_id = attach_external_dip_media(
                http, base, creds, item_id=item_id, s3_uri=str(dip["s3_uri"]),
                package_storage_prefix=str(dip["package_storage_prefix"]), dip_storage=str(dip["dip_storage"]),
                ingester=dip_cfg["dip_ingester"], is_public=False,
                package_bytes=int(row["total_bytes"] or 0), sha256="", api_url=reg.api_url,
            )
        steps.step("Updating the ledger")
        try:
            with connect() as conn:
                n = conn.execute(
                    "UPDATE game_ingest SET status = 'complete', block_reason = NULL, error_message = NULL, "
                    "omeka_media_id = %s, updated_at = NOW() WHERE game_key = %s AND status = 'quarantine'",
                    (media_id, args.game_key),
                ).rowcount
                if n != 1:
                    raise RuntimeError(f"ledger update touched {n} rows; expected 1 (released meanwhile?)")
        except Exception:
            if media_id != old_media:
                http.delete(reg.api_url(base, f"media/{media_id}", creds), headers=hdr, timeout=120)
                print(f"ledger update failed; removed media {media_id} again", file=sys.stderr)
            raise

        steps.step("Updating the record's storage addresses")
        with connect() as conn:
            refresh_item_staff_uris(http, base, creds, item_id, conn=conn, ingest_cfg=ingest_cfg,
                                    config_root=CONFIG_ROOT, api=reg.OmekaItemApi)

    # One line: the ledger reads the job's last line.
    print(json.dumps({"game_key": args.game_key, "item": item_id, "media": media_id,
                      "new_media": media_id != old_media, "item_public": plan["item_public"]}))


if __name__ == "__main__":
    main()
