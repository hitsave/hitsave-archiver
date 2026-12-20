# Config contract: which file owns each setting

Preservation scripts read their settings from committed YAML under `config/`. Each setting has
one owning file, listed below. Operator copies (`game.yml`, `batch.yml`, private secrets) should
extend these files, and restate a path or limit only to override it on purpose.

Remote contributor ingest (Drive, Wasabi incoming, lane routing) is described in
[remote-intake-lanes.md](./remote-intake-lanes.md). Operators fill in lane IDs in the private
`preservation/lane-inventory.yaml`, started from
[`lane-inventory.template.yaml`](../config/preservation/lane-inventory.template.yaml).

## Files that own each setting

| Topic | File | What belongs here |
|-------|------|-------------------|
| Container paths, ingest defaults, agent metadata | [`config/preservation/ingest.yaml`](../config/preservation/ingest.yaml) | `paths.*`, `defaults.max_files`, `content_policy.*` (booru blockers, `enforce`), ClamAV host/port |
| Ingest kind → catalog routing | [`config/preservation/ingest-kinds.yaml`](../config/preservation/ingest-kinds.yaml) | `press_material`, `dump`, `other`; Wasabi unpacked prefixes (see [`dump-preservation.md`](./dump-preservation.md)) |
| BagIt packaging | [`config/preservation/packaging.yaml`](../config/preservation/packaging.yaml) | BagIt dirs, Wasabi unpacked key pattern, validation |
| Portable zip limits, allowlists | [`config/preservation/submissions.yaml`](../config/preservation/submissions.yaml) | `limits.*`, `security.*`, submission-only `preservation.video_access` |
| Omeka catalog registration target | [`config/omeka-catalog.yaml`](../config/omeka-catalog.yaml) | API base URL, site slug, `api.default_is_public` (new items start private; publish them from the ledger or with `set-omeka-visibility.py`), `api.resource_template_label` (template for new press items; optional), `external_dip`, `aip_wasabi` staff URI (`is_public: false`) |
| Service host paths (shell helpers) | [`config/preservation/host-paths.yaml`](../config/preservation/host-paths.yaml) | `submissions_root`, `output_root`. Collection paths stay in `ingest.yaml` / `host.env` `HOST_*`. |
| MobyGames API + public URLs | [`config/mobygames.yaml`](../config/mobygames.yaml) | `api_base`, `public_game_url_template`, ad blurb fetch, `block_on_failure` |
| ClamAV scan caps (aligned with submissions) | [`config/clamav/clamd.conf`](../config/clamav/clamd.conf) | Must stay in sync with `submissions.yaml` `limits.max_member_bytes` / `max_archive_members`; see [`config/clamav/README.md`](../config/clamav/README.md) |
| Private credentials | hitsave-archiver-config (from `config/secrets/*.example`) | Wasabi, Omeka API, Moby, ledger DB |
| Test Omeka admin URL / site slug | hitsave-omeka-test `config/omeka-test/settings.yaml` | Must match `omeka-catalog.yaml` `site_slug` and API base when you upload to test |

## Game and batch operator YAML

`resolve_game_config()` in [`scripts/preservation_common.py`](../scripts/preservation_common.py)
merges operator YAML with `ingest.yaml`. Operator YAML takes these keys:

- `source_subpath`: the folder under the material root for the ingest kind. The examples use it.
- `omeka_item_title`: the catalog title, used for package identity and in Omeka.
- `attach_to_omeka_item`: an optional Omeka item id. Registration adds the bag to that existing
  item instead of creating one, and changes none of its values: no title, description, MobyGames
  or rights updates, only the staff AIP URI. Registration makes the item's public flat file media
  private without deleting them. An item can hold several bags, one ledger row each; registration
  stops if the item has a package that no ledger row owns. The new bag gets the item's visibility,
  except on a public item that already has a bag: there the new bag is private, held for review in
  the ledger (**Review → New packages**). Used for hand-catalogued press kits such as
  `Representation_Copies/Completed/` and for second press kits from `Current/`.
- `ingest_kind`: required on every game YAML, and on batch files for expand (see
  `ingest-kinds.yaml`).

Two keys never go into operator game YAML:

- `batch_key` comes from the batch file name (`batch-<slug>.yml` → `<slug>`). The batch shell
  scripts pass it to ingest as `HITSAVE_BATCH_KEY`. Output paths go under `…/batch/{batch_key}/`.
- `game_key` is assigned at ingest as the ledger's `package_id` (`title-slug` + UUID v7).

Unless you override them, these are derived: `source_game_folder`, `bagit_bag_dir`,
`staging_dir`, `aip_bag_dir`, `max_files`, `max_total_bytes`, `preservation.*`.

Examples: [`game.yml.example`](../config/preservation/game.yml.example),
[`batch.yml.example`](../config/preservation/batch.yml.example).

Batch expand writes minimal per-game YAML under `config/preservation/generated/{batch_key}/`,
with only `ingest_kind`, `source_subpath` and `omeka_item_title`. Generated filenames use a
folder slug, and `batch_manifest.py` derives `batch_key`. Ingest resolves paths at runtime with
`resolve_game_config()`. Batch output dirs come from `batch_output_dirs()` unless the `output:`
block in `batch.yml` overrides them (`bag_dir`, `aip_dir`, `staging_dir`). That override exists
on purpose for one-off runs; it isn't a script fallback.

## Settings that are duplicated on purpose

| Copy | Owner | Notes |
|------|-------|--------|
| `clamd.conf` byte limits | `submissions.yaml` `limits.max_member_bytes` | ClamAV can't import YAML, so tune both when you change submission caps |
| `ledger.yaml` `omeka.public_admin_base` / `public_site_base` | Production `https://archive.hitsave.org` | Omeka links in the status UI (use `public_url` + `site_slug` for the local test stack only) |
| `ledger.yaml` `ops.windmill` (`api_url`, `workspace`, `token_file`, `correct_catalog_script`, `move_package_script`, `release_package_script`, `job_wait_timeout_seconds`) | Operator copy from [`ledger.yaml.example`](../config/ledger.yaml.example) | `/correct` runs Windmill `correct_catalog_item`; `/move` runs `move_package_to_item`; `/quarantine/release` runs `release_quarantined_package`; `/ops` lists completed jobs, each linked to its log |
| Private `secrets/windmill-ledger.token` | Windmill personal/workspace token | Bearer token for `ops.windmill.token_file`; the file must be world-readable in the container (644) |
| `ledger.yaml` `ledger.default_per_page` / `per_page_options` | e.g. 50, [25, 50, 100, 200] | Ledger table pagination on `/` |
| Ledger compose mounts | Same private `omeka-catalog.yaml` + `secrets` as `omeka-catalog` | Lets `/correct` run `correct-catalog-item.py` in the container |
| `omeka-catalog.yaml` `site_slug` | Test Omeka settings | Same as above |

## Patterns to avoid

- Fallback defaults in Python or shell for URLs, buckets or paths. Scripts must read YAML and
  fail if a required key is missing.
- Full paths like `/data/press-material/...` in new operator YAML. Use `source_subpath`.
- Repeating `max_files` or `repository_code` in every `game.yml`. Leave them out; the defaults
  come from `ingest.yaml`.
- Committing `config/preservation/generated/`. It is gitignored batch expand output.

See also: [operator-config.md](./operator-config.md), [public-repos.md](./public-repos.md).
