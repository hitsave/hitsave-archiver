#!/usr/bin/env bash
set -euo pipefail
RI="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=common.sh
source "$RI/common.sh"
remote_intake_load_host_env
remote_intake_acquire_lock
ARCHIVER="$(remote_intake_archiver_root)"
GDRIVE="$(remote_intake_gdrive_root)"
BUNDLE="$(remote_intake_bundle_root)"
GEN="${HITSAVE_REMOTE_INTAKE_LOG_DIR:-$ARCHIVER/.generated}"
mkdir -p "$GEN"

# For each package in the Wasabi incoming lanes (redump/, no-intro/, other-dumps/, press-material/): stage → ingest →
# prod Omeka, then move it to processed/{lane}/ once the ledger says complete.
BUNDLE="$(remote_intake_bundle_root)"


LOG="$GEN/run-wasabi-redump-per-folder.log"
POLL_JSON="$GEN/wasabi-redump-poll.json"




READY="${HOST_INTAKE}/ready"

exec > >(tee -a "$LOG") 2>&1
echo "=== Wasabi Redump per-folder pipeline started $(date -Is) ==="

remote_intake_archiver_compose up -d postgres clamav >/dev/null

mapfile -t pairs < <("$RI/wasabi-redump-poll-packages.sh")
echo "packages on Wasabi: ${#pairs[@]}"

ledger_status_for_slug() {
  local slug="$1"
  local slug_sql="${slug//\'/\'\'}"
  remote_intake_archiver_compose run --rm -T psql -U hitsave -d hitsave_ledger -tAc \
    "SELECT COALESCE(status,'')
     FROM game_ingest
     WHERE ${REMOTE_INTAKE_KINDS_SQL}
       AND (source_path LIKE '%/${slug_sql}' OR source_path LIKE '%/${slug_sql}/%')
     ORDER BY (status = 'complete') DESC, game_key
     LIMIT 1" </dev/null 2>/dev/null \
    | tr -d '[:space:]' || true
}

register_omeka() {
  local slug="$1" lane="${2:-}"
  local rc=0
  "$RI/register-dump-omeka.sh" --slug "$slug" || rc=$?
  if [[ "$rc" -eq 0 ]]; then
    echo "--- omeka ok $slug ---"
    if [[ "$(remote_intake_lane_kind "$lane")" == dump ]]; then
      remote_intake_disc_contents "$slug"  # data-disc dumps only; press material has no disc
    fi
  elif [[ "$rc" -eq 3 ]]; then
    echo "--- omeka held for review: $slug (an existing item describes the same disc; see the Ledger) ---"
  else
    echo "WARN: omeka register failed for $slug $(date -Is)"
  fi
}

# Incoming bucket name, as intake saw it (the worker can't read the private intake config).
INCOMING_BUCKET="$(python3 -c "import json,sys; print(json.load(open(sys.argv[1])).get('bucket') or '')" "$POLL_JSON" 2>/dev/null || true)"

# Ledger complete: register in Omeka, then move the inbox copy to processed/{lane}/ (Wasabi MOVE,
# verified). Omeka retries work from the ledger, so a failed registration doesn't block the move.
finish_complete() {
  local slug="$1" lane="$2" src="$3" name="$4"
  register_omeka "$slug" "$lane"
  if [[ -z "$INCOMING_BUCKET" ]]; then
    echo "WARN: incoming bucket unknown; not moving $name to processed/"
    return
  fi
  if remote_intake_archiver_compose run --rm -T --no-deps \
    -v "$(remote_intake_archiver_compose_dir)/scripts:/app/scripts:ro" \
    --entrypoint python ingest-worker /app/scripts/remote-intake/move_wasabi_package_to_processed.py \
    --bucket "$INCOMING_BUCKET" --source-prefix "$src" --package-folder-name "$name" --lane "$lane"; then
    echo "--- moved to processed/$(remote_intake_lane_folder "$lane")/: $name ---"
  else
    echo "WARN: move to processed/$(remote_intake_lane_folder "$lane")/ failed for $name (stays in the inbox; retried next sweep)"
  fi
}

