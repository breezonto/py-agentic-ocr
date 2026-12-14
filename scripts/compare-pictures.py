#!/usr/bin/env python3
"""Compare picture detectors on one page against a hand-labelled ground truth.

Usage (from the repository root):

    .venv/bin/python scripts/compare-pictures.py \
        --page-image outputs/experiments/tier2-vs-tier3/page-p130.png \
        --ground-truth outputs/experiments/tier2-vs-tier3/ground-truth.json \
        --method tier2=outputs/.../tier2/p130/akira-p130/cards.json \
        --method sam2=outputs/.../tier3/sam2/p130/akira-p130/cards.json \
        --method grounding=outputs/.../tier3/grounding/p130/akira-p130/cards.json \
        --out outputs/experiments/tier2-vs-tier3

Writes <out>/<method>.png overlays and <out>/metrics.json, and prints a
markdown table. Matching is greedy: each ground-truth box takes the unused
detection with the highest IoU (threshold 0.5).
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

COLORS = {
    "tier2": "#1f77b4",
    "sam2": "#ff7f0e",
    "grounding": "#9467bd",
    "default": "#d62728",
}


def iou(a: list[float], b: list[float]) -> float:
    ax0, ay0, ax1, ay1 = a
    bx0, by0, bx1, by1 = b
    x0, y0 = max(ax0, bx0), max(ay0, by0)
    x1, y1 = min(ax1, bx1), min(ay1, by1)
    inter = max(0.0, x1 - x0) * max(0.0, y1 - y0)
    area_a = (ax1 - ax0) * (ay1 - ay0)
    area_b = (bx1 - bx0) * (by1 - by0)
    return inter / (area_a + area_b - inter) if area_a + area_b - inter else 0.0


def evaluate(gt: list[list[float]], boxes: list[list[float]]) -> dict:
    used: set[int] = set()
    matches: list[tuple[int, int, float]] = []
    for gt_index, target in enumerate(gt):
        best_index, best_iou = -1, 0.0
        for index, box in enumerate(boxes):
            if index in used:
                continue
            value = iou(target, box)
            if value > best_iou:
                best_index, best_iou = index, value
        if best_iou >= 0.5:
            used.add(best_index)
            matches.append((gt_index, best_index, best_iou))
    tp = len(matches)
    precision = tp / len(boxes) if boxes else 0.0
    recall = tp / len(gt) if gt else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {
        "boxes": len(boxes),
        "tp": tp,
        "fp": len(boxes) - tp,
        "fn": len(gt) - tp,
        "precision": round(precision, 3),
        "recall": round(recall, 3),
        "f1": round(f1, 3),
        "mean_iou": round(sum(item[2] for item in matches) / tp, 3) if tp else 0.0,
        "matches": [
            {"gt": gt_index + 1, "detection": det + 1, "iou": round(value, 3)}
            for gt_index, det, value in matches
        ],
    }


def load_boxes(cards_path: Path) -> list[list[float]]:
    data = json.loads(cards_path.read_text(encoding="utf-8"))
    card = data["cards"][0]
    return [[float(v) for v in picture["bbox_px"]] for picture in card.get("pictures", [])]


def draw(page: Image.Image, gt: list[list[float]], boxes: list[list[float]],
         title: str, color: str, matches: list[dict]) -> Image.Image:
    canvas = page.copy().convert("RGB")
    draw = ImageDraw.Draw(canvas)
    font = ImageFont.load_default(size=22)
    for index, box in enumerate(gt):
        draw.rectangle(box, outline="#00a000", width=3)
        draw.text((box[0] + 4, box[1] + 4), f"GT{index + 1}", fill="#00a000", font=font)
    matched = {item["detection"] - 1: item["iou"] for item in matches}
    for index, box in enumerate(boxes):
        draw.rectangle(box, outline=color, width=4)
        label = f"D{index + 1}"
        if index in matched:
            label += f" {matched[index]:.2f}"
        draw.text((box[0] + 6, box[3] - 28), label, fill=color, font=font)
    draw.rectangle((0, 0, 520, 40), fill="white")
    draw.text((8, 8), title, fill=color, font=font)
    return canvas


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--page-image", required=True)
    parser.add_argument("--ground-truth", required=True)
    parser.add_argument("--method", action="append", required=True,
                        metavar="NAME=PATH", help="name=cards.json")
    parser.add_argument("--out", required=True)
    args = parser.parse_args()

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    page = Image.open(args.page_image).convert("RGB")
    gt_data = json.loads(Path(args.ground_truth).read_text(encoding="utf-8"))
    gt = [[float(v) for v in item["bbox"]] for item in gt_data["pictures"]]

    # Ground-truth-only reference image.
    reference = page.copy()
    draw_ref = ImageDraw.Draw(reference)
    font = ImageFont.load_default(size=24)
    for index, box in enumerate(gt):
        draw_ref.rectangle(box, outline="#00a000", width=4)
        draw_ref.text((box[0] + 6, box[1] + 6), f"GT{index + 1}", fill="#00a000", font=font)
    reference.save(out / "ground-truth.png")

    results = {}
    for item in args.method:
        name, _, path = item.partition("=")
        boxes = load_boxes(Path(path))
        metrics = evaluate(gt, boxes)
        results[name] = metrics
        color = COLORS.get(name, COLORS["default"])
        image = draw(page, gt, boxes, f"{name}: P {metrics['precision']:.2f} "
                     f"R {metrics['recall']:.2f} F1 {metrics['f1']:.2f}", color,
                     metrics["matches"])
        image.save(out / f"{name}.png")

    (out / "metrics.json").write_text(
        json.dumps({"ground_truth": gt_data["pictures"], "methods": results},
                   ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print("| Method | Boxes | TP | FP | FN | Precision | Recall | F1 | Mean IoU |")
    print("|---|---|---|---|---|---|---|---|---|")
    for name, m in results.items():
        print(f"| {name} | {m['boxes']} | {m['tp']} | {m['fp']} | {m['fn']} | "
              f"{m['precision']:.2f} | {m['recall']:.2f} | {m['f1']:.2f} | {m['mean_iou']:.2f} |")


if __name__ == "__main__":
    main()
