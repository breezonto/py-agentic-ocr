# py-agentic-ocr

GPU-accelerated [PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR)
packaged so **agents can call OCR like any other shell tool**. The `pocr` CLI
turns images, screenshots, scans, and PDFs into plain text or a stable JSON
document, using the local GPU through a uv-managed, reproducible environment.

```console
$ pocr samples/demo.png
py-agentic-ocr
Agent-friendly OCR for screenshots, scans, and PDFs.
...
```

Everything installs from `uv.lock`; model weights are **not** committed and are
fetched on demand — see [docs/MODELS.md](docs/MODELS.md).

## What it provides

- **`pocr` CLI** — one command for images and PDFs, with `text`, `json`,
  `jsonl`, and `markdown` output, machine-checkable exit codes, and silent
  stderr (`-q`) so stdout stays parseable.
- **GPU first** — PaddlePaddle 3.3.1 (CUDA 12.6 wheel, cuDNN 9.5.1) runs on the
  local GPU; `--device auto` probes for a GPU and falls back to CPU only when
  needed (and says so).
- **Layout-aware ordering (opt-in)** — `--layout auto|columns` detects a
  vertical gutter and reads column-major, so two-column papers come out as
  coherent text. The default (`none`) keeps the original geometric order.
- **Album mode** — `pocr album` is a separate pipeline for picture-heavy PDFs
  (artbooks, albums, art collections): page pictures plus sparse captions
  become a card model (`cards.json`) and human-readable markdown (`album.md`).
  `--cards picture` turns each cropped illustration into its own card/node
  instead of one card per page.
- **Stable JSON contract** — `schema_version: 1`, per-page dimensions, joined
  text, per-line text/score/box, and timings, so agents can reason about
  confidence and geometry instead of scraping text.
- **Project-local models** — PaddleX downloads into `models/paddlex/` (override
  with `POCR_MODELS_DIR`) instead of polluting `~/.paddlex`, which makes offline
  and multi-device deployment a directory copy.
- **Agent discovery** — a DSH skill (global and project copies), plus
  `AGENTS.md`, so future agents know `pocr` exists and how to call it.
- **Self-check** — `scripts/smoke.sh` asserts version, GPU visibility, OCR,
  failure semantics, and markdown output in a few seconds.

## Result teaser — picture extraction at corpus scale

All **245 pages** of the two AKIRA Club albums were processed end-to-end:

| Method | Pictures | Pages with pictures | Runtime (245 pages) | Invalid outputs |
|---|---|---|---|---|
| Tier 2 (`--pictures layout`) | 287 | 68 / 245 | 2:30 | 0 |
| **Hybrid (`--pictures layout+sam2`)** | 287 | 68 / 245 | 3:10 | 0 |
| Grounding DINO (`--pictures grounding`) | 397 | 170 / 245 | 4:10 | 0 |

- The hybrid produced **287/287 accepted masks** (0 fallbacks) and reduced
  page-background pixels inside crops from **20.6 % to 15.1 %** (−27 % relative).
- Every page, crop, mask, and schema validated: **0 integrity errors**.
- The hybrid **refines only inside Tier 2 boxes** — it does not find missed
  pictures. The full test exposed that gap: Grounding DINO found genuine
  illustrations on **104 pages where the layout detector found none**.

![Corpus contact sheet](evaluation/contact-sheet.png)

Full report, metrics, and audit: [evaluation/REPORT.md](evaluation/REPORT.md).

## Quick start

```bash
cd /home/breezonto/workspace/ocr

pocr info --json                  # GPU, versions, model cache
pocr samples/demo.png             # plain text
pocr samples/demo.png --json      # stable JSON
pocr samples/two-column.png --layout auto   # column-major reading order
pocr document.pdf --out out/      # one <name>.json per input
pocr ./photos -r --format jsonl   # batch, one JSON object per line
pocr album book.pdf --out outputs/book   # artbook: cards.json + album.md
./scripts/smoke.sh                # contract self-test
```

If `~/.local/bin` is on `PATH` (it is in this environment), `pocr` works from any
directory; the wrapper is `~/.local/bin/pocr → .venv/bin/pocr`.

## Agent access

1. **Skill** — `~/.dsh/skills/paddleocr/SKILL.md` describes when to use OCR and
   the exact CLI contract; DSH publishes it in every session's skill catalog.
   The project also keeps `.dsh/skills/paddleocr/SKILL.md` for fresh checkouts.
2. **Project instructions** — `AGENTS.md` tells coding agents to shell out to
   `pocr` instead of writing new OCR glue.
3. **PATH** — no venv activation, no Python snippets needed.

