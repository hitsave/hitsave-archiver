# Dump preservation (BagIt unpacked on Wasabi)

This page explains where dumps go on Wasabi and how ingest classifies them. Ingest kind `dump`
covers preserved file dumps: Redump disc images (`.bin`/`.cue`/`.iso`), ROM sets, PC install
trees, coverdiscs, and anything else that isn't community press material (unpacked bags under
`press-material/`).

The settings live in [`config/preservation/ingest-kinds.yaml`](../config/preservation/ingest-kinds.yaml).

## Ingest kind

Set this on every dump game YAML or submission handoff:

```yaml
ingest_kind: dump
```

The legacy aliases `game_dump`, `disc_dump` and `redump` normalize to `dump`.

| Kind | Wasabi layout | Moby | Redump |
|------|---------------|------|--------|
| `press_material` | `press-material/{sort_letter}/{package_id}/` (unpacked bag) | yes (`press_material`) | no |
| `dump` | unpacked prefix (below) | no (opt-in via `moby_enrich: true`) | when sidecar + SHA-1 |
| `other` | same as press (unpacked bag) | no | no |

## Wasabi prefix layout

All dumps go under the bucket prefix `dumps/` (config `wasabi_root: dumps`).

### Redump-class dumps

Ingest classifies a SIP as Redump when it contains a Redump `!submissionInfo.txt` or
`submissionInfo.txt` that parses with:

