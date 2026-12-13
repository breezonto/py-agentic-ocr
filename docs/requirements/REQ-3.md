# REQ-3 — Sub-picture extraction (Tier 2: layout detector)

## Summary

`pocr album` originally made one card per page. Pages can contain several
isolated illustrations (a collage of cover reproductions, a grid of panels), and
each needs its own crop plus its own captions. This requirement adds an opt-in
**Tier 2** extractor using PaddleOCR's document layout model
(`PP-DocLayout_plus-L`, via `paddleocr.LayoutDetection`):

- `--pictures layout` proposes picture regions, filters them, crops them to
  `images/<page>-NN.jpg`, assigns nearby OCR text blocks, and records
  `pictures[]` on the page card;
- the page card remains the parent, so consumers that ignore `pictures` are
  unaffected.

Implemented in the album pipeline (`src/pocr/pictures.py`,
`src/pocr/album.py`). A Tier 3 segmentation experiment (SAM 2 / grounding
models) lives on branch `fzb/segmentation` and compares against this baseline.

## Motivation

The AKIRA Club collage page (Vol 1, page 130) contains six cover illustrations
plus one full-width typographic panel. A page-level card preserves the page but
cannot answer "crop each illustration and give me its caption". The card model
therefore needs sub-pictures with geometry and text ownership; the question is
which detector provides them reliably.

## Behaviour

CLI:

```bash
pocr album book.pdf --out out/ --pictures layout \
  [--picture-model PP-DocLayout_plus-L] \
  [--picture-min-score 0.3] [--picture-min-area 0.02] [--picture-max-area 0.60]
```

Pipeline per page:

1. Run OCR and build text blocks as before (blocks now get ids `b01`, `b02`, …).
2. Layout model proposes boxes; keep `image`/`figure` labels.
3. `filter_regions()`:
   - drop boxes outside `[min_area, max_area]` of the page (2 %–60 %);
   - drop boxes smaller than 40 px on either side or with extreme aspect ratio;
   - drop low-confidence boxes (`< min_score`);
   - deduplicate overlapping boxes (IoU > 0.6), keeping the higher score;
   - sort top-to-bottom, left-to-right.
   The 60 % cap deliberately avoids "sub-pictures" that merely duplicate the
   page image (a near-full-page layout box is a common false positive).
4. Crop each box from the page image, save JPEG q=92.
5. `assign_text_blocks()`: block centre containment first, otherwise nearest
   picture edge within 10 % of the page diagonal; each block goes to at most one
   picture. Unassigned text stays page-level.
6. Emit `pictures[]` and render them under `### Pictures` in `album.md`.

## Card model

Optional `pictures[]` is documented in
[CARD_MODEL.md §4.6](../CARD_MODEL.md); the JSON Schema gains a `picture`
definition, and text blocks gain an `id`. All additions are optional, so
`schema_version` stays 1.

## Acceptance criteria

- [x] `--pictures layout` produces crops, `pictures[]`, block ids, and caption
  associations; default (`none`) output is unchanged.
- [x] Filters drop the page-spanning false positive and low-score boxes;
  pure-function unit tests cover both filtering and assignment.
- [x] `album.md` shows unassigned page text once and each picture crop with its
  assigned captions.
- [x] `cards.json` validates against `schema/card-model.schema.json`.
- [x] Works on the three representative pages: collage (6 pictures), technical
  drawing (0 after the 60 % cap), text/colophon (0).
- [ ] Dense collages are fully and precisely segmented (Tier 3 experiment).
- [ ] Non-rectangular or overlapping sprites are supported (needs masks).

## Validation (Tier 2)

| Page | Contents | Tier 2 result |
|---|---|---|
| p130 | 6 cover illustrations + 1 text panel | 6 proposals; 5 full + 1 partial (the tall right-hand cover was cropped only in its lower half) |
| p80 | Technical drawings / diagrams | 0 pictures after the 60 % cap (previously 1 near-page box) |
| p6 | Colophon / text page | 0 pictures |

At the native 1280×1585 scan resolution, precision was 5/6 with no false
positives on p130 (ignoring the partial crop); recall was 5/6 full crops. This
is useful but not "precise" for every panel — exactly the motivation for the
Tier 3 comparison.

## Known limitations

- **Document prior.** PP-DocLayout is trained on papers, books, magazines, and
  reports; dense art collages are out-of-domain.
- **Coarse boxes.** Axis-aligned regions only; a tall panel can be split or a
  group merged. No masks, so irregular/overlapping art is unsupported.
- **Text association is geometric.** Captions far from a picture (e.g. in a
  page margin) are only attached within the 10 % diagonal margin.
- **Model cost.** 125 MB download, extra model load, ~1 s/page; documented in
  [MODELS.md](../MODELS.md).

## Future work (Tier 3)

Evaluate segmentation / zero-shot grounding on the same pages:

- SAM 2 automatic masks + geometric filtering;
- Grounding DINO (or similar) text-prompt boxes, optionally refined by SAM 2;
- compare precision/recall against hand-labelled boxes, plus runtime and VRAM;
- if masks are reliable, extend `pictures[]` with `mask`/alpha crops.

That experiment is tracked on branch `fzb/segmentation`; results are written to
`outputs/experiments/tier2-vs-tier3/` (gitignored).

## Status

done (Tier 2, album `--pictures layout`); Tier 3 experiment in progress on
`fzb/segmentation`.
