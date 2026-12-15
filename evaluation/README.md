# Evaluation — picture extraction on the AKIRA Club albums

Summary of the full-corpus picture-extraction experiment (245 pages, two
volumes). Full details: [REPORT.md](REPORT.md).

> Crop format was revised after this experiment: `layout+sam2` now saves an
> opaque JPEG cropped to the SAM 2 mask's tight bounding box, with the mask as
> a sidecar ([REQ-7](../docs/requirements/REQ-7.md)). The alpha-crop metrics
> below are historical; detection/recall numbers remain valid.

## Key numbers

| Method | Pictures | Pages with pictures | Runtime (245 pages) | Invalid outputs |
|---|---|---|---|---|
| Tier 2 (`--pictures layout`) | 287 | 68 / 245 | 2:30 | 0 |
| **Hybrid (`--pictures layout+sam2`)** | 287 | 68 / 245 | 3:10 | 0 |
| Grounding DINO (`--pictures grounding`) | 397 | 170 / 245 | 4:10 | 0 |

- **Hybrid masks:** 287/287 accepted, 0 fallbacks; SAM score mean 0.964.
- **Crop quality:** background pixels inside crops 20.6 % → 15.1 %
  (−27 % relative); mean transparency 12.3 %.
- **Integrity:** 0 invalid pages/crops/masks; all outputs schema-valid.
- **Recall gap:** Grounding DINO finds pictures on 104 pages the layout detector
  misses; a six-page audit found genuine illustrations on all six.

## Important semantics

`layout+sam2` is a **refiner**, not a detector. SAM 2 receives each layout box
as a prompt and its mask is clipped to that box; it never searches the page for
unproposed pictures. The hybrid improves crop pixels only, so layout recall
remains the bottleneck.

## Artifacts

| File | Contents |
|---|---|
| [REPORT.md](REPORT.md) | full report, methods, metrics, audit, recommendations |
| [pages.csv](pages.csv) | per-page metrics for all methods |
| [summary.json](summary.json) / [summary.md](summary.md) | aggregates and runtime |
| [contact-sheet.png](contact-sheet.png) | collage examples + zero-picture pages |
| [crop-gallery.png](crop-gallery.png) | hybrid alpha crops |
| [grounding-audit.png](grounding-audit.png) | grounding-only recall-gap audit |

![Hybrid alpha crops](crop-gallery.png)

Full outputs (cards, images, masks) are under
`outputs/experiments/full/` in the working tree (gitignored).
