#!/usr/bin/env bash
# Album-mode contract check: builds a tiny two-page PDF, runs `pocr album`,
# and asserts the card model, images, markdown, and index.
set -euo pipefail
cd "$(dirname "$0")/.."

POCR="${POCR:-pocr}"
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT

uv run python - "$WORK/test.pdf" <<'PY'
import sys
from PIL import Image, ImageDraw, ImageFont

font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 56)
pages = []
for label in ("ALBUM CARD ONE", "ALBUM CARD TWO"):
    image = Image.new("RGB", (800, 1000), "white")
    draw = ImageDraw.Draw(image)
    draw.text((60, 80), label, fill="black", font=font)
    draw.rectangle((60, 200, 740, 900), fill=(20, 40, 80), outline="black", width=4)
    pages.append(image)
pages[0].save(sys.argv[1], save_all=True, append_images=pages[1:], resolution=200)
PY

"$POCR" album "$WORK/test.pdf" --out "$WORK/out" --lang en --min-confidence 0.3 -q
"$POCR" album "$WORK/test.pdf" --out "$WORK/out-pictures" --lang en --min-confidence 0.3 \
    --pictures layout --cards picture -q

if .venv/bin/python -c "import jsonschema" 2>/dev/null; then
    PYTHON=(.venv/bin/python)
else
    PYTHON=(uv run --no-sync --with jsonschema python)
fi

"${PYTHON[@]}" - "$WORK/out" "$PWD/schema/card-model.schema.json" <<'PY'
import copy
import json
import pathlib
import sys
import tempfile

import jsonschema

root = pathlib.Path(sys.argv[1])
schema = json.loads(pathlib.Path(sys.argv[2]).read_text(encoding="utf-8"))
jsonschema.Draft202012Validator.check_schema(schema)

cards_path = next(root.glob("*/cards.json"))
data = json.loads(cards_path.read_text(encoding="utf-8"))
jsonschema.validate(data, schema)
assert data["schema_version"] == 1 and data["kind"] == "artbook-cards", data["kind"]
assert len(data["cards"]) == 2, len(data["cards"])
assert data["album"].get("dominant_language") == "en-US", data["album"].get("dominant_language")
for card in data["cards"]:
    image = cards_path.parent / card["image"]["path"]
    assert image.exists(), image
    assert card["bbox_pt"][2] > 0 and card["bbox_pt"][3] > 0
    assert card["neighbors"]["next"] or card["page"] == 2
    assert isinstance(card["pictures"], list)
    for block in card["text_blocks"]:
        assert block["id"].startswith("b"), block["id"]

# Pure logic checks for the Tier 2 picture filter/association (no model load).
from pocr.pictures import PictureRegion, assign_text_blocks, filter_regions

raw = [
    PictureRegion((0, 0, 1280, 1585), 0.99, "image"),      # page-spanning false positive
    PictureRegion((100, 100, 400, 400), 0.90, "image"),    # valid
    PictureRegion((500, 500, 700, 700), 0.10, "image"),    # low score
]
kept = filter_regions(raw, 1280, 1585)
assert len(kept) == 1, kept
blocks = [{"id": "b01", "bbox_px": [100, 100, 300, 300], "text": "caption"}]
owned = assign_text_blocks(blocks, kept, 1280, 1585)
assert owned == [[0]], owned
markdown = next(root.glob("*/album.md")).read_text(encoding="utf-8")
assert "ALBUM CARD ONE" in markdown and "ALBUM CARD TWO" in markdown
assert '<a id="p0001">' in markdown
assert (root / "index.md").exists()
print("album test passed:", cards_path.relative_to(root))

# Picture-card mode: each card is a cropped illustration, with a page fallback
# when a page has no detected sub-picture.
picture_root = pathlib.Path(sys.argv[1]).parent / "out-pictures"
picture_path = next(picture_root.glob("*/cards.json"))
picture_data = json.loads(picture_path.read_text(encoding="utf-8"))
jsonschema.validate(picture_data, schema)
assert picture_data["album"]["card_unit"] == "picture", picture_data["album"]
assert len(picture_data["cards"]) == 2, len(picture_data["cards"])
for card in picture_data["cards"]:
    assert card["classification"] == "picture", card["id"]
    assert card["image"]["source"] == "crop", card["image"]
    assert card["image"]["path"] != "", card["id"]
    assert (picture_path.parent / card["image"]["path"]).exists(), card["id"]
    assert card["text"].strip(), card["id"]
    assert card["text_blocks"] == [], card["id"]
