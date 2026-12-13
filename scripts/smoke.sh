#!/usr/bin/env bash
# Fast contract check for pocr (no model downloads beyond what is cached).
set -euo pipefail
cd "$(dirname "$0")/.."

POCR="${POCR:-pocr}"
command -v "$POCR" >/dev/null || { echo "pocr not on PATH"; exit 1; }

echo "[1/7] version"
"$POCR" version

echo "[2/7] info --json"
"$POCR" info --json | python3 -c 'import json,sys; d=json.load(sys.stdin); assert d["device_ready"], d; print("  ", d["device"], d["gpu_name"])'

echo "[3/7] image OCR (json)"
"$POCR" samples/tiny.png --json -q | python3 -c '
import json,sys
d = json.load(sys.stdin)
assert d["ok"] and d["schema_version"] == 1
text = d["inputs"][0]["pages"][0]["text"]
assert "OCR TEST 123" in text, text
print("   text:", text)'

echo "[4/7] missing input exits 3"
set +e
"$POCR" /nonexistent/file.png --json >/tmp/pocr-smoke-err.json 2>/dev/null
code=$?
set -e
[ "$code" -eq 3 ] || { echo "expected exit 3, got $code"; exit 1; }
python3 -c 'import json; d=json.load(open("/tmp/pocr-smoke-err.json")); assert d["ok"] is False'
echo "   exit 3 with ok=false"

echo "[5/7] markdown output"
OUT=$("$POCR" samples/tiny.png --format markdown -q)
[[ "$OUT" == *"OCR TEST 123"* ]] || { echo "markdown missing text"; exit 1; }

echo "[6/7] default layout is still geometric (columns interleave)"
"$POCR" samples/two-column.png -q | python3 -c '
import sys
lines = [l for l in sys.stdin.read().splitlines() if l.strip()]
assert lines[1].startswith("2.4 Challenges"), lines[:3]
print("   second line is the right column, as before:", lines[1][:30])'

echo "[7/7] --layout auto splits columns and leaves single-column input alone"
"$POCR" samples/two-column.png --layout auto --json -q | python3 -c '
import json,sys
page = json.load(sys.stdin)["inputs"][0]["pages"][0]
layout = page["layout"]
assert layout["mode"] == "columns" and layout["gutters"], layout
texts = [line["text"] for line in page["lines"]]
left_tail = next(i for i, t in enumerate(texts) if t.startswith("take effect"))
right_head = next(i for i, t in enumerate(texts) if t.startswith("2.4 Challenges"))
assert left_tail < right_head, (left_tail, right_head)
print("   gutter", layout["gutters"], "left column ends before right starts")'
NONE=$("$POCR" samples/demo.png -q)
AUTO=$("$POCR" samples/demo.png --layout auto -q)
[ "$NONE" = "$AUTO" ] || { echo "auto changed single-column output"; exit 1; }
echo "   single-column output unchanged by auto"

echo "smoke test passed"
