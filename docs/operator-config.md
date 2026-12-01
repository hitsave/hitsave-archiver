# Operator config: private checkout and examples

The preservation stack needs credentials and host paths that never go into this public repo.
This page shows how to build that private config from the templates here. For which file owns
each path, default and limit, see [config-contract.md](./config-contract.md).

Preservation Compose mounts a private config directory at `/config/secrets` and overlays
`/config/preservation/database.yaml`. Operators keep that directory in a separate checkout:
[hitsave-archiver-config](https://github.com/hitsave/hitsave-archiver-config) for Hit Save, or
any path you set with `HITSAVE_PRIVATE_CONFIG`.

Every template for that layout lives in this repo, under `config/**/*.example`, plus the host
path exports below.

## Create the private config automatically

From the public clone of this repo, run:

```bash
./scripts/ensure-local-config.sh
```

The script creates a sibling `../hitsave-archiver-config` (or uses `HITSAVE_PRIVATE_CONFIG`) and
copies each missing file from the matching `*.example` in the table below. Replace `REPLACE_ME`
and the example passwords before production use.

CI and the laptop Compose overrides (`docker-compose.ci.yml`) use the same templates:
`./scripts/bootstrap-private-config-from-examples.sh --force` writes the gitignored
`.ci/private-config/` before tests, so there are no duplicate committed copies.

Then write the preservation stack's env file (`config/preservation/generated.env`) from the
private `preservation/database.yaml`. The script needs Python with PyYAML, so run it in a
container instead of on the host:

```bash
docker run --rm -u "$(id -u):$(id -g)" -e HOME=/tmp \
  -v "$PWD:/repo" -v "$(realpath "${HITSAVE_PRIVATE_CONFIG:-../hitsave-archiver-config}"):/private:ro" \
  -e HITSAVE_PRIVATE_CONFIG=/private -w /repo python:3.12-slim-bookworm \
  sh -c 'pip install --quiet --user --disable-pip-version-check pyyaml && python scripts/sync-preservation-config.py'
```

It prints `Wrote /repo/config/preservation/generated.env` when it succeeds.

## Private checkout layout

Your private git repo or local directory holds this tree:

```text
hitsave-archiver-config/
  host.env                    # optional; not created by ensure-local-config.sh
  secrets/
    wasabi-credentials.yaml
    mobygames-credentials.yaml
    omeka-api-credentials-local.yaml
    omeka-api-credentials-prod.yaml
    windmill-ledger.token   # Windmill API token for the ledger's /ops job list (mode 644)
  preservation/
    database.yaml
    lane-inventory.yaml       # optional; Drive IDs / Wasabi prefixes, not in git
    wasabi-redump-intake.yaml # optional; Wasabi incoming roots for Redump
```

## Example files in this repo (hitsave-archiver)

| File you maintain | Copy from (this repo) |
|-------------------|------------------------|
| `secrets/wasabi-credentials.yaml` | [`config/secrets/wasabi-credentials.yaml.example`](../config/secrets/wasabi-credentials.yaml.example) |
| `secrets/mobygames-credentials.yaml` | [`config/secrets/mobygames-credentials.yaml.example`](../config/secrets/mobygames-credentials.yaml.example) |
| `secrets/omeka-api-credentials-local.yaml` | [`config/secrets/omeka-api-credentials-local.yaml.example`](../config/secrets/omeka-api-credentials-local.yaml.example) |
| `secrets/omeka-api-credentials-prod.yaml` | [`config/secrets/omeka-api-credentials-prod.yaml.example`](../config/secrets/omeka-api-credentials-prod.yaml.example) |
| `secrets/windmill-ledger.token` | [`config/secrets/windmill-ledger.token.example`](../config/secrets/windmill-ledger.token.example). Create the token in the Windmill UI under Settings → Account → Tokens; one line, no quotes. |
| `preservation/database.yaml` | [`config/preservation/database.yaml.example`](../config/preservation/database.yaml.example) |
| `preservation/lane-inventory.yaml` | [`config/preservation/lane-inventory.template.yaml`](../config/preservation/lane-inventory.template.yaml) |
| `preservation/wasabi-redump-intake.yaml` | [`config/preservation/wasabi-redump-intake.yaml.example`](../config/preservation/wasabi-redump-intake.yaml.example) |
| `host.env` (shell exports for `HOST_*`) | [`config/host.env.example`](../config/host.env.example) |
| `ledger.yaml` | [`config/ledger.yaml.example`](../config/ledger.yaml.example). Set `ops.windmill.api_url` to a host the ledger container can reach; `/correct` runs the Windmill script named in `correct_catalog_script`. Mounted at `/run/hitsave/ledger.yaml`. |
| `windmill/.env`, `windmill/worker-paths.env` | [`windmill_ops/docker/.env.example`](../windmill_ops/docker/.env.example), [`worker-paths.env.example`](../windmill_ops/docker/worker-paths.env.example). Symlink `.env` as `windmill_ops/docker/.env`; see [windmill_ops/README.md](../windmill_ops/README.md). |
| `intake/{host.env,intake.yaml,gdrive.yaml}` | hitsave-intake `config/*.example`. Remote intake mounts these into the intake container. |
| `intake/secrets/gdrive-service-account.json` | Google Cloud service account key. Mounted alone as `/secrets` in the intake container, which keeps the Wasabi and Omeka keys out of it. |

Compose mounts the private `omeka-catalog.yaml` at `/config/omeka-catalog.yaml`. To use local
credentials against test Omeka, copy `hitsave-archiver-config/omeka-catalog.test.yaml` over
`omeka-catalog.yaml`. Production batches and `register-dump-omeka.sh` use `omeka-catalog.yaml`,
which points to `secrets/omeka-api-credentials-prod.yaml` and `https://archive.hitsave.org/api`.

To copy the templates by hand instead, set the two checkout paths at the top and run:

```bash
PRIVATE=~/hitsave-archiver-config
ARCHIVER=~/hitsave-archiver
mkdir -p "${PRIVATE?}/secrets" "${PRIVATE?}/preservation" && \
cp "${ARCHIVER?}/config/secrets/wasabi-credentials.yaml.example" "$PRIVATE/secrets/wasabi-credentials.yaml" && \
cp "$ARCHIVER/config/secrets/mobygames-credentials.yaml.example" "$PRIVATE/secrets/mobygames-credentials.yaml" && \
cp "$ARCHIVER/config/secrets/omeka-api-credentials-local.yaml.example" "$PRIVATE/secrets/omeka-api-credentials-local.yaml" && \
cp "$ARCHIVER/config/secrets/omeka-api-credentials-prod.yaml.example" "$PRIVATE/secrets/omeka-api-credentials-prod.yaml" && \
cp "$ARCHIVER/config/preservation/database.yaml.example" "$PRIVATE/preservation/database.yaml" && \
cp "$ARCHIVER/config/preservation/wasabi-redump-intake.yaml.example" "$PRIVATE/preservation/wasabi-redump-intake.yaml" && \
cp "$ARCHIVER/config/host.env.example" "$PRIVATE/host.env"
```

Edit every copied file, then load the host paths with `source "$PRIVATE/host.env"`.

## Operator YAML in the public archiver clone (gitignored)

These files stay in your hitsave-archiver working tree, not in the private repo. Copy them from
the examples in this repo:

| File | Example |
|------|---------|
| `config/preservation/game.yml` | [`config/preservation/game.yml.example`](../config/preservation/game.yml.example) |
| `config/preservation/batch.yml` | [`config/preservation/batch.yml.example`](../config/preservation/batch.yml.example). `source_subpath` is relative to [`ingest.yaml`](../config/preservation/ingest.yaml) `paths.press_material_root`; expand it with [`batch-expand-preservation.sh`](../scripts/batch-expand-preservation.sh). |

The committed policy files hold no secrets: [`config/omeka-catalog.yaml`](../config/omeka-catalog.yaml),
[`config/preservation/ingest.yaml`](../config/preservation/ingest.yaml) and
[`config/preservation/submissions.yaml`](../config/preservation/submissions.yaml).

## Test Omeka (hitsave-omeka-test)

The Omeka admin and database settings are separate from the preservation secrets. Their examples
live in [hitsave-omeka-test](https://github.com/hitsave/hitsave-omeka-test) under
`config/omeka-test/*.example`; run `./scripts/ensure-local-config.sh` there. Uploads to test Omeka
still use `secrets/omeka-api-credentials-local.yaml` from the private checkout above.

For end-to-end DIP QA, see [hitsave-omeka-test `docs/build-real-dip.md`](https://github.com/hitsave/hitsave-omeka-test/blob/main/docs/build-real-dip.md).

## See also

- [remote-intake-lanes.md](./remote-intake-lanes.md): intake lanes and the private lane inventory
- [public-repos.md](./public-repos.md): repo split and git hygiene
- [portable-submissions.md](./portable-submissions.md): zip intake paths (`HOST_SUBMISSIONS`)
