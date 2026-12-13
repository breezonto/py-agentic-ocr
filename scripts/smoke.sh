#!/usr/bin/env bash
# Fast contract check for pocr (no model downloads beyond what is cached).
set -euo pipefail
cd "$(dirname "$0")/.."

POCR="${POCR:-pocr}"
command -v "$POCR" >/dev/null || { echo "pocr not on PATH"; exit 1; }

echo "[1/5] version"
"$POCR" version

echo "[2/5] info --json"
"$POCR" info --json | python3 -c 'import json,sys; d=json.load(sys.stdin); assert d["device_ready"], d; print("  ", d["device"], d["gpu_name"])'

echo "[3/5] image OCR (json)"
"$POCR" samples/tiny.png --json -q | python3 -c '
import json,sys
d = json.load(sys.stdin)
assert d["ok"] and d["schema_version"] == 1
text = d["inputs"][0]["pages"][0]["text"]
assert "OCR TEST 123" in text, text
print("   text:", text)'

echo "[4/5] missing input exits 3"
set +e
"$POCR" /nonexistent/file.png --json >/tmp/pocr-smoke-err.json 2>/dev/null
code=$?
set -e
[ "$code" -eq 3 ] || { echo "expected exit 3, got $code"; exit 1; }
python3 -c 'import json; d=json.load(open("/tmp/pocr-smoke-err.json")); assert d["ok"] is False'
echo "   exit 3 with ok=false"

echo "[5/5] markdown output"
OUT=$("$POCR" samples/tiny.png --format markdown -q)
[[ "$OUT" == *"OCR TEST 123"* ]] || { echo "markdown missing text"; exit 1; }

echo "smoke test passed"
