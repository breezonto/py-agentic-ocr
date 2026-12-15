# REQ-8 — Multilingual card text

## Summary

Keep `text` as the original OCR-language content and allow an optional
`translations` map on card and picture entries for post-generation
translations. Translation itself is an agent-driven step, not part of `pocr`.

## Motivation

Artbook readers may need captions in another language while the canonical data
must keep the original OCR text. The translation step needs a stable,
validated place to live and a documented locale set so the dsh-plaza detail
panel can switch languages without changing the card footer.

## Behaviour

- `pocr album` continues to write only original OCR text in `text`.
- After cards exist, `pocr album` automatically decides one global
  `album.dominant_language` (one of the four locale codes) from all card text.
  A text piece that mixes languages therefore still uses the album language;
  the decision is never made per piece.
- A card or picture entry may gain an optional `translations` object keyed by
  `en-US` (English US), `zh-Hans` (Simplified Chinese), `ja-JP` (Japanese), or
  `es-ES` (Spanish Spain). Values are translated strings, except the dominant
  locale entry may hold the unchanged original `text`. There is no `original`
  locale key.
- Missing locale keys mean unavailable; consumers must not substitute another
  language.
- The translation pass is triggered by the user after cards exist. The process
  is recorded in `.dsh/skills/paddleocr/SKILL.md`:
  compute/confirm the global dominant language, put the original text in that
  locale's slot, translate into the other three supported locales, merge into
  `translations` without overwriting `text`, validate against the schema, and
  do not invent missing-language content.
- Regenerating an album preserves existing translations only when the emitted
  card/picture id and original `text` still match.
- dsh-plaza's Workbench detail panel offers exactly the four locales (default
  `en-US`, no "Original" option); its global selection persists, missing
  translations show
  "The language selected not available now", and card footers stay in the
  original language.

## Schema additions

- `$defs.locale` enumerates the four current locale codes.
- `album.dominant_language` is optional and references `$defs.locale`.
- `$defs.translations` is an object whose property names must be supported
  locales and whose values are strings.
- `$defs.card.properties.translations` and
  `$defs.picture.properties.translations` are optional.

## Acceptance criteria

- [x] Schema accepts and validates `translations` on cards and pictures.
- [x] Unsupported locale keys, including `original`, are rejected.
- [x] `album.dominant_language` is computed automatically and globally after
  cards are generated.
- [x] Regeneration preserves a translation only for matching id + original
  text.
- [x] The translation workflow is recorded in the PaddleOCR skill.
- [x] dsh-plaza details expose a global four-locale selector with no Original
  option.
- [x] Card footers always show the original OCR language.

## Status

done
