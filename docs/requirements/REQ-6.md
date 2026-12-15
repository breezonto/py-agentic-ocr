# REQ-6 — Picture-card output mode

## Summary

Add `pocr album --cards picture`, which emits **one card per cropped
illustration** (plus its associated OCR text) instead of one card per PDF page.
This is the node shape needed by canvas consumers such as Plaza's PureRef.

## Motivation

The page-level card model keeps a page image and draws detection boxes over
it. A PureRef board of artbook illustrations instead wants each node to *be* the
cropped illustration, with its caption in the card footer. The crops and masks
already exist in the hybrid pipeline; this requirement promotes them to
first-class cards without changing the default page contract.

## Behaviour

```bash
pocr album book.pdf --out out/ --pictures layout+sam2 --cards picture
```

- Every accepted `pictures[]` entry becomes a card:
  `classification: "picture"`, `image.source: "crop"` (crop pixel dimensions),
  crop-image text association, `bbox_px`/`anchor` relative to the source page,
  `label`/`mode`/`score`/`mask`/`sam_score`, and `source_page`.
- `text_blocks` is empty: the text is in `text`, ready for a footer, and
  overlays are not needed on an already-cropped node.
- A page with no accepted sub-picture gets one node. In picture mode the
  largest page-spanning layout proposal (normally dropped by the 60 % page
  filter) is recovered as a fallback crop; if none exists, the full page is
  emitted (`label: "page"`, `mode: "page"`). Every processed page therefore
  still appears on the board.
- `--cards page` remains the default and the page-mode schema/output is
  unchanged. `--cards picture` without `--pictures` emits one full-page card
  per page.

## Acceptance criteria

- [x] `--cards picture` works with every `--pictures` backend.
- [x] Output validates against `schema/card-model.schema.json` (additive
  `card_unit`, `picture` classification, `crop` image source, and optional
  card-level picture metadata).
- [x] Crop images referenced by cards exist and their dimensions match
  `image.width`/`image.height`.
- [x] Pages without detected sub-pictures produce a crop or full-page fallback.
- [x] `scripts/test-album.sh` covers picture-card output and fallback.
- [x] Page mode and its schema invariants stay unchanged.

## Status

done
