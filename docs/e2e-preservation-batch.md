# Press-material batches

An operator ingests press material in batches, on the host that holds the press originals
(`HOST_PRESS_MATERIAL`, mounted read-only at `/data/press-material`). Press material has no remote
intake and no Windmill schedule; an operator starts each batch.

Batches register items on production Omeka by default. Compose mounts the private
`hitsave-archiver-config/omeka-catalog.yaml`, which points at production (`archive.hitsave.org`).
New items start private; publish them from the ledger once checked. For a dry run against the
local test stack, copy `omeka-catalog.test.yaml` over it first, and use
[hitsave-omeka-test](https://github.com/hitsave/hitsave-omeka-test/blob/main/docs/build-real-dip.md).

## Host paths (private `host.env`, not in git)

Set these in `hitsave-archiver-config/host.env` (from `config/host.env.example` in this repo):

| Variable | Role |
|----------|------|
| `HOST_OUTPUT` | Host directory mounted as `/output` (BagIt bags under `bag/…`) |
| `HOST_PRESS_MATERIAL` | Press material mounted read-only at `/data/press-material` |
| `HITSAVE_PRIVATE_CONFIG` | Private config checkout (secrets, operator `database.yaml`) |

```bash
source /path/to/hitsave-archiver-config/host.env
```

When `HOST_PRESS_MATERIAL` or `HOST_OUTPUT` is unset, the batch scripts
(`run-batch-preservation-omeka.sh`, `run-batch-resume-omeka.sh`) source
`$HITSAVE_PRIVATE_CONFIG/host.env` themselves (default `../hitsave-archiver-config/host.env`), and
stop if either variable is still unset. Without them, Compose mounts empty folders under `./data`,
and every ingest fails with "Source not found".

To reuse an existing DIP tree, point `HOST_OUTPUT` at that directory before you run compose or the
batch scripts.

## Batch configs (local, not in git)

Batch manifests stay on the operator's machine (see `AGENTS.md`). Start from the template, then
edit `source_subpath` / `select` in your copy:

```bash
cp config/preservation/batch.yml.example config/preservation/batch-my-run.yml
```

Then write the env file in a container, as in [operator-config.md](operator-config.md), and expand
the batch:

```bash
docker run --rm -u "$(id -u):$(id -g)" -e HOME=/tmp \
  -v "$PWD:/repo" -v "$(realpath "${HITSAVE_PRIVATE_CONFIG:-../hitsave-archiver-config}"):/private:ro" \
  -e HITSAVE_PRIVATE_CONFIG=/private -w /repo python:3.12-slim-bookworm \
  sh -c 'pip install --quiet --user --disable-pip-version-check pyyaml && python scripts/sync-preservation-config.py' && \
  ./scripts/batch-expand-preservation.sh config/preservation/batch-my-run.yml
```

`batch_key` is the slug in the batch file name (`batch-my-run.yml` → `my-run`). Batch expand writes
the per-game YAML under `config/preservation/generated/<batch_key>/`, three fields per game.
Ingest assigns the ledger's `game_key`.

A single-game pilot config is committed at `config/preservation/pilot-game.yaml`.

## Run a batch: ingest + Omeka catalog registration

From the hitsave-archiver checkout, start the database and ClamAV, then run the batch:

```bash
docker compose up -d postgres clamav && \
  bash scripts/run-batch-resume-omeka.sh config/preservation/batch-my-run.yml
```

To ingest and register only the pilot game:

```bash
docker compose run --rm -T ingest-worker /config/preservation/pilot-game.yaml </dev/null && \
  docker compose run --rm -T omeka-catalog /config/preservation/pilot-game.yaml </dev/null
```

`run-batch-resume-omeka.sh` skips ingest when the ledger has `status=complete`. It runs
omeka-catalog only when ingest finished `complete`, and skips quarantine and failed rows. When
ingest or Omeka fails for a game, the script logs the error and continues with the next game in
the manifest.

Content policy: with `content_policy.enforce: true` in
[`ingest.yaml`](../config/preservation/ingest.yaml) (the default), a booru-style filename aborts
ingest, and ingest writes the details under `$HOST_OUTPUT/quarantine/<game_key>/`. A Moby `no_match` (or any
Moby error) is recorded on the ledger only and never stops ingest. Set `enforce: false` only for
permissive test runs; it logs a warning instead of quarantining.

Moby title search: an API hit must pass
[`moby_title_matches_search`](../scripts/moby_resolve.py), which requires every significant search
word to appear in the Moby title. The optional DDG fallback
([`mobygames.yaml`](../config/mobygames.yaml) `web_search_fallback`) walks up to `max_results`
Moby URLs from `"{title} mobygames"` and accepts the first one that passes the same check, not
simply the first URL.

### Ingest only (ledger + Wasabi, no new Omeka items)

```bash
bash scripts/run-batch-resume-omeka.sh --ingest-only config/preservation/batch-my-run.yml
```

## Register in the catalog only (ingest already complete)

When the ledger rows are `complete` and Wasabi has the bag prefix, create only the Omeka items.
For a batch, or for the pilot game:

```bash
bash scripts/register-manifest-dips-omeka.sh config/preservation/batch-my-run.yml
```

```bash
bash scripts/register-manifest-dips-omeka.sh --pilot
```

The script logs to `.generated/register-manifest-dips-omeka.log`; override the path with
`HITSAVE_REGISTER_LOG`.

`docker compose run` must use `-T` and `</dev/null`, so Compose doesn't consume the manifest on
stdin (see the script).

## Check the batch

- The ledger's Ledger and Health pages show every game `complete` with an Omeka id, or listed in
  the attention queue with a reason ([archivist-guide.md](./archivist-guide.md)).
- To query the ledger by hand:

  ```bash
  docker compose exec -T postgres psql -U hitsave -d hitsave_ledger -c 'SELECT game_key, status, omeka_item_id FROM game_ingest ORDER BY updated_at DESC LIMIT 20;'
  ```

- Local bags under `$HOST_OUTPUT/bag/batch/<batch_key>/` are temporary. The prune job deletes
  them 14 days after upload, once it has verified Wasabi ([storage-retention.md](./storage-retention.md)).
