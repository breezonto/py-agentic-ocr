# py-agentic-ocr — Development Guide

## Requirements

- Linux or WSL2 with an NVIDIA GPU and a CUDA 12.x-capable driver.
- `uv` ≥ 0.12 (it also installs the pinned Python 3.12 interpreter).
- Internet for `uv sync` and the first `pocr warmup`.
- No system CUDA toolkit, no compilation: the wheels ship the runtime.

## File layout

| Path | Purpose |
|---|---|
| `pyproject.toml` | Project metadata, dependencies, Paddle CUDA 12.6 index, `pocr` entry point. |
| `uv.lock` | Fully pinned resolution (89 packages, including NVIDIA runtime wheels). Commit it. |
| `src/pocr/cli.py` | CLI: subcommands, input expansion, serialisers, exit-code mapping. |
| `src/pocr/engine.py` | `OcrEngine`: model cache, device policy, PDF rendering, normalisation, reading order. |
| `src/pocr/album.py` | Artbook pipeline: embedded-JPEG extraction, text-block clustering, `cards.json`, `album.md`, index. |
| `src/pocr/pictures.py` | Tier 2 sub-picture proposals: PP-DocLayout wrapper, region filtering, caption assignment. |
| `src/pocr/__main__.py` | `python -m pocr` entry. |
| `src/pocr/__init__.py` | `__version__`. |
| `scripts/smoke.sh` | Contract test; the only test suite today. |
| `scripts/test-album.sh` | Album-mode contract test on a generated two-page PDF. |
| `scripts/compare-pictures.py` | Scores picture backends against labelled boxes (IoU/P/R/F1), draws overlays and writes `metrics.json`. |
| `scripts/analyze-full-experiment.py` | Full-corpus QA: per-page integrity, coverage, background/mask stats, method consistency; writes CSV/JSON/Markdown. |
| `schema/card-model.schema.json` | Machine-readable JSON Schema for `cards.json` (draft 2020-12); validated by `test-album.sh`. |
| `evaluation/` | Committed full-corpus evaluation: report, per-page CSV, aggregates, contact sheets. Raw outputs stay in `outputs/` (gitignored). |
| `scripts/make-samples.py` | Regenerates the committed sample images. |
| `samples/` | `tiny.png` (smoke), `demo.png` (single column), `two-column.png` (REQ-1 fixture). |
| `.dsh/skills/paddleocr/SKILL.md` | Agent skill (project copy; the installed copy lives in `~/.dsh/skills/paddleocr/`). |
| `AGENTS.md` | Instructions for coding agents working in this repo. |
| `docs/` | Architecture, this guide, models, card model reference, requirement specs. |
| `models/` | Downloaded weights; **gitignored**, see [MODELS.md](MODELS.md). |
| `.venv/` | uv environment; **gitignored** (~6.7 GB). |

## Setup

```bash
cd /home/breezonto/workspace/ocr
uv sync                                   # create/refresh .venv from uv.lock
uv run pocr warmup                        # download models + GPU probe
ln -sf "$PWD/.venv/bin/pocr" ~/.local/bin/pocr
cp -r .dsh/skills/paddleocr ~/.dsh/skills/   # only after editing the skill
```

The project is installed **editable** (`uv pip show py-agentic-ocr`), so source
edits take effect immediately; only `pyproject.toml` changes require
`uv sync` (which also rewrites `uv.lock` when the dependency set changes).

## Debug loop

1. Edit `src/pocr/*.py`.
2. Run the CLI directly — no reinstall needed:

   ```bash
   uv run pocr samples/demo.png --json -q
   pocr samples/demo.png --json -q        # same, via ~/.local/bin symlink
   ```

3. Run the contract test whenever behaviour or output changes:

   ```bash
   ./scripts/smoke.sh
   ./scripts/test-album.sh     # album mode (builds its own PDF fixture)
   ```

4. For engine-level debugging, import the module and keep one pipeline alive
   (avoids paying the 3–4 s model load per call):

   ```bash
   uv run python - <<'PY'
   from pocr.engine import OcrEngine
   from pathlib import Path
   e = OcrEngine().load()
   print(e.device, e.init_elapsed_s)
   r = e.run_file(Path("samples/demo.png"))
   print(r.pages[0].text)
   PY
   ```

   To iterate on ordering without re-running OCR, keep the lines and call
   `order_lines()` directly:

   ```bash
   uv run python - <<'PY'
   from pathlib import Path
   from pocr.engine import OcrEngine, order_lines
   page = OcrEngine().load().run_file(Path("samples/two-column.png")).pages[0]
   for mode in ("none", "auto", "columns"):
       print(mode, order_lines(page.lines, mode, page.width)[1])
   PY
   ```

There is no watch mode, server, or hot reload: each `pocr` run is a fresh
process by design.

## Testing

`scripts/smoke.sh` is the contract test. It currently asserts:

1. `pocr version` prints a version;
2. `pocr info --json` reports a ready device (GPU when present);
3. `samples/tiny.png` OCRs to `OCR TEST 123` in the JSON schema;
4. a missing file exits **3** and emits `{"ok": false}`;
5. markdown output contains the text;
6. the default two-column output still interleaves (no silent default change);
7. `--layout auto` splits `samples/two-column.png` and leaves `samples/demo.png`
   byte-identical to the default.

