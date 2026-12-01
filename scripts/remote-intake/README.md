# Remote intake operator scripts

These scripts move community dumps from Google Drive and Wasabi incoming through hitsave-intake and the ingest-worker into prod Omeka. [docs/remote-intake-lanes.md](../../docs/remote-intake-lanes.md) describes the lanes in full.

Normally you don't run them by hand: the Windmill job `remote_intake_sweep` runs `run-wasabi-redump-per-folder.sh`, then `run-gdrive-redump-per-folder.sh`, every 30 minutes ([windmill_ops/README.md](../../windmill_ops/README.md)). For a manual run, first take the shared lock, so a scheduled sweep can't overlap, and tell the scripts you hold it:

```bash
exec 9<.generated/windmill/remote-intake.lock && flock -n 9 && \
  export HITSAVE_REMOTE_INTAKE_LOCK_HELD=1
```

## Prerequisites

- `hitsave-archiver-config` at `HITSAVE_PRIVATE_CONFIG` / `host.env`.
- Polling uses the Google Drive and Wasabi APIs through the `intake` container (`docker-compose.intake.yml` from the archiver root). It doesn't scan `HOST_INTAKE` for new packages.
- Intake config and the Drive key come from `hitsave-archiver-config/intake/` and `intake/secrets/`. Without them, the scripts fall back to the hitsave-intake checkout's `config/` and `secrets/`. Override the folders with `HITSAVE_INTAKE_CONFIG_DIR` and `HITSAVE_INTAKE_SECRETS_DIR`. `HITSAVE_INTAKE_ROOT` points at the intake checkout (compose file and build context).
- `source hitsave-archiver-config/host.env` sets `HOST_INTAKE`, `HOST_OUTPUT` and `HITSAVE_PRIVATE_CONFIG`.
- The prod Omeka catalog overlay at `$HITSAVE_PRIVATE_CONFIG/omeka-catalog.yaml` (for `register-dump-omeka.sh`).

Logs and poll JSON go to `hitsave-archiver/.generated/` by default; override with `HITSAVE_REMOTE_INTAKE_LOG_DIR`.

Only the sweeps and move-to-processed scripts read the poll JSON under `.generated/`. To see what intake did, use the `game_ingest` ledger and the ledger's Health page; there is no separate inbox poll UI.

## Main commands

| Script | Role |
|--------|------|
| `run-gdrive-redump-per-folder.sh` | Drive: stage → ingest → Omeka per package |
| `run-wasabi-redump-per-folder.sh` | Wasabi incoming: stage → ingest → Omeka per package |
| `register-dump-omeka.sh` | One dump on prod Omeka (`--slug` or `--game-key`) |
| `register-prod-dumps-omeka.sh` | Reconcile ledger `complete` rows missing `omeka_item_id` |
| `move_wasabi_package_to_processed.py` | One Wasabi package → `processed/{lane}/` (verified MOVE); the per-folder runner calls it once the ledger is complete |

The sweep also uses two poll helpers: `gdrive-redump-poll-packages.sh` and `wasabi-redump-poll-packages.sh`.

The Drive poll skips folders named `processed` and packages with no disc image. Those are sidecar-only stubs; ingest them from Wasabi instead. See the acceptance checklist in [remote-intake-lanes.md](../../docs/remote-intake-lanes.md).

Example:

```bash
source /path/to/hitsave-archiver-config/host.env && \
  cd /path/to/hitsave-archiver && \
  ./scripts/remote-intake/run-gdrive-redump-per-folder.sh
```

## DVD menu previews

Before each ingest, the sweep runs `remote_intake_dvd_menu_preview <slug>` (in `common.sh`). That
function starts the `dvd-menu-preview` compose service, which:

1. checks `!submissionInfo.txt` for `System: DVD-Video`;
2. renders the menu from the ISO;
3. writes `<HOST_OUTPUT>/dvd-menu/<slug>/{menu_preview.jpg,result.json}`.

The service's image is built from the private `hitsave/dvd-menu-preview` checkout
(`HITSAVE_DVD_MENU_PREVIEW_SRC`, default `../hitsave-dvd-menu-preview`) and runs with no network.
libdvdcss and the CSS descrambler stay out of this public repo and out of ingest-worker.

`build-bagit-package.py` packs the still as the `menu` preview (first slide, browse image), in
front of the payload previews (scans). If the preview fails, the item just has no menu slide, and
ingest continues. To add menu previews to bags packaged before this step existed, run
`scripts/apply_dvd_menu_bag_previews.py` (batch backfill).
