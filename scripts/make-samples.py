#!/usr/bin/env python3
"""Regenerate the committed sample images.

Kept as a script (not a one-off) so the fixtures are reproducible without
carrying binary provenance in git:

    uv run python scripts/make-samples.py

- samples/tiny.png        one short line; used by scripts/smoke.sh
- samples/demo.png        single-column paragraph with scoring noise
- samples/two-column.png  two aligned columns; reproduces the reading-order
                          limitation documented in docs/requirements/REQ-1.md
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = ROOT / "samples"
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
FONT_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"


def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(FONT_BOLD if bold else FONT, size)


def tiny() -> None:
    image = Image.new("RGB", (520, 120), "white")
    draw = ImageDraw.Draw(image)
    draw.text((20, 30), "OCR TEST 123", fill="black", font=font(48, bold=True))
    image.save(SAMPLES / "tiny.png")


def demo() -> None:
    lines = [
        ("py-agentic-ocr", 34, True),
        ("Agent-friendly OCR for screenshots, scans, and PDFs.", 20, False),
        ("", 20, False),
        ("The pocr CLI returns plain text or stable JSON on stdout,", 17, False),
        ("keeps diagnostics on stderr, and can be called from any", 17, False),
        ("directory once installed. Example: pocr scan.png --json", 17, False),
        ("", 17, False),
        ("Exit codes: 0 success, 2 usage, 3 bad input, 4 engine.", 17, False),
    ]
    image = Image.new("RGB", (900, 400), "white")
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((24, 24, 876, 376), radius=16, outline="#c8d0da", width=2)
    y = 60
    for text, size, bold in lines:
        if text:
            draw.text((56, y), text, fill="#1a2230", font=font(size, bold))
        y += size + 14
    image.save(SAMPLES / "demo.png")


def two_column() -> None:
    left = [
        "2.3 Replication and the ABD Protocol",
        "We are interested in strongly consistent",
        "replication, which ensures that operations",
        "take effect atomically at a single point.",
    ]
    right = [
        "2.4 Challenges",
        "There are many challenges in achieving",
        "replicated shared data in disaggregated",
        "memory with strong liveness guarantees.",
    ]
    image = Image.new("RGB", (1200, 420), "white")
    draw = ImageDraw.Draw(image)
    f = font(22)
    for column, lines in enumerate((left, right)):
        x = 60 + column * 600
        y = 60
        for index, text in enumerate(lines):
            draw.text((x, y), text, fill="#111111", font=font(22, bold=index == 0))
            y += 40
    draw.line((600, 50, 600, 400), fill="#dddddd", width=2)
    image.save(SAMPLES / "two-column.png")


def main() -> None:
    SAMPLES.mkdir(exist_ok=True)
    tiny()
    demo()
    two_column()
    print(f"wrote fixtures to {SAMPLES}")


if __name__ == "__main__":
    main()
