# REQ-2 — Artbook card model and album mode

## Summary

`pocr run` treats a PDF as a stream of text (papers, reports, documents). Art
books are the opposite: pages are full-page picture scans, text is sparse
(captions, cover copy, colophons), and there is no text layer. This
requirement adds a dedicated **`pocr album`** pipeline that turns such PDFs into:

1. `cards.json` — a **card model**: each card is a picture (page image) with its
   associated text blocks, pixel boxes, and normalised anchors, preserving the
   picture/text proximity;
2. `album.md` — a human-readable markdown file with the image and its text per
   page, and stable page anchors;
3. `images/` — the page pictures themselves.

Implemented in **0.3.0**.

The normative schema reference and design tour live in
[docs/CARD_MODEL.md](../CARD_MODEL.md); the machine-readable JSON Schema is
[schema/card-model.schema.json](../../schema/card-model.schema.json).

## Motivation

The two AKIRA Club volumes (130 + 115 pages) are 1:1 page scans: every PDF page
holds exactly one 1280×1585 or 2560×1585 JPEG (`DCTDecode`), no text layer, and
roughly 10–50 OCR lines only on the text/caption pages. Reading them as
articles is meaningless; what matters is the **picture**, the small amount of
text attached to it, and where that text sits relative to the picture.

The card model is also the natural intermediate representation for a future
canvas UI (dsh-plaza's PureRef-style board), where each card becomes an image
element with a text annotation anchored by its normalised position. That
integration is intentionally **out of scope** here; the JSON is shaped to make
it possible later.

## Output layout

```
<out>/
├── index.md                 # album index with page/card counts
├── vol-1/
│   ├── album.md             # human-readable: page image + caption text
│   ├── cards.json           # card model (schema below)
│   └── images/0001.jpg …    # picture per page
└── vol-2/…
```

## Card model (`cards.json`, `schema_version: 1`)

```json
{
  "schema_version": 1,
  "kind": "artbook-cards",
  "album": {
    "title": "Akira Club … Vol 1",
    "source": "/abs/path.pdf",
    "volume": 1,
    "pages": 130,
    "cards": 130,
    "lang": "japan",
    "min_confidence": 0.5,
    "generated_at": "2026-12-14T00:00:00+00:00",
    "generator": {"name": "pocr", "version": "0.3.0"}
  },
  "cards": [
    {
      "id": "p0001",
      "page": 1,
      "classification": "captioned",
      "image": {
        "path": "images/0001.jpg",
        "width": 1280,
        "height": 1585,
        "source": "embedded",
        "dpi": 300.0
      },
      "bbox_pt": [0.0, 0.0, 307.2, 380.4],
      "text": "OTOMO KATSUHIRO\n\nTHE MEMORY OF AKIRA LIVES ON IN OUR HEARTS!\n\nKODANSHA",
      "text_blocks": [
        {
          "zone": "top",
          "bbox_px": [879, 71, 1191, 148],
          "anchor": [0.8086, 0.0691],
          "text": "OTOMO KATSUHIRO",
          "lines": [
            {"text": "OTOMO KATSUHIRO", "score": 0.99,
             "box": [[879, 71], [1191, 71], [1191, 109], [879, 109]]}
          ]
        }
      ],
      "stats": {"lines": 4, "blocks": 2, "text_area_ratio": 0.098},
      "neighbors": {"prev": null, "next": "p0002"}
    }
  ]
}
```

Field semantics:

| Field | Meaning |
|---|---|
| `image` | Page picture. `source: "embedded"` means the PDF's own JPEG was copied byte-for-byte; `"render"` means the page was rasterised at `--dpi`. `dpi` is derived from pixels/page size. |
| `bbox_pt` | Page rectangle in PDF points, for coordinate conversions. |
| `text_blocks[]` | Spatially clustered OCR lines attached to the picture. `bbox_px` is in image pixels; `anchor` is the normalised block centre `[x, y]` (0–1), ready for a canvas. |
| `zone` | `top`, `bottom`, `left`, `right`, or `center` — coarse proximity label. |
| `stats.text_area_ratio` | Sum of block areas ÷ page area; a cheap text-density signal. |
| `classification` | `artwork` (no text), `captioned` (sparse text), or `text` (≥20 lines or ≥15 % text area). |
| `neighbors` | Previous/next card ids for sequential navigation. |

`album.md` mirrors this: an anchor `<a id="p0001">`, an HTML comment
`<!-- pocr-card id=p0001 classification=… blocks=… -->`, the page image, and
the text as blockquote paragraphs.

## Acceptance criteria

- [x] `pocr album PDF… --out DIR` exists as a dedicated mode, separate from
  `pocr run` (paper/article mode).
- [x] Each page becomes a card with its picture and OCR text; text blocks keep
  pixel boxes and normalised anchors (proximity preserved).
- [x] Images are copied byte-exact from embedded JPEGs when a page is a single
  full-page scan; a render fallback exists for other layouts.
- [x] `album.md` is human-readable (image + captions, one section per page) and
  agent-readable (stable ids, HTML comments, links to `cards.json`).
- [x] Both AKIRA volumes transform without errors; counts are reported in
  `index.md` and the CLI summary.
- [x] `cards.json` validates against the published JSON Schema
  (`schema/card-model.schema.json`), checked by `scripts/test-album.sh`.
- [x] The card JSON is shaped for a PureRef-style canvas: image path, page
  order, anchor coordinates, zones, neighbours.
- [x] dsh-plaza's built-in PureRef view imports the album directly (one card box
  per page, OCR and `sam2` picture overlays; implemented in dsh-plaza's
  `docs/requirements/REQ-5.md`).

