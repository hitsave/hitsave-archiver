# Ledger app

The ledger app is the staff web UI for the preservation ledger. Staff use it to browse packages, check
ledger health, review hidden catalog records, and correct, quarantine, publish or hide records.
Production runs at `https://ledger.hitsave.org`, behind oauth2-proxy and Pocket ID.

The app's code lives here, in `hitsave-archiver/ledger/`. There is no separate ledger repository:
the app depends on the pipeline's code and schema, so it ships with them.

## What it uses from the rest of this repo

- Database schema: `schema/*.sql`. The pipeline writes most tables and the app mostly reads them.
  Apply migrations with `scripts/apply-ledger-migrations.sh`.
- Shared modules: `scripts/*.py`, for example `preservation_common`, `ledger_health_report`,
  `omeka_catalog_common` and `batch_ledger`. The image copies all of `scripts/*.py` to `/app/scripts`.
- Scripts it runs as subprocesses: `set-omeka-visibility.py` (publish and hide),
  `curation-quarantine-omeka.py` (quarantine) and `set-disc-contents-display.py` (disc contents).
- Public config: `config/`, baked into the image at `/config`.

A change to any of these can change the ledger, so a change under `scripts/` or `config/` also
rebuilds and redeploys the app.

## Configure the app

The app reads `ledger.yaml` from `HITSAVE_LEDGER_CONFIG`, `/run/hitsave/ledger.yaml` or
`/config/ledger.yaml`. Start from `config/ledger.yaml.example`. The real file, the database
credentials and the Omeka keys are in the private `hitsave-archiver-config` repository.

## Build and deploy

1. The `ledger-image` workflow (`.github/workflows/ledger-image.yml`) builds `ledger/Dockerfile` and
   pushes `ghcr.io/hitsave/ledger:main` on every merge that touches the paths above.
2. Komodo on luigi sees the new digest within 5 minutes and redeploys the `ledger` service. See
   [The ledger](../docs/deploy-on-merge.md#the-ledger) in docs/deploy-on-merge.md.

The production compose stack is in the private `hitsave/docker-inventory` repository, under
`luigi/ledger/`.

## Run the tests

The tests are `tests/test_ledger_*.py`. CI runs them with the rest of the suite in the
ingest-worker image (`.github/workflows/unit-tests.yml`).

## Keep page requests short

oauth2-proxy stops waiting for a response after 5 minutes (`upstream_timeout` in
`docker-inventory/luigi/ledger/oauth2-proxy.cfg`) and shows a 502 page that says "There was a
problem connecting to the upstream server". Keep slow work out of page requests:

- A button that runs a Windmill job starts it without waiting and follows it live (`live_jobs.py`).
  Give the button `data-live-job="<busy label>"`, put `live_jobs.STATUS_ELEMENT` in its form, and
  answer the POST with `_answer_started(job)`. The job prints `STEP <n>/<total> <text>` lines
  (`scripts/job_steps.py`) for the status under the button.
- Load other slow data in the background. For example, `HiddenItems` in `review_queue.py` loads the list of hidden Omeka
items when the app starts and reloads it every 5 minutes.
