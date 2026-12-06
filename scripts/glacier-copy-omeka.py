#!/usr/bin/env python3
"""Copy Omeka's original files and assets from the Wasabi bucket `omeka` to S3 Glacier Deep Archive.

See docs/glacier-copy.md, "Omeka media". Omeka's API, not a bucket listing, says which files
exist: every media with an original gives `original/<o:filename>` with its size and SHA-256,
and every asset gives `asset/<o:filename>`. Thumbnails (large/, medium/, square/) are not copied:
Omeka rebuilds them from the originals.

A file is due when the copy has no object at `omeka/<path>`, or when the object's size differs
from Omeka's. Omeka never rewrites a stored file in place (a replaced file gets a new name), so
a matching size means the copy is current. --verify-target also compares each object's sha256
metadata (one HEAD per file).

While a file streams through, its SHA-256 is compared with Omeka's (glacier_copy_core.copy_file);
a damaged original is not uploaded. Assets have no SHA-256 in Omeka; their copy stores the digest
of the bytes read. Nothing is ever deleted from the copy: files that Omeka no longer lists are
only counted.

The Wasabi key may read files in `omeka` without listing the bucket. Wasabi then answers
AccessDenied, not 404, for a missing file, so a source error on one file is reported and the run
goes on. Twenty source errors in a row, or any access error on AWS, stop the run (exit 2).

Report-only unless --execute. Exit 1 when any file is damaged, missing or failed.

Usage (ingest-worker; scripts mounted so the image need not contain this file):
    docker compose run --rm -T --no-deps -v "$PWD/scripts:/app/scripts:ro" \\
      --entrypoint python ingest-worker /app/scripts/glacier-copy-omeka.py \\
      [--execute] [--max-files 5000] [--max-gb 200] [--verify-target]
"""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from botocore.exceptions import ClientError  # noqa: E402

from glacier_copy_core import DEFAULT_WORKERS, FatalError, copy_file, is_fatal  # noqa: E402

SOURCE_BUCKET = "omeka"
TARGET_PREFIX = "omeka/"
MAX_SOURCE_ERRORS_IN_A_ROW = 20
REPORT_LINES = 50
PER_PAGE = 100


@dataclass(frozen=True)
class Entry:
    path: str  # key in the omeka bucket, e.g. original/NP-001/IMG_3079.jpg
    size: int | None  # None for assets: Omeka doesn't record it
    sha256: str | None
    label: str  # "media 564" or "asset 1"


def parse_args(argv: list[str]) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--execute", action="store_true", help="Upload (default: report only)")
    ap.add_argument("--max-files", type=int, default=5000)
    ap.add_argument("--max-gb", type=float, default=200.0, help="Stop before reading more than this")
    ap.add_argument("--verify-target", action="store_true",
                    help="Also compare each copied file's sha256 metadata (one HEAD per file)")
    ap.add_argument("--workers", type=int, default=DEFAULT_WORKERS,
                    help="Parts copied at once for one large file (memory: about workers x 64 MB)")
    return ap.parse_args(argv)


def list_copy(dst_s3, bucket: str) -> dict[str, int]:
    """{path under omeka/: size} of the current objects in the copy."""
    out: dict[str, int] = {}
    for page in dst_s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=TARGET_PREFIX):
        for o in page.get("Contents") or []:
            out[str(o["Key"])[len(TARGET_PREFIX):]] = int(o["Size"])
    return out


def is_due(entry: Entry, copy: dict[str, int], dst_s3, bucket: str, verify: bool) -> bool:
    size = copy.get(entry.path)
    if size is None or (entry.size is not None and size != entry.size):
        return True
    if verify and entry.sha256:
        head = dst_s3.head_object(Bucket=bucket, Key=TARGET_PREFIX + entry.path)
        return (head.get("Metadata") or {}).get("sha256") != entry.sha256.lower()
    return False