`scripts/test-album.sh` additionally validates the generated `cards.json`
against `schema/card-model.schema.json`; it pulls `jsonschema` on demand with
`uv run --with jsonschema`, so the project lockfile stays runtime-only.
It also unit-tests the pure picture filter/association functions
(`filter_regions`, `assign_text_blocks`) without loading the layout model.

Add a check there when you add a flag or a schema field; keep it hermetic
(cached models, no network, no GPU assumptions beyond a visible device). For
layout work, extend the fixture set with `scripts/make-samples.py` and add a
two-column assertion once REQ-1 lands.

### Manual test checklist

1. `pocr info` shows `device: gpu:0`, CUDA 12.6, cuDNN 9.5.1, and the model
   cache path.
2. `pocr samples/demo.png` prints the six lines; stderr shows the device line.
3. `pocr samples/demo.png --json | jq .ok` is `true`; `jq .totals.lines` is 6.
4. `pocr samples/two-column.png` prints the columns interleaved (default), while
   `--layout auto` reads the left column before the right and reports
   `"layout": {"mode": "columns", "gutters": [...]}` in `--json`.
5. `pocr document.pdf --out /tmp/out` writes one `<name>.json` per input and a
   combined stdout document.
6. `pocr ./samples -r --format jsonl` emits one line per image, `meta` only on
   the first.
7. `pocr missing.png` exits 3; `pocr --bogus` exits 2.
8. `nvidia-smi` shows VRAM allocated while a large PDF is processing.
9. `pocr album <artbook.pdf> --out /tmp/album --limit 4` writes
   `<out>/<slug>/{album.md,cards.json,images/}` and `index.md`, with one card
   per page and the page image copied from the PDF.
10. `pocr album <page>.pdf --pictures layout --out /tmp/pics` extracts
    sub-pictures: `cards.json` has `pictures[]` with crops, scores, anchors, and
    `text_block_ids`; `album.md` lists each crop with its captions.
11. `uv run --extra segmentation pocr album <page>.pdf --pictures layout+sam2`
    adds alpha crops (`mode: "sam2"`, `mask`, `sam_score`) and falls back to
    `mode: "layout"` when `--hybrid-mask-min-score` is raised (e.g. 0.99).

### Layout regression checks

The gutter detector is heuristic, so treat these as golden cases before changing
`_detect_gutter()`/`_order_columns()`:

| Input | Expected |
|---|---|
| `samples/two-column.png` | `auto` → `columns`, left column complete before right |
| `samples/demo.png` | `auto` → `none`, output identical to default |
| `samples/tiny.png` | too few lines → `none` |
| Body pages of a two-column paper PDF | `columns` with one gutter (~50 % width) |
| Title pages with author grids / tables in a column | `none` (fallback is acceptable) |

If a change makes a two-column page split twice or scrambles a table row,
prefer reverting to the band order: the detector is conservative on purpose.

## Changing the JSON contract

- Additive fields are fine; removing/renaming one requires bumping
  `SCHEMA_VERSION` in `cli.py` and updating the README schema block, the skill,
  and `AGENTS.md`.
- Keep `ok`, `schema_version`, `engine`, `inputs[].pages[].lines[]`, and
  `totals` stable — agents key on them.
- Keep stdout pure: diagnostics go to `_eprint`.

## Models during development

- `pocr warmup` fetches PP-OCRv6 det+rec into `models/paddlex/`
  (133 MB total; see [MODELS.md](MODELS.md) for checksums).
- Delete `models/paddlex/official_models/<name>` to force a re-download.
- `POCR_MODELS_DIR=/tmp/models` is handy for testing a clean cache without
  touching the working one.
- Never `git add models/`; the directory is ignored on purpose.

## Git workflow

- `uv.lock` and `pyproject.toml` are committed; `.venv/` and `models/` are not.
- `.dsh/skills/` **is** committed (the skill is part of the deliverable).
- Commit messages should name the contract impact, e.g.
  `cli: add --layout columns, keep default ordering unchanged`.

## Coding rules

- Python 3.12, standard library plus the pinned dependencies; no new runtime
  dependency without updating `pyproject.toml` and re-running `uv lock`.
- `engine.py` may import `paddle`/`paddleocr` only lazily, inside methods, so
  `pocr version` and argument errors stay fast.
- Never write to `~/.paddlex`; `_pin_model_cache()` precedes every Paddle
  import.
- Keep every public flag documented in README and in
  `.dsh/skills/paddleocr/SKILL.md`; after editing the skill, copy it to
  `~/.dsh/skills/` (they are two copies on purpose).
- Prefer explicit exit codes over exceptions escaping `main()`.

## Useful verification facts

- Device: `pocr info --json | jq '{device,gpu_name,cuda_version,cudnn_version}'`.
- CUDA visibility inside the venv:
  `uv run python -c "import paddle; print(paddle.device.cuda.device_count())"`.
- Model revision files: `models/paddlex/official_models/*/inference.yml`.
- Installed versions: `uv pip list | grep -Ei 'paddle|numpy|opencv|pillow'`.
- Editable install: `uv pip show py-agentic-ocr | grep -i editable`.
- Skill discovery: `ls ~/.dsh/skills/paddleocr/SKILL.md`; DSH lists the skill
  in the session catalog on its next turn.
