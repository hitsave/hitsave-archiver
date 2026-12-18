#!/usr/bin/env python3
"""Reclassify an "other" dump package as press material: move it to the press bucket and catalog it
as press material.

Press kits sometimes arrive through the Drive or Wasabi `others/` lane and are ingested as dumps under
dumps/Others/. The DIP viewer treats every package under dumps/ as a preserved dump and hides its
file tree, so moving the item to the press item set is not enough. This script makes the package an
ordinary press package, with the same storage layout and catalog values as one ingested as press
material:

    s3://<dumps bucket>/dumps/Others/{L}/{package_id}/
      -> s3://<press bucket>/press-material/{L}/{package_id}/

Steps for each package, under the package lock (package_lock.py). Each step checks what is already
done, so a re-run after a failure picks up where it stopped:

1. Copy every object to the press bucket. Verify: same keys and sizes, every payload file matches
   manifest-sha256.txt, every tag file matches tagmanifest-sha256.txt.
2. Bag tag files at the new location: submission.json (new location, dump_* fields removed),
   bag-info.txt External-Description, a PREMIS event that records the move, tagmanifest.
   metadata/intake/ keeps the handoff files as received. The payload is not touched.
3. Ledger: ingest_kind press_material, the new prefixes, dump_* fields cleared.
4. Omeka: the media's location fields; on the item, the values press registration writes
   (description, rights and access, staff s3:// URI in dcterms:relation), the old dumps storage
   URL removed, the item set changed to press material, no template or class.
   Every item PATCH sends the whole item's values (register-dip-omeka-api.patch_item_rdf_values).

The source objects are deleted only with --delete-source, in a separate run after step 1-4 succeeded:
it re-verifies the new copy and that the ledger points at it first.

Dry run unless --execute. Run in the omeka-catalog service (Wasabi, ledger and production Omeka
credentials):

    docker compose run --rm -T --no-deps -v "$PWD/scripts:/app/scripts:ro" \\
      --entrypoint python omeka-catalog /app/scripts/reclassify_dump_as_press_material.py \\
      --game-key KEY [--execute] [--delete-source]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

PRESS_KIND = "press_material"
DUMP_FIELDS = ("dump_class", "dump_system", "dump_category")
CONFIG_ROOT = Path("/config")


def press_prefix(package_id: str, sort_letter: str) -> str:
    """press-material/{L}/{package_id}, from the press kind's configured key pattern."""
    from preservation_common import wasabi_package_storage_prefix

    return wasabi_package_storage_prefix(PRESS_KIND, package_id=package_id, sort_letter=sort_letter)


def s3_uri(bucket: str, prefix: str) -> str:
    return f"s3://{bucket}/{prefix.strip('/')}/"


def press_submission(submission: dict, *, new_prefix: str, new_uri: str) -> dict:
    """submission.json for the package as press material: new location, no dump classification."""
    out = {k: v for k, v in submission.items() if k not in DUMP_FIELDS}
    out["wasabi_key"] = new_prefix
    out["package_storage_prefix"] = new_prefix
    out["aip_wasabi_prefix"] = new_uri
    return out


def without_storage_url(rows: list | None, old_bucket: str, old_prefix: str) -> list:
    """Item values minus the ones that point at the old storage location (https or s3 form)."""
    needle = f"{old_bucket}/{old_prefix.strip('/')}/"
    return [r for r in rows or [] if needle not in str(r.get("@id") or r.get("@value") or "")]


def contains(obj, needle: str) -> bool:
    if isinstance(obj, str):
        return needle in obj
    if isinstance(obj, list):
        return any(contains(v, needle) for v in obj)
    if isinstance(obj, dict):
        return any(contains(v, needle) for v in obj.values())
    return False


def list_objects(s3, bucket: str, prefix: str) -> dict[str, int]:
    """{relative key: size} under prefix/."""
    root = prefix.strip("/") + "/"
    out: dict[str, int] = {}
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=root):
        for obj in page.get("Contents") or []:
            key = str(obj["Key"])
            if not key.endswith("/"):
                out[key[len(root):]] = int(obj.get("Size") or 0)
    return out


def manifest_lines(text: str) -> dict[str, str]:
    """{relpath: sha256} from a BagIt manifest."""
    out = {}
    for line in text.splitlines():
        if line.strip():
            digest, rel = line.split(None, 1)
            out[rel.strip()] = digest.lower()
    return out


def stream_sha256(s3, bucket: str, key: str) -> str:
    h = hashlib.sha256()
    body = s3.get_object(Bucket=bucket, Key=key)["Body"]
    for chunk in iter(lambda: body.read(8 * 1024 * 1024), b""):
        h.update(chunk)
    return h.hexdigest()


