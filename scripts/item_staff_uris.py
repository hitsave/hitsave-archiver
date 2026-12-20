#!/usr/bin/env python3
"""Rebuild an Omeka item's staff-only s3:// package URIs from the ledger.

The URI list (omeka-catalog.yaml `aip_wasabi.uri_property`, normally dcterms:relation) names every
complete package on the item. Registration and moves rebuild it themselves. A quarantine of some of a
record's packages, or a release from quarantine, changes which packages are complete, so those call
this too. An item with no complete package left keeps its list as it is: it is hidden as a whole.

Usage (in the omeka-catalog image):  python /app/scripts/item_staff_uris.py --item <omeka item id>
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


def complete_bags(conn, item_id: int) -> list[str]:
    """game_keys of the item's complete packages, oldest first."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT game_key FROM game_ingest WHERE omeka_item_id = %s AND status = 'complete' ORDER BY id",
            (item_id,),
        )
        return [r[0] for r in cur.fetchall()]


def refresh_item_staff_uris(session, base: str, creds: dict, item_id: int, *, conn, ingest_cfg: dict,
                            config_root: Path, api) -> str | None:
    """Rewrite the item's s3:// URIs to its complete packages. Returns the game_key it rebuilt from,
    or None when the item has no complete package (nothing changed)."""
    from omeka_staff_metadata import apply_item_aip_uri

    keys = complete_bags(conn, item_id)
    if not keys:
        return None
    # apply_item_aip_uri adds the other complete packages and drops every stale s3:// value.
    apply_item_aip_uri(session, base, creds, keys[0], item_id, ingest_cfg=ingest_cfg,
                       config_root=config_root, api=api)
    return keys[0]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--item", type=int, required=True, help="Omeka item id (the ARK number)")
    args = parser.parse_args()

    import psycopg
    import requests

    from omeka_catalog_common import load_register_dip_omeka_api
    from omeka_staff_metadata import load_omeka_catalog_config, require_omeka_api_config
    from yaml_config import load_yaml

    reg = load_register_dip_omeka_api()
    ingest_cfg = load_yaml(CONFIG_ROOT / "preservation" / "ingest.yaml")
    api_cfg = require_omeka_api_config(load_omeka_catalog_config(CONFIG_ROOT))
    creds = load_yaml(CONFIG_ROOT / str(api_cfg["credentials_file"]).removeprefix("config/"))
    db = load_yaml(Path(ingest_cfg["database"]["config_file"]))["postgres"]
    with psycopg.connect(host=db["host"], port=int(db.get("port", 5432)), dbname=db["database"],
                         user=db["user"], password=db["password"]) as conn:
        key = refresh_item_staff_uris(requests.Session(), api_cfg["base_url"], creds, args.item, conn=conn,
                                      ingest_cfg=ingest_cfg, config_root=CONFIG_ROOT, api=reg.OmekaItemApi)
    print(json.dumps({"item": args.item, "rebuilt_from": key}))


if __name__ == "__main__":
    from omeka_key_redaction import install_omeka_key_redaction

    install_omeka_key_redaction()
    main()
