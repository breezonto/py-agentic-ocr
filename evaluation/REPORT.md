# Full-corpus picture extraction — evaluation report

**Corpus:** AKIRA Club Vol 1 (130 pages) + Vol 2 (115 pages) = **245 pages**
**Branch:** `fzb/segmentation` (full-test commit `4d15127`)
**Environment:** torch 2.7.1+cu126, SAM 2.1 tiny, Grounding DINO tiny,
transformers 5.27.1, RTX 3060 Laptop 6 GB, WSL2.

> **Revision note (2026-12-15):** [REQ-7](../docs/requirements/REQ-7.md)
> replaced the alpha-cutout crop with an opaque JPEG cropped to the SAM 2
> mask's tight bounding box (mask retained as a sidecar). Detection/recall
> results and runtime below remain valid; RGBA/alpha-specific crop metrics and
> galleries describe the pre-revision outputs.

## TL;DR

- **Tier 2** (`PP-DocLayout` proposals) found 287 pictures on 68 pages in
  **2:30** for the whole corpus; **hybrid** (`layout+sam2`) found the *same*
  287 pictures in **3:10**, with **287/287 pixel masks accepted and 0 fallbacks**.
- The hybrid is a **crop refiner, not a detector**. SAM 2 receives each layout
  box as a prompt; it never searches the page for unproposed pictures.
- Crop quality improved: page-background pixels inside crops went from
  **20.6 % to 15.1 %** (−27 % relative); in that pre-revision run every crop
  had an alpha mask.
- **Recall is the real bottleneck:** Grounding DINO found pictures on
  **104 pages that Tier 2/hybrid missed entirely**; a six-page audit of those
  pages found genuine comic-panel/poster content on all six.
- **Integrity:** 0 invalid pages, crops, masks, or schemas across all methods.
- SAM 2 *automatic* mask generation was not run on 245 pages (~80 s/page ≈
  5.5 h); its single-page benchmark is included for reference.

## 1. What was run

| Method | Proposals | Crop | Full corpus? |
|---|---|---|---|
| Tier 2 | PaddleOCR `PP-DocLayout_plus-L` (`--pictures layout`) | rectangular box | yes |
| Hybrid | the same Tier 2 boxes → SAM 2.1 box prompts (`--pictures layout+sam2`) | alpha mask inside the box, rectangular fallback | yes |
| Grounding DINO | zero-shot boxes, prompt `"manga cover. illustration."` (`--pictures grounding`) | rectangular box | yes |
| SAM 2 auto | 64 × 64 point grid (`--pictures sam2`) | drifting rectangle | no (single-page benchmark) |

## 2. How the hybrid uses SAM 2 — box prompts only

```
PP-DocLayout proposals
      │  filter: area 2–60 %, score, aspect, IoU dedupe
      ▼
  boxes B1 … Bn                    ← layout decides WHERE
      │
      ├─ SAM2ImagePredictor.set_image(page)    (one embedding per page)
      ├─ predict(box=B1) → mask1, score1
      └─ predict(box=Bn) → maskn, scoren
      ▼
mask clipped to its box → RGBA/alpha crop      ← SAM decides WHICH PIXELS
```

Consequences:

- SAM only sees the **proposed boxes**. If the layout detector returns nothing,
  the hybrid produces nothing.
- The mask is **clipped to the layout box** for the crop; the card keeps the
  layout `bbox_px`. The box is a prompt, not a hard fence inside SAM, so small
  spills are discarded.
- Accepted masks become RGBA PNGs (`mode: "sam2"`, `mask`, `sam_score`);
  weak masks fall back to the rectangular crop (`mode: "layout"`).
- Therefore the hybrid improves **crop precision**, never **recall**. A
  missed panel cannot be recovered by SAM.
- Automatic SAM (`--pictures sam2`) is different: it scatters 4,096 point
  prompts over the page, discovers masks itself, and is much slower/noisier.

## 3. Full-corpus results

| Method | Pictures | Pages w/ pictures | Runtime | Per page | Invalid outputs |
|---|---|---|---|---|---|
| Tier 2 | 287 | 68 / 245 (28 %) | 2:30 | 0.61 s | **0** |
| **Hybrid** | 287 | 68 / 245 | 3:10 | 0.78 s | **0** |
| Grounding DINO | 397 | 170 / 245 (69 %) | 4:10 | 1.02 s | **0** |

Per volume:

| Method | Vol 1 | Vol 2 |
|---|---|---|
| Tier 2 | 107 pictures / 29 pages | 180 / 39 |
| Hybrid | 107 / 29 | 180 / 39 |
| Grounding DINO | 182 / 88 | 215 / 82 |

Every one of the 245 pages was checked for card/page counts, box bounds, crop
presence and size, mask presence/size, **alpha == mask**, and schema validity:
**0 errors**. All 287 hybrid masks were accepted (`sam_score` min 0.628, mean
0.964), with **0 fallbacks**.

Tier 2 and hybrid agree **exactly**: 0 picture-count mismatches and 0 bbox
mismatches on all 245 pages.

## 4. Coverage and the recall gap

Picture distribution per page (Tier 2/hybrid identical):

```
0: 177 pages    1: 21    2: 8    3: 4    4: 3    5: 4
6: 12    7: 5    8: 6    9: 3    11: 1    13: 1
```

The 177 zero-picture pages are mostly single-picture pages by design
(`captioned` 145, `text` 26, `artwork` 6); regions covering >60 % of the page
are rejected so the page card is not duplicated as a "sub-picture".

But the full test exposed a real gap:

