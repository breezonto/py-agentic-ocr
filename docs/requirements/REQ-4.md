# REQ-4 — Tier 3 picture extraction experiment (SAM 2 and Grounding DINO)

## Summary

Tier 2 (`--pictures layout`, PP-DocLayout) is coarse on dense artbook collages.
This branch integrates two heavier Tier 3 backends and compares all three on a
hand-labelled page:

- **`--pictures sam2`** — SAM 2.1 hiera-tiny automatic mask generation, masks
  filtered to panel-like rectangles (area 2–60 %, rectangularity ≥ 0.6,
  largest-in-cluster containment suppression).
- **`--pictures grounding`** — Grounding DINO tiny zero-shot boxes with the
  prompt `"manga cover. illustration."`, threshold 0.2.

Both reuse the album pipeline: OCR → text blocks → `filter_regions()` →
caption assignment → crops → `cards.json` / `album.md`.

Experiment page: AKIRA Club Vol 1, p.130 (six cover illustrations + one
typographic panel), 1280×1585 scan. Full report, overlays, and metrics:
`outputs/experiments/tier2-vs-tier3/` (gitignored).

## Results

| Method | Boxes | TP | FP | FN | Precision | Recall | F1 | Mean IoU | Wall clock |
|---|---|---|---|---|---|---|---|---|---|
| Tier 2 PP-DocLayout | 6 | 5 | 1 | 1 | **0.83** | **0.83** | **0.83** | 0.92 | ~6.6 s |
| Tier 3a SAM 2 auto | 7 | 5 | 2 | 1 | 0.71 | **0.83** | 0.77 | 0.80 | ~82 s |
| Tier 3b Grounding DINO | 7 | 4 | 3 | 2 | 0.57 | 0.67 | 0.61 | 0.93 | ~11 s |

Matching: greedy IoU ≥ 0.5; the typographic panel is excluded from ground truth.
Peak GPU memory: SAM 2 2.67 GB, Grounding DINO 1.76 GB (single image inference).

Other pages: on a technical-drawing page (p80) Tier 2 gives 0, SAM 2 gives 2
(header/caption strips), Grounding DINO 0; on a dense text page (p6) Tier 2 and
SAM 2 give 0, Grounding DINO 1 (whole text column mistaken for a cover).

## Acceptance criteria

- [x] `--pictures sam2` and `--pictures grounding` work through `pocr album`
  with lazy, optional dependencies; the default (`none`) is unchanged.
- [x] Tier 2 (`--pictures layout`) still works and remains the recommended
  default.
- [x] Same output schema (`pictures[]`, `text_block_ids`) for all backends.
- [x] A reproducible comparison script (`scripts/compare-pictures.py`) computes
  precision/recall/F1/IoU and draws overlays.
- [x] Experiment artifacts (report, metrics, overlays, full outputs) written
  under `outputs/experiments/tier2-vs-tier3/`.
- [x] Findings and recommendation recorded (below and in the experiment README).

## Findings

1. **Tier 2 wins on this page** (F1 0.83) and is an order of magnitude faster.
   Its failures are geometric: the tall right cover is cropped only in its lower
   half, and boxes are a few pixels off the panels.
2. **SAM 2 automatic masks under-perform as a detector**: 5/6 recall but boxes
   drift into gutters/neighbours and duplicate adjacent regions; 64-point mask
   generation costs ~1 min/page on the 3060. Masks are pixel-tight though — the
   right place for SAM is refining a good proposal, not proposing.
3. **Grounding DINO has the tightest boxes when it fires** (mean IoU 0.93) but
   the lowest recall and duplicates; semantic prompts do not understand the
   collage layout and a text column can be labelled a cover.
4. **No zero-shot model is a drop-in “exact illustration” extractor** for this
   corpus at 6 GB VRAM.

## Decision

- Keep Tier 2 as the shipped default (`main`), with the documented caveat that
  crops are approximate.
- Follow-up **implemented in [REQ-5](REQ-5.md)**: `--pictures layout+sam2` uses
  layout boxes as SAM 2 prompts and saves alpha/mask crops. On p130 it keeps
  Tier 2 detection metrics, refines 6/6 crops (~9 % background removed), runs in
  ~12 s, and leaves the missing-panel recall gap to better proposals.
- Keep the Grounding DINO backend experimental, not default.

The full-corpus follow-up is summarized in
[evaluation/REPORT.md](../../evaluation/REPORT.md): 245 pages, 0 integrity
errors, 287/287 hybrid masks, and a 104-page recall gap where Grounding DINO
found illustrations the layout detector missed.

## Reproduce

```bash
uv sync --extra segmentation        # torch 2.7.1+cu126, sam2 1.1.0, transformers

curl -L -o models/sam2/sam2.1_hiera_tiny.pt \
  https://dl.fbaipublicfiles.com/segment_anything_2/092824/sam2.1_hiera_tiny.pt

uv run --extra segmentation pocr album /tmp/akira-p130.pdf --out out/p130 --lang japan --pictures sam2
uv run --extra segmentation pocr album /tmp/akira-p130.pdf --out out/p130g --lang japan --pictures grounding

.venv/bin/python scripts/compare-pictures.py \
  --page-image outputs/experiments/tier2-vs-tier3/page-p130.png \
  --ground-truth outputs/experiments/tier2-vs-tier3/ground-truth.json \
  --method tier2=.../tier2/p130/akira-p130/cards.json \
  --method sam2=.../tier3/sam2/p130/akira-p130/cards.json \
  --method grounding=.../tier3/grounding/p130/akira-p130/cards.json \
  --out outputs/experiments/tier2-vs-tier3
```

## Status

experiment complete (branch `fzb/segmentation`); Tier 2 remains the default on
`main`.
