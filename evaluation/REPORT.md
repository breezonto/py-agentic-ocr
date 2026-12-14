# Full-corpus picture-extraction experiment — final report

Date: 2026-12-14 · Branch: `fzb/segmentation` · Commit: `29fef50`

## 1. Scope

Every page of both AKIRA Club volumes was processed end-to-end:

| Volume | Pages | Source |
|---|---|---|
| Vol 1 | 130 | `Akira Club … Vol 1.pdf` (300 dpi scans) |
| Vol 2 | 115 | `Akira Club … Vol 2.pdf` |
| **Total** | **245** | 245 page cards, 245 page images |

Three proposal pipelines were run over the whole corpus:

| Method | Proposals | Crop |
|---|---|---|
| **Tier 2** | PaddleOCR PP-DocLayout_plus-L (`--pictures layout`) | rectangular layout box |
| **Hybrid** | same Tier 2 boxes → SAM 2.1 tiny box prompts (`--pictures layout+sam2`) | alpha mask inside the box, rectangular fallback |
| **Grounding DINO** | zero-shot boxes, prompt `manga cover. illustration.` (`--pictures grounding`) | rectangular box |

SAM 2 automatic-mask generation was **not** run over the full corpus: at
~80 s/page it would take ~5.5 hours. Its single-page benchmark is included for
reference.

Environment: torch 2.7.1+cu126, SAM 2 1.1.0, transformers 5.27.1, NCCL 2.29.3
override, RTX 3060 Laptop 6 GB, WSL2.

## 2. Headline results

| Method | Pictures | Pages with pictures | Pictures/page | Runtime (245 pages) | Per page | Invalid outputs |
|---|---|---|---|---|---|---|
| Tier 2 | 287 | 68 / 245 (28 %) | 1.17 | 2:30 | 0.61 s | **0** |
| Hybrid | 287 | 68 / 245 (28 %) | 1.17 | 3:10 | 0.78 s | **0** |
| Grounding DINO | 397 | 170 / 245 (69 %) | 1.62 | 4:10 | 1.02 s | **0** |
| SAM 2 auto (sample only) | — | — | — | ~80 s/page | — | — |

Per volume:

| Method | Vol 1 pictures | Vol 1 pages w/ pics | Vol 2 pictures | Vol 2 pages w/ pics |
|---|---|---|---|---|
| Tier 2 | 107 | 29 / 130 | 180 | 39 / 115 |
| Hybrid | 107 | 29 / 130 | 180 | 39 / 115 |
| Grounding | 182 | 88 / 130 | 215 | 82 / 115 |

Both Tier 2 and hybrid produced **287 pictures**, and a page-by-page comparison
found **0 count mismatches and 0 bbox mismatches** between them: the hybrid
changes crop pixels only, exactly as designed.

## 3. Integrity — every page

All 245 pages were checked for:

- cards/page counts and picture ids;
- picture boxes inside the page image;
- crop files present and dimensions equal to `bbox_px`;
- SAM mask files present, same size as the crop, and **alpha channel equal to
  the mask**;
- schema validation against `schema/card-model.schema.json`.

Result: **0 invalid pages, 0 integrity errors** across all three methods.
Schemas validate for every `cards.json`; all 287 hybrid masks were accepted
(`sam_score` min 0.628, mean 0.964), with **0 fallbacks** on this corpus.

## 4. Coverage and the recall gap

Picture distribution per page (Tier 2/hybrid identical):

```
0 pictures: 177 pages    1: 21    2: 8    3: 4    4: 3    5: 4
6: 12    7: 5    8: 6    9: 3    11: 1    13: 1
```

The 177 zero-picture pages break down as:

| Classification | Zero-picture pages |
|---|---|
| `captioned` (single full-page image + caption) | 145 |
| `text` (text/colophon pages) | 26 |
| `artwork` (full-page art, no text) | 6 |

This is partly by design: regions covering **>60 % of the page are rejected** as
"sub-pictures" because the page card already carries the full page image. A
single full-page artwork therefore yields zero sub-pictures.

**But the full test exposed a real recall problem.** Grounding DINO detects
pictures on **104 pages where Tier 2/hybrid find none**, and only 2 pages are
Tier-2-only. On 66 pages both find pictures; 197/287 (69 %) of Tier-2 boxes are
matched by Grounding DINO at IoU ≥ 0.5.

A six-page audit of grounding-only pages found genuine illustration content on
all six:

![Grounding-only audit pages: comic panels and merchandise/poster pages](grounding-audit.png)

Examples:

- **Vol 1 p53** — a page of comic panels; Tier 2 = 0, grounding = 6 real panels
  (some boxes nested/duplicated).
- **Vol 2 p70** — merchandise/poster page; Tier 2 = 0, grounding = 6 real
  regions (some boxes merge several posters).
- Vol 1 p62/p55, Vol 2 p99/p104 — panel pages missed by the layout detector.

