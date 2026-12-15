# REQ-5 — Layout+SAM2 hybrid crops

> **Revision:** the alpha-cutout crop described here was superseded by
> [REQ-7](REQ-7.md). `layout+sam2` now saves an opaque JPEG cropped to the SAM
> mask's tight bounding box, with the mask as a same-size sidecar. The
> detection/recall results below remain valid; RGBA-specific metrics describe
> the original implementation.

## Summary

Tier 2 proposals are good enough to locate most illustrations but their crops are
rectangles, so they include beige gutters, panel margins, and background that
belongs to the page rather than the picture. SAM 2's automatic masks find
boundaries but drift and cost ~80 s/page. This requirement combines them:

- **layout proposes** the picture (recall/locality unchanged from Tier 2);
- **SAM 2 refines** each proposal with a box prompt and returns a pixel mask;
- the mask is clipped to the layout box and saved as an **RGBA PNG crop**
  (alpha = mask) plus a `-mask.png` sidecar;
- if the mask looks degenerate (low score or too little coverage), the pipeline
  falls back to the rectangular layout crop.

Implemented on `fzb/segmentation` via `--pictures layout+sam2`.

## Behaviour

```bash
uv sync --extra segmentation
pocr album book.pdf --out out/ --pictures layout+sam2 \
  [--hybrid-mask-min-score 0.5]
```

Pipeline per page:

1. Layout detector proposes regions; `filter_regions()` applies the Tier 2
   filters (area 2–60 %, score, aspect, IoU dedupe).
2. `SAM2ImagePredictor.set_image()` computes the image embedding once.
3. For each region, the layout box is passed as a box prompt; SAM returns a
   mask, predicted IoU, and logits.
4. The mask is clipped to the layout box. It is accepted when
   `sam_score >= --hybrid-mask-min-score` and the clipped mask covers at least
   15 % of the box. Otherwise the rectangle crop is kept (`mode: "layout"`).
5. Accepted masks are saved as `images/<page>-NN.png` (RGBA) and
   `images/<page>-NN-mask.png`; `cards.json` records `mode: "sam2"`,
   `sam_score`, and `mask`.

### Card model additions (all optional)

| Field | Meaning |
|---|---|
| `mode` | `layout` (rectangular fallback) or `sam2` (mask-refined). |
| `mask` | Relative path to the grayscale mask PNG used as alpha. |
| `sam_score` | SAM 2 mask-quality score for the accepted mask. |

`bbox_px` remains the **layout box**, so detection geometry, text association,
and anchors are unchanged; only the crop pixels are refined. The image is RGBA
with transparent background outside the mask.

### Prompt semantics (important)

SAM 2 only segments **inside the layout boxes it is given**. The box is a
prompt, not a page-wide search: if the layout detector proposes nothing, the
hybrid produces nothing; if a box covers only part of an illustration, SAM
cannot recover the rest. Masks are clipped to the box, so the hybrid improves
**crop precision**, never **recall**. The full-corpus test found 104 illustrated
pages that the layout detector missed entirely; Grounding DINO recovered them
(see [evaluation/REPORT.md](../../evaluation/REPORT.md)).

## Acceptance criteria

- [x] `--pictures layout+sam2` works through `pocr album` and keeps all other
  backends intact.
- [x] Detection metrics are identical to Tier 2 (same proposals), by construction.
- [x] Accepted masks remove background from the crop (p130: mean mask fill
  0.91 → ~9 % of the box transparent; scores 0.92–0.99).
- [x] Fallback path is exercised: with `--hybrid-mask-min-score 0.99`, all six
  p130 regions fall back to `mode: "layout"` crops.
- [x] `cards.json` validates against the schema; mask/alpha files exist and match
  the bbox.
- [x] Runtime stays well below automatic SAM: ~12 s/page vs ~82 s.
- [ ] Recover pictures the layout detector missed (out of scope; needs better
  proposals).

## Experiment (p130, 6 illustrations)

| Method | Boxes | TP/FP/FN | F1 | Crop | Time |
|---|---|---|---|---|---|
| Tier 2 | 6 | 5/1/1 | 0.83 | rectangle (includes margins) | 6.6 s |
| **Hybrid** | 6 | 5/1/1 | 0.83 | alpha mask, 6/6 accepted | ~12 s |
| SAM 2 auto | 7 | 5/2/1 | 0.77 | rectangle of drifting mask | 82 s |
| Grounding DINO | 7 | 4/3/2 | 0.61 | rectangle | 11 s |

The hybrid **does not fix recall**: the tall right-hand cover remains partial
because the layout proposal itself only covers its lower half. Fixing that needs
border-aware proposals or a tuned detector; the SAM refiner is orthogonal.

## Why this shape

- **Proposal quality and boundary quality are separate problems.** Mixing them
  (SAM automatic masks) loses both speed and precision.
- **Box prompts are cheap and stable.** One embedding + six box prompts is far
  cheaper than a 64×64 automatic grid and avoids SAM drifting to neighbouring
  elements.
- **Alpha crops are useful downstream.** Canvas/PureRef placement, compositing,
  and annotation can use the mask; consumers that want simple images can ignore
  alpha.
- **The fallback keeps the pipeline total.** Every proposal still produces a
  picture card, even when SAM fails or is low-confidence.

## Limitations / future work

- Masks are clipped to the layout box; if the layout box misses part of the
  picture, SAM cannot add it (recall is proposal-bound).
- Masks are axis-aligned crops; rotated/overlapping art still needs better
  proposals and possibly mask-aware placement.
- `--hybrid-mask-min-score` and the 15 % fill floor are heuristics validated on
  one page; tune on a larger labelled set.
- A future `layout+sam2` could expand the prompt box slightly before prompting
  and keep the mask bbox; currently the layout box wins for stable geometry.

## Status

done on `fzb/segmentation` (v0.3.0 + segmentation extra); `main` keeps Tier 2 as
default. Evaluation: [evaluation/REPORT.md](../../evaluation/REPORT.md)
(summary: [evaluation/README.md](../../evaluation/README.md)).

## Full-corpus validation (245 pages)

Both volumes were processed end-to-end (branch `fzb/segmentation`, full-test
commit `4d15127`):

| Method | Pictures | Pages w/ pics | Runtime | Invalid outputs |
|---|---|---|---|---|
| Tier 2 | 287 | 68 / 245 | 2:30 | 0 |
| Hybrid | 287 | 68 / 245 | 3:10 | 0 |
| Grounding DINO | 397 | 170 / 245 | 4:10 | 0 |

- **Integrity:** 0 errors over 245 pages; every hybrid mask exists, matches the
  crop, and its alpha equals the mask; all outputs validate against the schema.
- **Masks:** 287/287 accepted, 0 fallbacks; mean SAM score 0.964 (min 0.628).
- **Crops:** mean page-background pixels 20.6 % → 15.1 % (−27 % relative);
  mean transparency 12.3 %; mean mask fill 87.7 %.
- **Consistency:** Tier 2 and hybrid have identical picture counts and boxes on
  every page (0 mismatches).
- **Recall gap:** Grounding DINO finds pictures on 104 pages where the layout
  detector finds none; a six-page audit (comic-panel and poster pages) found
  genuine illustrations on all six. The hybrid cannot fix this because it only
  refines existing proposals.

Full report and per-page data are committed under `evaluation/`
(`REPORT.md`, `pages.csv`, `summary.json`, contact sheets); the raw outputs
remain in `outputs/experiments/full/` (gitignored).

Next step: union the layout and grounding proposals, deduplicate, and feed them
into the existing SAM 2 refiner; label ~30 stratified pages to measure real
precision/recall.
