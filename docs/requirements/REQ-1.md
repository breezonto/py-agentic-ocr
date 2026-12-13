# REQ-1 — Layout-aware reading order (multi-column documents)

## Summary

Today `pocr` orders recognised lines **geometrically**: top-to-bottom, with
aligned lines grouped into horizontal bands and read left-to-right. That is
correct for single-column content but interleaves the columns of a two-column
paper, report, or newsletter, because a line in the left column and a line in
the right column share the same vertical band. This requirement adds a
`--layout none|columns|auto` mode that detects vertical gutters and orders each
column before moving to the next, while keeping the current behaviour as the
default.

## Motivation

The OCR itself is accurate; only the order is wrong. On a two-column page the
joined `text` alternates between unrelated sentences, so any downstream
consumer that reads `.text` verbatim (agent summarisation, quoting, indexing)
produces nonsense. Repro, using the committed fixture
`samples/two-column.png`:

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

Expected: the four left lines, then the four right lines. The same failure was
observed on a real 22-page ACM paper (SWARM.pdf), e.g. page 3:

| y | x-range | line |
|---|---|---|
| 204 | 146–789 | `2.3 Read-Write Replication and the ABD Protocol` (left) |
| 206 | 880–1085 | `2.4 Challenges` (right) |
| 248 | 146–821 | `We are interested in strongly consistent replication provid-` |
| 245 | 880–1554 | `There are many challenges in achieving our goal of repli-` |

The two columns are aligned within ~2 px, while the band tolerance is
`max(4 px, 0.5 × median line height)` (≈10 px at 200 DPI). Lowering the
tolerance cannot fix this: the columns are genuinely at the same height.

## Proposed behaviour

| Mode | Behaviour |
|---|---|
| `none` | Current geometric sort. Default, unchanged. |
| `columns` | Detect one or more vertical gutters, partition line boxes into column groups, sort each group top-to-bottom, then concatenate columns left-to-right. |
| `auto` | Try gutter detection; fall back to `none` when no reliable gutter is found (single-column, complex layout). |

Gutter detection (pure geometry, no new model):

1. Project every line's `[x0, x1]` interval onto the x axis.
2. Find empty gaps wider than `max(24 px, 2 % of page width)` that span at least
   the vertical extent of most lines (ignore page margins and header/footer
   regions).
3. Keep the widest candidate as the gutter; split lines by `x0 < gutter < x1`
   (lines crossing the gutter are treated as full-width and emitted in place,
   breaking the column flow).
4. Recurse into each side for 3+ column layouts, with a depth limit.

The JSON document should gain an additive per-page field, e.g.
`"layout": {"mode": "columns", "gutters": [850]}`; `lines`/`text` keep their
shape, the page `text` becomes column-major, and the boxes are unchanged.

## Acceptance criteria

- [ ] `--layout none` reproduces today's output byte-for-byte.
- [ ] `--layout columns` on `samples/two-column.png` yields all left-column
      text before right-column text; `--layout auto` selects `columns` there.
- [ ] `--layout auto` on `samples/demo.png` (single column) equals `none`.
- [ ] Full-width lines (headers, footers, figures spanning the gutter) do not
      cause re-ordering regressions: they are emitted at their vertical
      position, and detection falls back to `none` if the gutter is ambiguous.
- [ ] `--format json` gains `layout` metadata per page without breaking
      `schema_version` consumers (additive).
- [ ] Reading order change is covered in `scripts/smoke.sh` (two-column
      assertion), and the README/skill no longer describe the caveat as
      unconditional.
- [ ] No measurable slowdown (<1 %) for single-column inputs.

## Design notes / constraints

- Keep the implementation in `engine.py` (`order_lines`), so `cli.py` only
  forwards the mode and the schema stays in one place.
- The heuristic must operate on normalised line boxes, not pixels, so it works
  for PDF pages and arbitrary image sizes alike.
- Multi-column layouts with floated figures, tables, or sidebars can defeat
  purely geometric detection; those are the reason `auto` is allowed to bail
  out to `none`.
- The layout-aware alternative is PaddleX's PP-StructureV3 (layout detection +
  region ordering), which ships extra models and a different API. It is not
  proposed here: it costs hundreds of MB and changes result semantics, while
  the gutter heuristic covers the common paper/report case.

## Known limitation

Current releases do not implement any of this. All output uses the `none`
strategy, and the per-line `box` coordinates are the only escape hatch:
consumers can split lines at a known gutter themselves, as documented in
[README's caveats](../../README.md#caveats). The upstream `paddleocr doc2md`
command targets Office documents (docx/xlsx/pptx), not PDFs, so it does not
solve this yet.

## Future work

1. Implement the `--layout` modes and per-page `layout` metadata.
2. Optional PP-StructureV3 backend behind the same flag for pages that defeat
   the geometric heuristic (tables, sidebars, 3+ columns).
3. Region-aware ordering that uses `rec_boxes` and font size (headings) to
   recover section structure.

## Status

open — specified, not implemented.