def verify_bag(s3, bucket: str, prefix: str) -> list[str]:
    """Problems with the bag at prefix: every payload and tag file against its manifest."""
    root = prefix.strip("/")
    problems = []
    for manifest in ("manifest-sha256.txt", "tagmanifest-sha256.txt"):
        text = s3.get_object(Bucket=bucket, Key=f"{root}/{manifest}")["Body"].read().decode("utf-8")
        for rel, digest in manifest_lines(text).items():
            got = stream_sha256(s3, bucket, f"{root}/{rel}")
            if got != digest:
                problems.append(f"{manifest}: {rel} has sha256 {got}, expected {digest}")
    return problems


def copy_package(s3, src_bucket: str, src_prefix: str, dst_bucket: str, dst_prefix: str) -> int:
    """Copy every object; skip ones already at the destination with the same size."""
    src = list_objects(s3, src_bucket, src_prefix)
    dst = list_objects(s3, dst_bucket, dst_prefix)
    copied = 0
    for rel, size in sorted(src.items()):
        if dst.get(rel) == size:
            continue
        s3.copy({"Bucket": src_bucket, "Key": f"{src_prefix}/{rel}"}, dst_bucket, f"{dst_prefix}/{rel}")
        copied += 1
    after = list_objects(s3, dst_bucket, dst_prefix)
    missing = sorted(rel for rel, size in src.items() if after.get(rel) != size)
    if missing:
        raise RuntimeError(f"after copy, {len(missing)} objects missing or wrong size, e.g. {missing[:3]}")
    return copied


def rewrite_tag_files(s3, bucket: str, prefix: str, *, game_key: str, old_uri: str, new_uri: str) -> list[str]:
    """Point the bag at its new location and record the move; returns the keys written."""
    from premis_events import PremisEvent, repository_code, stage_event
    from sync_dump_bag_metadata_from_ledger import (
        patch_bag_info_external_description,
        sha256_hex,
        update_manifest_digest,
    )
    from upload_bag_wasabi import upload_file_to_s3
    from yaml_config import dumps_json

    def get(rel: str) -> bytes:
        return s3.get_object(Bucket=bucket, Key=f"{prefix}/{rel}")["Body"].read()

    submission = json.loads(get("metadata/submission.json"))
    if submission.get("package_storage_prefix") == prefix and not any(k in submission for k in DUMP_FIELDS):
        return []  # done on an earlier run
    new_sub = press_submission(submission, new_prefix=prefix, new_uri=new_uri)
    sub_bytes = dumps_json(new_sub, indent=2).encode("utf-8") + b"\n"
    bag_info = patch_bag_info_external_description(
        get("bag-info.txt").decode("utf-8"),
        omeka_title=str(submission.get("omeka_item_title") or ""),
        package_id=game_key,
        wasabi_uri=new_uri,
        submission_date=str(submission.get("submission_date") or ""),
    )
    bag_info_bytes = bag_info.encode("utf-8") + (b"" if bag_info.endswith("\n") else b"\n")
    tagmanifest = get("tagmanifest-sha256.txt").decode("utf-8")
    tagmanifest = update_manifest_digest(tagmanifest, "metadata/submission.json", sha256_hex(sub_bytes))
    tagmanifest = update_manifest_digest(tagmanifest, "bag-info.txt", sha256_hex(bag_info_bytes))
    event_rel, event_bytes, tagmanifest = stage_event(tagmanifest, PremisEvent(
        event_type="metadata modification",
        detail=(
            f"Reclassified from dump (class other) to press material: the package arrived through the "
            f"others intake lane but holds a press kit. Copied from {old_uri} to {new_uri}, verified "
            f"against both manifests; submission.json and bag-info.txt point at the new location and no "
            f"longer carry the dump classification. Payload unchanged."
        ),
        program="reclassify_dump_as_press_material.py",
        package_id=game_key,
        package_uuid=str(submission.get("package_uuid") or ""),
        repository_code=str(submission.get("repository_code") or repository_code()),
    ), "reclassify")
    uploads = [
        ("metadata/submission.json", sub_bytes),
        ("bag-info.txt", bag_info_bytes),
        (event_rel, event_bytes),
        ("tagmanifest-sha256.txt", tagmanifest.encode("utf-8")),  # last, as every tag file edit
    ]
    for rel, payload in uploads:
        tmp = Path("/tmp") / f"reclassify-{hashlib.sha256(rel.encode()).hexdigest()[:12]}"
        tmp.write_bytes(payload)
        try:
            upload_file_to_s3(s3, bucket=bucket, key=f"{prefix}/{rel}", path=tmp)
        finally:
            tmp.unlink(missing_ok=True)
    return [rel for rel, _ in uploads]


