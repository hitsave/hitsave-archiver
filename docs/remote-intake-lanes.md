# Remote intake lanes

This page is the one reference for how Hit Save moves contributor material from Google Drive and
Wasabi incoming into long-term preservation: BagIt bags, the preservation Wasabi buckets, the
Postgres ledger and the Omeka catalog. Other docs link here instead of repeating it.

In short: contributors drop each package into one of four lane inboxes. Every 30 minutes, a
Windmill job stages, verifies, ingests and registers each new package, then moves the inbox copy
to `processed/{folder}/`.

## Related repos

| Repo | Role |
|------|------|
| [hitsave-archiver](https://github.com/hitsave/hitsave-archiver) (this repo) | ClamAV, BagIt, preservation Wasabi upload, ledger, Omeka registration |
| [hitsave-intake](https://github.com/hitsave/hitsave-intake) | Drive poll, Wasabi incoming poll, download, fixity, local `ready/` handoff YAML |
| hitsave-archiver-config (private) | Credentials, operator `database.yaml`, lane inventory (IDs/prefixes), optional `wasabi-*-intake.yaml` |

Never commit Drive folder IDs, incoming bucket names tied to contributors, or host paths to the
public repo. Copy [`config/preservation/lane-inventory.template.yaml`](../config/preservation/lane-inventory.template.yaml)
into your private config checkout and fill it in there.

Tracking: GitHub [Phase 0–5 remote intake issues](https://github.com/hitsave/hitsave-archiver/issues?q=is%3Aissue+Remote+intake+lanes).
Archivist steps: [archivist-guide.md](./archivist-guide.md).

## The four inbox lanes

Drive and Wasabi use the same four lanes. The lane decides which checks a package gets and what it
is preserved as
([hitsave-intake `intake/lanes.py`](https://github.com/hitsave/hitsave-intake/blob/main/src/intake/lanes.py)):

- `redump/`: a Redump sidecar is required, and intake verifies the checksums against it. Dump.
- `no-intro/`: `dumpinfo.txt` or a Nintendo Switch `* Submission.xml` is required, and intake
  verifies the checksums against it. Dump.
- `other-dumps/`: no sidecar and no checksum gate. Dump, under `dumps/Others/`.
- `press-material/`: no sidecar and no checksum gate. Press material (`ingest_kind:
  press_material`): bagged at `press-material/{L}/{package_id}` in `hitsave-press-material`,
  matched on MobyGames, registered by `register-dip-omeka-api.py` in the press item set, private.

`other-dumps/` was `others/` until 2026-12-18. Code, config keys, slugs (`others-…`) and the
`others:` block in bag metadata still use the lane id `others`; `other-dumps` is an alias for it.

Only the configured Wasabi prefixes in `hitsave-incoming` are polled. Once the ledger says
`complete`, the sweep moves the package to `processed/{folder}/` on the surface it came from
(Drive: `intake move-to-processed`; Wasabi: `move_wasabi_package_to_processed.py`).

Drive and Wasabi share this layout:

```text
redump/  no-intro/  other-dumps/  press-material/      inboxes (Drive: top of the HitSave shared
                                                         drive; Wasabi: prefixes in hitsave-incoming)
processed/redump/  processed/no-intro/                   finished packages, moved by the sweep
processed/other-dumps/  processed/press-material/
```


The Drive folder ids live in the private `intake/gdrive.yaml` (`gdrive.lanes`,
`gdrive.processed`). The intake service account is Content manager on the shared drive. The Wasabi
lanes are the `source_roots` (with `lane:`) in the private
`preservation/wasabi-redump-intake.yaml`. Older Wasabi prefixes (`F.Wave/`, `GameWaveDVD/`, …)
aren't polled, and the sweep leaves them as they are.

Windmill runs `remote_intake_sweep` every 30 minutes, first for the Wasabi lanes and then for the
Drive lanes. For each package it stages, verifies, ingests, registers in Omeka and moves to
`processed/{folder}/`. New Omeka items start private; staff publish them from the ledger. The
schedules are listed in [windmill_ops/README.md](../windmill_ops/README.md).

## Principles

1. **Two-stage storage.** Contributors drop files on an incoming surface: Drive, or a Wasabi
   bucket used for intake. After archiver ingest, the authoritative copies live in the
   preservation buckets configured in [`config/preservation/ingest.yaml`](../config/preservation/ingest.yaml)
   (`wasabi.buckets.*`). The intake repos never write to the preservation buckets.
2. **Community dump sidecars (Redump, No-Intro, …).** The official game dumps we preserve are
   reported to community-run catalog organizations. Each package includes a sidecar (e.g. Redump
   `submissionInfo.txt` / `!submissionInfo.txt`) with checksums, official title, system/category
   and related metadata. In the `redump/` and `no-intro/` lanes, intake verifies fixity against
   that sidecar before `ready/`. The archiver then classifies the SIP, enriches the catalog from
   the sidecar (Redump, No-Intro `dumpinfo.txt`, Switch `Submission.xml`), and runs ClamAV and
   BagIt. The `other-dumps/` and `press-material/` lanes have no sidecar and no checksum gate, but otherwise run the same
   pipeline: ClamAV, content policy, BagIt, verified upload, fixity.
3. **A lane sets routing and provenance.** Each lane fixes the `ingest_kind`, the submission
   provenance ([`submission-sources.yaml`](../config/preservation/submission-sources.yaml)), the
   container SIP path, and the catalog behavior ([`ingest-kinds.yaml`](../config/preservation/ingest-kinds.yaml)).
4. **Minimal handoff YAML.** Each package's config lists `ingest_kind`, the SIP location and
   `omeka_item_title`. Ingest assigns the ledger's `game_key` (`package_id`)
   ([`config-contract.md`](./config-contract.md)).

## End-to-end flow (community dumps)

Redump, No-Intro and any future organization's sidecars follow the same steps; only the intake
profile names differ.

```mermaid
flowchart TD
  subgraph remote [Contributor surfaces]
    GD[Google Drive folder]
    WBI[Wasabi incoming prefix]
  end
  subgraph intake [hitsave-intake]
    ST[staging/]
    RD[ready/dumps/slug/]
    FL[failed/]
    VER[Verify sidecar checksums]
  end
  subgraph archiver [hitsave-archiver ingest-worker]
    CL[ClamAV]
    BG[BagIt build]
    UP[upload-bag-wasabi]
    LG[Postgres ledger]
  end
  subgraph preserve [Preservation + catalog]
    WB[Wasabi preservation bucket]
    OK[Omeka catalog]
  end
  GD --> intake
  WBI --> intake
  ST --> VER
  VER --> RD
  VER --> FL
  RD --> CL --> BG --> UP --> LG
  UP --> WB
  LG --> OK
```

Intake writes two handoff files into each `ready/…` package directory:

| File | Purpose |
|------|---------|
| `game.ingest.yaml` | Entrypoint for `ingest-folder.py`: `ingest_kind: dump`, `source_game_folder`, title |
| `hitsave-submission.yaml` | Catalog/provenance (sidecar-derived fields, expected Wasabi layout, source notes) |

See [intake-handoff.md](./intake-handoff.md) and [hitsave-intake `docs/archiver-handoff.md`](https://github.com/hitsave/hitsave-intake/blob/main/docs/archiver-handoff.md).

## Lane catalog (target state)

Status: Live means implemented today. Planned means documented here, with the work tracked in the
GitHub phases.

| Lane | Status | Contributor surface | Intake | Archiver `ingest_kind` | Preservation Wasabi | Omeka |
|------|--------|----------------------|--------|------------------------|---------------------|-------|
| Community dumps (`redump/`, `no-intro/`, `other-dumps/`) | Live | Child folders of the dump lane inboxes on Drive and Wasabi | Lane decides: Redump or No-Intro/Switch sidecar checksum verify; `other-dumps/` none | `dump`; `dump_class` from sidecar (`redump`, `no-intro`, `switch`; `others` without one) | `wasabi.buckets.dumps` / layout in [dump-preservation.md](./dump-preservation.md) | `apply_dump_catalog_omeka.py` (+ org-specific enrichment) |
| Analog media | Planned ([#17](https://github.com/hitsave/hitsave-archiver/issues/17)) | Dedicated Drive folder and/or incoming prefix | intake analog profile (no community dump sidecar gate) | `analog` | `wasabi.buckets.analog` / `analog/{relative_sip_path}/` | TBD (no Moby by default) |
| Press material | Live | The `press-material/` lane on Drive and Wasabi, and operator-run batches from the press share ([#20](https://github.com/hitsave/hitsave-archiver/issues/20)) | — | `press_material` | `wasabi.buckets.press_material` | Moby + press profile |
| Portable zip | Live | SFTP / shared zip to submissions volume | `ingest-submission.py` | From manifest or `submissions.yaml` | Same as kind (usually press) | Register after ingest |

There are no extra drop folders. Every dump goes into one of the three dump lanes, press kits into `press-material/`, and Nintendo Switch
carts go in `no-intro/`. A new lane needs a change to hitsave-intake `intake/lanes.py`, not just a
new folder.

Dump layout details: [dump-preservation.md](./dump-preservation.md). Wasabi buckets:
[preservation-wasabi.md](./preservation-wasabi.md).

## Recommended directory layout (target)

Use lane subdirectories under one intake root, so the provenance prefixes stay distinct:

```text
{HOST_INTAKE}/          →  intake container /data/intake
  staging/
  failed/
  ready/
    dumps/{slug}/              community dumps (Redump, No-Intro, …): sidecar + images
    analog/{slug}/               (planned)

Optional on-site analog tree (alternative to ready/analog):
  {HOST_ANALOG}/               →  ingest-worker /data/analog  (planned mount)
```

Many deployments use a flat `ready/{slug}/` tree today (Redump only). The target is to split it
under `ready/dumps/` when several dump drop zones share one mount ([#16](https://github.com/hitsave/hitsave-archiver/issues/16)).

The archiver's container bind mounts today: `ready/` → `/data/intake/ready`. Planned:
`HOST_ANALOG` → `/data/analog` ([#17](https://github.com/hitsave/hitsave-archiver/issues/17)).

Each lane needs a row in [`submission-sources.yaml`](../config/preservation/submission-sources.yaml).
Ingest picks the row whose `container_path_prefix` is the longest match for `source_game_folder`.

## Operator inventory (private)

Keep `preservation/lane-inventory.yaml` in hitsave-archiver-config (gitignored). Start from the
public template:

```bash
cp hitsave-archiver/config/preservation/lane-inventory.template.yaml \
   hitsave-archiver-config/preservation/lane-inventory.yaml
```

Fill in the Drive folder IDs, the Wasabi incoming bucket and prefixes, and the host env variable
values only in that private file. The template lists the lane id, `ingest_kind` and placeholder
fields, and holds no secrets.

## Per-lane workflows

### Community dumps and press material: `redump/`, `no-intro/`, `other-dumps/`, `press-material/` (live)

1. **Configure:** `hitsave-archiver-config/intake/gdrive.yaml` (`lanes` + `processed` folder
   ids), `intake/intake.yaml` (dump profile / sidecar names), the archiver's `submission-sources`
   row for the ready-tree prefix, and the private `preservation/wasabi-redump-intake.yaml` for the
   Wasabi drop zones ([example](../config/preservation/wasabi-redump-intake.yaml.example),
   [intake README](https://github.com/hitsave/hitsave-intake)).
2. **Automatic:** the Windmill `remote_intake_sweep` (every 30 min) runs steps 3–5 and 7 for every
   package in every lane. Both surfaces pick up a package once every file has been unchanged for
   1 hour, and don't retry a package that hasn't changed since it failed. The sweep skips
   quarantined packages.
3. **Stage:** `intake poll --once` / `process --folder-id … --lane <lane>`, or `poll-wasabi` /
   `process-wasabi … --lane <lane>`. Intake verifies the sidecar before it promotes the package to
   `ready/`, except in `other-dumps` and `press-material`, which have no sidecar.
4. **Scan, then ingest.** Nothing opens a package's files before ClamAV has scanned it.
   1. **Scan:** `docker compose run --rm ingest-worker /data/intake/ready/<slug>/game.ingest.yaml --scan-only`.
      This runs the ingest gates and then stops: the re-ingest and duplicate guards, the content
      policy, and ClamAV, which quarantines the package on a hit. The ledger shows `scanned`, and
      the report is saved in `/output/virus-scan/<package_id>.json`. If the scan fails, the sweep
      skips the rest of this step for the package.
   2. **DVD menu preview:** the `dvd-menu-preview` container renders the menus, and a vision
      model picks the main menu. A disc with no usable menu (often it has none: one video that
      plays straight away) gets a contact sheet of its main title instead, shown in the menu's
      place and labelled "Contact sheet".
   3. **Ingest:** the same command without `--scan-only`. It reuses the saved report, and its
      PREMIS event, when the files' sizes and mtimes still match and the scan is under 24 hours
      old. Otherwise it scans again.
5. **Catalog:** `scripts/remote-intake/register-dump-omeka.sh` or `register-prod-dumps-omeka.sh`
   ([intake-handoff.md](./intake-handoff.md)). Items start private.
   - Disc contents (data discs only): after registration, `remote_intake_disc_contents` extracts a
     PC/Mac disc's files into a second bag under `disc-contents/` and attaches it to the item
     ([disc-contents.md](./disc-contents.md)).
6. **By hand (operator):** the same per-folder scripts (`run-gdrive-redump-per-folder.sh`,
   `run-wasabi-redump-per-folder.sh`), with logs under `.generated/`
   ([README](../scripts/remote-intake/README.md)).
7. **Move to `processed/{lane}/` (automatic):** once the ledger says `complete` (after Omeka
   registration), the runner moves the inbox copy: Drive with
   `intake move-to-processed --folder-id … --lane …`, Wasabi with
   `scripts/remote-intake/move_wasabi_package_to_processed.py` (verified copy + delete,
   idempotent, refuses to overwrite). If a move fails, the package stays in the inbox; the next
   sweep sees it `complete` and retries the move. The runner never moves quarantined or failed
   packages.

The sidecar parsers live in the shared `hitsave-dump-sidecars` package (`packages/` in this repo):
Redump, No-Intro `dumpinfo.txt` and Switch `Submission.xml`. A new organization's sidecar needs a
parser there plus a lane rule in hitsave-intake.

### Nintendo Switch dumps (live, `no-intro/` lane)

Contributors upload Switch dumps to `no-intro/`, in this layout:

- `{game title}/Scans/`: photos
- `{game title}/{version}/`: the No-Intro-style `Submission.xml`, the cart `.xci` and the `.bin`
  sidecars

Intake verifies the primary default-format `.xci` against its size and every hash in
`Submission.xml`. It also verifies other listed files when a file with the same extension and size
is present.

The ingest SIP is the game title folder, so the bag includes everything: `Scans/`, each
`{version}/`, and the sidecars. When the sidecar XML isn't at the game root, ingest looks for it in
a version subfolder. The archiver sets `dump_class: switch` and stores the bag at
`dumps/No-Intro/Nintendo - Nintendo Switch/{sort_letter}/{package_id}/`, with the other No-Intro
dumps. The Omeka record uses the folder title and the version label (no box or cart serials); the
title ID (`gameid1`) may be stored as `dcterms:identifier`.

### Analog (planned)

Analog will follow the same poll/process/ingest pattern with `ingest_kind: analog`, keep the folder
tree under `analog_material_root`, and turn Moby off. See [#17](https://github.com/hitsave/hitsave-archiver/issues/17).

### Press material (on-site batches)

An operator runs batch expand and `run-batch-resume-omeka.sh` on
[`/data/press-material`](../config/preservation/ingest.yaml), on the host that holds the press
originals. See [e2e-preservation-batch.md](./e2e-preservation-batch.md).

### Portable zip (live)

See [portable-submissions.md](./portable-submissions.md): the submissions volume, with an optional
`hitsave-submission.yaml` in the zip.

## Acceptance checklist (every lane, every package)

Run these checks after stage and ingest, and again after any code or config change.

| Step | Check | Pass criteria |
|------|--------|----------------|
| 1. Stage | Intake `ready/` tree | Handoff YAML present; package not in `failed/` |
| 2. Sidecar | `redump/` and `no-intro/` lanes | Checksums/size match sidecar before archiver (intake verify) |
| 3. Provenance | Submission source | Ingest registers ledger row (no "no submission-sources match") |
| 4. Scan | ClamAV | Ledger not `quarantine` (a virus hit quarantines with `block_reason = virus_detected`) |
| 5. BagIt | Local output | Ledger `complete`; bag under `/output/bag/…` |
| 6. Preservation Wasabi | Upload | `package_storage_prefix` set; objects in the correct preservation bucket ([preservation-wasabi.md](./preservation-wasabi.md)) |
| 7. Omeka | Catalog | `omeka_item_id` set when the lane requires a public catalog |
| 8. Idempotency | Re-run ingest/register | Skips or no-ops without duplicate items (batch resume scripts) |
| 9. Incoming cleanup | Automatic | Inbox copy moved to `processed/{lane}/` on its own surface once the ledger is `complete` |

To spot-check the ledger:

```bash
docker compose exec -T postgres psql -U hitsave -d hitsave_ledger -c \
  "SELECT game_key, ingest_kind, status, package_storage_prefix, omeka_item_id
   FROM game_ingest ORDER BY updated_at DESC LIMIT 10;"
```

## Configuration map (public files)

| Concern | File |
|---------|------|
| Container paths, Wasabi preservation buckets | [`config/preservation/ingest.yaml`](../config/preservation/ingest.yaml) |
| Kind → Moby, dump layout | [`config/preservation/ingest-kinds.yaml`](../config/preservation/ingest-kinds.yaml) |
| SIP provenance | [`config/preservation/submission-sources.yaml`](../config/preservation/submission-sources.yaml) |
| Host env variable names | [`config/host.env.example`](../config/host.env.example) |
| Omeka API target | [`config/omeka-catalog.yaml`](../config/omeka-catalog.yaml) |
| Lane inventory (operator copy) | [`config/preservation/lane-inventory.template.yaml`](../config/preservation/lane-inventory.template.yaml) |

Private files: `hitsave-archiver-config/secrets/*`, `preservation/database.yaml`, the filled
`lane-inventory.yaml`, the Wasabi incoming YAML (e.g. `wasabi-redump-intake.yaml`), and intake's
own config under `intake/` (`gdrive.yaml`, `intake.yaml`, `secrets/gdrive-service-account.json`).

## Implementation phases (GitHub)

| Phase | Issue | Focus |
|-------|-------|--------|
| 0 | [#15](https://github.com/hitsave/hitsave-archiver/issues/15) (done) | This document + inventory template |
| 1 | [#16](https://github.com/hitsave/hitsave-archiver/issues/16) (done) | Community dump intake hardening (Drive + Wasabi; Redump reference) |
| 2 | [#17](https://github.com/hitsave/hitsave-archiver/issues/17) | Analog lane |
| 3 | [#18](https://github.com/hitsave/hitsave-archiver/issues/18) | Additional dump drop folders (same sidecar pipeline) |
| 4 | [#19](https://github.com/hitsave/hitsave-archiver/issues/19) | Scheduling / visibility |
| 5 | [#20](https://github.com/hitsave/hitsave-archiver/issues/20) | Press material batches |

## See also

- [intake-handoff.md](./intake-handoff.md): community dump handoff commands (archiver side; Redump today)
- [dump-preservation.md](./dump-preservation.md): dump BagIt and Wasabi prefixes
- [config-contract.md](./config-contract.md): game YAML and batch files
- [operator-config.md](./operator-config.md): private config checkout
