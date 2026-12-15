# py-agentic-ocr — The Artbook Card Model (schema v1)

This document explains the JSON produced by `pocr album`. It is both a
**reference** (field-by-field contract) and a **tour** of the design decisions,
so the model can be extended without breaking consumers.

The machine-readable schema is
[`schema/card-model.schema.json`](../schema/card-model.schema.json) (JSON Schema
draft 2020-12). The requirement that motivated it is
[REQ-2](requirements/REQ-2.md).

---

## 1. The mental model

An artbook page is a **picture that may carry a little text**. The card model
makes that unit explicit:

```
                    ┌──────────────────────────── card ───────────────────────────┐
                    │                                                             │
                    │   image:  images/0001.jpg   (1280 × 1585 px, 300 dpi)        │
                    │   ┌──────────────────────────────────────────────────────┐  │
                    │   │  "OTOMO KATSUHIRO"        ← text_block, zone: top    │  │
                    │   │                                                      │  │
                    │   │              [ artwork ]                             │  │
                    │   │                                                      │  │
                    │   │  "THE MEMORY OF AKIRA …"  ← text_block, zone: bottom │  │
                    │   └──────────────────────────────────────────────────────┘  │
                    │   text_blocks[] carry bbox_px + anchor → proximity data      │
                    │   id = p0001 · page = 1 · classification = captioned         │
                    └─────────────────────────────────────────────────────────────┘
```

A card is deliberately **flat** by default:

- one **image** (the page picture),
- zero or more **text blocks**, each with geometry,
- a few **derived stats** and **navigation links**.

There is no nested "picture → caption → words" tree. Flat cards are easy to
index, diff, filter, and lay out on a canvas. The hierarchy is reconstructed
when needed (`card.text_blocks[].lines` keeps the OCR provenance).

When a page contains several isolated illustrations, `--pictures layout` adds an
optional `pictures[]` array of cropped sub-pictures, each with its own
captions. The page card stays the parent and remains the fallback.

`--cards picture` flips the card unit: **the card is the cropped illustration**
(or, when a page has no detected sub-picture, a full-page fallback), and the
page is represented by the `source_page` field and `bbox_px`. This is the mode
to use when importing cards into a canvas such as Plaza's Workbench (PureRef-style), where each
node should be one picture plus its associated text.

### Why page-level cards?

In the source PDFs, a page *is* one embedded JPEG scan; that object defines the
picture unit. Splitting a collage page into its sub-pictures would require
picture segmentation, which this pipeline intentionally does not attempt (see
REQ-2 future work). A page card is therefore honest about what the PDF
contains: one picture, its caption text, and where that text sits.

---

## 2. Document envelope

`cards.json` is one document per album:

```json
{
  "schema_version": 1,
  "kind": "artbook-cards",
  "album": { … metadata … },
  "cards": [ … one per page, or one per cropped picture with --cards picture … ]
}
```

| Field | Type | Meaning |
|---|---|---|
| `schema_version` | integer | Contract version; currently `1`. Additive changes do **not** bump it. |
| `kind` | string | Always `"artbook-cards"`; lets a consumer distinguish this from `pocr run` output. |
| `album` | object | Provenance and counts for the whole PDF. |
| `cards` | array | The card list. |

The album object:

```json
{
  "title": "Akira Club The Memory of Akira Lives on in Our Hearts Vol 1",
  "source": "/abs/path/to/vol 1.pdf",
  "volume": 1,
  "pages": 130,
  "cards": 130,
  "lang": "japan",
  "dominant_language": "ja-JP",
  "min_confidence": 0.5,
  "generated_at": "2026-12-13T23:53:37+00:00",
  "generator": {"name": "pocr", "version": "0.3.0"}
}
```

- `pages` counts pages **processed** (in page mode it equals `len(cards)`; in
  picture mode one page can yield several cards); when `--limit` is used it is
  the limited count, not the PDF's total.
