#!/usr/bin/env bash
# Patch Omeka catalog fields for one item (optional title, alternative titles, Moby URL, description, developer, publisher, donor).
# shellcheck shell=bash
# arguments of the form X="$I" are parsed as parameters X of type string
omeka_ref="$1"
title="${2:-}"
moby_url="${3:-}"
clear_moby_url="${4:-false}"
description="${5:-}"
developer="${6:-}"
clear_developer="${7:-false}"
publisher="${8:-}"
clear_publisher="${9:-false}"
reset_ledger_moby="${10:-true}"
former_title="${11:-}"
correction_summary="${12:-}"
execute="${13:-true}"
donor="${14:-}"
clear_donor="${15:-false}"
alternative_title="${16:-}"
clear_alternative_title="${17:-false}"
# shellcheck disable=SC1091
source /run/hitsave/hitsave-bootstrap.sh

: "${omeka_ref:?omeka_ref required (Omeka item id or /item/<id> URL)}"

args=(--omeka-ref "$omeka_ref")
[[ -n "${title:-}" ]] && args+=(--title "$title")
[[ -n "${moby_url:-}" ]] && args+=(--moby-url "$moby_url")
if [[ "${clear_moby_url:-false}" == "true" ]]; then
  args+=(--clear-moby-url)
fi
# Omit --description when empty so --clear-moby-url can restore press-kit text (the ledger app follows the same rule).
if [[ -n "${description:-}" ]]; then
  args+=(--description "$description")
fi
[[ -n "${developer:-}" ]] && args+=(--developer "$developer")
if [[ "${clear_developer:-false}" == "true" ]]; then
  args+=(--clear-developer)
fi
[[ -n "${publisher:-}" ]] && args+=(--publisher "$publisher")
if [[ "${clear_publisher:-false}" == "true" ]]; then
  args+=(--clear-publisher)
fi
[[ -n "${donor:-}" ]] && args+=(--donor "$donor")
if [[ "${clear_donor:-false}" == "true" ]]; then
  args+=(--clear-donor)
fi
# One title per line: a title can contain commas.
while IFS= read -r line; do
  if [[ -n "${line//[[:space:]]/}" ]]; then
    args+=("--alternative-title=$line")
  fi
done <<<"$alternative_title"
if [[ "${clear_alternative_title:-false}" == "true" ]]; then
  args+=(--clear-alternative-title)
fi
if [[ "${reset_ledger_moby:-true}" == "false" ]]; then
  args+=(--no-reset-ledger-moby)
fi
[[ -n "${former_title:-}" ]] && args+=(--former-title "$former_title")
[[ -n "${correction_summary:-}" ]] && args+=(--correction-summary "$correction_summary")
if [[ "${execute:-true}" != "false" ]]; then
  args+=(--execute)
fi

archiver_compose run --rm --entrypoint python omeka-catalog \
  /app/scripts/correct-catalog-item.py "${args[@]}"