Typical agent call:

```bash
pocr /abs/file.pdf --json --quiet | jq -r '.inputs[].pages[].text'
```

## CLI

```
pocr [run] INPUT... [options]     # run is the default subcommand
pocr info [--json]                # environment + GPU facts (no model load)
pocr warmup [--json]              # fetch/verify models, run a GPU probe
pocr version
```

| Option | Default | Meaning |
|---|---|---|
| `--lang` | `ch` | `ch`, `en`, `japan`, `korean`, `chinese_cht`, `latin`, `arabic`, `cyrillic`, `devanagari`, `ta`, `te`, `ka` |
| `--ocr-version` | PaddleOCR default (PP-OCRv6) | pin `PP-OCRv6/5/4/3` |
| `--device` | `auto` | `auto`, `gpu`, `gpu:0`, `cpu` |
| `--no-fallback` | off | fail instead of degrading to CPU |
| `--pdf-dpi` | `200` | PDF rasterisation DPI |
| `--layout` | `none` | `none` = geometric bands (unchanged), `auto` = detect a vertical gutter with conservative fallback, `columns` = same detector with looser thresholds |
| `--min-confidence` | none | drop lines below this score |
| `--format` | `text` | `text`, `json`, `jsonl`, `markdown` |
| `--json` | — | shorthand for `--format json` |
| `--out DIR` | — | also write `<name>.json` per input |
| `-r/--recursive` | off | recurse into directories |
| `-q/--quiet` | off | silence progress and engine logs on stderr |

Inputs may be images (`.png .jpg .jpeg .bmp .tif .tiff .webp .gif`), PDFs, or
directories. Multiple inputs share one loaded pipeline.

### Exit codes

| Code | Meaning |
|---|---|
| 0 | success |
| 2 | usage error (bad flag / no input) |
| 3 | input missing or unsupported |
| 4 | OCR engine failure (model, CUDA, …) |
| 130 | interrupted |

With `--json`, failures also print `{"ok": false, "error": {…}}` to stdout.

## JSON schema (`schema_version: 1`)

```json
{
  "ok": true,
  "schema_version": 1,
  "engine": {
    "name": "paddleocr",
    "paddleocr_version": "3.8.0",
    "device": "gpu:0",
    "gpu_name": "NVIDIA GeForce RTX 3060 Laptop GPU",
    "lang": "ch",
    "ocr_version": null,
    "layout": "none",
    "model_cache": "/home/breezonto/workspace/ocr/models/paddlex",
    "init_elapsed_s": 3.3
  },
  "inputs": [
    {
      "path": "/abs/path/samples/demo.png",
      "kind": "image",
      "pages": [
        {
          "index": 0,
          "width": 900,
          "height": 400,
          "text": "py-agentic-ocr\nAgent-friendly OCR for screenshots, scans, and PDFs.",
          "layout": {"mode": "none", "gutters": []},
          "lines": [
            {"text": "py-agentic-ocr", "score": 1.0,
             "box": [[53.0, 63.0], [337.0, 60.0], [338.0, 97.0], [53.0, 99.0]]}
          ],
          "elapsed_s": 0.86
        }
      ],
      "elapsed_s": 0.87
    }
  ],
  "totals": {"files": 1, "pages": 1, "lines": 6, "elapsed_s": 4.14}
}
```

`--format jsonl` prints one file object per line (with `meta` on the first) —
preferred for large batches and streaming consumers.

## Album mode (artbooks)

`pocr album` is deliberately **separate from `pocr run`**: articles are read as
text streams, artbooks as pictures with a little text. Each page becomes a
**card** — the page picture plus its OCR text blocks, with pixel boxes and
normalised anchors that preserve the picture/text proximity. With
`--cards picture`, the card unit becomes the **cropped illustration** (or a
full-page fallback): one node per picture plus its associated text, ready for
a canvas such as Plaza's Workbench (PureRef-style) view.

```bash
pocr album "Akira Club … Vol 1.pdf" "Akira Club … Vol 2.pdf" \
  --out outputs/akira
```

Output per album:

```
outputs/akira/
├── index.md                  # album index and counts
├── vol-1/
│   ├── album.md              # human-readable: image + captions
│   ├── cards.json            # card model (schema_version 1)
│   └── images/0001.jpg …     # page scans plus cropped pictures/masks
└── vol-2/…
```

How it works:

- **Pictures** — when a page holds a single full-page JPEG (as both AKIRA
  volumes do), the embedded JPEG is copied byte-exact: no re-render, no loss,
  ~0.4 s/page including OCR. Other layouts fall back to rendering at `--dpi`.