picture_markdown = next(picture_root.glob("*/album.md")).read_text(encoding="utf-8")
assert "## Picture p0001-01 (page 1)" in picture_markdown, picture_markdown[:400]

translated = copy.deepcopy(picture_data)
translated["cards"][0]["translations"] = {
    "en-US": "ALBUM CARD ONE",
    "zh-Hans": "专辑卡片一",
    "ja-JP": "アルバムカード一",
    "es-ES": "TARJETA DE ÁLBUM UNO",
}
jsonschema.validate(translated, schema)
invalid = copy.deepcopy(picture_data)
invalid["cards"][0]["translations"] = {"fr-FR": "carte"}
try:
    jsonschema.validate(invalid, schema)
except jsonschema.ValidationError:
    pass
else:
    raise AssertionError("unsupported translation locale was accepted")
original_key = copy.deepcopy(picture_data)
original_key["cards"][0]["translations"] = {"original": "ALBUM CARD ONE"}
try:
    jsonschema.validate(original_key, schema)
except jsonschema.ValidationError:
    pass
else:
    raise AssertionError("the non-locale 'original' translation key was accepted")
blank = copy.deepcopy(picture_data)
blank["cards"][0]["translations"] = {"en-US": "   "}
try:
    jsonschema.validate(blank, schema)
except jsonschema.ValidationError:
    pass
else:
    raise AssertionError("blank translation was accepted")

from pocr.album import (
    _build_picture_cards,
    _dominant_language,
    _load_existing_translations,
    _restore_translations,
)
from pocr.pictures import _mask_subject_box

import numpy as np

mask = np.zeros((30, 40), dtype=bool)
mask[2:25, 3:35] = True
assert _mask_subject_box(mask, 100, 200) == (103.0, 202.0, 135.0, 225.0)
small = np.zeros((10, 12), dtype=bool)
small[2:5, 3:8] = True
assert _mask_subject_box(small, 100, 200) is None

fallback = _build_picture_cards([{
    "id": "p0009", "page": 9, "classification": "artwork",
    "image": {"path": "images/0009.jpg", "width": 800, "height": 1000,
              "source": "embedded", "dpi": 200.0},
    "bbox_pt": [0.0, 0.0, 288.0, 360.0], "text": "page text",
    "pictures": [], "text_blocks": [],
    "stats": {"lines": 1, "blocks": 1, "text_area_ratio": 0.01},
}])
assert fallback[0]["id"] == "p0009" and fallback[0]["label"] == "page", fallback
assert fallback[0]["classification"] == "picture" and fallback[0]["fallback"], fallback
assert fallback[0]["text"] == "page text", fallback

# The dominant language is a single global decision over all card text, so a
# mixed Japanese/English piece still resolves to the album language.
assert _dominant_language([{"text": "これは日本語のテキストです"}]) == "ja-JP"
assert _dominant_language([
    {"text": "これは日本語です"},
    {"text": "The album card is for the readers"},
]) == "ja-JP"
assert _dominant_language([{"text": "专辑卡片一"}]) == "zh-Hans"
assert _dominant_language([{"text": "The album card is for the readers"}]) == "en-US"
assert _dominant_language([{"text": "El álbum de tarjetas para los lectores"}]) == "es-ES"
assert _dominant_language([]) is None

with tempfile.TemporaryDirectory() as tmp:
    album_dir = pathlib.Path(tmp)
    (album_dir / "cards.json").write_text(json.dumps({"cards": [
        {"id": "p0001", "text": "hello", "translations": {"en-US": "hola"}},
        {"id": "p0002", "text": "bye", "translations": {"zh-Hans": "再见"}},
    ]}), encoding="utf-8")
    table = _load_existing_translations(album_dir)
    next_cards = [{"id": "p0001", "text": "hello"}, {"id": "p0002", "text": "changed"}]
    _restore_translations(next_cards, table)
    assert next_cards[0]["translations"] == {"en-US": "hola"}, next_cards
    assert "translations" not in next_cards[1], next_cards
PY