- Grounding DINO detects pictures on **104 pages where Tier 2/hybrid find none**.
- Only **2 pages** are Tier-2-only; **66 pages** have pictures from both.
- **197/287 (69 %)** of Tier-2 boxes are matched by Grounding DINO at IoU ≥ 0.5.

A six-page audit of grounding-only pages found genuine illustrations on all six:

![Grounding-only audit: comic panels and merchandise/poster pages](grounding-audit.png)

Examples: Vol 1 p53 (comic panels), Vol 1 p62/p55 (portrait panels), Vol 2 p70
(merch/posters), Vol 2 p99/p104 (panels). Grounding boxes are still noisy — they
duplicate inner objects, merge several posters, or occasionally cover text — but
the *recall* of illustrated pages is clearly better.

## 5. Crop quality

Over all 287 crops:

| Metric | Tier 2 | Hybrid |
|---|---|---|
| Mean page-background pixels in crop | **20.6 %** | **15.1 %** (−27 % relative) |
| Median background in crop | 8.7 % | 4.0 % |
| Mean transparent area | — | 12.3 % |
| Mean mask fill (mask / layout box) | — | 87.7 % (median 92.9 %) |
| Mean SAM 2 mask score | — | 0.964 |

![Hybrid alpha crops](crop-gallery.png)

![Corpus contact sheet](contact-sheet.png)

The 36 "suspicious" text-classified pages with many pictures are dominated by
genuine collages; spot checks of Vol 2 p65 (11 posters) and Vol 1 p66 (8 covers)
confirm real pictures.

## 6. Labelled single-page benchmark (p130)

The only fully hand-labelled page is Vol 1 p130 (6 covers + one typographic
panel). It gives the only formal precision/recall numbers:

| Method | TP/FP/FN | Precision | Recall | F1 |
|---|---|---|---|---|
| Tier 2 | 5/1/1 | 0.83 | 0.83 | 0.83 |
| Hybrid | 5/1/1 | 0.83 | 0.83 | 0.83 |
| SAM 2 auto | 5/2/1 | 0.71 | 0.83 | 0.77 |
| Grounding DINO | 4/3/2 | 0.57 | 0.67 | 0.61 |

![Vol 1 p130 benchmark: ground truth vs Tier 2/hybrid, SAM 2 automatic masks, and Grounding DINO](p130-benchmark.jpg)

The page has six labelled illustrations (green boxes in the top-left panel)
plus one typographic panel. Tier 2 and hybrid share the same six boxes (blue):
five match, the tall
right-hand cover is only partially captured. SAM 2 automatic masks produce seven
boxes (orange) with two extra detections, and Grounding DINO produces seven
(red) with lower recall and three extra boxes. The hybrid adds the alpha-mask
crop inside the same blue boxes; its detection metrics are identical to Tier 2
by construction.

Corpus-level numbers are operational/quality proxies, not ground truth.

## 7. Why SAM 2 automatic mode was not run on all pages

`--pictures sam2` uses a **64 × 64 grid = 4,096 point prompts per page** and
must discover masks from scratch. Measured end-to-end: ~82 s/page. For 245 pages
that is ≈ **5.5 hours** of GPU time, so it was excluded from the full run. Its
p130 benchmark (F1 0.77) is a single-page reference, not a corpus metric.
Options if needed: run overnight, use a stratified 20–30-page sample, or lower
`--sam2-points` (faster, lower recall).

## 8. Recommendations

1. Keep `--pictures layout` as the fast baseline and `layout+sam2` as the
   quality crop mode for proposals that exist.
2. **Union proposals**: layout + Grounding DINO (plus optional border/panel
   heuristic), deduplicate, then feed all boxes into the existing SAM refiner.
   This targets the 104 missed pages without changing the validated crop path.
3. Rework the ">60 % page box" rule: subdivide/re-propose page-spanning boxes
   instead of dropping them (panel pages currently get zero sub-pictures).
4. Keep Grounding DINO optional until its duplicate/merged/text-column boxes are
   filtered.
5. Label ~30 stratified pages (collage, panel, full-page art, text) to measure
   real precision/recall before changing defaults.

## 9. Artifacts

Committed in this folder:

| File | Contents |
|---|---|
| `REPORT.md` | this report |
| `pages.csv` | per-page metrics, all methods |
| `summary.json` / `summary.md` | aggregates, consistency, errors, runtime |
| `contact-sheet.png`, `crop-gallery.png` | visual examples |
| `p130-benchmark.jpg` | labelled-page comparison: ground truth, Tier 2/hybrid, SAM 2 auto, Grounding DINO |
| `grounding-audit.png`, `grounding-only-p53/p70.png` | recall-gap audit |

Full outputs (page images, crops, masks, `cards.json`, `album.md`, logs) live in
`outputs/experiments/full/{tier2,hybrid,grounding}/` (gitignored).

Reproduce:

```bash
uv sync --extra segmentation
.venv/bin/pocr album "…Vol 1.pdf" "…Vol 2.pdf" \
  --out outputs/experiments/full/tier2 --lang japan --pictures layout -q
.venv/bin/pocr album "…Vol 1.pdf" "…Vol 2.pdf" \
  --out outputs/experiments/full/hybrid --lang japan --pictures layout+sam2 -q
.venv/bin/pocr album "…Vol 1.pdf" "…Vol 2.pdf" \
  --out outputs/experiments/full/grounding --lang japan --pictures grounding -q
.venv/bin/python scripts/analyze-full-experiment.py \
  --root outputs/experiments/full --methods tier2 hybrid grounding \
  --out outputs/experiments/full/report
```