## Design notes

- **Why page-level cards** — each PDF page is one embedded picture object, so the
  PDF itself defines the picture unit. Splitting collages (e.g. a page of six
  cover reproductions) into sub-pictures would require picture segmentation,
  which is not reliable without a layout model.
- **Sparse-text clustering** — OCR lines are merged into blocks when they are
  vertically stacked (≤1.5 × median line height, horizontal overlap) or side by
  side (same thresholds, vertical overlap). Blocks are sorted top-down; a block
  is treated as vertical Japanese only when its *lines* are taller than wide,
  then ordered right-to-left. (Using the block bbox aspect instead produced
  scrambled text on tall narrow text columns.)
- **Low-confidence noise** — art pages contain incidental letterforms; the
  default `--min-confidence 0.5` drops most, and `classification` exposes the
  remaining text density.
- **No re-render** — using the embedded JPEG avoids both quality loss and the
  cost of rasterising 245 pages; OCR still runs at native 300 dpi.
- **Performance** — measured ~0.48 s/page on the RTX 3060 (det+rec, japan
  model): 48.5 s for volume 1 (130 pages) and 66.8 s for volume 2 (115 pages),
  including image copying. Output: 245 page cards and ~180 MB of JPEGs.

## Known limitations

- One card per page: multi-picture pages (collages, grids of covers) are not
  split into individual picture cards.
- Text printed inside the artwork is both visible in the image and duplicated as
  OCR text in the markdown; no attempt is made to crop or erase it.
- Vertical versus horizontal Japanese is a per-block heuristic; mixed blocks can
  still be ordered imperfectly.
- `classification` is approximate (big display type inflates the text-area
  ratio; line count compensates).
- Card images are full page scans, including margins; there is no automatic
  trim or deskew.

## Future work

1. **Richer PureRef board support** — beyond the current page-card boxes:
   per-picture card boxes, mask/alpha compositing on the board, and saved board
   presets.
2. **Picture segmentation** — detect multiple pictures per page (grids of
   covers, collages) and emit one card per picture with the nearest caption
   blocks, using a layout/picture detector rather than page-level cards.
3. **Caption pairing across spreads** — associate captions on the facing page
   when a spread is split into two page-ordered cards.
4. **Text cleanup** — use `rec_boxes` and font-size heuristics to separate
   headings, captions, and marginalia, and to normalise line joins for Japanese
   (no spaces) versus Latin (space-joined).
5. **Image optimisation** — optional trim/deskew and WebP output for smaller
   boards.

## Status

done (v0.3.0) — page-level card model, markdown, image extraction, CLI mode,
tests, and dsh-plaza PureRef import. Collage splitting and richer board
features remain future work.
