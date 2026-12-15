---
name: paddleocr
description: Use when a task needs text extracted from an image, screenshot, scanned document, or PDF (OCR), in any language PaddleOCR supports (Chinese, English, Japanese, Korean, Latin, Arabic, Cyrillic, Devanagari, ...). The `pocr` CLI wraps a GPU PaddleOCR install and prints plain text, markdown, or a stable JSON schema. Prefer it over ad-hoc tesseract or Python OCR snippets.
---

# PaddleOCR via `pocr`

GPU PaddleOCR 3.8 lives in the **py-agentic-ocr** repository at
`/home/breezonto/workspace/ocr` in a uv-managed venv, with models cached in
`models/paddlex`. A wrapper on `PATH`
(`~/.local/bin/pocr`) makes it callable from any directory without activating
anything. Verify with `pocr info --json`.

## When to use

* Extract text from screenshots, photos, scans, receipts, forms, invoices.
* OCR a PDF page by page (rendered internally with pypdfium2).
* Batch-process a directory of images into per-file JSON.

Not for: heavy document layout/table reconstruction (use `paddleocr doc2md` /
PP-Structure pipelines directly), handwriting-only corpora, or pure image
classification.

## Usage

```bash
pocr IMAGE [IMAGE...] [--json]            # run is the default subcommand
pocr scan.png                             # plain text on stdout
pocr scan.png --json                      # stable JSON (schema_version 1)
pocr doc.pdf --out out/                   # one <name>.json per input
pocr paper.pdf --layout auto              # column-major order for two columns
pocr album book.pdf --out out/album       # artbook: cards.json + album.md
pocr album book.pdf --out out/album --pictures layout+sam2 --cards picture  # one node per crop
pocr ./photos -r --format jsonl --quiet   # batch, one JSON object per line
pocr info --json                          # versions, GPU, model cache
pocr warmup                               # download models + GPU probe
```

Key flags: `--lang ch|en|japan|korean|...` (default `ch`, which also reads
English), `--device auto|gpu|cpu`, `--pdf-dpi 200`, `--min-confidence 0.6`,
`--ocr-version PP-OCRv5`, `--layout none|auto|columns`, `-q`.

For artbooks/albums (picture-heavy PDFs), use `pocr album` instead of
`pocr run`: it extracts each page picture (byte-exact when the page is one
embedded JPEG), clusters sparse OCR text into blocks with pixel boxes and
normalised anchors, and writes `cards.json` (page cards) plus human-readable
`album.md` with the images. Defaults: `--lang japan`, `--min-confidence 0.5`.
Add `--cards picture` to make each accepted crop its own card/node (its image
is the crop, its text is the associated caption, and `source_page` points back
to the page); pages without a detected crop get a full-page fallback. That is
the mode for PureRef-style boards.
Add `--pictures layout` to also crop sub-pictures per page into `pictures[]`
(PaddleOCR PP-DocLayout; coarse on dense collages — verify crops before relying
on them).
On the `fzb/segmentation` branch, `--pictures layout+sam2` adds SAM 2 mask
refinement: an accepted mask crops the original page to the mask's tight
bounding box (opaque JPEG, `mode`/`mask`/`sam_score` fields); the mask is a
sidecar, not an alpha cutout.
It only segments inside the layout boxes it is given (no page-wide search), so
it refines crops but does not improve recall; evaluation:
`/home/breezonto/workspace/ocr/evaluation/REPORT.md`.
Any album's `cards.json` can be opened in dsh-plaza's Plaza → PureRef view
(click/drag it in the file explorer); page mode draws hybrid pictures as teal
overlays, picture mode shows each crop as its own node with a text footer that
expands/collapses.
Card schema and field semantics:
`/home/breezonto/workspace/ocr/docs/CARD_MODEL.md`.

Exit codes: `0` ok, `2` usage, `3` bad/missing input, `4` engine (model/CUDA)
failure. On failure with `--json`, stdout still contains
`{"ok": false, "error": {...}}`.

## Parsing results

`--json` shape (abridged):

```json
{"ok": true, "schema_version": 1,
 "engine": {"device": "gpu:0", "gpu_name": "...", "lang": "ch"},
 "inputs": [{"path": "...", "kind": "image|pdf",
             "pages": [{"index": 0, "width": 2336, "height": 1400,
                        "text": "joined text",
                        "lines": [{"text": "LightRAG", "score": 0.99,
                                   "box": [[x,y],[x,y],[x,y],[x,y]]}],
                        "elapsed_s": 0.18}],
             "elapsed_s": 0.19}],
 "totals": {"files": 1, "pages": 1, "lines": 42, "elapsed_s": 3.4}}
```

Lines are already sorted in reading order (top-to-bottom, left-to-right). For
quick text:

```bash
pocr page.png --json | jq -r '.inputs[0].pages[].text'
pocr page.png --json | jq -r '.inputs[].pages[].lines[] | "\(.score | tonumber | . * 100 | floor)% \(.text)"'
```

`--format jsonl` emits one file object per line (with `meta` on the first) —
prefer it for many files or when streaming.

## Practical notes

* Cold start is ~5 s (imports + model load); a 2336×1400 screenshot takes
  ~0.4 s to infer, a 22-page paper PDF at 200 DPI ~64 s. Use `--quiet` to keep
  stderr silent.
* If stderr says it fell back to CPU, pass `--no-fallback` to surface the
  error instead.
* Line order is geometric by default: on two-column pages the columns
  interleave. Pass `--layout auto` (or `columns`) for papers/reports; the
  per-page `layout.mode` in JSON tells you whether a gutter was found. Detector
  limits and the gutter algorithm: `docs/requirements/REQ-1.md`.
* `--device cpu` works; MKLDNN is disabled automatically because Paddle 3.x's
  oneDNN path crashes on some CPUs.
* Models are project-local (`models/paddlex`); do not delete that directory
  while offline or expecting reproducibility. Sources, checksums, and offline
  deployment: `/home/breezonto/workspace/ocr/docs/MODELS.md`.
* To reinstall/repair: `cd /home/breezonto/workspace/ocr && uv sync`, then
  re-link `~/.local/bin/pocr`.
* Low-confidence noise on UI screenshots is common; filter with
  `--min-confidence 0.6` or in `jq`.
