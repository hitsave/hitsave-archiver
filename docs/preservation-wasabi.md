# Wasabi storage (BagIt unpacked)

Press and dump ingest upload unpacked RFC 8493 BagIt trees to Wasabi, one bucket per ingest kind. The keys inside each bucket are the same as before buckets were split by kind.

| Ingest kind | Script | Bucket (config) | S3 key layout |
|-------------|--------|-----------------|---------------|
| `press_material` | `upload-bag-wasabi.py` | `wasabi.buckets.press_material` | `press-material/{sort_letter}/{package_id}/` |
| `dump` | `upload-bag-wasabi.py` | `wasabi.buckets.dumps` | prefix from `ingest-kinds.yaml` dump layout |
| `other` | `upload-bag-wasabi.py` | `wasabi.buckets.other` | `other/{sort_letter}/{package_id}/` |
| `analog` | `upload-bag-wasabi.py` | `wasabi.buckets.analog` | `analog/{relative_sip_path}/` (folder tree under `paths.analog_material_root`, e.g. `VHS/USA/promotional/Nintendo/The Invasion of Nintendo`) |

Omeka reads press packages through the S3 API; see [dip-wasabi-s3.md](./dip-wasabi-s3.md). Point Omeka's `dip-s3.config.php` at the `press_material` bucket.

## Set up Wasabi for ingest

1. Create one or two Wasabi buckets in the region set in `config/preservation/ingest.yaml` (default `us-east-2`).
2. Store the credentials in the private config repo (`secrets/wasabi-credentials.yaml`).
3. In `ingest.yaml`, set `wasabi.enabled: true` and a `wasabi.buckets` entry for every ingest kind you use (`press_material`, `dumps`, `other`, …). There is no fallback bucket.
4. Apply ledger migrations if needed: `bash scripts/apply-ledger-migrations.sh`.
5. Rebuild the workers: `docker compose build ingest-worker`.

## What a full ingest does

With `wasabi.enabled: true`, `ingest-folder.py` runs ClamAV, builds the bag, syncs it to Wasabi, and marks the ledger row `complete` with `package_storage_prefix` and `inventory_json`.

`upload_bag_wasabi.py` uploads large objects with S3 multipart upload. Its part size is fixed, so the expected ETag is predictable. With `verify_upload: true`, it sends a HEAD request for every object and compares the size and S3 ETag with the local file's MD5 or multipart MD5. It also re-downloads objects up to 256 MiB and checks their SHA-256.

Omeka registration is a separate step (`register-dip-omeka-api.py` / `apply_dump_catalog_omeka.py`); remote intake runs it automatically. New items start private.

After upload, Wasabi holds the permanent copy. The Wasabi fixity job re-reads every package at most every 90 days, and local copies are pruned once verified; see [storage-retention.md](./storage-retention.md).
