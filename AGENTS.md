# Agent guide: hitsave-archiver

## Repos

- **Public:** this repo. Never commit credentials to it.
- **Private:** `hitsave-archiver-config` holds the Wasabi, Omeka API and MobyGames credentials, the ledger Postgres password, host paths, and the intake, ledger and Windmill config.
- **Private:** `hitsave-intake` polls the Drive and Wasabi inboxes and verifies sidecar checksums.
- **Omeka QA:** `hitsave-omeka-test` runs a local MariaDB/Omeka stack (not in this repo).
- **Theme:** `hitsave-archive-theme` builds and deploys on its own.

Compose reads the private config from `HITSAVE_PRIVATE_CONFIG` (default: the sibling `../hitsave-archiver-config`). After you clone, run `./scripts/ensure-local-config.sh`.

**Cursor:** glob rules live in `.cursor/rules/` (compose/ingest, `config/**`). When the parent `hitsave-e2e/` folder is the workspace, it has its own prefixed rules.

**Preservation direction:** OAIS + BagIt, stored unpacked on Wasabi with the payload under `data/`. See `docs/oais-bagit-preservation-plan.md` and `config/preservation/submission-sources.yaml`.

**Remote intake lanes:** `docs/remote-intake-lanes.md` covers the handoff from intake to the archiver. The template for the private lane inventory is `config/preservation/lane-inventory.template.yaml`.

**Ops UI:** the ledger app (`ledger/`, image `ghcr.io/hitsave/ledger`) listens on `:8090`. Production runs at `https://ledger.hitsave.org` on luigi, behind Caddy and oauth2-proxy (Pocket ID). It shows the ledger and health pages, `/correct`, `/quarantine`, and publish/hide. Its config is `ledger.yaml` in the private repo, started from `config/ledger.yaml.example`.

**Windmill** runs schedules and keeps job logs; see `windmill_ops/README.md`. Windmill keeps its own copy of each script. After each merge, the `hitsave-deploy` container on saturn (`deploy/`, runs `scripts/deploy/deploy-poll.sh`) waits for green checks, syncs Windmill, and rebuilds the ingest-worker and omeka-catalog images when needed. Komodo on luigi deploys each new ledger image. See `docs/deploy-on-merge.md`.

**Storage:** Wasabi holds the permanent copy. Jobs prune local bags and `ready/` after they verify the Wasabi copy; see `docs/storage-retention.md`. A nightly job copies every complete package to S3 Glacier Deep Archive, versioned and locked for 365 days; see `docs/glacier-copy.md`. Restores start from the ledger (problem reports, admin approval) and run in the `glacier_restore_worker` Windmill job; see `docs/restore-from-glacier.md`. Archivist usage is in `docs/archivist-guide.md`.

## Docker

Use `docker compose` for the ingest worker, omeka-catalog and CI fixtures. When the stack defines a runtime for a preservation script, run the script there, not with bare host Python.

Run the unit tests in the ingest-worker image, as CI does (`.github/workflows/unit-tests.yml`). If you have no local image, run `docker compose -f docker-compose.yml -f docker-compose.ci.yml build ingest-worker` first and use the image it prints. Use this `docker run` form in worktrees too: `docker compose run ingest-worker` fails there with "env file config/preservation/generated.env not found", because worktrees lack the generated config.

```bash
docker run --rm --entrypoint "" -v "$PWD:/repo:ro" -w /repo \
  -e PYTHONPATH=/repo/scripts -e PYTHONDONTWRITEBYTECODE=1 \
  hitsave-preservation-ingest-worker:latest \
  sh -c "pip install -q pytest && pytest -p no:cacheprovider tests -q"
```

After you change `ingest-worker/` or submission security code, also run:

```bash
CI=1 ./scripts/test-submission-security-fixtures.sh
```

## Git

Ship public changes through a PR when this repo uses branch protection. Push private config only to `hitsave-archiver-config` (private remote).

Never commit operator-specific preservation batch manifests under `config/preservation/`: real tank paths, one-off game lists, local batch names. Copy `batch.yml.example` to a local `batch.yml` or another ignored `batch-*.yml` path. Never commit `data/` from test runs.
