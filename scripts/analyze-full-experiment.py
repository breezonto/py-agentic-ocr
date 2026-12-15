#!/usr/bin/env python3
"""Full-corpus QA/analysis for the album picture experiment.

Reads the album-mode outputs produced by multiple backends
(`<root>/<method>/<album>/cards.json`), checks every page and crop, and writes
machine- and human-readable reports.

Usage:
    python scripts/analyze-full-experiment.py \
        --root outputs/experiments/full \
        --methods tier2 hybrid [grounding] \
        --out outputs/experiments/full/report
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import statistics
from collections import Counter
from pathlib import Path

import numpy as np
from PIL import Image

BG_TOLERANCE = 45.0


def estimate_background(image: Image.Image) -> np.ndarray:
    arr = np.asarray(image.convert("RGB"))
    border = 8
    strips = [
        arr[:border, :, :].reshape(-1, 3),
        arr[-border:, :, :].reshape(-1, 3),
        arr[:, :border, :].reshape(-1, 3),
        arr[:, -border:, :].reshape(-1, 3),
    ]
    return np.median(np.concatenate(strips, axis=0), axis=0)


def background_fraction(crop: Image.Image, background: np.ndarray) -> tuple[float, float]:
    """Return (background fraction of visible pixels, transparent fraction)."""
    if crop.mode == "RGBA":
        arr = np.asarray(crop)
        visible = arr[..., 3] > 0
        pixels = arr[..., :3][visible]
        transparency = 1.0 - visible.mean()
    else:
        arr = np.asarray(crop.convert("RGB"))
        pixels = arr.reshape(-1, 3)
        transparency = 0.0
    if len(pixels) == 0:
        return 0.0, transparency
    distances = np.linalg.norm(pixels.astype(np.int16) - background.astype(np.int16), axis=1)
    return float((distances < BG_TOLERANCE).mean()), float(transparency)


def box_iou(a: list[float], b: list[float]) -> float:
    x0, y0 = max(a[0], b[0]), max(a[1], b[1])
    x1, y1 = min(a[2], b[2]), min(a[3], b[3])
    inter = max(0.0, x1 - x0) * max(0.0, y1 - y0)
    area_a = (a[2] - a[0]) * (a[3] - a[1])
    area_b = (b[2] - b[0]) * (b[3] - b[1])
    return inter / (area_a + area_b - inter) if area_a + area_b - inter else 0.0


def analyze_method(root: Path, method: str) -> tuple[list[dict], dict]:
    method_root = root / method
    pages: list[dict] = []
    integrity: list[str] = []
    bbox_map: dict[str, list[list[float]]] = {}

    album_dirs = sorted(path for path in method_root.iterdir() if (path / "cards.json").is_file())
    for album_dir in album_dirs:
        document = json.loads((album_dir / "cards.json").read_text(encoding="utf-8"))
        album = document["album"]
        if len(document["cards"]) != album["cards"]:
            integrity.append(f"{method}/{album_dir.name}: cards count mismatch")
        for card in document["cards"]:
            page_image = Image.open(album_dir / card["image"]["path"]).convert("RGB")
            page_width, page_height = page_image.size
            background = estimate_background(page_image)
            pictures = card.get("pictures", [])
            modes = Counter(picture.get("mode", "layout") for picture in pictures)
            sam_scores = [picture["sam_score"] for picture in pictures if "sam_score" in picture]
            fills = []
            backgrounds = []
            transparent = []
            assigned = set()
            picture_boxes = []
            union = np.zeros((page_height, page_width), dtype=bool)
            text_union = np.zeros((page_height, page_width), dtype=bool)
            for block in card.get("text_blocks", []):
                bbox = block.get("bbox_px") or []
                if len(bbox) != 4:
                    continue
                bx0, by0, bx1, by1 = [int(round(v)) for v in bbox]
                bx0, by0 = max(0, bx0), max(0, by0)
                bx1, by1 = min(page_width, bx1), min(page_height, by1)
                if bx1 > bx0 and by1 > by0:
                    text_union[by0:by1, bx0:bx1] = True
            page_errors = []
            text_coverages: list[float] = []

            for picture in pictures:
                box = [float(v) for v in picture["bbox_px"]]
                picture_boxes.append(box)
                if box[0] < 0 or box[1] < 0 or box[2] > page_width or box[3] > page_height:
                    page_errors.append(f"picture {picture['id']} outside page")
                if box[2] <= box[0] or box[3] <= box[1]:
                    page_errors.append(f"picture {picture['id']} empty box")
                crop_path = album_dir / picture["image"]
                if not crop_path.is_file():
                    page_errors.append(f"picture {picture['id']} missing crop")
                    continue
                crop = Image.open(crop_path)
                expected = (round(box[2] - box[0]), round(box[3] - box[1]))
                if abs(crop.width - expected[0]) > 1 or abs(crop.height - expected[1]) > 1:
                    page_errors.append(f"picture {picture['id']} crop size {crop.size} != {expected}")
                if picture.get("mode") == "sam2":
                    mask_path = album_dir / picture.get("mask", "")
                    if not mask_path.is_file():
                        page_errors.append(f"picture {picture['id']} missing mask")
                    else:
                        mask = Image.open(mask_path).convert("L")
                        if mask.size != crop.size:
                            page_errors.append(f"picture {picture['id']} mask size mismatch")
                        # Historical RGBA cutouts stored the mask as alpha; the
                        # revised opaque bbox crops do not. Check the mask only
                        # when an alpha channel is actually present.
                        if crop.mode == "RGBA":
                            alpha = np.asarray(crop)[..., 3]
                            if not np.array_equal(alpha, np.asarray(mask)):
                                page_errors.append(f"picture {picture['id']} alpha != mask")
                        fills.append(float((np.asarray(mask) > 127).mean()))
                bg_fraction, transparency = background_fraction(crop, background)
                backgrounds.append(bg_fraction)
                transparent.append(transparency)
                assigned.update(picture.get("text_block_ids", []))
                x0, y0, x1, y1 = [int(round(v)) for v in box]
                x0, y0 = max(0, x0), max(0, y0)
                x1, y1 = min(page_width, x1), min(page_height, y1)
                if crop.mode == "RGBA":
                    visible = np.asarray(crop.convert("RGBA"))[..., 3] > 0
                    height = min(visible.shape[0], max(0, y1 - y0))
                    width = min(visible.shape[1], max(0, x1 - x0))
                    union[y0:y0 + height, x0:x0 + width] |= visible[:height, :width]
                else:
                    union[y0:y1, x0:x1] = True
                if x1 > x0 and y1 > y0:
                    text_coverages.append(float(text_union[y0:y1, x0:x1].mean()))

            # Duplicate/overlapping picture proposals.
            nested = 0
            for i in range(len(picture_boxes)):
                for j in range(i + 1, len(picture_boxes)):
                    if box_iou(picture_boxes[i], picture_boxes[j]) > 0.8:
                        nested += 1

            text_blocks = card.get("text_blocks", [])
            page = {
                "method": method,
                "album": album_dir.name,
                "page": card["page"],
                "classification": card["classification"],
                "pictures": len(pictures),
                "sam2": modes.get("sam2", 0),
                "layout": modes.get("layout", 0),
                "pictures_with_text": sum(1 for picture in pictures if picture.get("text_block_ids")),
                "text_blocks": len(text_blocks),
                "assigned_blocks": len(assigned),
                "mean_sam_score": round(statistics.fmean(sam_scores), 4) if sam_scores else None,
                "mean_mask_fill": round(statistics.fmean(fills), 4) if fills else None,
                "mean_background": round(statistics.fmean(backgrounds), 4) if backgrounds else None,
                "mean_transparency": round(statistics.fmean(transparent), 4) if transparent else 0.0,
                "picture_coverage": round(float(union.mean()), 4),
                "mean_text_coverage": round(statistics.fmean(text_coverages), 4) if text_coverages else None,
                "overlaps": nested,
                "errors": len(page_errors),
            }
            pages.append(page)
            for error in page_errors:
                integrity.append(f"{method}/{album_dir.name}/p{card['page']}: {error}")
            bbox_map[f"{album_dir.name}:{card['page']}"] = picture_boxes

    summary = {
        "method": method,
        "albums": [path.name for path in album_dirs],
        "pages": len(pages),
        "pictures": sum(page["pictures"] for page in pages),
        "pages_with_pictures": sum(1 for page in pages if page["pictures"]),
        "pages_with_sam2": sum(1 for page in pages if page["sam2"]),
        "sam2": sum(page["sam2"] for page in pages),
        "layout": sum(page["layout"] for page in pages),
        "mean_pictures_per_page": round(statistics.fmean([page["pictures"] for page in pages]), 3),
        "max_pictures": max((page["pictures"] for page in pages), default=0),
        "mean_sam_score": round(statistics.fmean([p["mean_sam_score"] for p in pages if p["mean_sam_score"] is not None]), 4)
        if any(p["mean_sam_score"] is not None for p in pages) else None,
        "mean_mask_fill": round(statistics.fmean([p["mean_mask_fill"] for p in pages if p["mean_mask_fill"] is not None]), 4)
        if any(p["mean_mask_fill"] is not None for p in pages) else None,
        "mean_background": round(statistics.fmean([p["mean_background"] for p in pages if p["mean_background"] is not None]), 4)
        if any(p["mean_background"] is not None for p in pages) else None,
        "mean_transparency": round(statistics.fmean([p["mean_transparency"] for p in pages]), 4) if pages else None,
        "mean_picture_coverage": round(statistics.fmean([p["picture_coverage"] for p in pages if p["pictures"]]), 4)
        if any(p["pictures"] for p in pages) else None,
        "max_picture_coverage": max((p["picture_coverage"] for p in pages), default=0.0),
        "mean_text_coverage": round(statistics.fmean([p["mean_text_coverage"] for p in pages if p["mean_text_coverage"] is not None]), 4)
        if any(p["mean_text_coverage"] is not None for p in pages) else None,
        "pages_with_errors": sum(1 for page in pages if page["errors"]),
        "integrity_errors": integrity,
        "classification_counts": dict(Counter(page["classification"] for page in pages)),
        "pictures_per_page_histogram": dict(sorted(Counter(page["pictures"] for page in pages).items())),
    }
    return pages, summary, bbox_map


def load_runtime(root: Path, method: str) -> str | None:
    log = root / f"{method}.log"
    if not log.is_file():
        return None
    text = log.read_text(encoding="utf-8", errors="replace")
    match = re.search(r"elapsed=([0-9:.]+)", text)
    return match.group(1) if match else None


def consistency(pages_a: list[dict], map_a: dict, pages_b: list[dict], map_b: dict) -> dict:
    keys_a = {f"{page['album']}:{page['page']}" for page in pages_a}
    keys_b = {f"{page['album']}:{page['page']}" for page in pages_b}
    common = sorted(keys_a & keys_b)
    count_mismatch = []
    box_mismatch = []
    for key in common:
        boxes_a, boxes_b = map_a[key], map_b[key]
        if len(boxes_a) != len(boxes_b):
            count_mismatch.append({"page": key, "a": len(boxes_a), "b": len(boxes_b)})
            continue
        for index, (box_a, box_b) in enumerate(zip(boxes_a, boxes_b)):
            if any(abs(box_a[i] - box_b[i]) > 1 for i in range(4)):
                box_mismatch.append({"page": key, "picture": index, "a": box_a, "b": box_b})
    return {
        "common_pages": len(common),
        "count_mismatches": count_mismatch,
        "box_mismatches": box_mismatch,
    }


def write_report(
    out: Path,
    root: Path,
    methods: list[str],
    summaries: dict[str, dict],
    pages: dict[str, list[dict]],
    consistency_results: dict[str, dict],
) -> None:
    out.mkdir(parents=True, exist_ok=True)
    def mean_or_dash(values: list[float]) -> str:
        return f"{statistics.fmean(values):.3f}" if values else "—"

    all_pages = [page for method in methods for page in pages[method]]
    with (out / "pages.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(all_pages[0].keys()))
        writer.writeheader()
        for page in all_pages:
            writer.writerow(page)

    report = {
        "methods": {method: summaries[method] for method in methods},
        "consistency": consistency_results,
        "runtime": {method: load_runtime(root, method) for method in methods},
    }
    (out / "summary.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    lines = ["# Full-corpus experiment — operational report", ""]
    lines.append("| Method | Album | Pages | Pictures | Pages w/ pics | Pics/page | SAM2 | Fallback | Mean SAM score | Mean bg in crops | Mean text in crops | Integrity errors | Runtime |")
    lines.append("|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    for method in methods:
        summary = summaries[method]
        runtime = load_runtime(root, method) or "?"
        for album in summary["albums"]:
            album_pages = [page for page in pages[method] if page["album"] == album]
            count = len(album_pages)
            pictures = sum(page["pictures"] for page in album_pages)
            with_pics = sum(1 for page in album_pages if page["pictures"])
            sam2 = sum(page["sam2"] for page in album_pages)
            fallback = sum(page["layout"] for page in album_pages)
            sam_scores = [page["mean_sam_score"] for page in album_pages if page["mean_sam_score"] is not None]
            backgrounds = [page["mean_background"] for page in album_pages if page["mean_background"] is not None]
            texts = [page["mean_text_coverage"] for page in album_pages if page["mean_text_coverage"] is not None]
            errors = sum(page["errors"] for page in album_pages)
            lines.append(
                f"| {method} | {album} | {count} | {pictures} | {with_pics} | "
                f"{pictures / count:.2f} | {sam2} | {fallback} | "
                f"{mean_or_dash(sam_scores)} | {mean_or_dash(backgrounds)} | "
                f"{mean_or_dash(texts)} | "
                f"{errors} | {runtime} |"
            )
    lines.append("")
    lines.append("## Consistency")
    lines.append("")
    for pair, result in consistency_results.items():
        lines.append(
            f"- {pair}: {result['common_pages']} common pages, "
            f"{len(result['count_mismatches'])} count mismatches, "
            f"{len(result['box_mismatches'])} box mismatches"
        )
    lines.append("")
    lines.append("## Suspicious pages")
    lines.append("")
    for method in methods:
        flagged = [page for page in pages[method] if page["pictures"] > 8 or page["errors"] or
                   (page["classification"] == "text" and page["pictures"] > 2)]
        lines.append(f"### {method} ({len(flagged)} flagged)")
        for page in flagged[:25]:
            lines.append(
                f"- {page['album']} p{page['page']}: {page['classification']}, "
                f"{page['pictures']} pictures, {page['errors']} errors"
            )
        lines.append("")
    (out / "summary.md").write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", required=True)
    parser.add_argument("--methods", nargs="+", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    root = Path(args.root)

    summaries = {}
    pages = {}
    maps = {}
    for method in args.methods:
        if not (root / method).is_dir():
            continue
        pages[method], summaries[method], maps[method] = analyze_method(root, method)

    consistency_results = {}
    if "tier2" in pages and "hybrid" in pages:
        consistency_results["tier2 vs hybrid"] = consistency(pages["tier2"], maps["tier2"], pages["hybrid"], maps["hybrid"])
    if "tier2" in pages and "grounding" in pages:
        consistency_results["tier2 vs grounding"] = consistency(pages["tier2"], maps["tier2"], pages["grounding"], maps["grounding"])

    write_report(Path(args.out), root, [method for method in args.methods if method in summaries],
                 summaries, pages, consistency_results)
    print(json.dumps({method: {
        "pages": summaries[method]["pages"],
        "pictures": summaries[method]["pictures"],
        "sam2": summaries[method]["sam2"],
        "fallback": summaries[method]["layout"],
        "integrity_errors": len(summaries[method]["integrity_errors"]),
    } for method in summaries}, indent=2))


if __name__ == "__main__":
    main()