def update_omeka(api, http, base: str, creds: dict, row: dict, *, old_bucket: str, old_prefix: str,
                 new_prefix: str, new_uri: str, ingest_cfg: dict, press_item_set_id: int) -> list[str]:
    from omeka_staff_metadata import apply_item_aip_uri
    from press_material_description import press_material_description
    from rights_access import ACCESS, RIGHTS, access_label, merged_access, merged_rights

    hdr = {"Accept": "application/ld+json"}
    done = []
    media_id, item_id = row["omeka_media_id"], row["omeka_item_id"]
    if media_id:
        ext = _external_dip_module()
        catalog = api.load_omeka_catalog_config(CONFIG_ROOT)
        dip_storage = str((catalog.get("external_dip") or {}).get("dip_storage") or "wasabi-s3")
        ext.patch_media_external_dip(
            http, base, creds, int(media_id), s3_uri=new_uri, package_bytes=int(row["total_bytes"] or 0),
            sha256="", package_storage_prefix=new_prefix, dip_storage=dip_storage, api=api.OmekaItemApi,
        )
        done.append("media location")
    if not item_id:
        return done
    url = api.api_url(base, f"items/{item_id}", creds)
    item = http.get(url, headers=hdr, timeout=120).json()

    def pid(term: str) -> int:
        return api.resolve_property_id(http, base, creds, term)

    updates = {
        "dcterms:description": [api.literal_value(pid("dcterms:description"), press_material_description(
            str(row.get("omeka_title") or item.get("o:title") or ""), row.get("inventory_json")))],
        RIGHTS: merged_rights(item, None, pid(RIGHTS)),
        ACCESS: merged_access(item, access_label(PRESS_KIND), pid(ACCESS), force=True),
    }
    for term in ("bibo:uri", "dcterms:relation"):
        if item.get(term):
            updates[term] = without_storage_url(item.get(term), old_bucket, old_prefix)
    api.patch_item_rdf_values(http, base, creds, int(item_id), updates, item_body=item)
    done.append("item values")
    # Whole item back with only the o: fields changed, as omeka_catalog_common.apply_item_item_sets does.
    body = {k: v for k, v in http.get(url, headers=hdr, timeout=120).json().items() if not k.startswith("@")}
    body.update({"o:item_set": [{"o:id": press_item_set_id}], "o:resource_template": None,
                 "o:resource_class": None})
    r = http.put(url, headers={**hdr, "Content-Type": "application/json"}, timeout=120, json=body)
    if not r.ok:
        raise RuntimeError(f"PUT item {item_id} item set failed ({r.status_code}): {r.text[:300]}")
    done.append("item set")
    if apply_item_aip_uri(http, base, creds, row["game_key"], int(item_id), ingest_cfg=ingest_cfg,
                          config_root=CONFIG_ROOT, api=api.OmekaItemApi):
        done.append("staff s3 uri")
    after = http.get(url, headers=hdr, timeout=120).json()
    if contains(after, f"{old_bucket}/{old_prefix}/"):
        raise RuntimeError("Omeka item still mentions the old storage location")
    if not contains(after.get("dcterms:relation"), new_uri.rstrip("/")):
        raise RuntimeError("Omeka item has no staff URI for the new location")
    return done


