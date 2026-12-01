# Storage and retention

This page lists where each copy of an archived package lives, which copies are permanent, how
often each copy is checked, and when jobs delete local working copies.

## Copies

| Copy | Location | Role | Kept |
|------|----------|------|------|
| Preservation copy (AIP) | Wasabi (`hitsave-dumps`, press/analog buckets), unpacked BagIt | The permanent archive | Permanently |
| Second copy | S3 Glacier Deep Archive, bucket `hitsave-backup-glacier` (AWS us-east-2), copied nightly from Wasabi ([glacier-copy.md](glacier-copy.md)) | Disaster recovery | Permanently; replaced and deleted file versions for 365 days |
| Warm copy | Google Drive shared drives, through restic | Quick repairs | Planned, not set up yet |
| Press-material originals | `/tank2/press-material/<game>/` | Source material | For now; not a preservation copy |
| Contributor originals | `processed/{lane}/` in Wasabi `hitsave-incoming` and on the shared Drive (moved there automatically once the ledger says complete) | Source uploads after ingest | Kept; no automatic deletion |
| Intake SIP | `<HOST_INTAKE>/ready/<slug>/` on `/tank` | Temporary working copy | Until pruned |
| Local bag | `<HOST_OUTPUT>/bag/...` on `/tank` | Temporary working copy | Until pruned |

Local copies on `/tank` are scratch space, not a backup. You may correct files there as a step
toward uploading to Wasabi. Never treat them as a second copy, and never "refresh" them from
Wasabi just to fix drift: Wasabi is authoritative, and the local copy is deleted soon anyway.
Backups go from Wasabi to a third party, never from `/tank`.

## Fixity schedule (Wasabi copy)

`scripts/wasabi-fixity-check.py`, scheduled as `f/hitsave/wasabi_fixity_check` (daily 03:00 UTC),
streams every object of a package back from Wasabi. It verifies each SHA-256 against the bag
manifests and the ingest-time ledger inventory, and records the result as a `fixity_run` row
(`wasabi: …`). For a dump with a disc-contents bag, the same run also checks that bag against the
file list in the bag's own `metadata/inventory.json`, and records both bags in one row.

- The job checks every package at most once per 90 days (`min_interval_days: 90`), up to 300
  packages / 150 GB per night, least recently checked first. A full pass takes about 9 nights.
  After that, nothing is due, and the nightly run exits in seconds until packages come due again.
- A package that was never checked is always due, so the job checks a new package on the first
  night after ingest.
- After any storage migration, run a full pass (`min_interval_days: 0`). Verify the third-party
  backup copy when it is transferred.

Why 90 days (decided 2026-11-02): APTrust checked its S3 and Wasabi copies every 90 days (its
2025 policy moved hot copies to 180). The DPC suggests about six months for disk storage. The
NDSA gives monthly, quarterly or yearly as examples, and lists provider integrity checks and
redundant copies as reasons to check less often. Wasabi runs its own replication and integrity
checks, and the archive also verifies its copy at ingest and again before it prunes local copies.

## Fixity schedule (Glacier copy)

The nightly copy job checks every file's SHA-256 against its bag manifest while it uploads the
file, and records a `fixity_run` row (`glacier-copy: …`) for each package it copies. Once a month,
`scripts/glacier-copy-check.py` (`f/hitsave/glacier_copy_check`, 07:00 UTC on the 1st) asks AWS
for the size and SHA-256 of every file in every up-to-date copy, without restoring anything,
and records a `fixity_run` row (`glacier: …`). See [glacier-copy.md](glacier-copy.md).

## Pruning local working copies

`scripts/prune-local-working-copies.py`, scheduled in Windmill as
`f/hitsave/prune_local_working_copies` (daily 04:30 UTC), deletes local copies only after it
proves that the Wasabi copy equals the ingest-time bytes. It doesn't download the payload. A
package qualifies only when all of these hold:

1. Its ledger status is `complete`, and it was uploaded at least `min_age_days` ago (default
   14). The delay leaves time for manual follow-up steps that read local files (DVD menu
   previews, rescans, catalog fixes).
2. Every file in the ledger's ingest-time inventory, hashed locally, still matches its SHA-256.
3. Every Wasabi object's size and S3 ETag match the local file (`HEAD` only). With step 2,
   this proves that Wasabi equals the ingested bytes.
4. The Wasabi payload manifest lists exactly the inventory, each Wasabi tag file matches the
   Wasabi tagmanifest, and there are no stray payload objects.
5. The latest Wasabi-side fixity run (`wasabi-fixity-check.py`), if any, didn't fail.
6. Every local payload file is in the inventory. Anything else was never preserved, so the job
   refuses the package rather than lose that file.

On success, the job deletes the local bag directory and the payload in `ready/<slug>/`. It keeps
`hitsave-submission.yaml` and `game.ingest.yaml` and writes `PRUNED.txt`. The slug-collision
guard (`scripts/remote-intake/ready_source.py`) reads that handoff manifest; without it, a new
package with the same slug would be skipped as "already preserved". The job never touches
originals under `/data/press-material`, or quarantined and failed packages.

Each checked package gets a `fixity_run` row with detail `wasabi-etag: …`. If any package fails
verification, the job keeps that package's local copy and exits non-zero.

### Stale local copies

A local copy can be older than the package on Wasabi, because scans were added to the bag after
ingest or the payload folder was renamed. Then the only problems are inventory files missing
locally, or local files that are older copies of preserved content: the same bytes under an old
path, or, in early bags, the handoff files whose current version `ready/` keeps. Nothing local
would be lost, but the job can't prove the copy equal either. It records such a package once with
outcome `stale`, keeps its local copy, doesn't count it as a failure, and skips it on later
nights until the package is uploaded again (`--game-key` still checks it). When you need the
space, delete a stale local copy by hand: Wasabi and Glacier hold the current package.

### Deleting since 2026-11-02

The schedule runs with `execute: "true"`. It was turned on after the first scheduled dry run
verified all 50 candidates (199.9 GB). Set `execute` to `"false"` for a read-only report of what
would be deleted. The script itself is a dry run unless you pass `--execute`. The job holds the
shared remote-intake lock, so intake sweeps skip while it runs.

To check one package by hand (dry run), run this from the hitsave-archiver checkout. Add
`--min-age-days 0` to check a package uploaded less than 14 days ago.

```bash
GAME_KEY=psworld-volume-84-01a1b692-bc46-777c-a3ef-b370cc5a8304
source ../hitsave-archiver-config/host.env && \
docker compose run --rm -T --no-deps -v "$PWD/scripts:/app/scripts:ro" \
  -v "$HOST_INTAKE/ready:/data/intake-ready:ro" \
  --entrypoint python ingest-worker -u /app/scripts/prune-local-working-copies.py \
  --game-key "${GAME_KEY?}"
```

### After pruning

Scripts that need the local payload refuse a pruned package and don't fall back to Wasabi:
`rescan-virus-unscanned.py`, `apply_dvd_menu_bag_previews.py`, `fixity-check.py` (local bag),
and `dvd-menu-preview` (reads ISOs from `ready/`). To rework a pruned package, download it from
Wasabi first. A pruned `ready/` can't be re-ingested: re-stage the package from the original
source.
