# Public repositories: split and secrets

HitSave splits its code across public and private repos so no credential ever lands in a public one. This page lists the repos, what stays out of this one, and how to scan before you push.

## Published repos

| Repo | Visibility | Contents |
|------|------------|----------|
| [hitsave-archiver](https://github.com/hitsave/hitsave-archiver) | Public (Apache-2.0) | Ingest worker, BagIt scripts, Compose stack, schema, CI fixtures (Python/Postgres: [Chainguard](https://images.chainguard.dev/) `cgr.dev`; ClamAV: Docker Hub) |
| [hitsave-archiver-config](https://github.com/hitsave/hitsave-archiver-config) | Private | Wasabi, Omeka API, MobyGames credentials; `preservation/database.yaml`; host paths; intake, ledger and Windmill config |
| [hitsave-intake](https://github.com/hitsave/hitsave-intake) | Private | Drive and Wasabi inbox polling, download, sidecar checksum verification; installs the shared `hitsave-dump-sidecars` package from this repo |
| [hitsave-omeka-test](https://github.com/hitsave/hitsave-omeka-test) | Public (Apache-2.0) | Local Omeka S stack, theme/DIP QA, prod mirror scripts |
| [hitsave-archive-theme](https://github.com/hitsave/hitsave-archive-theme) | Public (GPL-3.0-or-later) | Foundation overlay theme build |
| [omeka-dip-viewer](https://github.com/hitsave/omeka-dip-viewer) | Public (Apache-2.0) | Omeka S module `OmekaDipViewer`: BagIt browse on Wasabi S3 (`omeka_dip_package`) |

## What never goes into the public archiver

Real credentials live only in `hitsave-archiver-config`, which Compose mounts at `/config/secrets` and as `preservation/database.yaml`. To build that tree from templates (`config/secrets/*.example`, `config/preservation/database.yaml.example`, `config/host.env.example`), see [operator-config.md](./operator-config.md). The committed policy YAML (paths, limits, upload targets) is described in [config-contract.md](./config-contract.md).

The public archiver clone ignores these operator batch files:

- `config/preservation/batch.yml`, `game.yml`, `generated/` (batch expand output)
- `config/preservation/generated.env` (rendered from the private `database.yaml`)

The Omeka test stack's operator files live in hitsave-omeka-test (see that repo's `.gitignore`).

CI builds `.ci/private-config/` from `config/**/*.example` with `scripts/bootstrap-private-config-from-examples.sh --force`. That folder is gitignored and never holds live keys.

## Bootstrap a clone

```bash
./scripts/ensure-local-config.sh
```

## Scan for secrets before you push

```bash
git grep -iE 'key_credential|secret_access|password.*[0-9]{6}|BEGIN (RSA|OPENSSH)|AKIA[0-9A-Z]{16}' \
  -- ':!*.example' ':!docs/'
```

No output means no match. If a credential ever appeared in public git history, rotate it.