- **Text** — OCR runs on the native scan (default `--lang japan`,
  `--min-confidence 0.5`), lines are clustered into blocks, and blocks are
  ordered top-down (right-to-left for vertical Japanese columns).
- **Cards** — stable ids (`p0001`), page order, neighbour links, `bbox_pt`,
  per-block `bbox_px`/`anchor`/`zone`, and a `classification` of `artwork`,
  `captioned`, or `text`.
- **Sub-pictures (opt-in)** — `--pictures layout` runs PaddleOCR's PP-DocLayout
  detector on each page, filters its proposals, saves cropped
  `images/<page>-NN.jpg` files, and attaches nearby text blocks to each crop via
  `pictures[]` (`text_block_ids`). Off by default; it is a document layout model,
  so dense collages can be merged or missed.
- **Hybrid crops (opt-in, branch)** — `--pictures layout+sam2` keeps those
  proposals but refines each with a SAM 2 box prompt. For an accepted mask the
  crop is the original image cropped to the mask's **tight bounding box** — an
  opaque JPEG (`mode: "sam2"`, `mask` sidecar, `sam_score`) — and it falls back
  to the layout rectangle when the mask is weak. SAM only segments **inside the
  proposed boxes**; it never searches the page, so detection/recall is
  inherited from Tier 2 (see the [evaluation](evaluation/REPORT.md)).
- **Picture cards (`--cards picture`)** — emit one card per cropped picture,
  with the crop's own `image` (`source: "crop"`, its width/height), its
  associated OCR `text`, and a `classification` of `picture`. Cards keep
  `source_page`, page-pixel `bbox_px`, and the detector `label`/`mode`
  (`layout`/`sam2`) as additive fields; their `text_blocks` is empty because
  the crop is already the picture and the footer only needs its text. Pages
  with no accepted sub-picture get one node: the page-spanning layout proposal
  if there is one, otherwise the full page. This is the node mode for
  PureRef-style boards.
- **Multilingual text** — OCR always fills `text` in the original language.
  After cards are generated, `pocr album` automatically decides one global
  `album.dominant_language` among `en-US`, `zh-Hans`, `ja-JP`, and `es-ES`
  from all card text, so a piece that mixes languages still resolves to the
  album's language. A post-generation translation pass (agent-driven, not
  performed by `pocr`) may add `translations` keyed by those four locales
  only: the dominant locale carries the original text and the other three
  carry translations. Missing locale keys are unavailable and show
  "The language selected not available now"; regenerating keeps a translation
  only when the card/picture id and original text still match.

Abridged `cards.json`:

```json
{
  "schema_version": 1,
  "kind": "artbook-cards",
  "album": {"title": "…", "pages": 130, "cards": 130, "lang": "japan"},
  "cards": [{
    "id": "p0001", "page": 1, "classification": "captioned",
    "image": {"path": "images/0001.jpg", "width": 1280, "height": 1585,
              "source": "embedded", "dpi": 300.0},
    "text": "OTOMO KATSUHIRO\n\nTHE MEMORY OF AKIRA LIVES ON IN OUR HEARTS!",
    "text_blocks": [{"zone": "top", "bbox_px": [879, 71, 1191, 148],
                     "anchor": [0.81, 0.07], "text": "OTOMO KATSUHIRO",
                     "lines": [{"text": "OTOMO KATSUHIRO", "score": 0.99,
                                "box": [[879, 71], [1191, 71], [1191, 109], [879, 109]]}]}],
    "stats": {"lines": 4, "blocks": 2, "text_area_ratio": 0.098},
    "neighbors": {"prev": null, "next": "p0002"}
  }]
}
```

`album.md` uses the same ids as anchors (`<a id="p0001">`), an HTML comment with
the card id/classification, the page image, and the text as blockquote
paragraphs. The schema and the PureRef behaviour are in
[docs/CARD_MODEL.md](docs/CARD_MODEL.md) and
[docs/requirements/REQ-2.md](docs/requirements/REQ-2.md); the machine schema is
[schema/card-model.schema.json](schema/card-model.schema.json). Plaza's
built-in Workbench/PureRef view imports `cards.json` directly.

Album options: `--out` (required), `--lang japan`, `--limit N`, `--dpi 200`
(render fallback), `--min-confidence 0.5`, `--det-limit-side-len 1280`,
`--pictures none|layout|layout+sam2|sam2|grounding`, `--picture-model PP-DocLayout_plus-L`,
`--picture-min-score 0.3`, `--picture-min-area 0.02`, `--picture-max-area 0.60`,
`--cards page|picture`, `--hybrid-mask-min-score 0.5`, `--device`,
`--no-fallback`, `--json`, `-q`.

