# Windmill ops (hitsave-archiver)

Self-hosted [Windmill](https://www.windmill.dev/) runs, schedules and logs the preservation jobs.
Each job is a bash script in git (`windmill_ops/wmill/f/hitsave/`). The scripts call existing
archiver scripts through `archiver_compose`, using the host path `ARCHIVER_HOST_PATH`, not the
container path `/archiver`.

## Schedules

| Schedule | When (UTC) | What it does |
|---|---|---|
| `remote_intake_sweep` | Every 30 min | Wasabi incoming, then Google Drive: stage, verify checksums, ingest, register in Omeka. Holds the remote-intake lock. |
| `ledger_backup` | 02:30 | `pg_dump` of the ledger into `HOST_LEDGER_BACKUPS`, checked with `pg_restore --list`; keeps the newest 30. |
| `wasabi_fixity_check` | 03:00 | Re-reads packages from Wasabi and verifies every SHA-256. Each package at most every 90 days, up to 300 packages / 150 GB a night ([storage-retention.md](../docs/storage-retention.md#fixity-schedule-wasabi-copy)). |
| `prune_local_working_copies` | 04:30 | Deletes local bags and `ready/` payloads proven identical on Wasabi (`execute: true`). Holds the remote-intake lock. |
| `retry_catalog_registration` | 05:00, 17:00 | Reruns Omeka registration for bagged packages whose registration failed, up to 50 a run; fails while a package needs a person ([catalog-registration-retry.md](../docs/catalog-registration-retry.md)). |
| `sync_catalog_snapshots` | 05:30 | Adds a dated copy of the catalog record to each bag whose Omeka record changed (`metadata/catalog/`); unchanged bags are only read ([preservation-packaging-standard.md](../docs/preservation-packaging-standard.md#catalog-record-copies)). |
| `glacier_copy` | 06:15 | Copies new and changed packages from Wasabi to S3 Glacier Deep Archive, checking every SHA-256 on the way; up to 2,000 packages / 200 GB a night ([glacier-copy.md](../docs/glacier-copy.md)). Until the backlog is gone, each run also copies the next packages that have no copy yet. |
| `glacier_copy_omeka` | 07:30 | Copies Omeka originals and assets from the Wasabi bucket `omeka` to Glacier Deep Archive, checking each original against Omeka's SHA-256; up to 5,000 files / 200 GB a run ([glacier-copy.md](../docs/glacier-copy.md#omeka-media)). Copying since 2026-12-06; until the backlog is gone, each run copies the next 5,000 files. |
| `glacier_copy_check` | 07:00 on the 1st | Checks every file of the Glacier copy against Wasabi's manifests with HEAD requests, without restores ([glacier-copy.md](../docs/glacier-copy.md)). |
| `glacier_restore_worker` | Every 15 min | Moves each restore request from the ledger one step forward: checks Wasabi, restores only missing and corrupted files from Glacier, and writes them back after an admin approves ([restore-from-glacier.md](../docs/restore-from-glacier.md#restore-from-the-ledger)). |
| `publish_damaged_files_page` | Every 3 h at :15 | Rebuilds the public "Damaged files" page from the ledger ([damaged-files.md](../docs/damaged-files.md)). |
| `discord_digest` | 09:00, 12:00, 15:00, 18:00, 21:00 Pacific (not UTC) | Posts newly published items to the Discord changelog channel, up to 40 a run ([discord-digest.md](../docs/discord-digest.md)). |

Each schedule is defined in `wmill/f/hitsave/<name>.schedule.yaml`, next to its script. The
times keep the daily jobs from overlapping and put them in a useful order:

- The ledger backup runs before the fixity check, and the prune and catalog copies run after it.
- The registration retry runs before the catalog copies, so a package it registers gets its
  catalog record copied the same morning.
- The Glacier copy runs after the catalog copies, so it copies bags with their newest catalog
  record.

The prune started deleting local copies only after its first scheduled dry run, on 2026-11-02,
verified 50 of 50 packages. For a read-only report, set `execute` to `'false'` in its schedule.

## Scripts (`f/hitsave/`)

| Script | Role |
|---|---|
| `remote_intake_sweep` | Scheduled sweep (above) |
| `ledger_backup` | Scheduled ledger dump (above) |
| `wasabi_fixity_check` | Scheduled Wasabi fixity (above). Run with `max_packages: 0` to only count what's due. |
| `prune_local_working_copies` | Scheduled prune (above). Set `execute: 'false'` for a read-only report. |
| `glacier_copy` | Scheduled Glacier copy (above). Set `execute: 'false'` to only list what's due. |
| `glacier_copy_omeka` | Omeka media copy (above). Set `execute: 'false'` to only list what's due. |
| `glacier_copy_check` | Monthly Glacier check (above). Set `record: 'false'` to only report. |
| `glacier_restore_worker` | Restore requests from the ledger (above). Takes no arguments. |
| `discord_digest` | Discord digest (above). Set `execute: 'false'` to only list what would be posted. |
| `retry_catalog_registration` | Registration retry (above). Set `execute: 'false'` to only list what's due. |
| `correct_catalog_item` | Catalog correction. The ledger's `/correct` submits this job. |
| `quarantine_catalog_item` | Manual quarantine (`scripts/curation-quarantine-omeka.py`). The ledger's `/quarantine` offers the same form. |
| `release_quarantined_package` | Releases a package from quarantine (`scripts/release_quarantined_package.py --execute`): new private package media for the bag, ledger row back to `complete`. The ledger's **Release from quarantine** submits this job. |
| `move_package_to_item` | Moves a package to another Omeka item (`scripts/move_package_to_item.py --execute`). The ledger's `/move` submits this job; JSON backups go to `$HOST_OUTPUT/omeka-register/package-moves/`. |
| `batch_resume_omeka` | `run-batch-resume-omeka.sh` (long; manual) |

Windmill passes a bash script its arguments by position, in schema order (`x="$1"`). The worker
runs with `FAVOR_UNSHARE_PID: "false"`, because PID-namespace mode drops bash arguments.

## Set up Windmill on a host

Both env files live in the private config repo, under `hitsave-archiver-config/windmill/`:

- `.env`: compose variables (Windmill DB password, `WMILL_TOKEN`, host paths)
- `worker-paths.env`: host paths for jobs; compose mounts it from there

Start the preservation stack first, because Windmill joins its `hitsave-preservation_default`
network. On a new host without `windmill/` yet, `./scripts/windmill-ops-up.sh` creates both files
from the examples.

Compose only loads `.env` from its own folder, so link it in. Run this from the hitsave-archiver
checkout:

```bash
PRIVATE=../hitsave-archiver-config
ln -s "$(cd "$PRIVATE" && pwd)/windmill/.env" windmill_ops/docker/.env
```

Edit `$PRIVATE/windmill/.env` and `worker-paths.env`: set `ARCHIVER_HOST_PATH`,
`HITSAVE_PRIVATE_CONFIG_HOST`, `HITSAVE_INTAKE_HOST` and `WMILL_TOKEN`. Then create the folder for
job logs and the intake lock, and start Windmill:

```bash
mkdir -p .generated/windmill && chmod 1777 .generated/windmill && \
  cd windmill_ops/docker && docker compose up -d
```

After you change a path variable, recreate only the worker:
`docker compose up -d --no-deps windmill_worker`.

### Paths seen from jobs

Set `HITSAVE_PRIVATE_CONFIG_HOST` in `worker-paths.env` to the same path as in `.env`. The worker
mounts `<private>/intake` at that same host path, so remote intake finds its config there. Never
set `HITSAVE_PRIVATE_CONFIG=/config/private` on the worker: the host Docker daemon would create
bogus `/config/private/...` paths.

## Deploy script changes

Windmill keeps its own copy of every script and schedule. After a merge into `main`, the deploy
container on saturn makes Windmill match `windmill_ops/wmill/`: it pushes changed scripts and
schedules, and deletes any under `f/` that git no longer has. See
[deploy-on-merge.md](../docs/deploy-on-merge.md).

The files use the layout and formatting that `wmill sync pull` writes, so a deploy pushes only
what changed. Keep it that way: write a new schedule as `f/hitsave/<name>.schedule.yaml`, and put
explanations in this README, because Windmill doesn't keep YAML comments.

To see what a deploy would change, run `./scripts/windmill-sync-push.sh --dry-run` from the
checkout on saturn. To check a cron expression without deploying it, send
`POST :8089/api/schedules/preview` with a body of `{"schedule", "timezone"}`.

## Where the config lives

- Public paths and URLs: `config/windmill-ops.yaml`, `windmill_ops/docker/.env.example`, `worker-paths.env.example`.
- Secrets and host paths: `hitsave-archiver-config` (`windmill/`, `secrets/`, `intake/`).

Automation that isn't part of the archiver belongs in other repos or Windmill folders, not under
`f/hitsave/`.