- `card_unit` is `"page"` or `"picture"` and records which card unit was emitted.
- `dominant_language` is the album's globally decided dominant language, one of
  `en-US`, `zh-Hans`, `ja-JP`, or `es-ES`, computed automatically from all card
  text after cards are generated (omitted if no supported language is
  detected). It is not the per-card language of every text piece.
- `source` is an absolute path recorded at generation time; it is provenance,
  not a portable link.
- `generated_at` is UTC ISO-8601.

---

## 3. A complete card

This example is schema-valid (values are illustrative, geometry is
self-consistent):

```json
{
  "id": "p0042",
  "page": 42,
  "classification": "captioned",
  "image": {
    "path": "images/0042.jpg",
    "width": 1280,
    "height": 1585,
    "source": "embedded",
    "dpi": 300.0
  },
  "bbox_pt": [0.0, 0.0, 307.2, 380.4],
  "text": "Title page of Episode 032\nYoung Magazine (Aug. 4, '86)",
  "text_blocks": [
    {
      "zone": "bottom",
      "bbox_px": [900.0, 1440.0, 1240.0, 1520.0],
      "anchor": [0.8359, 0.9338],
      "text": "Title page of Episode 032\nYoung Magazine (Aug. 4, '86)",
      "lines": [
        {
          "text": "Title page of Episode 032",
          "score": 0.97,
          "box": [[900.0, 1440.0], [1240.0, 1440.0], [1240.0, 1480.0], [900.0, 1480.0]]
        },
        {
          "text": "Young Magazine (Aug. 4, '86)",
          "score": 0.95,
          "box": [[900.0, 1484.0], [1240.0, 1484.0], [1240.0, 1520.0], [900.0, 1520.0]]
        }
      ]
    }
  ],
  "stats": {"lines": 2, "blocks": 1, "text_area_ratio": 0.0134},
  "neighbors": {"prev": "p0041", "next": "p0043"}
}
```

A page with no detected text is the same shape with `text: ""`,
`text_blocks: []`, `classification: "artwork"`, and `stats` zeroed.

---

## 4. Field reference

### 4.1 `card`

| Field | Type | Required | Description |
|---|---|---|---|
| `id` | string, `^p[0-9]{4,}(?:-[0-9]{2,})?$` | yes | Stable identifier within the album: `p0001` for a page/full-page card, `p0001-02` for the second cropped picture on page 1. Use it as the canonical key, not the array index. |
| `page` | integer ≥ 1 | yes | 1-based page number in the source PDF. |
| `classification` | enum | yes | `artwork` (no text), `text` (≥ 20 lines or ≥ 15 % text area), otherwise `captioned`; `picture` in picture-card mode. Evaluated in that order for page cards. |
| `image` | object | yes | The picture (see 4.2). |
| `bbox_pt` | `[x0, y0, x1, y1]` numbers | yes | The page rectangle in **PDF points**, normally `[0, 0, width_pt, height_pt]`; for picture cards, the crop rectangle. Resolution-independent. |
| `text` | string | yes | All block texts joined with a blank line (`"\n\n"`); empty when no text. This is the convenience field for search/embedding. |
| `translations` | object | no | Post-generation translations keyed by supported locale; `text` stays the original OCR text. See §4.8. |
| `text_blocks` | array | yes | Spatially clustered OCR text (see 4.3); sorted top-to-bottom, left-to-right by block bbox. Picture cards carry no page-level overlays, so this is empty and the text is in `text`. |
| `stats` | object | yes | Derived numbers (see 4.5). |
| `neighbors` | object | yes | `{prev, next}` card ids or `null` at the ends. |

### 4.2 `image`

| Field | Type | Description |
|---|---|---|
| `path` | string | Image path **relative to the album directory** (the directory containing `cards.json`), e.g. `images/0001.jpg`. |
| `width`, `height` | integer ≥ 1 | Pixel dimensions of the actual file. |
| `source` | `embedded` \| `render` \| `crop` | `embedded`: the PDF's own JPEG was copied byte-for-byte. `render`: the page was rasterised at `--dpi` because it was not a single full-page JPEG (vector pages, multiple images). `crop`: a picture cropped from that page image. |
| `dpi` | number \| null | Effective resolution: `width / (page_width_pt / 72)`. For the AKIRA scans this is 300. |

