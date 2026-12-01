# OAIS + BagIt preservation (Hit Save)

This page explains how Hit Save packages community press material and dumps. It maps the roles of
ISO 14721 (OAIS) onto RFC 8493 BagIt bags, which are stored on Wasabi and browsed in Omeka S
through OmekaDipViewer and the S3 API.

The normative machine config is in `config/preservation/packaging.yaml`,
`config/preservation/ingest.yaml` and `config/preservation/submission-sources.yaml`.

## 1. How OAIS roles map to Hit Save

| OAIS role | Implementation |
|-----------|----------------|
| SIP | Game folder under press material, or an approved submission archive |
| AIP / DIP | One BagIt bag per package; payload under `data/` |
| Storage | Unpacked bag on Wasabi (`press-material/{sort_letter}/{package_id}/` for press; see [dump-preservation.md](./dump-preservation.md) for dumps) |
| Access | Omeka item + `omeka_dip_package` media; DipViewer reads `metadata/inventory.json` over S3 |
| Fixity | `manifest-sha256.txt` in the bag; verified at upload (size + ETag per object), again before a local copy is pruned, and by `wasabi-fixity-check.py` on the Wasabi copy at most every 90 days ([storage-retention.md](./storage-retention.md)) |
| Integrity scan | ClamAV before packaging; result recorded as PREMIS events under `metadata/premis/` |
| Provenance | PREMIS events under `metadata/premis/` for ingestion, digests, format identification and every later change to the bag ([preservation-packaging-standard.md](./preservation-packaging-standard.md#premis-events)) |

## 2. Press-material submission record

All material under `/data/press-material` (host path set by `HOST_PRESS_MATERIAL`) shares one
donation record in `config/preservation/submission-sources.yaml`:

| Field | Example |
|-------|---------|
| Submission type | Community donation (press material) |
| Submission date | 2020-07-23 |
| Internal source id | `hitsave-submission:press-material-community-2020-07-23` |
| SIP | One game directory = one ingest package |

Ingest copies this provenance into each bag (`bag-info.txt`, `metadata/submission.json`) and into
the Postgres ledger (`submission_source_id`, `sip_fingerprint`, `package_id`).

## 3. Pipeline

```text
/data/press-material/{game}/     →  ClamAV + policy
        │
        ▼
   build-bagit-package.py        →  local bag under /output/bag/…
        │
        ▼
   upload-bag-wasabi.py          →  Wasabi prefix (kind-specific layout)
        │
        ▼
   register-dip-omeka-api.py     →  Omeka item + S3-backed DIP media
```

| Step | Script / component |
|------|---------------------|
| Ingest | `ingest-folder.py` (ingest-worker) |
| Bag build | `build-bagit-package.py` |
| Wasabi | `upload-bag-wasabi.py` |
| Omeka | `register-dip-omeka-api.py` |
| Fixity (Wasabi copy) | `wasabi-fixity-check.py` (Windmill, daily, 90-day interval per package); `fixity-check.py` for a local bag |
| Prune local copy | `prune-local-working-copies.py` (Windmill, daily) |
| Catalog export | `export-preservation-catalog.py` |

## 4. BagIt layout

```text
{bag_root}/
├── bagit.txt
├── bag-info.txt
├── manifest-sha256.txt
├── tagmanifest-sha256.txt          (when tag files are manifested)
├── metadata/
│   ├── submission.json
│   ├── inventory.json
│   ├── premis/                         (one PREMIS event per file: ingestion, digests, format identification, virus check, later changes)
│   └── hitsave/                        (preview-manifest.json, browse images, thumbnails for Omeka)
└── data/                           ← press files (relative paths preserved)
```

- `build-bagit-package.py` validates each bag after the build with `bagit-python` (`bag.validate()`).
- `metadata/inventory.json` lists each file's `path`, `size_bytes`, `sha256` and `mime`. Omeka
  indexes the browseable files from this file on S3.
- Format identification: before the bag is made, Siegfried identifies every payload file against
  PRONOM. Each inventory entry gets a `format` record (`puid`, `name`, `version`, `mime`,
  `basis`). A file PRONOM can't identify has `"puid": null` and Siegfried's warning. The
  inventory's `format_identification` block names the Siegfried version and signature file, and
  `summary.by_format` counts files per PUID. If Siegfried fails, the bag is still built:
  `format_identification.status` is `failed` and `error` says why. The `mime` field still comes
  from the file extension, because the viewer uses it.
- `metadata/submission.json` holds `package_id`, `package_storage_prefix`, `wasabi_key`, the
  submission ids and the ingest timestamps (see the builder output).

## 5. Wasabi keys

Press material keys follow `packaging.yaml` / `ingest.yaml`:

```text
s3://hitsave-press-material/press-material/{sort_letter}/{package_id}/bagit.txt
```

Dumps use the prefixes in [dump-preservation.md](./dump-preservation.md) (`ingest-kinds.yaml`).

The ledger column `package_storage_prefix` holds the prefix that Omeka and DipViewer use. The API
doesn't require a trailing slash; URIs use `s3://bucket/prefix/`.

## 6. Omeka access

Each package has one `omeka_dip_package` media row. The media `data` includes:

- `dip_storage`: `wasabi-s3`
- `package_storage_prefix`: e.g. `press-material/F/my-game-01947c2a-…`
- `dip_wasabi_uri` / `package_wasabi_uri`: `s3://hitsave-press-material/…/` (dumps: `s3://hitsave-dumps/…/`)

Nothing is uploaded into Omeka's file storage. On the test stack, render `dip-s3.config.php` and
use `docker-compose.s3-direct.yml`
([hitsave-omeka-test docs](https://github.com/hitsave/hitsave-omeka-test/blob/main/docs/dip-wasabi-s3-direct.md)).

`omeka_staff_metadata.py` sets the staff preservation URI (`dcterms:relation`) from the ledger
prefix.

## 7. Dumps

Ingest kind `dump` stores unpacked bags under
`dumps/Redump/{System}/{Category}/{sort_letter}/{package_id}/` (No-Intro: `dumps/No-Intro/{System}/…`;
unclassified: `dumps/Others/…`). `apply_dump_catalog_omeka.py` creates metadata-only Omeka
items for them. Details: [dump-preservation.md](./dump-preservation.md).

## 8. Published catalog (Git)

Operations live in Postgres (`game_ingest`). `export-preservation-catalog.py` exports a
preservation catalog as JSON, which can be committed to a private repo for history and analytics.
Each game row may embed a copy of `inventory_json` from the ledger.

Example package fields:

```json
"package": {
  "format": "bagit",
  "wasabi_bucket": "hitsave-press-material",
  "package_storage_prefix": "press-material/T/tekken-7-01947c2a-8b3d-7a1e-b2c4-9d8e1f2a3b4c"
}
```

## 9. Wording for outside readers

> Hit Save follows ISO 14721 (OAIS): we ingest submission packages, store RFC 8493 BagIt archives on Wasabi, and provide access through Omeka. For press material, the archival package and the access package are the same BagIt bag.

You can also cite the BagIt validation tool and date from `bag-info.txt` (`Bag-Software` /
`Bag-Software-Version`).

## 10. References

- [RFC 8493 (BagIt)](https://www.datatracker.ietf.org/doc/html/rfc8493)
- [bagit-python](https://github.com/LibraryOfCongress/bagit-python)
- [dip-wasabi-s3.md](./dip-wasabi-s3.md): Omeka + Wasabi
- [config-contract.md](./config-contract.md)
