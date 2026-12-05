# Damaged files

Hit Save preserves every file as received, including damaged ones. The archive marks a damaged file
as damaged, so that someone with an intact copy can replace it. A check never stops a package from
being preserved.

## What each status means

Each checked file gets one of three statuses:

- `ok`: the file opened and decoded without errors. A PDF that qpdf repaired without losing
  content is `ok`, with `"detail": "recoverable: …"`.
- `damaged`: the tool reported the file as cut off, corrupt, or not the format its name says.
- `unchecked`: the check couldn't answer, for example because the file has a password, a non-TIFF
  image is over 500 megapixels, or the tool timed out.

## Replace a damaged file

If someone sends an intact copy, check that it is the same file: the same name and content, and
usually a larger size than the cut-off copy. Add the intact copy to the package, and keep the
damaged copy in the payload, because it is what we received.

## The public "Damaged files" page

The archive lists damaged files on its "Damaged files" page (`/s/start/page/damaged-files`). The
page lists each damaged file of a public item with its name, folder, type, size and problem, and
asks visitors with an intact copy to get in touch. A file is listed only if the public Omeka API,
called without a key, returns both its item and its package. So a new package held for review on a
public item stays off the page until someone publishes it.

The Windmill job `f/hitsave/publish_damaged_files_page` rebuilds the page every 3 hours, at 15
minutes past (UTC). An item published from the review queue appears on the page by the next run.
To update the page sooner, run the job by hand in Windmill. Each run replaces the whole page, so
change its wording in `render_html` in `scripts/publish-damaged-files-page.py`, not in the Omeka
admin.

## What is checked

`scripts/file_integrity.py` chooses a check by file extension:

| Kind | Tool | A file is damaged when |
|------|------|------------------------|
| TIFF | `tiffinfo -D` (libtiff) | libtiff can't read or decode a strip or tile on any page |
| Other images (JPEG, PNG, GIF, BMP, WebP, TGA, PCX) | Pillow | It doesn't open, a PNG chunk checksum fails, or the image data ends early |
| PDF | `qpdf --check` | qpdf reports errors, or warnings that mean content is lost (no trailer, a stream it can't recover) |
| Video and audio | `ffprobe`, then `ffmpeg` decoding the whole file (at ingest) or the last 15 seconds (on Wasabi) | ffprobe finds no duration, or any part of what's decoded fails |
| Archives (ZIP, 7z, RAR) | `7zz t` | 7-Zip reports an error |

The archive doesn't check other files, such as disc images, text and programs. It verifies dumps
against their Redump or No-Intro hashes instead.

TIFFs go to libtiff, the reference TIFF library, because Pillow can't open some valid TIFFs
(CMYK with an alpha channel, common in print-ready art) and misses some broken compressed strips.
libtiff reads one strip at a time, so large scans have no size limit. When Pillow can't identify
any other image, a full `ffmpeg` decode decides.

At ingest the files are on local disk, so the archive decodes video and audio in full, which also
finds damage in the middle of a file. A full decode can take minutes for a long video and times
out after an hour (the file is then `unchecked`). For packages already on Wasabi, reading every
video back would be slow and costly, so `check-integrity-wasabi.py` decodes only the last 15
seconds. That finds the commonest damage, a cut-off file, from a few MB of reads.

Seeking 15 seconds from the end of an MPEG file usually lands inside an MP1, MP2 or MP3 audio
frame, and decoding that frame fails even when the file is intact. When the first error comes from
one of these audio decoders, the check decodes the last 15 seconds again with the video only, and
judges the file by the video. Its result says `"detail": "video checked; MPEG audio can't be
checked after a seek"`. A cut that damages only the audio looks the same as an intact file there,
so this check misses it.

## Where results are recorded

- `metadata/inventory.json`: each checked file has an `integrity` record (`status`, `check`,
  `detail`), and `summary.integrity` counts the statuses.
- The ledger's `inventory_json` holds the same records.
- `metadata/premis/validation-*.xml`: a PREMIS `validation` event. Its outcome is `pass`, or
  `fail` with the damaged files listed.

## Check new packages

`build-bagit-package.py` checks every payload file before it makes the bag, and prints each
damaged file in the sweep log. `build_disc_contents_bag.py` runs the same checks on the files
taken from a disc and records them in the contents bag's `metadata/inventory.json`.

## Check packages preserved before the check existed

`scripts/check-integrity-wasabi.py` checks packages on Wasabi. It downloads images, PDFs and
archives, and their bytes must match the bag's `manifest-sha256.txt`. It reads video and audio
from a presigned URL, so ffmpeg fetches only the parts it needs. The script refuses to run if
qpdf, ffprobe, ffmpeg, tiffinfo or 7-Zip is missing.

```sh
docker compose run --rm -T --no-deps -v "$PWD/scripts:/app/scripts:ro" \
  --entrypoint python ingest-worker /app/scripts/check-integrity-wasabi.py \
  [--execute] [--game-key KEY ...] [--kind press_material] [--limit N] [--max-gb 50] [--report out.json] \
  [--recheck-unchecked] [--recheck-damaged] [--recheck-ext EXT[,EXT]] [--disc-contents]
```

- Without `--execute`, the script checks files and prints results but writes nothing. With
  `--execute`, it updates `metadata/inventory.json` on Wasabi, adds the validation event, uploads
  the tagmanifest last, and updates the ledger. It never changes the payload,
  `manifest-sha256.txt` or `bag-info.txt`.
- `--recheck-unchecked` checks files recorded as `unchecked` again.
- `--recheck-damaged` checks `damaged` files again after a checker fix.
- `--recheck-ext tif,tiff` checks every file with those extensions again, whatever its result,
  after a checker change for that format.
- `--disc-contents` checks the dumps' disc-contents bags instead. Their file list lives only in
  the bag, so the results go to the bag on Wasabi, not to the ledger, and they don't appear on the
  public page.

## Publish the "Damaged files" page by hand

`scripts/publish-damaged-files-page.py` builds the page. The Windmill job above runs it with
`--execute`.

```sh
docker compose run --rm -T --no-deps -e HITSAVE_CONFIG_ROOT=/config \
  -v "$PWD/scripts:/app/scripts:ro" -v "$PWD/.generated/damaged-files:/out" \
  --entrypoint python omeka-catalog /app/scripts/publish-damaged-files-page.py --out /out [--execute]
```

Without `--execute`, the script writes `damaged-files.html` to `--out` for review. With
`--execute`, it creates the page, or replaces the page's blocks after saving the old page as JSON
in `--out`. Adding the page to the site menu is a one-time step in the Omeka admin.