### 4.3 `text_block`

Text blocks are OCR lines merged by proximity. Each block is one visual unit:
a caption, a heading, a column of vertical Japanese, etc.

| Field | Type | Description |
|---|---|---|
| `id` | string `^b[0-9]{2,}$` | Block id within the card (`b01`, `b02`, …); referenced by `pictures[].text_block_ids`. |
| `zone` | enum | Coarse position: `top`, `bottom`, `left`, `right`, `center` (see §5.3). |
| `bbox_px` | `[x0, y0, x1, y1]` numbers | Block bounding box in **image pixels**. |
| `anchor` | `[x, y]`, each 0–1 | Normalised block centre: `((x0+x1)/2/width, (y0+y1)/2/height)`. DPI-independent; the field a canvas would use to place a text note. |
| `text` | string | Block text, its lines joined with `"\n"`. |
| `lines` | array | The OCR lines that make the block, in reading order (see 4.4). |

### 4.4 `line`

| Field | Type | Description |
|---|---|---|
| `text` | string | Recognised text of the line. |
| `score` | number 0–1 | PaddleOCR recognition confidence. Lines below `album.min_confidence` were dropped before blocks were built. |
| `box` | array of `[x, y]` | Quad polygon in image pixels (typically 4 points, top-left → top-right → bottom-right → bottom-left in OCR order). Kept for provenance and precise overlays. |

### 4.5 `stats` and `neighbors`

| Field | Type | Description |
|---|---|---|
| `stats.lines` | integer | OCR lines kept after confidence filtering. |
| `stats.blocks` | integer | Number of text blocks (`len(text_blocks)`). |
| `stats.text_area_ratio` | number 0–1 | Sum of block bbox areas ÷ page area, clipped to 1. A cheap density signal; overlaps and big display type inflate it. |
| `neighbors.prev` | string \| null | Previous card id; `null` on the first card. |
| `neighbors.next` | string \| null | Next card id; `null` on the last card. |

### 4.6 `pictures[]` (optional, `--pictures layout|layout+sam2`)

Picture-heavy pages can contain several isolated illustrations. With
`pocr album --pictures layout`, the page card gains a `pictures` array: one
entry per detected sub-picture, with a cropped image and its own text. The page
card is still the parent; existing fields are unchanged.

```json
{
  "id": "p0042-01",
  "label": "image",
  "score": 0.71,
  "mode": "layout",
  "bbox_px": [95, 558, 435, 1022],
  "anchor": [0.207, 0.4984],
  "image": "images/0042-01.jpg",
  "text": "第51回\nHIROOTOMO'S\n…",
  "text_block_ids": ["b02", "b03"]
}
```

| Field | Type | Description |
|---|---|---|
| `id` | string `^p[0-9]{4,}-[0-9]{2,}$` | Parent card id + two-digit picture ordinal (`p0042-01`). |
| `label` | string | Detector label: `image` (PP-DocLayout), `sam2` (SAM 2 masks), or a grounding phrase such as `manga cover`. |
| `score` | number 0–1 | Detector confidence. |
| `mode` | `layout` \| `sam2` | `layout` = rectangular layout crop; `sam2` = crop rectangle is the tight bounding box of the SAM 2 mask. |
| `bbox_px` | `[x0, y0, x1, y1]` | Crop rectangle in page-image pixels. |
| `anchor` | `[x, y]` 0–1 | Normalised picture centre, for canvas placement. |
| `image` | string | Cropped image path relative to the album directory: an opaque rectangle (JPEG) cropped from the page. |
| `mask` | string (optional) | Grayscale mask PNG (`sam2` only), same dimensions as the crop; white = picture. It describes the silhouette inside the crop and is not an alpha cutout. |
| `sam_score` | number 0–1 (optional) | SAM 2 mask-quality score (`sam2` only). |
| `text` | string | Text blocks assigned to this picture (blank-line joined). |
| `translations` | object | Optional post-generation translations keyed by supported locale; see §4.8. |
| `text_block_ids` | string[] | Ids of the assigned `text_blocks[]` entries. |