**Experimental on `fzb/segmentation`:** `--pictures layout+sam2` (hybrid,
recommended when mask-derived crop boxes matter), `--pictures sam2` (automatic masks)
and `--pictures grounding` (Grounding DINO zero-shot boxes) require the
`segmentation` extra: `uv sync --extra segmentation`. Tier 2 (`layout`) remains
the fast default; see [REQ-4](docs/requirements/REQ-4.md) and
[REQ-5](docs/requirements/REQ-5.md). The crop is now the opaque SAM-mask
bounding box ([REQ-7](docs/requirements/REQ-7.md)).

`--pictures layout` extracts shapes like:

```json
{"id": "p0130-02", "label": "image", "score": 0.54, "mode": "sam2",
 "bbox_px": [85, 558, 420, 1027], "anchor": [0.197, 0.5],
 "image": "images/0130-02.jpg", "mask": "images/0130-02-mask.png",
 "sam_score": 0.92, "text": "第51回 …", "text_block_ids": ["b03"]}
```

### Open the cards in Plaza's Workbench

`dsh-plaza`'s built-in Workbench (PureRef-style) board reads this card model
natively: use the top-bar **Open** searchable file dialog (or drag/drop) to
open an album's `cards.json`. Generate hybrid cards and open them:

```bash
uv sync --extra segmentation
pocr album "Akira Club … Vol 1.pdf" "Akira Club … Vol 2.pdf" \
  --out /home/breezonto/workspace/dsh-workspace/assets/albums/akira-cards \
  --lang japan --pictures layout+sam2 --cards picture
```

Then in DSH: **Plaza → Workbench** → **Open** → open
`vol-1/cards.json` (and `vol-2/cards.json`; the second album starts a new grid
to the right). Each card renders as an isolated **cropped illustration** box
with an associated text footer; click the footer caret to expand/collapse the
original text. Pages without a detected sub-picture appear as a full-page node, so no
page disappears from the board. Cards can be selected, dragged, and deleted;
`cards.json` remains the source of truth for image paths and geometry. Page
mode (the default) still renders page images with OCR text-block and teal
`sam2` picture overlays, toggled by the board's **`T`** button. The right-side
detail panel has a global language selector with exactly the four supported
locales (`en-US`, `zh-Hans`, `ja-JP`, `es-ES`) for the focused card; card
footers always stay in the original language.

The generated example under
`/home/breezonto/workspace/dsh-workspace/assets/albums/akira-cards` has **464
picture nodes** across 245 pages: 447 opaque JPEG crops (287 accepted
sub-pictures plus 160 page-spanning fallback crops, cropped to the SAM-mask
bounding box) and 17 full-page fallback nodes; 394 nodes carry associated OCR
text. Both albums carry `album.dominant_language: "ja-JP"`; every text-bearing
node has `translations` for the four supported locales, with `ja-JP` holding
the unchanged original text.

## Performance (measured)

On this machine: RTX 3060 Laptop (6 GB VRAM), WSL2, PP-OCRv6 medium det+rec.

| Workload | Result |
|---|---|
| Cold start (imports + model load) | 3.3–4.5 s |
| `samples/demo.png` (900×400, 6 lines) | 0.86 s inference |
| 2336×1400 UI screenshot, 51 lines | ~0.4 s inference |
| 22-page two-column paper PDF @ 200 DPI | ~64 s total (~2.9 s/page), 2,660 lines |
| Gutter detection (`--layout auto`) | < 1 ms per page, no extra model |
| Artbook album mode, 245 pages (2 volumes) | ~119 s total (~0.48 s/page), 180 MB images |
| Picture-card mode, same 245 pages (`--cards picture`) | ~211 s total (~0.86 s/page), 464 nodes, 307 MB |
| GPU utilisation during inference (sampled) | ~51 %, ~2.1 GB VRAM |
| Disk | `.venv` 6.7 GB (bundled CUDA), models 133 MB |

## Requirements

- Linux or WSL2 with an NVIDIA GPU and a CUDA 12.x-capable driver. PaddlePaddle
  publishes no macOS GPU wheels, and Windows needs its own Paddle index.
