# Packaged DIP previews (metadata/hitsave)

`build-bagit-package.py` puts the browse images for Omeka inside each bag, so Omeka doesn't have to make them on the fly. In the unpacked bag on Wasabi, `metadata/hitsave/` holds browse collages, grid JPEG thumbnails and `preview-manifest.json`. OmekaDipViewer serves these for item browse and the Embla carousel (`fN.thumb` ARK/file URLs). The lightbox and downloads use the full-size members under `data/`.

The settings are in `config/preservation/dip-previews.yaml`; keep them aligned with the Omeka `DipConfig` defaults. `max_image_pixels` raises Pillow's decompression-bomb limit, so large press art still gets thumbnails.

For a package without `preview-manifest.json`, Omeka falls back to making previews on the fly.

## Add previews to older packages

Re-run the bag build and Wasabi upload for an existing press package to add its previews.
