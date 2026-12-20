# Wasabi S3 for Omeka (BagIt unpacked)

Omeka shows preserved packages straight from Wasabi; it stores no copy of their files. Press and dump ingest upload unpacked BagIt trees to the preservation bucket for each ingest kind (`hitsave-press-material`, `hitsave-dumps`, …; see [preservation-wasabi.md](./preservation-wasabi.md)). `hitsave-incoming` is only the contributor inbox, never a preservation target.

## How a package reaches Omeka

1. **Ingest:** `build-bagit-package.py` builds the bag, and `upload-bag-wasabi.py` uploads it.
2. **Ledger:** the ledger records `package_storage_prefix`, `inventory_json` and the temporary local bag under `$HOST_OUTPUT/bag/…`. A job prunes that local bag after it verifies the Wasabi copy.
3. **Omeka:** `register-dip-omeka-api.py` creates the `omeka_dip_package` media with `package_storage_prefix` and `dip_wasabi_uri`.
4. **Browse:** OmekaDipViewer reads the objects over S3 (`dip-s3.config.php`).

## Test stack

The test stack lives in hitsave-omeka-test; see its [dip-wasabi-s3-direct.md](https://github.com/hitsave/hitsave-omeka-test/blob/main/docs/dip-wasabi-s3-direct.md). It uses `docker-compose.s3-direct.yml` and `scripts/shell/render-dip-s3-config.py`.

## Staff AIP URI

`omeka_staff_metadata.py` sets a staff-only `dcterms:relation` URI from the ledger's `package_storage_prefix`.
The list names every **complete** package on the record. Registration and `move_package_to_item.py`
rebuild it; quarantining some of a record's packages (`curation-quarantine-omeka.py`, which also
deletes their package media) and releasing a package (`release_quarantined_package.py`, which
attaches new media) rebuild it through `item_staff_uris.py`. A record quarantined as a whole keeps
its list. To rebuild one record by hand:

```bash
docker compose run --rm -T --no-deps --entrypoint python omeka-catalog \
  /app/scripts/item_staff_uris.py --item <omeka item id>
```