- [`uv`](https://docs.astral.sh/uv/) ≥ 0.12.
- ~8 GB free disk (CUDA runtime dominates), 16 GB RAM recommended.
- Internet for `uv sync` and the first `pocr warmup` (Hugging Face).

## Install

```bash
cd /home/breezonto/workspace/ocr
uv sync                                   # venv + GPU PaddlePaddle + PaddleOCR
uv run pocr warmup                        # fetch models, validate GPU
ln -sf "$PWD/.venv/bin/pocr" ~/.local/bin/pocr
mkdir -p ~/.dsh/skills && cp -r .dsh/skills/paddleocr ~/.dsh/skills/
```

`pyproject.toml` pins the CUDA 12.6 wheel index for PaddlePaddle, and
`uv.lock` pins every transitive version (including the NVIDIA runtime wheels).

## Models

Not committed to git (binary weights, upstream licensing, 133 MB). They are
fetched into `models/paddlex/` by the first run or `pocr warmup`, and the whole
directory is relocatable.

[docs/MODELS.md](docs/MODELS.md) covers repositories, sizes and checksums,
`POCR_MODELS_DIR`, offline/mirror deployment, and reproduction on another
device.

## Test

```bash
./scripts/smoke.sh        # version, GPU, OCR, exit codes, layout modes — ~8 s
./scripts/test-album.sh   # album mode + cards.json schema validation — ~10 s
```

There is no pytest suite yet; every contract check lives in `scripts/smoke.sh`
so it can run in a fresh environment. See
[docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) for how to extend it.

## Caveats

- **Reading order defaults to geometric.** Two-column documents still interleave
  unless you pass `--layout auto` (or `columns`); e.g. `samples/two-column.png`
  prints left/right/left/right by default and two coherent columns with
  `--layout auto`. Mixed layouts (title pages with author grids, tables,
  sidebars) can defeat the geometry-only detector and fall back to `none`;
  three-plus column layouts are not split. Every page reports the effective
  `layout` metadata, and every line keeps its `box`. See
  [docs/requirements/REQ-1.md](docs/requirements/REQ-1.md).
- **CPU mode** works (`--device cpu`) but disables MKLDNN: the Paddle 3.x
  oneDNN PIR path crashes on some CPUs
  (`ConvertPirAttribute2RuntimeAttribute not support`).
- **No page parallelism.** Pages are processed sequentially in one process;
  lower `--pdf-dpi` for throughput.
- **Album cards are page-level by default.** `--pictures layout` adds cropped
  sub-pictures, and `--cards picture` promotes each crop to its own node, but
  the detector is document-oriented: on dense collages it can merge or miss
  panels (a 7-panel test page yielded 5 full + 1 partial crops).
  `layout+sam2` refines the mask inside each box but cannot recover a missed
  panel — the full-corpus evaluation found 104 illustrated pages that layout
  missed entirely and Grounding DINO recovered. Picture mode's full-page
  fallback keeps those pages on the board rather than dropping them. Text
  printed inside artwork remains visible and repeated as OCR text.
- The upstream `paddleocr` binary also exists in `.venv/bin/paddleocr`
  (`doc2md` for Office documents, `api` for the cloud service).

## Documentation

| Document | Contents |
|---|---|
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | process/data flow, module boundaries, ordering, device selection, extension points |
| [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) | file layout, debug loop, tests, coding rules, verification facts |
| [docs/MODELS.md](docs/MODELS.md) | model sources, checksums, offline and multi-device deployment |
| [docs/CARD_MODEL.md](docs/CARD_MODEL.md) | card model tutorial + field reference, coordinates, invariants, JSON Schema |
| [docs/requirements/REQ-1.md](docs/requirements/REQ-1.md) | multi-column reading order: `--layout` design, thresholds, limitations |
| [docs/requirements/REQ-2.md](docs/requirements/REQ-2.md) | artbook card model, album mode, PureRef integration plan |
| [docs/requirements/REQ-3.md](docs/requirements/REQ-3.md) | sub-picture extraction (Tier 2 layout detector): filters, association, limits |
| [docs/requirements/REQ-4.md](docs/requirements/REQ-4.md) | Tier 3 experiment (SAM 2 / Grounding DINO): metrics, findings, recommendation |
| [docs/requirements/REQ-5.md](docs/requirements/REQ-5.md) | layout+sam2 hybrid: mask acceptance, fallback, crop results |
| [docs/requirements/REQ-6.md](docs/requirements/REQ-6.md) | picture-card output: one node per crop, full-page fallback |
| [docs/requirements/REQ-7.md](docs/requirements/REQ-7.md) | SAM 2 mask-bbox opaque crops (supersedes alpha-cutout crops) |
| [docs/requirements/REQ-8.md](docs/requirements/REQ-8.md) | multilingual card text: `translations`, locale set, post-generation pass |
| [evaluation/REPORT.md](evaluation/REPORT.md) | full-corpus evaluation: 245 pages, integrity, recall gap, crop quality, recommendations |
