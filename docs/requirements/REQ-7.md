# REQ-7 — Crop by the SAM 2 mask bounding box

## Summary

Revise `--pictures layout+sam2` so an accepted SAM 2 mask **defines the crop
rectangle** instead of turning the crop into an alpha cutout. The saved image
is an opaque rectangle of the original page; the mask remains a sidecar.

## Motivation

The first hybrid implementation clipped each layout box with the mask as
alpha, so illustrations looked "cut out" by the mask: object edges were
transparent and transparent background pixels remained inside the crop. For
an artbook node the useful unit is a clean rectangular illustration crop. The
mask still tells us where the illustration is, so its tight bounding box is
the natural crop rectangle.

## Behaviour

- The layout box is the SAM 2 box prompt (recall is still proposal-bound).
- The mask is clipped to the prompt box and accepted under the existing
  `sam_score` / ≥ 15 % fill checks.
- For an accepted mask, compute its tight page-pixel bounding box inside the
  prompt. That rectangle becomes the picture's `bbox_px`/`anchor` and the
  crop; a degenerate (< 20 px) bbox falls back to the layout box.
- The crop is saved as an opaque JPEG (`images/<page>-NN.jpg`), not an RGBA
  PNG. The grayscale mask is saved at the same dimensions as a sidecar
  (`...-mask.png`); `mode: "sam2"`, `mask`, and `sam_score` remain.
- Text association uses the tightened picture rectangle.
- `--pictures layout` and the page-card/picture-card envelopes are unchanged.

## Acceptance criteria

- [x] Accepted SAM 2 regions set `bbox_px` to the tight mask bbox.
- [x] Crop files are opaque JPEGs of the page at that bbox; no alpha cutout.
- [x] Mask sidecars exist with the same dimensions as their crop.
- [x] `scripts/test-album.sh` checks the mask-bbox helper.
- [x] Schema docs/invariants describe the crop as opaque and the mask as a
  sidecar rather than alpha.

## Status

done

## Supersedes

The alpha-crop semantics in [REQ-5](REQ-5.md). The detection/recall findings in
REQ-5 and the full-corpus evaluation remain valid; their RGBA crop metrics are
historical.
