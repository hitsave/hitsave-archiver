#!/usr/bin/env bash
# Release one package from quarantine: scripts/release_quarantined_package.py --execute.
# shellcheck shell=bash
# arguments of the form X="$I" are parsed as parameters X of type string
game_key="$1"
# shellcheck disable=SC1091
source /run/hitsave/hitsave-bootstrap.sh

: "${game_key:?game_key required (the quarantined ledger package)}"

archiver_compose run --rm -T --no-deps \
  -v "$ARCHIVER_HOST_PATH/scripts:/app/scripts:ro" \
  --entrypoint python omeka-catalog /app/scripts/release_quarantined_package.py \
  --game-key "$game_key" --execute
