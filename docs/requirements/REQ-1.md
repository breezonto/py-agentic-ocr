# REQ-1 — Layout-aware reading order (multi-column documents)

## Summary

`pocr` orders recognised lines **geometrically** by default: top-to-bottom, with
aligned lines grouped into horizontal bands and read left-to-right. That is
correct for single-column content but interleaves the columns of a two-column
paper, report, or newsletter, because a line in the left column and a line in the
right column share the same vertical band.

This requirement adds `--layout none|columns|auto`. `none` keeps the historic
behaviour and remains the default; `columns`/`auto` detect a vertical gutter and
read column-major. Implemented in **0.2.0**.

## Motivation

The OCR itself is accurate; only the order is wrong. On a two-column page the
joined `text` alternates between unrelated sentences, so any downstream consumer
that reads `.text` verbatim (agent summarisation, quoting, indexing) produces
nonsense. Repro with the committed fixture:

```console
$ pocr samples/two-column.png
2.3 Replication and the ABD Protocol
2.4 Challenges
We are interested in strongly consistent
There are many challenges in achieving
replication, which ensures that operations
replicated shared data in disaggregated
take effect atomically at a single point.
memory with strong liveness guarantees.
```

The same failure was observed on a real 22-page ACM paper, e.g. page 3:

| y | x-range | line |
|---|---|---|
| 204 | 146–789 | `2.3 Read-Write Replication and the ABD Protocol` (left) |
| 206 | 880–1085 | `2.4 Challenges` (right) |
| 248 | 146–821 | `We are interested in strongly consistent replication provid-` |
| 245 | 880–1554 | `There are many challenges in achieving our goal of repli-` |

The two columns are aligned within ~2 px, while the band tolerance is
`max(4 px, 0.5 × median line height)` (≈10 px at 200 DPI). Lowering the
tolerance cannot fix this.

## Behaviour as implemented

| Mode | Behaviour |
|---|---|
| `none` | Geometric band sort. **Default**, unchanged from 0.1.0. |
| `auto` | Gutter detection with conservative thresholds; falls back to `none` (and reports it) when the evidence is weak. |
| `columns` | Same detector with looser thresholds, in case `auto`'s conservative checks reject a real gutter. Still never invents a split: no gutter found → `none`. |

Algorithm (`_detect_gutter` / `_order_columns` in `src/pocr/engine.py`):

1. Compute content bounds. Lines narrower than 75 % of the content width are
   *body* lines; wider lines are *spanners* (titles, tables, figures) and are
   excluded from the probe.
2. Sweep the x axis over body-line `[x0, x1]` intervals to find low-coverage
   valleys (≤ `max(1, 5 % of body lines)` deep). Zero coverage is not required —
   a page number or rule sitting in the gutter must not hide it.
3. For each valley centre inside the middle 20–80 % of the content width, accept
   it only if:
   - at least 10 % (strict) / 6 % (loose) of lines lie fully on each side;
   - at most 8 % / 15 % of lines overlap the centre;
   - the effective gap between the facing column edges is at least
     `max(24 px, 2 % page width)` (strict) or `max(16 px, 1.5 %)` (loose);
   - the two side blocks overlap vertically by ≥ 50 % / ≥ 35 % of the shorter
     block.
4. The widest valid valley wins. Body lines split left/right by the gutter;
   spanners are reinserted at the nearest vertical boundary; each side is
   band-ordered. Recursion is limited to one split (`depth=1`).
5. Each page reports `"layout": {"mode": "columns"|"none", "gutters": [x, …]}`;
   line `box` coordinates and the rest of the JSON schema are unchanged
   (additive field, `schema_version` stays 1).

## Validation

On the 22-page SWARM paper used for development, both `auto` and `columns`
detect a gutter on 21 pages; only the title page (full-width title + 3-column
author grid) falls back to `none`. On those pages the relaxed `columns`
thresholds made no difference — they exist for pages with weaker evidence
(short columns, large figures) rather than for this corpus. Verified by
inspection: a body page's left column reads continuously before the right
column starts, and a page containing Table 2 keeps the table rows in band order
instead of splitting its numeric cell columns.

## Acceptance criteria

- [x] `--layout none` reproduces the previous output byte-for-byte.
- [x] `--layout columns` / `auto` on `samples/two-column.png` yields all left
      text before right text; `auto` selects `columns` and reports a gutter.
- [x] `--layout auto` on `samples/demo.png` (single column) equals `none`.
- [x] Full-width lines (headers, captions, page numbers) keep their place; the
      page-number case that originally defeated zero-coverage detection is
      covered by valley detection.
- [x] `--format json` carries per-page `layout` metadata without breaking
      existing consumers (additive).
- [x] `scripts/smoke.sh` asserts the two-column split, the single-column
      fallback, and the unchanged default (7 checks total).
- [x] No measurable slowdown (< 1 ms/page of detection; no extra model).
- [~] Multi-page papers: body pages are column-correct; **title pages with
      three-column author grids** still fall back to `none` (mixed layout).
- [ ] Three-plus column layouts and nested splits are not supported yet.

## Known limitations

- **Mixed layouts** — a title page that combines a full-width title, a
  three-column author block, and two-column body has no single gutter; `auto`
  and `columns` correctly fall back to `none`.
- **Tables** — a table inside a column is ordered by bands (row-major), which is
  usually better than splitting its numeric cell columns. A table that spans
  the page gutter is treated as a spanner.
- **More than two columns** — only one split is performed. The nested split was
  prototyped and disabled: on a two-column page with a table it split the table
  into cell columns and read worse than band order.
- **No layout model** — this is geometry only. PaddleX's PP-StructureV3
  (`PPStructureV3`) remains the heavier, layout-aware alternative for complex
  documents.

## Future work

1. Nested splitting gated by a table/figure detector (or layout model) so 3+
   column pages and sidebars work without regressing tables.
2. Title-page handling: detect author-grid regions separately and order them by
   row, then process the body columns.
3. Feed `rec_boxes`/font size into headings detection to recover section
   structure, not just linear order.

## Status

done (v0.2.0) — single-gutter layout modes shipped with tests and docs;
nested/3+ columns and title pages remain future work.
