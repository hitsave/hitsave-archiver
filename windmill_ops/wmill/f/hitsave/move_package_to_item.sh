#!/usr/bin/env bash
# Move one package (bag) to another Omeka item: scripts/move_package_to_item.py --execute.
# The JSON backups of both items and the old media go to <HOST_OUTPUT>/omeka-register/package-moves/.
# shellcheck shell=bash
# arguments of the form X="$I" are parsed as parameters X of type string
game_key="$1"
to_item="$2"
allow_empty_source="${3:-false}"
# shellcheck disable=SC1091
source /run/hitsave/hitsave-bootstrap.sh

: "${game_key:?game_key required (the ledger package to move)}"
[[ "${to_item:-}" =~ ^[0-9]+$ ]] || { echo "to_item must be an Omeka item id, got: ${to_item:-}" >&2; exit 2; }
backups="${HOST_OUTPUT:?set HOST_OUTPUT in host.env}/omeka-register/package-moves"
mkdir -p "$backups"

args=(--game-key "$game_key" --to-item "$to_item" --execute)
if [[ "${allow_empty_source:-false}" == "true" ]]; then
  args+=(--allow-empty-source)
fi

archiver_compose run --rm -T --no-deps \
  -v "$ARCHIVER_HOST_PATH/scripts:/app/scripts:ro" \
  -v "$backups:/backups" \
  --entrypoint python omeka-catalog /app/scripts/move_package_to_item.py "${args[@]}"
