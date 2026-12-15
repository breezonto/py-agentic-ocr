# py-agentic-ocr — Architecture

## Overview

`py-agentic-ocr` is a thin, opinionated wrapper around PaddleOCR, packaged as a
uv project. Its job is to turn "here is an image or a PDF" into "here is a
stable result on stdout" without requiring callers to know anything about
Paddle, CUDA, or the PaddleX pipeline API.

```
                   ┌──────────────────────────────────────────────┐
 stdin/args ──────▶│ cli.py                                       │
                   │  argparse, input expansion, output format    │
                   └───────────────┬──────────────────────────────┘
                                   │ OcrEngine(...).run_file(path)
                   ┌───────────────▼──────────────────────────────┐
                   │ engine.py                                    │
                   │  device selection · PDF rasterisation ·      │
                   │  result normalisation · reading-order sort   │
                   └──────┬──────────────────────────┬────────────┘
                          │                          │
              ┌───────────▼─────────┐   ┌────────────▼─────────────┐
              │ pypdfium2           │   │ PaddleOCR (PaddleX)      │
              │ PDF page → PIL RGB  │   │ det + rec pipelines      │
              └─────────────────────┘   └────────────┬─────────────┘
                                                     │
                                      ┌──────────────▼─────────────┐
                                      │ paddlepaddle-gpu 3.3.1     │
                                      │ CUDA 12.6 / cuDNN 9.5      │
                                      └────────────────────────────┘
```

`pocr` deliberately has **no daemon, no database, and no network service**. Each
invocation is a process: parse args → expand inputs → load the pipeline once →
OCR every input → serialise. That makes it trivial to use from agent shells,
cron, `xargs`, and pipelines, at the cost of a ~3–4 s model load per invocation.

## Data pipeline

```
argv ──▶ expand_inputs()                       files, directories, recursion
            │
            ▼
        OcrEngine.load()                       device probe → PaddleOCR(...)
            │                                  (GPU first, CPU fallback)
            ▼
   ┌── image ──┐        ┌──────── PDF ────────┐
   │ PIL open │        │ pypdfium2 render     │
   │ → BGR    │        │ (dpi/72 scale) → BGR │
   └────┬─────┘        └──────────┬───────────┘
        └────────────┬────────────┘
                     ▼
        pipeline.predict(BGR ndarray)          det → rec, per page
                     ▼
        _payload(result) → rec_texts/rec_scores/rec_polys
                     ▼
        reading-order sort → PageResult ──▶ FileResult
                     ▼
   text | markdown | json | jsonl            (+ optional --out sidecars)
```

### Module boundaries

| Module | Responsibility |
|---|---|
| `src/pocr/cli.py` | Argument parsing (`run`/`info`/`warmup`/`version`), input expansion, progress on stderr, and all output serialisation (text/markdown/json/jsonl). Knows nothing about Paddle beyond the `OcrEngine` interface. |
| `src/pocr/engine.py` | `OcrEngine`: pins the model cache, picks the device, builds the `PaddleOCR` pipeline, rasterises PDFs, runs inference, normalises results, sorts reading order, writes sidecars. Also exposes `env_info()` and the module-level helpers used by `pocr info`. |
| `src/pocr/album.py` | Artbook pipeline: page-image extraction, OCR text-block clustering, card model (`cards.json`), markdown (`album.md`), and the album index. |
| `src/pocr/pictures.py` | Tier 2 sub-picture proposals: PP-DocLayout wrapper, box filtering, and text-block assignment. |
| `src/pocr/__main__.py` | `python -m pocr` entry point. |
| `src/pocr/__init__.py` | Version only. |

The split keeps the *contract* (cli) stable while the *engine* can change
(e.g. swapping PaddleOCR for another backend) without touching argument parsing
or serialisation.

### Result normalisation

PaddleOCR 3.x returns pipeline objects whose payload shape has changed across
minor versions. `_payload()` accepts either a `.json` property/attribute or a
`.to_dict()` method, unwraps `{"res": …}`, and the engine then reads only:

- `rec_texts` (list of strings), `rec_scores` (parallel floats),
- `rec_polys`, falling back to `dt_polys` (list of 4-point polygons).

