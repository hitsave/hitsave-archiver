#!/usr/bin/env python3
"""Set an Omeka item and all its bags' DIP media public or private (post-ingest curation)."""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

try:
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


def _ledger_rows(register_api, ingest_cfg, omeka_item_id: int) -> list[tuple[str, int | None, str]]:
    """(game_key, omeka_media_id, status) for every ledger row on the item, oldest first.

    An item can hold several bags (one ledger row and one package media each).
    """
    db_cfg = load_yaml(Path(ingest_cfg["database"]["config_file"]))["postgres"]
    conn = register_api.pg_connect(db_cfg)
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT game_key, omeka_media_id, status
                FROM game_ingest
                WHERE omeka_item_id = %s
                ORDER BY id
                """,
                (omeka_item_id,),
            )
            rows = cur.fetchall()
    finally:
        conn.close()
    if not rows:
        raise SystemExit(f"No ledger row for omeka_item_id={omeka_item_id}")
    return [(r[0], r[1], str(r[2] or "")) for r in rows]


def bags_to_change(
    rows: list[tuple[str, int | None, str]], *, is_public: bool, game_key: str | None = None
) -> list[tuple[str, int | None]]:
    """(game_key, omeka_media_id) of the bags this change may touch.

    Publishing never includes a quarantined bag: an item can hold one next to a good bag.
    Hiding includes every bag."""
    if not is_public:
        return [(key, media_id) for key, media_id, _ in rows]
    if game_key and any(key == game_key and status == "quarantine" for key, _, status in rows):
        raise SystemExit(f"{game_key} is quarantined, so it can't be published")
    bags = [(key, media_id) for key, media_id, status in rows if status != "quarantine"]
    if not bags:
        raise SystemExit("Every package on this item is quarantined, so it can't be published")
    return bags


def resources_to_update(item_id: int, rows: list[tuple[str, int | None]]) -> list[tuple[str, int]]:
    """The item, then each bag's package media once."""
    out = [("items", int(item_id))]
    seen: set[int] = set()
    for _, media_id in rows:
        if media_id is not None and int(media_id) not in seen:
            seen.add(int(media_id))
            out.append(("media", int(media_id)))
    return out


def bag_resources(rows: list[tuple[str, int | None]], game_key: str) -> list[tuple[str, int]]:
    """Only this bag's package media (the item itself and other bags are left alone).

    Used to publish a new bag held for review on an item that is already public."""
    for key, media_id in rows:
        if key == game_key:
            if media_id is None:
                raise SystemExit(f"{game_key}: the ledger has no Omeka media id for this bag")
            return [("media", int(media_id))]
    raise SystemExit(f"{game_key} is not a bag on this item")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--omeka-ref",
        required=True,
        help="Omeka item id or URL containing /item/<id>",
    )
    vis = parser.add_mutually_exclusive_group(required=True)
    vis.add_argument("--public", action="store_true", help="Show item and DIP media on the public site")
    vis.add_argument("--private", action="store_true", help="Hide item and DIP media from the public site")
    parser.add_argument(
        "--game-key",
        help="Change only this bag's package media, not the item or its other bags",
    )
    args = parser.parse_args()

    item_id = parse_omeka_item_id(args.omeka_ref)
    is_public = bool(args.public)

    register_api = load_register_dip_omeka_api()
    api_cfg = load_yaml(CONFIG_ROOT / "omeka-catalog.yaml")["api"]
    cred_path = CONFIG_ROOT / api_cfg["credentials_file"]
    if cred_path.parts and cred_path.parts[0] == "config":
        cred_path = CONFIG_ROOT / Path(*cred_path.parts[1:])
    creds = load_yaml(cred_path)
    ingest_cfg = load_yaml(CONFIG_ROOT / "preservation/ingest.yaml")

    rows = bags_to_change(
        _ledger_rows(register_api, ingest_cfg, item_id), is_public=is_public, game_key=args.game_key
    )
    if args.game_key:
        resources = bag_resources(rows, args.game_key)
        rows = [r for r in rows if r[0] == args.game_key]
    else:
        resources = resources_to_update(item_id, rows)

    session = requests.Session()
    base = api_cfg["base_url"]
    updated: list[dict] = []
    for resource, rid in resources:
        set_resource_public(
            session,
            base,
            creds,
            resource,
            rid,
            is_public=is_public,
            api=register_api,
        )
        updated.append({"resource": resource, "id": rid, "o:is_public": is_public})

    print(
        json.dumps(
            {
                "game_keys": [r[0] for r in rows],
                "omeka_item_id": item_id,
                "omeka_media_ids": [rid for res, rid in resources if res == "media"],
                "is_public": is_public,
                "updated": updated,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    from omeka_key_redaction import install_omeka_key_redaction

    install_omeka_key_redaction()
    main()
