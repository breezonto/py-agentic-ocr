# AGENTS.md — py-agentic-ocr

GPU PaddleOCR packaged for agents. The `pocr` CLI is the product; the uv
environment is the implementation detail.

## Using OCR (do not write new glue)

Any task that needs text from an image, screenshot, scan, or PDF should call
`pocr` — it is on `PATH` (`~/.local/bin/pocr`), so no venv activation is needed:

```bash
pocr FILE_OR_DIR... [--json|--format jsonl] [--out DIR] [--min-confidence X]
pocr paper.pdf --layout auto     # column-major order for two-column pages
pocr album book.pdf --out DIR    # artbooks: cards.json + album.md + images/
pocr album book.pdf --out DIR --pictures layout   # + cropped sub-pictures
pocr album book.pdf --out DIR --pictures layout+sam2   # + SAM 2 bbox-refined crops (branch)
pocr album book.pdf --out DIR --pictures layout+sam2 --cards picture  # one card per crop
pocr info --json        # GPU, versions, model cache
pocr warmup             # fetch models + GPU probe
```

- Parse stdout only: `--json` is one document, `jsonl` is one object per file
  (`meta` on the first). Diagnostics go to stderr; add `-q` in pipelines.
- Exit codes: `0` ok, `2` usage, `3` bad/missing input, `4` engine failure.
- Album sub-pictures (`--pictures layout`) are optimistic: the layout detector
  is document-oriented and can merge or miss panels. Check `pictures[]` before
  trusting crops; captions are attached via `text_block_ids`.
- On `fzb/segmentation`, `--pictures layout+sam2` refines each layout box with
  SAM 2. An accepted mask crops the original image to the mask's tight bounding
  box (opaque JPEG plus a `mask` sidecar, `mode: "sam2"`, `sam_score`). SAM only
  segments inside the boxes it is given; it never searches the page, so recall
  is inherited from layout. Requires `uv sync --extra segmentation`.
  Full-corpus results: [evaluation/REPORT.md](evaluation/REPORT.md).
- `--cards picture` (with `--pictures ...`) makes each accepted crop its own
  card/node: `classification: "picture"`, `image.source: "crop"`, crop
  `image` dimensions, associated `text`, and `source_page`/`bbox_px` pointing
  back to the page. `text_blocks` is empty (the text is in `text`). Pages with
  no accepted crop get their largest page-spanning proposal, else one
  full-page card, so no page disappears. The default `--cards page` contract
  is unchanged.
- **Multilingual text:** `text` is always the original OCR-language text.
  After cards are generated, `pocr album` automatically decides one global
  `album.dominant_language` (one of `en-US`, `zh-Hans`, `ja-JP`, `es-ES`) from
  all card text, so a mixed-language text piece still resolves to the album's
  language rather than being classified per piece. A post-generation
  translation pass (agent-driven, not by `pocr`) may add `translations` keyed
  by those four locales only (never an `original` key): the dominant locale
  holds the original text and the other three hold translations. Missing keys
  mean unavailable. Regeneration preserves a translation only when the
  card/picture id and original text still match. Translation workflow:
  `.dsh/skills/paddleocr/SKILL.md`.
- Album `cards.json` files render directly in dsh-plaza's Workbench
  (PureRef-style) view: use the top-bar **Open** searchable file dialog (or
  drop `cards.json`). The right-side panel is the selected-node detail panel;
  its text area has a global language selector with exactly the four supported
  locales, and the card footer stays in the original language. In page mode,
  hybrid pictures (`mode: "sam2"`) are drawn as teal overlays and `T` toggles
  overlays; in picture mode each node is the crop itself.
- Lines are sorted geometrically by default, so two-column pages interleave.
  Pass `--layout auto` (or `columns`) for papers/reports; the page's `layout`
  metadata says whether a split was applied. Mixed layouts (title pages,
  3+ columns) fall back to `none` — then use per-line `box` to split columns.
- Contract: [README.md](README.md); model sources:
  [docs/MODELS.md](docs/MODELS.md); design:
  [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md); card model:
  [docs/CARD_MODEL.md](docs/CARD_MODEL.md).

## Repository rules

- **Never commit weights or the environment.** `models/` and `.venv/` are
  gitignored. Models are fetched with `pocr warmup`; deployment and offline
  copies are covered by [docs/MODELS.md](docs/MODELS.md).
- **Commit** `uv.lock`, `pyproject.toml`, `src/`, `scripts/`, `samples/`,
  `docs/`, and both skill copies.
- **Keep the JSON contract stable.** Additive fields are fine; anything else
  bumps `SCHEMA_VERSION` in `src/pocr/cli.py` and must update README, the skill,
  and this file.
- **Two skill copies**: `.dsh/skills/paddleocr/SKILL.md` is the source; copy it
  to `~/.dsh/skills/paddleocr/` after editing.
- **Test with `./scripts/smoke.sh`** after CLI/engine changes; it runs in a few
  seconds and needs only cached models.
- **Do not silence stdout** with progress or logging; stdout is data.

## Environment facts

| Fact | Value |
|---|---|
| Project root | `/home/breezonto/workspace/ocr` |
| Python | 3.12 (uv-managed) |
| PaddlePaddle GPU | 3.3.1, CUDA 12.6 runtime, cuDNN 9.5.1 |
| PaddleOCR | 3.8.0 (PP-OCRv6 medium det+rec) |
| Model cache | `models/paddlex` (`POCR_MODELS_DIR` overrides) |
| Recreate env | `uv sync && pocr warmup` |