- Common Disc Info (tab-indented fields)
- Size & Checksum with SHA-1
- `System` and `Category` fields (same labels as [redump.info](https://redump.info))

Storage path (system first, then category):

```text
dumps/Redump/{System}/{Category}/{sort_letter}/{package_id}/
  bagit.txt
  manifest-sha256.txt
  bag-info.txt
  metadata/
    submission.json
    inventory.json
  data/
    … disc images and sidecars …
```

Examples:

- `dumps/Redump/DVD-Video/Coverdiscs/F/{package_id}/`: a coverdisc such as [disc 91919](https://redump.info/disc/91919)
- `dumps/Redump/PlayStation/Games/T/{package_id}/`: e.g. [disc 134898](https://redump.info/disc/134898)

The path segments use the Redump System and Category strings, with `/` and `\` replaced by `-`.
`package_id` is the same `{title_slug}-{uuid_v7}` identity as in press ingest.

Staff URI (Omeka / ledger): `s3://hitsave-dumps/dumps/Redump/PlayStation/Games/{sort_letter}/{package_id}/`

Redump bags sit under `dumps/Redump/`, as No-Intro bags sit under `dumps/No-Intro/`. The 196 bags
ingested before 2026-11-02 were moved there on that date, together with their ledger rows, bag tag
files and catalog links.

### No-Intro-class dumps

Ingest classifies a SIP as No-Intro when it contains a dumping.guide / No-Intro text sidecar (see
[Gathering and Submitting Dump Info](https://dumping.guide/submission/general)) that parses with
`Game name`, `--ROM(s)/file(s)--`, and per-ROM Size / CRC32 / MD5 / SHA-1 (SHA-256 when present).
The sidecar filenames are configurable: `dumpinfo.txt`, `!dumpinfo.txt`, `no-intro.txt`, …

The sidecar must have a `System:` line with the DAT-o-MATIC dat label, exactly. Browse the systems
at [datomatic.no-intro.org](https://datomatic.no-intro.org/); each record page shows the label as
its heading, e.g. [Nintendo - Nintendo 3DS](https://datomatic.no-intro.org/index.php?page=show_record&s=64&n=0342).
Ingest also accepts the dumping.guide `Platform:` line as a fallback alias.

Optional lines: `No-Intro record:` (DAT-o-MATIC index number), and the dumper/tool/date lines from
the [common template](https://dumping.guide/submission/general).

```text
dumps/No-Intro/{System}/{sort_letter}/{package_id}/
```

Example: `dumps/No-Intro/Nintendo - Nintendo 64/F/{package_id}/`

Ledger: `dump_class = no-intro`, `dump_system` = DAT-o-MATIC system label, `dump_category = ROM`.

Nintendo Switch cart dumps are No-Intro submissions too (`Submission.xml` under a version folder),
and are stored with them:

```text
dumps/No-Intro/Nintendo - Nintendo Switch/{sort_letter}/{package_id}/
```

Ledger: `dump_class = switch` (Switch-specific catalog: folder title, version, title ID),
`dump_system = Nintendo Switch`. The path pattern is `ingest-kinds.yaml` →
`dump_layout.switch.path_pattern`.

Intake verifies each ROM file against the sidecar hashes before `ready/`, in the same pipeline as
Redump.

### Other dumps

SIPs without a valid Redump or No-Intro sidecar are stored here until dedicated automation exists:

```text
dumps/Others/{sort_letter}/{package_id}/
```

Ledger: `dump_class = other`, `dump_system` / `dump_category` null.

## How ingest classifies and uploads a dump

1. `ingest-folder.py` runs `dump_classify.classify_dump_sip()` on the SIP folder after ClamAV, and
   sets the ledger columns `dump_class`, `dump_system`, `dump_category`, `package_storage_prefix`
   and `storage_layout = bagit_unpacked`.
2. `build-bagit-package.py` writes `wasabi_key` and the staff URI into `metadata/submission.json`
   from the same classification.
3. `upload-bag-wasabi.py` syncs the unpacked bag tree. It does this for all ingest kinds, taking
   the bucket and prefix from the ledger and `ingest-kinds.yaml`.

## Catalog enrichment

- Redump: the sidecar's SHA-1 goes to redump.info, which returns titles, contents and
  `dcterms:relation`. The sidecar's System and Category become `dcterms:format` and
  `dcterms:type`.
- Moby: the `game_catalog` profile adds an optional synopsis and release date when
  `moby_game_id` or a search resolves.

For the sidecar → Omeka field mapping, see
[`hitsave-intake/docs/redump-submissioninfo.md`](https://github.com/hitsave/hitsave-intake/blob/main/docs/redump-submissioninfo.md).

## Ledger schema

Migration `schema/008_dump_storage.sql` adds `storage_layout`, `package_storage_prefix`,
`dump_class`, `dump_system` and `dump_category`.

Migration `schema/009_backfill_ingest_kind_dump.sql` changes `game_dump` / `disc_dump` to `dump`.

## Omeka (catalog only)

Dump items in Omeka hold metadata only; the files stay in the unpacked bag on Wasabi, not in
Omeka's file storage.

- `apply_dump_catalog_omeka.py` is the one CLI for these items:
  - From the ledger: `apply_dump_catalog_omeka.py <game.yaml> [handoff.yaml] [--item-id ID]`.
    It builds Redump RDF from the SIP and a SHA-1 lookup, adds Moby data from the ledger, and sets
    the staff `bibo:uri` to the ledger's `aip_wasabi_prefix`.
  - From the handoff YAML only: `apply_dump_catalog_omeka.py --manifest <handoff.yaml> [--item-id ID]`
    (through `apply_handoff_dump_catalog()`).
- `register-dip-omeka-api.py` hands off to `apply_dump_catalog()` when `ingest_kind: dump`.
- The Redump and No-Intro sidecar parsers live in the shared package
  [`packages/hitsave-dump-sidecars`](../packages/hitsave-dump-sidecars/README.md), installed in
  the ingest-worker image and pinned by commit in hitsave-intake.

## Remote intake (Drive and Wasabi)

[hitsave-intake](https://github.com/hitsave/hitsave-intake) downloads from the Drive inbox or
Wasabi incoming, verifies sidecar checksums (Redump, No-Intro), and stages `ready/{game_key}/`
with `game.ingest.yaml` + `hitsave-submission.yaml`. The archiver's `ingest-folder.py` then builds
the bag and uploads it to Wasabi (see [`intake-handoff.md`](./intake-handoff.md)).

## Related docs

- Press BagIt plan: [`oais-bagit-preservation-plan.md`](./oais-bagit-preservation-plan.md)
- Config contract: [`config-contract.md`](./config-contract.md)