for pair in "${pairs[@]}"; do
  IFS=$'\t' read -r source_prefix lane pkg_name slug <<< "$pair"
  if [[ "$source_prefix" == "." ]]; then
    source_prefix=""
  fi
  if [[ -z "$slug" || -z "$pkg_name" ]]; then
    echo "WARN: skip malformed poll line: $pair"
    continue
  fi
  if ! remote_intake_ready_source_guard "$READY" "$slug" \
    --wasabi-prefix "${source_prefix:+$source_prefix/}$pkg_name"; then
    continue
  fi
  cfg="$READY/$slug/game.ingest.yaml"

  if [[ -f "$cfg" ]]; then
    game_key="$(python3 -c "import yaml; print(yaml.safe_load(open('$cfg'))['game_key'])")"
  else
    game_key="$slug"
  fi

  status="$(ledger_status_for_slug "$slug")"
  if [[ "$status" == "complete" ]]; then
    echo "SKIP ingest (ledger complete): $slug"
    finish_complete "$slug" "$lane" "$source_prefix" "$pkg_name"
    continue
  fi
  if [[ "$status" == "quarantine" ]]; then
    # Virus or content-policy hit, or a manual quarantine: never re-ingest automatically.
    echo "SKIP (ledger quarantine; see the ledger's Health page): $slug"
    continue
  fi

  echo ""
  echo "=== package $slug ($game_key) ledger=${status:-none} $(date -Is) ==="

  if [[ ! -f "$cfg" ]]; then
    echo "--- stage from Wasabi ${source_prefix:+$source_prefix/}$pkg_name ---"
    # Exit 3 = not ready yet (still uploading, or unchanged since it last failed); not a failure.
    rc=0
    remote_intake_gdrive_compose run --rm -T --user 1000:1000 intake process-wasabi \
      --source-prefix "$source_prefix" \
      --package-folder-name "$pkg_name" \
      --lane "$lane" \
      --game-key "$slug" \
      --config-root /config || rc=$?
    if [[ $rc -eq 0 ]]; then
      echo "--- staged $slug ---"
    elif [[ $rc -eq 3 ]]; then
      echo "--- not ready yet: $slug (see reason above) ---"
      continue
    else
      echo "--- FAILED stage $slug (skip ingest; details in intake failed/$slug/error.txt) ---"
      continue
    fi
    cfg="$READY/$slug/game.ingest.yaml"
    if [[ ! -f "$cfg" ]]; then
      echo "--- no game.ingest.yaml after process-wasabi; skip ingest ---"
      continue
    fi
    status="$(ledger_status_for_slug "$slug")"
    if [[ "$status" == "complete" ]]; then
      echo "SKIP ledger complete after stage: $slug"
      finish_complete "$slug" "$lane" "$source_prefix" "$pkg_name"
      continue
    fi
  else
    echo "--- already staged; ingest pending ---"
  fi

  if ! remote_intake_scan_then_menu "$slug" "$lane"; then
    echo "=== FAILED scan $slug $(date -Is) ==="
    continue
  fi
  echo "--- ingest (BagIt + Wasabi preservation) $slug ---"
  if remote_intake_ingest_or_reject "$slug" "$lane"; then
    echo "=== done ingest $slug $(date -Is) ==="
    if [[ "$(ledger_status_for_slug "$slug")" == "complete" ]]; then
      finish_complete "$slug" "$lane" "$source_prefix" "$pkg_name"
    else
      register_omeka "$slug" "$lane"
    fi
  else
    echo "=== FAILED ingest $slug $(date -Is) ==="
  fi
done

remote_intake_sync_rejections
echo "=== Wasabi Redump per-folder pipeline finished $(date -Is) ==="
