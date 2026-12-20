# Dev variant: pip, apk (ffmpeg, docker CLI, libpq), and Siegfried for preservation ingest.
FROM cgr.dev/chainguard/python:latest-dev

USER root

ARG SIEGFRIED_VERSION=1.11.9
# Release assets use 1-11-9, not 1.11.9, in the zip filename.
ARG SIEGFRIED_RELEASE=1-11-9
RUN apk add --no-cache \
      ca-certificates \
      curl \
      docker-cli \
      ffmpeg-7 \
      libpq-16 \
      7zip \
      poppler-utils \
      qpdf \
      tiff \
    && curl -fsSL -o /tmp/siegfried.zip \
      "https://github.com/richardlehane/siegfried/releases/download/v${SIEGFRIED_VERSION}/siegfried_${SIEGFRIED_RELEASE}_linux64.zip" \
    && 7zz x -y "/tmp/siegfried.zip" "sf" -o/usr/local/bin \
    && chmod +x /usr/local/bin/sf \
    && rm -f /tmp/siegfried.zip \
    && sf -update

WORKDIR /app

COPY ingest-worker/requirements.txt /app/requirements.txt
# --only-binary=lxml: lxml (via ddgs) needs libxml2/libxslt headers to build from source, which this image
# lacks, and a release can ship as source only for hours (6.2.1, 2026-11-29). Take the newest lxml wheel.
# Not --prefer-binary: that also swaps source-only pure-Python releases (bagit 1.9.0) for older wheels.
RUN pip install --no-cache-dir --only-binary=lxml -r /app/requirements.txt
# Shared Redump/No-Intro sidecar parsers (hitsave-intake pins the same package by commit).
COPY packages/hitsave-dump-sidecars /tmp/hitsave-dump-sidecars
RUN pip install --no-cache-dir /tmp/hitsave-dump-sidecars && rm -rf /tmp/hitsave-dump-sidecars

COPY scripts/batch-expand-preservation.py \
    scripts/batch_manifest.py \
    scripts/build-bagit-package.py \
    scripts/dip_package_previews.py \
    scripts/apply_dvd_menu_bag_previews.py \
    scripts/rank_dvd_menu_vlm.py \
    scripts/refresh_bag_previews_wasabi.py \
    scripts/add_catalogue_scans_wasabi.py \
    scripts/reset-batch-manifest-ledger.py \
    scripts/upload-bag-wasabi.py \
    scripts/upload_bag_wasabi.py \
    scripts/s3_etag.py \
    scripts/discord_digest.py \
    scripts/validate_dump_wasabi_packages.py \
    scripts/audit_dump_title_slugs.py \
    scripts/rename_dump_package_slug.py \
    scripts/sync_dump_bag_metadata_from_ledger.py \
    scripts/disc_contents_policy.py \
    scripts/build_disc_contents_bag.py \
    scripts/wasabi_rename.py \
    scripts/export-preservation-catalog.py \
    scripts/config_require.py \
    scripts/yaml_config.py \
    scripts/omeka_catalog_common.py \
    scripts/host_paths.py \
    scripts/read-host-path-config.py \
    scripts/submission_sources.py \
    scripts/intake_source.py \
    scripts/preservation_common.py \
    scripts/ingest_kind.py \
    scripts/dump_classify.py \
    scripts/dump_catalog_omeka.py \
    scripts/donor_provenance.py \
    scripts/dump_platforms.py \
    scripts/apply_dump_catalog_omeka.py \
    scripts/dump_catalog_match.py \
    scripts/batch_ledger.py \
    scripts/ledger_health_report.py \
    scripts/package_identity.py \
    scripts/package_ledger.py \
    scripts/format_identification.py \
    scripts/premis_events.py \
    scripts/package_lock.py \
    scripts/bag_manifest.py \
    scripts/rights_access.py \
    scripts/file_integrity.py \
    scripts/damaged_listing.py \
    scripts/source_content_policy.py \
    scripts/normalize_display_title.py \
    scripts/ingest-folder.py \
    scripts/premis_virus_check.py \
    scripts/virus_scan_cache.py \
    scripts/clamav_full_scan.py \
    scripts/archive_scan.py \
    scripts/udf_extents.py \
    scripts/fixity-check.py \
    scripts/omeka_dip_media.py \
    scripts/omeka_attach_existing.py \
    scripts/omeka_key_redaction.py \
    scripts/catalog_registration.py \
    scripts/omeka_external_dip.py \
    scripts/dip_mount_preflight.py \
    scripts/omeka_staff_metadata.py \
    scripts/register-dip-omeka-api.py \
    scripts/press_material_description.py \
    scripts/moby_omeka_fields.py \
    scripts/apply-moby-metadata-omeka.py \
    scripts/strip-moby-catalog-omeka.py \
    scripts/strip-moby-ddg-mismatches-omeka.py \
    scripts/curation-quarantine-omeka.py \
    scripts/item_staff_uris.py \
    scripts/release_quarantined_package.py \
    scripts/job_steps.py \
    scripts/set-omeka-visibility.py \
    scripts/patch-press-catalog-omeka-and-bag.py \
    scripts/correct-catalog-item.py \
    scripts/moby_resolve.py \
    scripts/moby_page_scrape.py \
    scripts/moby_web_search.py \
    scripts/apply-moby-ad-blurbs-from-web.py \
    scripts/moby_enrich_game.py \
    scripts/reset-batch-ledger.py \
    scripts/submission_common.py \
    scripts/ingest-submission.py \
    scripts/redump_info_lookup.py \
    scripts/apply-external-dip-omeka.py \
    scripts/attach_dump_external_dip_omeka.py \
    scripts/move_package_to_item.py \
    /app/scripts/

ENTRYPOINT ["python", "/app/scripts/ingest-folder.py"]