def run(argv: list[str], *, entries: list[Entry], src_s3, dst_s3, dst_bucket: str) -> dict:
    args = parse_args(argv)
    budget = int(args.max_gb * 1e9)
    try:
        copy = list_copy(dst_s3, dst_bucket)
        due = [e for e in entries if is_due(e, copy, dst_s3, dst_bucket, args.verify_target)]
    except ClientError as e:
        if is_fatal(e):
            raise FatalError(f"stopping: cannot read the copy: {e}") from e
        raise
    known = {e.path for e in entries}
    summary = {
        "files_listed": len(entries),
        "files_due": len(due),
        "gb_due": round(sum(e.size or 0 for e in due) / 1e9, 2),
        "files_copied": 0,
        "damaged": 0,
        "missing": 0,
        "failed": 0,
        "gb_read": 0.0,
        "in_copy_not_in_omeka": sum(1 for p in copy if p not in known),
        "executed": bool(args.execute),
    }
    if not args.execute:
        for e in due[:REPORT_LINES]:
            size = f"{e.size / 1e6:.1f} MB" if e.size is not None else "size unknown"
            print(f"DUE  {e.label}: {e.path} ({size})", flush=True)
        if len(due) > REPORT_LINES:
            print(f"...  and {len(due) - REPORT_LINES} more", flush=True)
        return summary

    spent = 0
    attempted = 0
    source_errors_in_a_row = 0
    for e in due:
        if attempted >= args.max_files:
            break
        if attempted and e.size is not None and spent + e.size > budget:
            continue  # try smaller files that still fit
        attempted += 1
        try:
            size = int(src_s3.head_object(Bucket=SOURCE_BUCKET, Key=e.path)["ContentLength"])
        except ClientError as err:
            source_errors_in_a_row += 1
            summary["missing"] += 1
            print(f"MISSING {e.label}: s3://{SOURCE_BUCKET}/{e.path}: {err}", flush=True)
            if source_errors_in_a_row >= MAX_SOURCE_ERRORS_IN_A_ROW:
                raise FatalError(f"stopping: {source_errors_in_a_row} source files in a row unreadable; "
                                 f"check the Wasabi key's access to {SOURCE_BUCKET}") from err
            continue
        source_errors_in_a_row = 0
        if e.size is not None and size != e.size:
            summary["damaged"] += 1
            print(f"FAIL {e.label}: {e.path} is {size} bytes on Wasabi, Omeka says {e.size}", flush=True)
            continue
        try:
            result = copy_file(src_s3, SOURCE_BUCKET, e.path, dst_s3, dst_bucket, TARGET_PREFIX + e.path,
                               e.sha256, size=size, label=e.path, workers=args.workers)
        except ClientError as err:
            if is_fatal(err):
                raise FatalError(f"stopping: {err}") from err
            summary["failed"] += 1
            print(f"ERROR {e.label}: {e.path}: {err}", flush=True)
            continue
        except Exception as err:  # noqa: BLE001 - one file's surprise must not stop the backlog
            summary["failed"] += 1
            print(f"ERROR {e.label}: {e.path}: {type(err).__name__}: {err}", flush=True)
            continue
        spent += size
        if not result.ok:
            summary["damaged"] += 1
            print(f"FAIL {e.label}: {result.problem.replace('the bag manifest', 'Omeka')}", flush=True)
            continue
        summary["files_copied"] += 1
        print(f"PASS {e.label}: {e.path} ({size / 1e6:.1f} MB)", flush=True)
    summary["gb_read"] = round(spent / 1e9, 2)
    return summary


def omeka_entries(session, base_url: str, creds: dict) -> list[Entry]:
    """Every original (with size and SHA-256) and every asset, from the Omeka API.

    Media with no filename are skipped: the omeka_dip_package ones point at a package, which
    glacier-copy.py copies.
    """
    def pages(resource: str, extra: dict):
        page = 1
        while True:
            params = {"per_page": PER_PAGE, "page": page, "sort_by": "id", "sort_order": "asc",
                      "key_identity": creds["key_identity"], "key_credential": creds["key_credential"], **extra}
            r = session.get(f"{base_url}/{resource}", params=params, timeout=120)
            r.raise_for_status()
            rows = r.json()
            if not rows:
                return
            yield from rows
            page += 1

    out: list[Entry] = []
    for m in pages("media", {"has_original": 1}):
        name = m.get("o:filename")
        if not name:
            continue
        size = m.get("o:size")
        out.append(Entry(f"original/{name}", int(size) if size is not None else None,
                         m.get("o:sha256") or None, f"media {m['o:id']}"))
    for a in pages("assets", {}):
        if a.get("o:filename"):
            out.append(Entry(f"asset/{a['o:filename']}", None, None, f"asset {a['o:id']}"))
    return out


def connect():
    """(Omeka entries, Wasabi client, AWS client, AWS settings) from /config."""
    import requests

    from glacier_copy_core import AWS_CONFIG, INGEST_CONFIG, make_aws_client, make_wasabi_source_client
    from omeka_staff_metadata import load_omeka_catalog_config, require_omeka_api_config
    from upload_bag_wasabi import load_wasabi_settings, resolve_config_path
    from yaml_config import load_yaml

    config_root = INGEST_CONFIG.parent.parent
    api_cfg = require_omeka_api_config(load_omeka_catalog_config(config_root))
    creds = load_yaml(resolve_config_path(api_cfg["credentials_file"], config_root))
    entries = omeka_entries(requests.Session(), api_cfg["base_url"].rstrip("/"), creds)
    wasabi, _ = load_wasabi_settings(INGEST_CONFIG)
    src = make_wasabi_source_client(wasabi, load_yaml(resolve_config_path(str(wasabi["credentials_file"]),
                                                                          config_root)))
    aws = load_yaml(AWS_CONFIG)
    dst = make_aws_client(aws, load_yaml(resolve_config_path(str(aws["credentials_file"]), config_root)))
    return entries, src, dst, aws


def main() -> int:
    from omeka_key_redaction import install_omeka_key_redaction

    install_omeka_key_redaction()
    entries, src, dst, aws = connect()
    try:
        summary = run(sys.argv[1:], entries=entries, src_s3=src, dst_s3=dst, dst_bucket=str(aws["bucket"]))
    except FatalError as e:
        print(f"FATAL {e}", file=sys.stderr, flush=True)
        return 2
    print(json.dumps(summary))
    return 1 if summary["damaged"] or summary["missing"] or summary["failed"] else 0


if __name__ == "__main__":
    sys.exit(main())
