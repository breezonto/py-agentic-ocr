# py-agentic-ocr — Models

## Why the weights are not in git

`pocr` needs the PP-OCRv6 detection and recognition weights (133 MiB total).
They are **not committed**:

- they are binary blobs that would dominate every clone and diff;
- they are hosted and versioned upstream on Hugging Face;
- they are reproducible from a model name, a revision, and a checksum recorded
  below;
- `.gitignore` excludes `models/` on purpose.

Instead, this document is the model contract: what is downloaded, where it
lives, how to verify it, and how to reproduce or move it to another device.

## What gets downloaded

PaddleX fetches each model into `models/paddlex/official_models/<name>/` on
first use. Observed on this machine (2026-12-13, `paddleocr==3.8.0`):

| Role | Model | Hugging Face repo @ revision | Size | `sha256(inference.pdiparams)` |
|---|---|---|---|---|
| Text detection | `PP-OCRv6_medium_det` | `PaddlePaddle/PP-OCRv6_medium_det` @ `8e0f56fb2ef86b461d99cfc7ac5c137738985f61` | 62,320,276 B (59.4 MiB) | `85218d2e3d98f5a21c58b4220627be923a97aee5db3cc71f39536ab31ac53960` |
| Text recognition | `PP-OCRv6_medium_rec` | `PaddlePaddle/PP-OCRv6_medium_rec` @ `e5a92bcbc5cc1b494628e458d267778f0704fd7c` | 76,884,474 B (73.3 MiB) | `1b01c79a914587933f615569e75de54f2e638ebb5d3f3b3c1b38c24ede8c7319` |
| Layout detection (optional) | `PP-DocLayout_plus-L` | `PaddlePaddle/PP-DocLayout_plus-L` (revision resolved by PaddleX) | 125 MB | `24ca3e2e442164505e250deef59f7ee9a54ea12dd32875c9cd6155d959dc97da` |

Each directory contains `inference.json`, `inference.yml`,
`inference.pdiparams`, `README.md`, and `.gitattributes`.

Notes:

- The default `lang=ch` and `lang=en` both use these PP-OCRv6 models (v6 is
  multilingual for its supported languages). Other languages or a pinned
  `--ocr-version` download additional directories under the same cache.
- The revisions above were the repository defaults when the cache was created.
  `pocr` does not pin a Hugging Face revision; it relies on PaddleX's resolver.
  If you need byte-identical weights, keep and ship the cache directory (and
  check the checksums) rather than relying on re-downloads.
- `PP-DocLayout_plus-L` is downloaded only when `pocr album --pictures layout`
  is used. It is a document layout model (RT-DETR-L, 20 categories) and is
  independent of the OCR det/rec models.

## Where models live

```
models/paddlex/                      PADDLE_PDX_CACHE_HOME
├── official_models/
│   ├── PP-OCRv6_medium_det/
│   └── PP-OCRv6_medium_rec/
├── locks/
└── temp/
```

`src/pocr/engine.py` sets `PADDLE_PDX_CACHE_HOME` **before** importing
PaddleOCR, using `models/paddlex` by default. Resolution order:

| Variable | Effect |
|---|---|
| `POCR_MODELS_DIR` | Parent directory for models; the cache becomes `$POCR_MODELS_DIR/paddlex`. |
| `POCR_HOME` | Project root override (models default to `$POCR_HOME/models`). |

Both must be absolute paths when set by a wrapper or service.

## Fetching and verifying

```bash
pocr warmup --json            # downloads if missing, then runs a GPU probe
sha256sum models/paddlex/official_models/*/inference.pdiparams
```

Expected hashes are in the table above. The first fetch needs access to
`huggingface.co`; later runs are fully local. `pocr info --json` reports the
resolved `model_cache` path.

Behind a mirror, set the standard Hugging Face variables before the first run:

```bash
export HF_ENDPOINT=https://hf-mirror.com   # any compatible mirror
pocr warmup
```

For a cache that is already warm, force offline behaviour:

```bash
export HF_HUB_OFFLINE=1
```

## Reproduce on another device (online)

Prerequisites: Linux or WSL2, NVIDIA GPU with a CUDA 12.x-capable driver, `uv`,
and network access.

```bash
git clone <this-repo> py-agentic-ocr
cd py-agentic-ocr

uv sync                       # Python 3.12 + pinned wheels (CUDA runtime included)
uv run pocr warmup            # downloads 133 MiB of weights, validates the GPU
uv run pocr info --json       # expect device_ready: true, gpu_count: 1

ln -sf "$PWD/.venv/bin/pocr" ~/.local/bin/pocr
mkdir -p ~/.dsh/skills && cp -r .dsh/skills/paddleocr ~/.dsh/skills/
./scripts/smoke.sh
```

There is no compilation step and no system CUDA/cuDNN installation; the
`paddlepaddle-gpu` wheel and its `nvidia-*` dependencies carry the runtime.

## Deploy offline / air-gapped

1. **Prepare the environment where the network exists** (see above), so
   `.venv` and `models/paddlex` are complete.
2. **Models** — copy the cache and point the CLI at it:

   ```bash
   rsync -a models/paddlex/ target-host:/srv/ocr-models/paddlex/
   # on the target:
   export POCR_MODELS_DIR=/srv/ocr-models     # cache becomes /srv/ocr-models/paddlex
   export HF_HUB_OFFLINE=1
   ```

   The path need not be inside the repository; `POCR_MODELS_DIR` decouples it.
3. **Python environment** — do not copy `.venv` between machines (absolute
   paths, platform-specific wheels). Either:

   - run `uv sync` on the target against a populated uv cache or a local
     package mirror, or
   - build a wheelhouse on a connected Linux host of the same architecture and
     install into a fresh venv:

     ```bash
     uv export --format requirements-txt --no-hashes > requirements.txt
     pip download -r requirements.txt -d wheelhouse   # online host
     uv venv && .venv/bin/pip install --no-index --find-links wheelhouse -r requirements.txt
     ```

   The PaddlePaddle wheel comes from Paddle's CUDA 12.6 index (pinned in
   `pyproject.toml`); make sure it is present in the wheelhouse.
4. **Verify** on the target:

   ```bash
   pocr info --json
   pocr warmup --json        # must not attempt a download
   ./scripts/smoke.sh
   ```

## Updating or resetting models

- Re-download one model: delete
  `models/paddlex/official_models/<model>` (and its `locks/` entry if the
  download was interrupted), then run `pocr warmup`.
- Switch model generation: `pocr warmup --ocr-version PP-OCRv5` (or
  `PP-OCRv4`); `pocr run --ocr-version …` uses the same cache.
- Different language: `pocr warmup --lang en`; PaddleOCR selects the matching
  recognition model and stores it beside the others.
- Checksums change when upstream republishes or you change the model name —
  update this table when you do.

## Licensing

PaddleOCR and PaddlePaddle are Apache-2.0. The model weights are distributed by
the PaddlePaddle organization on Hugging Face; review the model card for the
terms that apply to redistribution, especially if you ship the cache to another
device.