Grounding DINO's boxes are not clean: they can duplicate an inner object, merge
several posters, or cover a text column (e.g., the colophon page p6), but the
*recall* of illustrated pages is clearly better than the layout detector on this
corpus.

## 5. Crop quality

Crop-level measurements over all 287 crops (not page averages):

| Metric | Tier 2 | Hybrid |
|---|---|---|
| Mean page-background pixels in crop | **20.6 %** | **15.1 %** (−27 % relative) |
| Median background in crop | 8.7 % | 4.0 % |
| Mean transparent area | — | 12.3 % |
| Mean mask fill (mask / layout box) | — | 87.7 % (median 92.9 %) |
| Mean SAM 2 mask score | — | 0.964 |

The hybrid removes roughly a quarter of the page-background pixels from the
average crop while keeping the panel content; the mask is a real alpha cutout,
not just a tighter rectangle.

![Hybrid alpha crops on a checkerboard](crop-gallery.png)

Visible examples across the corpus:

![Corpus contact sheet: collage pages with boxes, plus zero-picture pages](contact-sheet.png)

The 36 "suspicious" pages flagged by the analyzer (text-classified pages with
6–11 pictures) are dominated by collage/poster pages: spot checks of Vol 2 p65
(11 posters) and Vol 1 p66 (8 cover reproductions) confirm genuine pictures.
Flagging them as suspicious is a classification artifact, not necessarily an
extraction error.

## 6. Single-page ground-truth benchmark (p130)

The only fully hand-labelled page remains AKIRA Vol 1 p130 (6 cover
illustrations + 1 typographic panel). Metrics from the earlier controlled test:

| Method | TP/FP/FN | Precision | Recall | F1 | Crop |
|---|---|---|---|---|---|
| Tier 2 | 5/1/1 | 0.83 | 0.83 | 0.83 | rectangle |
| Hybrid | 5/1/1 | 0.83 | 0.83 | 0.83 | alpha mask (6/6 accepted) |
| SAM 2 auto | 5/2/1 | 0.71 | 0.83 | 0.77 | drifting rectangle |
| Grounding DINO | 4/3/2 | 0.57 | 0.67 | 0.61 | rectangle |

The full corpus has **no page-level ground truth**; its numbers are operational
and quality proxies, not precision/recall. The p130 result and the audit above
are the only labelled/grounded evidence.

## 7. Interpretation

1. **The hybrid does its job.** Given a layout proposal, SAM 2 produces a valid
   pixel mask essentially every time (287/287), with 0 fallbacks on this
   corpus, ~0.17 s/page extra, and a 5.5-point reduction in page-background
   pixels inside crops.
2. **Recall is the bottleneck, not masks.** The layout detector misses entire
   illustrated pages (104 pages found only by Grounding DINO). SAM cannot
   recover a picture that was never proposed; the hybrid inherits this.
3. **The 60 % area cap hides panel pages.** It prevents duplicate page-level
   "pictures" but also discards a page-spanning layout box on pages that are
   actually grids of panels; those pages end up with zero sub-pictures.
4. **Grounding DINO is a better recall source but a noisier proposer** on this
   corpus: genuine panels are found, but boxes can duplicate, merge posters, or
   cover text columns.
5. **No zero-shot pipeline is production-exact** on 245 artbook pages at 6 GB;
   the current hybrid is a strong *refiner*, not a complete extractor.

## 8. Recommendation

1. Keep `--pictures layout` as the fast metadata baseline, and
   `--pictures layout+sam2` as the quality crop mode for proposals that exist.
2. Build **union proposals**: layout + Grounding DINO (and possibly a
   border/panel heuristic), deduplicate by IoU/containment, then feed every box
   into the existing SAM 2 refiner. This directly targets the 104 missed pages
   while reusing the validated alpha-crop path.
3. Treat the 60 % area cap as policy, not truth: add a "page-spanning box"
   strategy that subdivides or re-proposes panels (Grounding DINO or a panel
   detector) instead of dropping the whole page.
4. Keep Grounding DINO optional and prompt-tuned; do not enable it by default
   until its false positives (text columns, duplicates) are filtered.
5. Label a stratified set of ~30 pages (collage pages, panel pages, full-page
   art, text pages) to measure real precision/recall; the current full-corpus
   evaluation cannot substitute for that.

## 9. Artifacts

All under `outputs/experiments/full/`:

| Path | Contents |
|---|---|
| `tier2/`, `hybrid/`, `grounding/` | full album outputs (`cards.json`, `album.md`, page images, crops/masks) |
| `tier2.log`, `hybrid.log`, `grounding.log` | timings and run logs |
| `report/pages.csv` | per-page metrics for every method |
| `report/summary.json` | aggregates, consistency, errors |
| `report/summary.md` | generated operational tables |
| `report/contact-sheet.png` | collage examples + zero-picture pages |
| `report/crop-gallery.png` | hybrid alpha crops |
| `report/grounding-audit.png` | grounding-only pages audit |
| `report/FINAL_REPORT.md` | this document |

Reproduce:

```bash
cd /home/breezonto/workspace/ocr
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