Assignment is geometric: a text block belongs to the picture containing its
centre, otherwise to the nearest picture edge within 10 % of the page diagonal.
Blocks that match no picture remain page-level and are listed on the card only.

With `--pictures layout+sam2`, the layout box is used as a SAM 2 box prompt and
the mask is clipped to that box. If the mask is accepted, the picture's
`bbox_px`/`anchor` and crop become the **tight bounding box of the mask**; the
album saves the original page cropped to that rectangle as an opaque JPEG, with
a same-size mask sidecar. It is not a transparent cutout. If the mask score is
below `--hybrid-mask-min-score`, covers less than 15 % of the box, or its bbox
is degenerate, the card falls back to the layout rectangle (`mode: "layout"`),
including its original `bbox_px`. The `sam2` mask is not a new proposal: SAM
only segments inside the boxes it is given and never searches the rest of the
page, so a picture the layout detector missed cannot be recovered by the
refiner. The [full-corpus evaluation](../evaluation/REPORT.md) measured this as
a 104-page recall gap that only a proposal source (Grounding DINO) recovered.

### 4.7 Picture cards (`--cards picture`)

With `--cards picture`, the card list is **flat over illustrations**: every
accepted `pictures[]` entry becomes a card whose `image` is the crop and whose
`text` is its associated caption text. The page card is not emitted; instead
`source_page`, `bbox_px`, and `anchor` point back to the source page. A page
with no accepted sub-picture still gets one node: the largest page-spanning
layout proposal if the detector offered one, otherwise the full page. That
fallback keeps text-only and missed-panel pages visible on a board instead of
dropping them.

```json
{
  "id": "p0042-01",
  "page": 42,
  "classification": "picture",
  "image": {"path": "images/0042-01.jpg", "width": 340, "height": 464,
            "source": "crop", "dpi": 300.0},
  "bbox_pt": [22.8, 133.9, 104.4, 245.3],
  "bbox_px": [95, 558, 435, 1022],
  "anchor": [0.207, 0.4984],
  "label": "image",
  "mode": "sam2",
  "score": 0.71,
  "sam_score": 0.94,
  "mask": "images/0042-01-mask.png",
  "text": "第51回\nHIROOTOMO'S\n…",
  "text_block_ids": ["b02", "b03"],
  "text_blocks": [],
  "stats": {"lines": 3, "blocks": 2, "text_area_ratio": 0.0},
  "neighbors": {"prev": "p0041-02", "next": "p0042-02"},
  "source_page": "p0042"
}
```

Picture-card additions (all optional except `mode` for detected crops):

