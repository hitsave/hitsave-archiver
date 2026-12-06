#!/usr/bin/env bash
# Copy Omeka's original files and assets from the Wasabi bucket omeka to S3 Glacier Deep Archive,
# checking each original's SHA-256 against Omeka on the way (scripts/glacier-copy-omeka.py,
# docs/glacier-copy.md "Omeka media"). Runs in the omeka-catalog service, which mounts
# omeka-catalog.yaml for the Omeka API.
# shellcheck shell=bash
# arguments of the form X="$I" are parsed as parameters X of type string
execute="${1:-true}"
max_files="${2:-5000}"
max_gb="${3:-200}"
verify_target="${4:-false}"
# shellcheck disable=SC1091
source /run/hitsave/hitsave-bootstrap.sh

args=(--max-files "$max_files" --max-gb "$max_gb")
[[ "$execute" != "false" ]] && args+=(--execute)
[[ "$verify_target" == "true" ]] && args+=(--verify-target)

# Scripts mounted from the checkout so the job does not depend on the image contents.
archiver_compose run --rm -T --no-deps \
  -v "$ARCHIVER_HOST_PATH/scripts:/app/scripts:ro" \
  --entrypoint python omeka-catalog /app/scripts/glacier-copy-omeka.py "${args[@]}"
