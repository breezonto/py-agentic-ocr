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
    draw.rectangle((60, 200, 740, 900), outline="black", width=4)
    pages.append(image)
pages[0].save(sys.argv[1], save_all=True, append_images=pages[1:], resolution=200)
PY

"$POCR" album "$WORK/test.pdf" --out "$WORK/out" --lang en --min-confidence 0.3 -q

if .venv/bin/python -c "import jsonschema" 2>/dev/null; then
    PYTHON=(.venv/bin/python)
else
    PYTHON=(uv run --no-sync --with jsonschema python)
fi

"${PYTHON[@]}" - "$WORK/out" "$PWD/schema/card-model.schema.json" <<'PY'
import json
import pathlib
import sys

import jsonschema

root = pathlib.Path(sys.argv[1])
schema = json.loads(pathlib.Path(sys.argv[2]).read_text(encoding="utf-8"))
jsonschema.Draft202012Validator.check_schema(schema)

cards_path = next(root.glob("*/cards.json"))
data = json.loads(cards_path.read_text(encoding="utf-8"))
jsonschema.validate(data, schema)
assert data["schema_version"] == 1 and data["kind"] == "artbook-cards", data["kind"]
assert len(data["cards"]) == 2, len(data["cards"])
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
PY