| Field | Description |
|---|---|
| `bbox_px` | Crop rectangle in **source-page** image pixels (same as the parent picture's `bbox_px`). |
| `anchor` | Normalised crop centre on the source page. |
| `source_page` | Parent page card id, e.g. `p0042`. |
| `label` / `mode` / `score` | Detector label, crop method (`layout`/`sam2`), and detector confidence. |
| `mask` / `sam_score` | Present for `sam2` crops. |
| `text_block_ids` | Source-page text blocks assigned to the picture. |
| `fallback` | `true` for a page-spanning crop or full-page fallback. |

The image itself is the crop, so `text_blocks` is empty and `bbox_pt` is the
crop rectangle in PDF points. `stats.lines`/`stats.blocks` count the associated
source text blocks; `stats.text_area_ratio` is `0.0` because their bboxes are
page-relative and no longer describe this crop. A full-page fallback uses the
page id (`p0042`), `label: "page"`, `mode: "page"`, the page image as `image`,
and the page's original stats.

### 4.8 Multilingual text (`translations`)

`text` is always the **original OCR-language text**. After cards are generated,
`pocr album` automatically decides one **global** `album.dominant_language`
from all card text. This global decision is deliberate: a single text piece may
mix languages (for example Japanese with English titles), so deciding per piece
would assign different source languages to neighbouring cards. The dominant
language is one of the four supported locales below.

A post-generation translation pass can add an optional `translations` object
to a card or a picture entry:

```json
{
  "text": "第51回\nHIROOTOMO'S\n…",
  "translations": {
    "en-US": "Issue 51\nHIROOTOMO'S\n…",
    "zh-Hans": "第51期\nHIROOTOMO'S\n…",
    "ja-JP": "第51回\nHIROOTOMO'S\n…",
    "es-ES": "Número 51\nHIROOTOMO'S\n…"
  }
}
```

Currently supported locales:

| Locale | Language |
|---|---|
| `en-US` | English (US) |
| `zh-Hans` | Simplified Chinese |
| `ja-JP` | Japanese |
| `es-ES` | Spanish (Spain) |

- **pocr does not translate.** Translation is a separate agent-driven step
  after generation; the OCR pipeline only writes `text` in the source language.
- The translation pass fills the four supported locales: the dominant locale
  (`album.dominant_language`) holds the original `text`, and the other three
  hold translations. There is no `original` locale key and no "Original"
  dropdown option; `text` itself remains the canonical original.
- A missing or blank locale value means that translation is not available;
  consumers must not substitute a different language silently.
- `translations` is optional on both card and picture entries. Keep `text`
  unchanged when adding translations.
- Re-running `pocr album` preserves existing translations only when the emitted
  card/picture id and original `text` still match; changed text drops stale
  translations.
- The dsh-plaza detail panel exposes a global language selector for exactly
  these four locales (default `en-US`); the card footer always shows the
  original text.
See [REQ-8](requirements/REQ-8.md) for the requirement history.

---

## 5. Coordinate systems

Two spaces are used on purpose:

```
PDF points (page media box)                 image pixels
┌──────────────────────────┐               ┌──────────────────────────┐
│ bbox_pt = [0,0,307.2,380.4]              │ bbox_px, line.box        │
│ 1 pt = 1/72 inch          │  × dpi/72 →  │ 1280 × 1585              │
└──────────────────────────┘               └──────────────────────────┘
                                                  │
                                    anchor = centre ÷ (width,height)
                                                  ▼
                                            [0.0 … 1.0]²
```

- **Points** describe the page in a resolution-independent way — stable across
  re-renders, useful for printing or cropping.
- **Pixels** describe the actual image — the only space in which blocks and
  lines can be drawn.
- **Anchors** are normalised pixel centres — resolution-independent *and*
  tied to the visual content, which is what a canvas needs.

Picture cards use **source-page pixels** for `bbox_px`/`anchor`/`bbox_pt` and
the crop's own pixel dimensions for `image.width`/`image.height`. That keeps
the crop traceable to the page while the image itself is self-contained.
`text_blocks` is empty, so there is no text geometry on a picture card.

All three use a **top-left origin**, x to the right, y downwards.

### 5.1 Worked anchor calculation

From the real page 1 card:

```
bbox_px = [250, 1373, 1037, 1514]   width = 1280, height = 1585
anchor.x = (250 + 1037) / 2 / 1280 = 643.5 / 1280  = 0.5027
anchor.y = (1373 + 1514) / 2 / 1585 = 1443.5 / 1585 = 0.9107
```

### 5.2 DPI derivation

`dpi = image.width / (bbox_pt[2] / 72)`. For a 1280 px image on a 307.2 pt
(4.27 in) page: `1280 / 4.27 = 300`.

### 5.3 Zone thresholds

Zones are tested **in this order** (a block in both the left strip and the
bottom strip reports `bottom`):

```
┌──────────────────────────── 100 % ────────────────────────────┐
│  top:    y1 ≤ 16 % of height                                   │
├───────────────┬───────────────────────────────┬───────────────┤
│ left:         │                               │         right: │
│ x1 ≤ 16 %     │           center              │ x0 ≥ 84 %      │
│ of width      │                               │ of width       │
├───────────────┴───────────────────────────────┴───────────────┤
│  bottom: y0 ≥ 84 % of height                                   │
└─────────────────────────────────────────────────────────────────┘
```

Order: `top` → `bottom` → `left` → `right` → `center`.

---

## 6. Invariants

Consumers may rely on these in **page mode** (the default); the generator holds
them by construction and the schema encodes most of them. Picture-mode
invariants follow the list.

1. `schema_version == 1` and `kind == "artbook-cards"`.
2. `album.cards == len(cards)` and `album.pages == len(cards)` (processed
   pages).
3. Cards are in page order: `cards[i].page == i + 1`, and
   `cards[i].id == "p%04d" % cards[i].page`.
4. `neighbors.prev` is the previous card's id (or `null`); `neighbors.next` is
   the next card's id (or `null`).
5. `image.path` is relative to the album directory and points to an existing
   file whose real pixel size equals `image.width × image.height`.
6. `bbox_pt == [0, 0, page_width_pt, page_height_pt]`.
7. `card.text == "\n\n".join(block.text for block in text_blocks)`.
8. `text_blocks` are sorted by `(bbox_px[1], bbox_px[0])`; lines inside a block
   are in reading order (top-down, or right-to-left for vertical Japanese).
9. `anchor` equals the normalised centre of `bbox_px`, rounded to 4 decimals.
10. `zone` follows the thresholds and order in §5.3.
11. `stats.blocks == len(text_blocks)` and `stats.lines` equals the total number
    of lines across blocks (post-confidence filtering).
12. `line.score` ∈ [0, 1]; every line box has at least 3 points.
13. Every text block has an `id` unique within the card (`b01`, `b02`, …).
14. `pictures[].id` is `<card id>-NN`; `text_block_ids` reference blocks of the
    same card, and each block id appears in at most one picture.
15. `pictures[].bbox_px` lies inside the page image and `anchor` is its
    normalised centre (4 decimals).
16. `pictures[].image` exists on disk and is the crop of `bbox_px` from the
    page image.
17. When `pictures[].mode == "sam2"`, `mask` and `sam_score` are present, the
    mask file exists with the same pixel dimensions as `image`/`bbox_px`, and
    the crop is opaque (no alpha cutout). The mask marks the silhouette inside
    that crop, which is the tight bounding box of the mask.
18. `pictures[].mode` is absent only for legacy outputs; new album runs always
    set it.
19. Picture mode sets `album.card_unit == "picture"`. Every card has
    `classification == "picture"`, empty `text_blocks`, and a `source_page`.
20. Picture cards with ids `pNNNN-NN` have `image.source == "crop"`, an image
    whose real size is `image.width × image.height`, and `bbox_px` inside the
    source page; `image` is the crop of that rectangle. Cards with id `pNNNN`
    are full-page fallbacks (`label: "page"`, `mode: "page"`, image = page).
21. Picture mode emits at least one card per processed page, in page order;
    cards on the same page follow the detector's order. `neighbors` link the
    emitted picture cards (not source pages).
22. A picture card's `text` is the picture's associated text (or the page text
    for a full-page fallback), and `text_block_ids` reference the source page's
    blocks. `stats.lines`/`stats.blocks` count those blocks; `text_area_ratio`
    is `0.0` for crops and the page value for a full-page fallback.
23. Optional `translations` objects use only the four supported locale keys
    (`en-US`, `zh-Hans`, `ja-JP`, `es-ES`) and string values; an `original`
    key is not valid. A missing key means that language is unavailable;
    `text` remains the original OCR text.
24. Regeneration preserves a translation only when the card/picture id and
    original `text` match the previous output.
25. `album.dominant_language`, when present, is one of the four supported
    locales and is decided globally from all card text.

Uniqueness of ids is not expressible in JSON Schema; it holds because ids are
derived from page numbers and pages are processed once.

---

## 7. Machine-readable schema

The normative schema is
[`schema/card-model.schema.json`](../schema/card-model.schema.json), draft
2020-12. It defines `album`, `card`, `image`, `textBlock`, `line`, `stats`,
`neighbors`, `picture`, `locale`, and `translations` under `$defs`, and uses `prefixItems` +
`items: false` for fixed tuples so a box cannot silently grow or shrink.

Validate a generated album (jsonschema is not a runtime dependency; `uv` can
load it on demand):

```bash
cd /home/breezonto/workspace/ocr
uv run --with jsonschema python - <<'PY'
import json, jsonschema
schema = json.load(open("schema/card-model.schema.json"))
data = json.load(open("outputs/akira/vol-1/cards.json"))
jsonschema.validate(data, schema)
print("valid")
PY
```

The schema permits unknown properties (additive evolution) but fixes the
required set, enumerations, id pattern, coordinate tuple lengths, and numeric
ranges.

---

## 8. How the fields are produced

| Output | Source in `src/pocr/album.py` |
|---|---|
| `image.source` | The page has exactly one `PdfImage` with `DCTDecode` → copy bytes (`embedded`); otherwise render at `--dpi` (`render`). |
| `image.dpi` | `width / (page_width_pt / 72)`. |
| `text_blocks` | OCR lines merged when stacked (vertical gap ≤ 1.5 × median line height, horizontal overlap) or side by side (same thresholds, vertical overlap). |
| block order | Orientation from the *lines* (median height > 1.5 × median width ⇒ vertical Japanese, right-to-left), else the band sorter. |
| `zone` | Block bbox vs page thresholds (§5.3). |
| `classification` | No lines → `artwork`; ≥ 20 lines or ratio ≥ 0.15 → `text`; else `captioned`. |
| `stats.text_area_ratio` | Σ block bbox areas ÷ page area, clipped to 1. |
| `text` | Blocks joined with a blank line. |
| `dominant_language` | Computed automatically after cards are built, from script counts (and English/Spanish word scores) over all card text; one album-level locale or omitted. |
| `translations` | Not produced by pocr; added by the agent translation pass. Existing valid translations are carried over when id + original text match on regeneration. |
| `neighbors` | Second pass after all cards exist. |
| `pictures[]` | `LayoutPictureDetector` proposes regions, `filter_regions()` drops small/large/low-score/overlapping boxes, `assign_text_blocks()` attaches captions, and crops are saved as `images/<page>-NN.jpg`. |
| `pictures[].mode/mask/sam_score` | With `layout+sam2`, `HybridPictureDetector.refine()` prompts SAM 2 with each box, clips the mask, and replaces `bbox_px` with the mask's tight bbox; the album saves an opaque JPEG crop + mask sidecar. Rejected/degenerate masks keep the layout rectangle. |
| `--cards picture` | `_build_picture_cards()` projects every picture into a card (crop image + `text`); a page with no accepted picture gets its largest page-spanning proposal, else one full-page card. |

---

## 9. Consuming the model

Load `cards.json` next to `images/`; resolve image paths against the JSON's
directory. The queries below target page mode; in picture mode iterate
`.cards[]` directly (the crop is `image` and its text is `text`).

```bash
# card inventory: id, page, classification, line count
jq -r '.cards[] | "\(.id)\t\(.page)\t\(.classification)\t\(.stats.lines)"' vol-1/cards.json

# every bottom-zone caption with its page
jq -r '.cards[] | .page as $p | .text_blocks[] | select(.zone=="bottom") | "\($p): \(.text)"' vol-1/cards.json

# text-dense pages only
jq -r '.cards[] | select(.classification=="text") | .id' vol-1/cards.json

# anchors for text near the top of the page (y < 0.2)
jq -r '.cards[] | .text_blocks[] | select(.anchor[1] < 0.2) | "\(.anchor) \(.text)"' vol-1/cards.json

# sub-pictures per page (only with --pictures layout)
jq -r '.cards[] | .page as $p | .pictures[] | "\($p): \(.id) \(.image) \(.score)"' vol-1/cards.json

# pictures with no assigned caption (candidates for manual review)
jq -r '.cards[] | .pictures[] | select(.text_block_ids | length == 0) | .id' vol-1/cards.json
```

### Rendering in dsh-plaza's PureRef

`dsh-plaza` implements the canvas consumer: its built-in **Workbench/PureRef**
view imports a card-model album via the top-bar **Open** file dialog (or
drag/drop); implementation: dsh-plaza `docs/requirements/REQ-5.md` and
`REQ-7.md`.

- One isolated **CardBox** per card: in page mode, the page image, OCR
  text-block overlays from `text_blocks[].bbox_px`, picture overlays from
  `pictures[].bbox_px` (hybrid `mode: "sam2"` boxes get a teal style); in
  picture mode, the cropped illustration itself. Each box's footer shows the
  **original** card text and a caret to expand/collapse it.
- The right-side panel is the selected-node detail view. Its text area has a
  global language selector with exactly the four supported locales (`en-US`,
  `zh-Hans`, `ja-JP`, `es-ES`); choosing a locale shows
  `translations[locale]` for whatever card is focused, or
  "The language selected not available now" when that key is absent.
- The board toolbar's **`T`** toggles OCR/picture overlays; card boxes can be
  selected, dragged, and deleted.
- The tab record stores only layout (`albumPath`, `cardId`, page,
  classification, image size, x/y/scale); `cards.json` and the image files
  remain the source of truth and are read on demand.
- A second album starts a new grid to the right; re-importing the same album is
  deduplicated by album path + card id.

For a board of individual illustrations, generate with
`pocr album … --pictures layout+sam2 --cards picture`: every PureRef node is
then a cropped illustration (with a full-page fallback when no sub-picture was
detected) and its associated text. Page-mode output remains available for
consumers that want the page context plus picture boxes; the opaque crop JPEGs
and mask sidecars in `images/` are present in both modes.

---

## 10. Versioning and extension

- `schema_version` is an integer contract version. **Additive** fields (a new
  optional key, a new enum member that consumers can ignore) do not bump it;
  removing/renaming a field, changing a coordinate space, or changing the
  meaning of an existing value does.
- Consumers should ignore unknown properties and tolerate absent optional
  fields, which is why the schema does not set `additionalProperties: false`.
- Candidate extensions:
  - transparent cutout exports for non-rectangular pictures (current crops are opaque axis-aligned rectangles; masks are available as sidecars);
  - picture-level text confidence or caption metadata;
  - `board` coordinates / a saved PureRef layout;
  - OCR language confidence per block, or a normalised `caption` field;
  - page `rotation` or trim boxes for deskewed scans.

Any of these can be added alongside v1 fields and documented here.

---

## 11. Design rationale, briefly

- **Picture first, text attached.** The card owns the image; text is metadata
  with geometry, not a separate document. That matches how artbooks are read.
- **Page as the unit.** It is what the PDF embeds and what the reader sees;
  it avoids unreliable segmentation while keeping a direct mapping to the book.
- **Two coordinate spaces.** Points for page layout, pixels for drawing,
  anchors for layout-independent positioning on a canvas.
- **Flat over nested.** Easy to filter, index, and render; provenance is still
  available through `lines`.
- **JSON authoritative, markdown derived.** `album.md` is a human rendering of
  the same data; `cards.json` is the machine contract.
- **Conservative classification.** `classification` and `text_area_ratio` are
  signals, not truth; the raw `lines` and `boxes` let consumers re-decide.

---

## 12. Related documents

- [REQ-2 — artbook card model and album mode](requirements/REQ-2.md)
- [REQ-3 — sub-picture extraction (Tier 2 layout detector)](requirements/REQ-3.md)
- [REQ-5 — layout+sam2 hybrid crops](requirements/REQ-5.md)
- [ARCHITECTURE — album pipeline](ARCHITECTURE.md#album-mode-artbooks)
- [README — album mode](../README.md#album-mode-artbooks)
- [schema/card-model.schema.json](../schema/card-model.schema.json)
