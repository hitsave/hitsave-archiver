# Portable submissions (zip intake)

Archivists without access to `/tank2/press-material` can deliver games, press kits or other
digital material as a zip file. An operator copies the zip onto the preservation host, and the
stack unpacks it and runs the same BagIt ingest as on-site press material: ClamAV →
`build-bagit-package.py` → Wasabi (when enabled) → optional Moby enrich → Omeka catalog
registration.

This page covers how to prepare a zip, how the operator ingests it, and the security checks every
zip passes. Policy and limits live in
[`config/preservation/submissions.yaml`](../config/preservation/submissions.yaml).

## Prepare a zip

Put one game in each zip, in one of two layouts:

- one top-level folder named for the game, such as `Topatoi.zip` containing `Topatoi/*.jpg`;
- loose files inside a zip whose filename is the game name.

Today the stack unwraps a single top-level folder, and it ingests loose files at the zip root
as they are. A layout it can't recognise, such as `bob.zip` holding only an `.exe`, should go to
quarantine in future. The full planned rules are in
[submission-zip-layout-standard.md](./submission-zip-layout-standard.md).

Send only images, documents, video and audio whose extensions are on the allowlist in
`submissions.yaml`. The stack rejects executables (`.exe`, `.html`, `.sh`, …), files without an
extension, and archives nested inside the zip. See [Extension allowlist](#extension-allowlist).

### Add an optional manifest

To set the catalog title and ingest kind, include
[`examples/hitsave-submission.yaml`](../examples/hitsave-submission.yaml) at the zip root, or
inside a single top-level folder:

```yaml
ingest_kind: press_material
omeka_item_title: "My Game — press and marketing materials"
material_type: press
submitter: archivist@example.org
donor: Anthony Perkins   # optional: who donated the physical item (a list works too)
```

Registration adds each `donor` name to the catalog record's **Donated by** field (Omeka
`dcterms:provenance`) and keeps any donors already there. Write each name without commas: the
archive treats a comma as the start of the next name. Drive and Wasabi uploads use the same key;
see [Credit the person who donated the item](archivist-guide.md#credit-the-person-who-donated-the-item).
`submitter` is the person who sent the files, who isn't always the donor.

Ingest assigns the ledger `game_key` (`package_id`), so don't set it in the zip manifest.

A manifest file must be 64 KiB or smaller (`limits.max_manifest_bytes`). The stack parses it with
`yaml.safe_load` only, so it can't hold executable content.

If the zip contains one top-level folder and no loose files, that folder becomes
`source_game_folder`, the same as unpacking a game directory tree.

## Ingest a zip (operators)

1. The archivist sends `materials.zip` (SFTP, shared drive, etc.).
2. The operator copies it to `/tank/hitsave-archiver/submissions/incoming/`.
3. The operator runs:

   ```bash
   cd /path/to/hitsave-archiver
   ./scripts/ingest-submission-incoming.sh materials.zip
   ```

   The same step, invoked by hand:

   ```bash
   docker compose run --rm --entrypoint python ingest-worker \
     /app/scripts/ingest-submission.py /data/submissions/incoming/materials.zip
   ```

   To override the title:

   ```bash
   docker compose run --rm --entrypoint python ingest-worker \
     /app/scripts/ingest-submission.py /data/submissions/incoming/materials.zip \
     --title "My Game — press materials"
   ```

   To unpack only, without ingesting yet:

   ```bash
   docker compose run --rm --entrypoint python ingest-worker \
     /app/scripts/ingest-submission.py /data/submissions/incoming/materials.zip --skip-ingest
   ```

4. After ingest completes, the operator registers the Omeka DIP catalog record with
   `register-dip-omeka-api.py` or `register-manifest-dips-omeka.sh` and the ledger `game_key`.

### Host layout

Create these folders once on the preservation host:

```bash
sudo mkdir -p /tank/hitsave-archiver/submissions/{incoming,workspace,processed,failed}
sudo chown -R "$USER:$USER" /tank/hitsave-archiver/submissions
```

| Container path | Role |
|----------------|------|
| `/data/submissions/incoming` | Drop zone for `.zip` files |
| `/data/submissions/workspace` | Extract + scratch (per zip) |
| `/data/submissions/processed` | Successful zips moved here |
| `/data/submissions/failed` | Failed zips + `workspace/.../error.txt` |

The stack writes game YAML for the worker under `/output/submissions/game-configs/` (host:
`/tank/hitsave-archiver/output/submissions/game-configs/`).

### Operational checklist

- [ ] Known submitter / ticket reference in manifest `submitter` / `notes`
- [ ] Ingest on the preservation host only (`ingest-submission-incoming.sh`)
- [ ] Inspect `failed/` and ledger `status = failed`
- [ ] Keep ClamAV image and virus definitions current
- [ ] Tighten `limits.*` for external partners if needed

## Security model

A submission is untrusted input until ingest completes. The controls below are layered, and none
of them replaces vetting who may send zips and reviewing `failed/` alerts.

### Trust and placement

- Only operators copy zips onto the preservation host; archivists get no shell and no
  press-material paths.
- Extracted data stays under `/data/submissions/workspace` (ClamAV mounts this read-only for
  scanning).
- Press material stays read-only on the worker; submissions never write into
  `/data/press-material`.

### Zip structure and zip bombs

| Control | Config key | Behavior |
|---------|------------|----------|
| Max zip size | `limits.max_zip_bytes` | Reject before open |
| Declared uncompressed total | `limits.max_uncompressed_bytes` | Sum of central-directory `file_size` |
| **Actual bytes written** | `limits.max_extracted_bytes` | Streamed extract; catches lying metadata |
| Max files in archive | `limits.max_archive_members` | Member count cap |
| Max path length | `limits.max_path_length` | Path normalization |
| Per-member size | `limits.max_member_bytes` | Declared size + streamed write cap |
| Zip slip | (code) | Resolved path must stay under extract root |
| Symlinks in zip | (code) | Unix symlink entries rejected |
| Special file types | (code) | Non-file/non-dir Unix modes rejected |
| Symlinks on disk | (code) | Walk after extract rejects symlinks |
| Nested archives | `security.reject_nested_archives` | Blocks `.zip`, `.7z`, `.rar`, `.tar.*`, etc. inside the submission |

Implementation: [`scripts/submission_common.py`](../scripts/submission_common.py).

### Extension allowlist

After extract, every file under the source tree must match `security.allowed_extensions` in
`submissions.yaml` (images, office docs, AV, etc.). The stack rejects extensionless files and
executables (`.exe`, `.html`, `.sh`, …). Set `allowed_extensions: []` in config to disable the
allowlist (not recommended for external submitters).

### Malware scanning (ClamAV)

1. `scan_file` scans the `.zip` before extract, with `ScanArchive yes` in
   [`config/clamav/clamd.conf`](../config/clamav/clamd.conf) so that it inspects nested archive
   bytes inside the zip.
2. `scan_sip_tree` in [`ingest-folder.py`](../scripts/ingest-folder.py) scans every extracted
   file before the BagIt build.

On success, ingest writes a PREMIS 3 virus-check event at `metadata/premis/virus-check-event.xml`
(linked to `package_id` / `package_uuid` in `submission.json`) and refreshes the BagIt manifests
before the Wasabi upload. ClamAV scans every byte of every file, whatever its size
([`scripts/clamav_full_scan.py`](../scripts/clamav_full_scan.py) scans files over ClamAV's ~2 GiB
object cap as disc-image members or overlapping raw chunks). The event says `success` only when
all bytes were scanned and nothing was found. If clamd reports a limit (`AlertExceedsMax`), the
event is `partial` and names the file.

The daemon's recursion limits (`MaxRecursion`, `MaxFiles`) match the submission caps, and its size
limits are lifted (see [`config/clamav/README.md`](../config/clamav/README.md)). ClamAV is
signature-based, so zero-days and non-malware abuse can still pass.

After changing `clamd.conf`, recreate the ClamAV container so that it loads the settings:

```bash
docker compose up -d --force-recreate clamav
```

### Packaging caps (second line of defense)

The generated game config takes `max_files` and `max_total_bytes` from
[`config/preservation/ingest.yaml`](../config/preservation/ingest.yaml) `defaults` (see
[config-contract.md](./config-contract.md)), so `build-bagit-package.py` refuses oversized trees
even if something bypassed the zip checks. Override them in `submissions.yaml` `preservation` only
when you need a stricter cap.

### Downstream risk

Ingest never opens files in Omeka or a browser. After Omeka DIP catalog registration, staff and
public viewers sit behind a separate trust boundary: treat new submissions like any other
untrusted user content until someone reviews them.

### Regression tests

Curated samples (EICAR, Snyk/HEXAQA zip-slip, synthetic allowlist and bomb cases) live under
[`fixtures/submissions-security/`](../fixtures/submissions-security/README.md). Run:

```bash
./scripts/test-submission-security-fixtures.sh
```

To re-download the upstream zips and regenerate the synthetic ones, follow that README.

## Future work

- An HTTP upload UI, or an SFTP-only `incoming` watch (same script, triggered by cron or inotify).
- Ledger columns for `submitter` / `material_type` (today the stack stores them in the generated
  game YAML `submission` block).