def _external_dip_module():
    import importlib.util

    path = REPO_ROOT / "scripts" / "apply-external-dip-omeka.py"
    spec = importlib.util.spec_from_file_location("apply_external_dip_omeka", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--game-key", required=True)
    ap.add_argument("--execute", action="store_true", help="Copy, rewrite tag files, update ledger and Omeka")
    ap.add_argument("--delete-source", action="store_true",
                    help="After a successful --execute run: re-verify the new copy, then delete the old one")
    args = ap.parse_args()

    from omeka_key_redaction import install_omeka_key_redaction

    install_omeka_key_redaction()
    import psycopg
    import requests

    from omeka_catalog_common import load_register_dip_omeka_api
    from package_lock import ledger_lock
    from upload_bag_wasabi import load_wasabi_settings, make_s3_client
    from yaml_config import load_yaml

    ingest_path = CONFIG_ROOT / "preservation" / "ingest.yaml"
    ingest_cfg = load_yaml(ingest_path)
    wasabi_cfg, _ = load_wasabi_settings(ingest_path)
    s3 = make_s3_client(wasabi_cfg, load_yaml(CONFIG_ROOT / str(wasabi_cfg["credentials_file"]).removeprefix("config/")))
    buckets = wasabi_cfg["buckets"]
    db = load_yaml(Path(ingest_cfg["database"]["config_file"]))["postgres"]

    def connect():
        return psycopg.connect(host=db["host"], port=int(db.get("port", 5432)), dbname=db["database"],
                               user=db["user"], password=db["password"])

    with connect() as conn:
        cur = conn.execute(
            "SELECT game_key, ingest_kind, dump_class, status, package_storage_prefix, sort_letter, "
            "omeka_item_id, omeka_media_id, total_bytes, inventory_json FROM game_ingest WHERE game_key = %s",
            (args.game_key,),
        )
        rec = cur.fetchone()
        if not rec:
            raise SystemExit(f"no ledger row for {args.game_key}")
        row = dict(zip([d.name for d in cur.description], rec))

    new_prefix = press_prefix(row["game_key"], row["sort_letter"] or "")
    new_bucket = buckets["press_material"]
    old_bucket = buckets["dumps"]
    old_prefix = f"dumps/Others/{row['sort_letter']}/{row['game_key']}"
    new_uri, old_uri = s3_uri(new_bucket, new_prefix), s3_uri(old_bucket, old_prefix)
    already = row["ingest_kind"] == PRESS_KIND and row["package_storage_prefix"] == new_prefix
    if not already and not (row["ingest_kind"] == "dump" and row["dump_class"] == "other"
                            and row["status"] == "complete" and row["package_storage_prefix"] == old_prefix):
        raise SystemExit(f"{args.game_key}: not a complete 'other' dump at {old_prefix} "
                         f"(ingest_kind={row['ingest_kind']}, dump_class={row['dump_class']}, "
                         f"status={row['status']}, prefix={row['package_storage_prefix']})")

    plan = {"game_key": row["game_key"], "from": old_uri, "to": new_uri, "omeka_item_id": row["omeka_item_id"],
            "omeka_media_id": row["omeka_media_id"], "ledger_already_press": already,
            "objects_at_source": len(list_objects(s3, old_bucket, old_prefix)),
            "objects_at_target": len(list_objects(s3, new_bucket, new_prefix))}
    print(json.dumps({"dry_run": not args.execute, **plan}, indent=2))
    if not args.execute:
        return

    with ledger_lock(row["game_key"], ingest_path):
        if args.delete_source:
            if not already:
                raise SystemExit("the ledger doesn't point at the press copy yet; run --execute first")
            problems = verify_bag(s3, new_bucket, new_prefix)
            if problems:
                raise SystemExit("new copy fails verification; not deleting: " + "; ".join(problems[:5]))
            src = list_objects(s3, old_bucket, old_prefix)
            for rel in src:
                s3.delete_object(Bucket=old_bucket, Key=f"{old_prefix}/{rel}")
            left = list_objects(s3, old_bucket, old_prefix)
            if left:
                raise SystemExit(f"{len(left)} objects still at the old prefix")
            print(json.dumps({"deleted": len(src), "from": old_uri}))
            return

        log = []
        if not already:
            copied = copy_package(s3, old_bucket, old_prefix, new_bucket, new_prefix)
            log.append(f"copied {copied} objects")
        problems = verify_bag(s3, new_bucket, new_prefix)
        if problems and not already:
            # Tag files are rewritten after this check; before that the copy must match the source bag.
            raise SystemExit("copy fails verification: " + "; ".join(problems[:5]))
        written = rewrite_tag_files(s3, new_bucket, new_prefix, game_key=row["game_key"], old_uri=old_uri,
                                    new_uri=new_uri)
        if written:
            log.append("tag files: " + ", ".join(written))
        problems = verify_bag(s3, new_bucket, new_prefix)
        if problems:
            raise SystemExit("bag at the new location fails verification: " + "; ".join(problems[:5]))
        log.append("bag verified")

        if not already:
            with connect() as conn:
                n = conn.execute(
                    "UPDATE game_ingest SET ingest_kind = %s, package_storage_prefix = %s, aip_wasabi_prefix = %s, "
                    "dump_class = NULL, dump_system = NULL, dump_category = NULL, updated_at = NOW() "
                    "WHERE game_key = %s AND package_storage_prefix = %s",
                    (PRESS_KIND, new_prefix, new_uri, row["game_key"], old_prefix),
                ).rowcount
            if n != 1:
                raise SystemExit(f"ledger update touched {n} rows; expected 1")
            log.append("ledger updated")

        api = load_register_dip_omeka_api()
        ocfg = load_yaml(CONFIG_ROOT / "omeka-catalog.yaml")
        api_cfg = ocfg["api"]
        creds = load_yaml(CONFIG_ROOT / str(api_cfg["credentials_file"]).removeprefix("config/"))
        press_set = int(((ocfg.get("dump_catalog") or {}).get("press_kit") or {}).get("item_set_id"))
        row["omeka_title"] = None
        log += update_omeka(api, requests.Session(), api_cfg["base_url"], creds, row, old_bucket=old_bucket,
                            old_prefix=old_prefix, new_prefix=new_prefix, new_uri=new_uri,
                            ingest_cfg=ingest_cfg, press_item_set_id=press_set)
    print(json.dumps({"game_key": row["game_key"], "done": log,
                      "next": "check the item page, then re-run with --execute --delete-source"}, indent=2))


if __name__ == "__main__":
    main()
