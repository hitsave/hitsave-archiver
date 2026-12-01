# Disc contents of data-disc dumps

PC, Mac and other computer discs, such as press kits and bonus discs, hold videos, pictures and
documents. When the archive preserves a dump of one of these discs, it also takes those files off
the disc so that visitors can see them on the catalog record. This page explains which discs get
this treatment, where the files are stored, and how the pipeline builds them.

## What archivists see

The disc's Omeka item shows the disc's files the way it shows press material: images, videos (MP4
web copies), documents (PDF web copies) and the file tree. The disc image in the dump's bag stays
the preservation copy, and the archive never changes it. The disc's files go into a second BagIt
package, called the **contents bag**.

Each disc gets one of four display decisions, listed in the next section. Labelled press kits are
`public`. For a disc marked `review`, staff choose `public` or `none` on the ledger's Disc
contents page, and that decision stands when the step runs again. Games, demos and other software are never shown.

## Which discs are shown

`scripts/disc_contents_policy.py` decides from the Redump sidecar and the contributor's folder name:

| Disc | Display |
|---|---|
| Labelled press kit (Edition, Comments or folder name: press kit / press disc / EPK / media kit) | `public` |
| Retailer disc (Redump Title: "Retailer DVD", "Retail Disc", "Trade Kit"…; never the Edition, where "Retail" means the shop release) | `review` |
| Multimedia, Video, Audio, Bonus Discs, Coverdiscs, or unknown category | `review` (staff decide in the ledger) |
| Games, Demos, Applications, Educational, Add-Ons, Preproduction | `none`, even with a press kit label |
| Console and video discs | `skip` |

Labelled press kits and retailer discs are catalogued in the press material item set
(`dump_catalog.press_kit` in omeka-catalog.yaml, `is_press_material` in dump_catalog_omeka.py).

The ledger row holds the decision (`game_ingest.disc_contents_*`, schema/012).

## Where the contents bag is stored

The contents bag goes in the same bucket as the dump, under `disc-contents/` in place of `dumps/`:

```
s3://hitsave-dumps/dumps/Redump/IBM PC compatible/Multimedia/T/<package_id>/          disc image bag
s3://hitsave-dumps/disc-contents/Redump/IBM PC compatible/Multimedia/T/<package_id>/  contents bag
```

This keeps the contents hot when an idle dump's image moves to cold storage, and tools that work
on a dump's prefix (fixity, renames, validation) never see the contents bag.

Contents bag layout:

- `data/<volume label>/…`: the disc's files, with their original names and dates
- `metadata/inventory.json`: for each file path, its size, sha256, mime, kind, `download` (false
  for programs: listed, not downloadable) and `access` (web copy: path, mime, size)
- `metadata/hitsave/access/<key>.mp4|.pdf|.jpg`: web copies, keyed like the viewer (`f<N>`)
- `metadata/hitsave/preview-manifest.json`: grid and display previews (a contact sheet per video,
  the first page per document), `video_file_keys`, `document_file_keys`
- `metadata/submission.json`: source dump, classification, extraction tools, ClamAV summary

## How the pipeline builds it

The remote-intake sweep runs these steps after Omeka registration (`remote_intake_disc_contents`
in `scripts/remote-intake/common.sh`). An admin can rerun each step by hand:

1. `build_disc_contents_bag.py classify --slug S` (ingest-worker) writes the display decision to
   the ledger. Exit 3 means the disc isn't shown.
2. `docker compose run --rm disc-contents --package /data/intake/ready/S --out /output/S`
   (`disc-contents/Dockerfile`, no network) writes the files and web copies under
   `<output>/disc-contents/S/`. It reads raw CD sectors (BIN MODE1/MODE2 2352) through a scratch
   ISO. There is no size cap: a full DVD-ROM needs its size in free space under
   `<output>/disc-contents/` (files + scratch). When a folder holds the same clip in several
   encodes (`_BIG` / `_HD_720p` / `_HI` / `_LO`…), only the best one (resolution label, then size)
   gets an MP4; the others stay downloadable.
3. `build_disc_contents_bag.py build --slug S` (ingest-worker) runs ClamAV over every file
   (malware sets the display to `none`), builds and validates the bag, uploads it with
   verification, and records the ledger prefix and summary.
4. `build_disc_contents_bag.py attach --slug S` (omeka-catalog) adds the Omeka media to the item.
   The media is public only when the display is `public` and the item is public. Reruns refresh
   `previews_version`.