Missing scores become `0.0`, missing boxes become `[]`, blank lines are dropped,
and `--min-confidence` filters after normalisation so the JSON is identical in
shape whether the threshold is used or not. The output shape is frozen in
[README's JSON schema](../README.md#json-schema-schema_version-1).

### Reading order

PaddleOCR does not guarantee reading order. Two strategies exist; `--layout`
chooses between them per run.

**`none` (default) — geometric bands.** `_order_reading_order()`:

1. sorts lines by their topmost `y`,
2. greedily groups lines into horizontal bands while they stay within
   `max(4 px, 0.5 × median line height)` of the band's centre,
3. sorts each band left→right by minimum `x`.

Correct for screenshots, forms, tables, and single-column documents. It
interleaves columns when they are aligned, which is why the opt-in mode exists.

**`auto` / `columns` — gutter detection.** `order_lines()` calls
`_order_columns(lines, width, depth=1, strict=… )`:

1. Ignore full-width lines ("spanners": titles, tables, figures) when probing,
   using the remaining *narrow* lines.
2. Sweep the x axis over the narrow lines' `[x0, x1]` intervals to find
   low-coverage valleys (≤ 5 % of lines deep). Zero coverage is not required:
   a page number or rule can sit in the gutter.
3. Validate each valley centre: it must lie in the central 20–80 % of the
   content width, have enough lines fully on each side (10 % strict / 6 %
   loose), few crossing lines (8 % / 15 %), an effective gap of at least
   `max(24 px, 2 % width)` (strict) or `max(16 px, 1.5 %)` (loose), and the two
   blocks must overlap vertically by ≥ 50 % (strict) or ≥ 35 % (loose) of the
   shorter block.
4. Widest valid gutter wins. Lines are split into left/right blocks plus
   spanners; spanners are re-inserted at the nearest vertical boundary; each
   block is band-ordered recursively (`depth=1` means no nested split).

`auto` uses the strict thresholds and reports `mode: "none"` when it bails out;
`columns` uses the loose thresholds and *still* reports `none` if no gutter is
found — it never invents a split. The effective decision is recorded per page as
`"layout": {"mode": "columns"|"none", "gutters": [x, …]}`; the per-line `box`
coordinates are always preserved.

The detector is geometry-only and cheap (< 1 ms/page). It is defeated by mixed
layouts (title pages with three-column author grids, tables spanning the
gutter) and does not split three-plus column pages; those cases fall back to
geometric order. See [docs/requirements/REQ-1.md](requirements/REQ-1.md) for the
motivating example and open future work.

### Device selection

`_device_candidates()` implements the policy:

| Request | Candidates, in order |
|---|---|
| `auto` (default) | `gpu:0` (if `paddle.device.cuda.device_count() > 0`), then `cpu` |
| `gpu` / `gpu:0` | `gpu:0`, then `cpu` unless `--no-fallback` |
| `cpu` | `cpu` |

Construction failures are collected and reported together in an `OcrError`
(exit 4). CPU construction always sets `enable_mkldnn=False` because Paddle
3.x's oneDNN PIR path crashes on some CPUs with
`ConvertPirAttribute2RuntimeAttribute not support`. Note that "auto falls back
to CPU" is silent by design except for the `pocr: using …` line on stderr;
`--no-fallback` makes a GPU problem fatal.

### Model cache pinning

`_pin_model_cache()` sets `PADDLE_PDX_CACHE_HOME=<project>/models/paddlex`
*before* `paddleocr`/`paddlex` is imported (PaddleX reads it at import time).
Root resolution:

1. `POCR_HOME` (project root override),
2. else the repository root inferred from `__file__`,
3. models live under `POCR_MODELS_DIR` (override) or `<root>/models`.

Keeping models beside the project makes offline deployment a directory copy and
avoids surprises when `~/.paddlex` is shared with other Paddle tools. See
[MODELS.md](MODELS.md).

### Output and failure contract

- stdout carries **only** results; all progress, PaddleX INFO lines, warnings,
  and errors go to stderr.
- `--json` prints one document; `--jsonl` prints one object per input with
  `meta` on the first line; `text` and `markdown` are human-oriented.
- Exit codes: 0 success, 2 usage, 3 bad input, 4 engine failure, 130 interrupt.
  JSON mode additionally prints `{"ok": false, "error": …}` on failure.

## Album mode (artbooks)

`pocr album` is a second pipeline, not a flag on `run`: artbooks invert the
usual priority (pictures first, text second), and the output shape is a card
model rather than a text document.

```
PDF page ──▶ embedded JPEG? ──yes──▶ copy bytes (byte-exact, 300 dpi)
                  │no
                  └──▶ render page @ --dpi ──▶ JPEG
                              │
                              ▼
                    OcrEngine.run_image()      det+rec, layout none
                              │
                              ▼
              cluster lines → blocks (proximity, orientation)
                              │
                              ▼
           card {image, text_blocks[bbox_px, anchor, zone], stats}
                              │
                 ┌────────────┴─────────────┐
                 ▼                          ▼
           cards.json                album.md (anchors + images + quotes)
```

- **Picture unit** — one page = one embedded image in both AKIRA volumes, so a
  page is the card. If a page is not a single full-page JPEG (multi-image or
  vector), it is rendered at `--dpi` and the whole page becomes the card. With
  `--cards picture`, the unit is the cropped illustration instead (page
  fallback when no sub-picture is detected).
- **Sub-pictures (Tier 2, `--pictures layout`)** — PP-DocLayout_plus-L proposes
  `image`/`figure` boxes; `filter_regions()` drops low-score, tiny, page-spanning
  (> 60 %) and duplicate proposals; crops are saved; `assign_text_blocks()`
  attaches captions by containment or nearest-edge distance. This is a
  document layout model, not instance segmentation: dense collages can be
  merged or missed. See [REQ-3](requirements/REQ-3.md).
- **Hybrid crops (`--pictures layout+sam2`)** — the same layout proposals are
  passed to `SAM2ImagePredictor` as box prompts (one image embedding, one prompt
  per box). For an accepted mask the crop rectangle (`bbox_px`/`anchor`) is the
  mask's tight bounding box inside that prompt, and the saved image is the
  opaque original page cropped to that rectangle (JPEG) plus a mask sidecar.
  Low-score or degenerate masks fall back to the layout rectangle. SAM never
  searches outside the prompt boxes; it refines boundaries, it does not find
  missed panels. Recall stays proposal-bound. The original full-corpus run
  measured 287/287 accepted masks but a 104-page recall gap versus Grounding
  DINO proposals. See [REQ-5](requirements/REQ-5.md),
  [REQ-7](requirements/REQ-7.md), and
  [evaluation/REPORT.md](../evaluation/REPORT.md).
- **Picture cards (`--cards picture`)** — after detection, each accepted
  picture (and its SAM 2 mask, when present) becomes its own card: crop image,
  associated `text`, `classification: "picture"`, plus page-relative
  `bbox_px`/`anchor`/`source_page`. A page with no accepted sub-picture gets
  its largest page-spanning layout proposal as a fallback crop, or the full
  page when there is none. This is the one-node-per-illustration mode consumed
  by Plaza's Workbench board.
- **Text blocks** — OCR lines are merged by proximity: stacked lines when the
  vertical gap ≤ 1.5 × median line height and they overlap horizontally;
  side-by-side lines when the horizontal gap meets the same threshold with
  vertical overlap. Block orientation is decided from the *lines* (tall thin
  boxes ⇒ vertical Japanese, read right-to-left); everything else uses the
  band sorter.
- **Proximity data** — each block keeps its pixel `bbox_px` and a normalised
  `anchor` (block centre ÷ page size), plus a coarse `zone`. These are the
  fields dsh-plaza's built-in Workbench view uses to align OCR and picture
  overlays on each card box; the top-bar **Open** dialog imports
  `cards.json`, and the detail panel shows the selected node's text.
- **Classification** — `artwork` (no lines), `text` (≥ 20 lines or ≥ 15 % text
  area), otherwise `captioned`.
- **Multilingual text** — `text` is always the original OCR language. A
  post-generation translation pass may add `translations` for `en-US`,
  `zh-Hans`, `ja-JP`, and `es-ES`; pocr never translates on its own. After
  cards are generated, pocr automatically computes one global
  `album.dominant_language` over all card text, so mixed-language pieces use
  the album language instead of per-piece guesses. See
  [CARD_MODEL.md](CARD_MODEL.md) §4.8 and the
  [PaddleOCR skill](../.dsh/skills/paddleocr/SKILL.md).
- **Cost** — ~0.4–0.6 s/page on the RTX 3060 (japan model, native 300 dpi);
  embedded JPEGs make image output a copy, not a rasterisation.

See [CARD_MODEL.md](CARD_MODEL.md) for the schema reference,
[REQ-2](requirements/REQ-2.md) for the requirement and future work, and
[REQ-3](requirements/REQ-3.md) for sub-picture extraction.

## Extension points

- **New output format** — add a writer to `cli.py` and a choice to `--format`.
  Do not change the JSON schema without bumping `SCHEMA_VERSION`.
- **Layout-aware ordering** — `--layout` lives in `engine.py`
  (`_detect_gutter`/`_order_columns`). Extend it for nested/3+ columns and
  mixed layouts (REQ-1 future work) without changing the default `none`.
- **Alternative engine** — `cli.py` only needs `load()`, `run_file()`, `env_info()`,
  `gpu_name()`, `cache_home`, `device`, `lang`, `ocr_version`,
  `init_elapsed_s`. A second engine can be injected behind that seam.
- **Server / MCP wrapper** — because the contract is process-level, an MCP
  server or HTTP wrapper can call `pocr --json` or import `OcrEngine` without
  changing either.
- **New languages / OCR versions** — extend `LANGS`/`OCR_VERSIONS` in
  `engine.py`; PaddleOCR downloads the matching models into the same cache.
- **New picture detector** — implement a `detect(path) -> list[PictureRegion]`
  class like `LayoutPictureDetector` and pass it to `process_album()`; the
  filtering/association/crop pipeline is shared.

## Constraints

- **Platform** — PaddlePaddle publishes GPU wheels for Linux (and a separate
  Windows index). macOS is CPU-only; this project targets Linux/WSL2.
- **CUDA is bundled** — `paddlepaddle-gpu` and the `nvidia-*` wheels carry the
  CUDA 12.6 runtime and cuDNN 9.5; the host only needs a compatible driver
  (WSL2 exposes it via `/usr/lib/wsl/lib/libcuda.so.1`).
- **Pinned stack** — `paddlepaddle-gpu==3.3.1`, `paddleocr==3.8.0`,
  Python 3.12. Newer PaddleOCR releases have different pipeline APIs; bumping
  is a deliberate change with a smoke-test run.
- **Sequential pages** — one process, one pipeline, pages processed in order;
  there is no page-level parallelism.
- **stderr is noisy by default** — PaddleX logs model creation/details at INFO;
  `-q` silences them, `--json` consumers should pass it.
