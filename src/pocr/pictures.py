"""Picture-region detection for album cards (Tier 2: PaddleOCR layout model).

The OCR pipeline finds text; this module finds *pictures* so a page card can
carry cropped sub-pictures (`pictures[]`) with their own captions.

Tier 2 is deliberately model-based but document-oriented: PaddleOCR's
PP-DocLayout detector proposes `image`/`figure` regions. It is cheap, runs on
the same GPU/pipeline family as OCR, and is useful as a semantic prior, but it
is not an instance segmentation model — dense collages can be missed or merged.
The filtering here removes the most common failure mode (a page-spanning box).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Sequence

PICTURE_LABELS = {"image", "figure"}


@dataclass
class PictureRegion:
    """A detected picture rectangle in page-image pixels."""

    bbox: tuple[float, float, float, float]
    score: float
    label: str

    @property
    def width(self) -> float:
        return self.bbox[2] - self.bbox[0]

    @property
    def height(self) -> float:
        return self.bbox[3] - self.bbox[1]

    @property
    def area(self) -> float:
        return max(0.0, self.width) * max(0.0, self.height)

    def to_dict(self) -> dict[str, Any]:
        return {
            "bbox_px": [round(value, 1) for value in self.bbox],
            "score": round(self.score, 4),
            "label": self.label,
        }


def _iou(a: PictureRegion, b: PictureRegion) -> float:
    ax0, ay0, ax1, ay1 = a.bbox
    bx0, by0, bx1, by1 = b.bbox
    inter_w = max(0.0, min(ax1, bx1) - max(ax0, bx0))
    inter_h = max(0.0, min(ay1, by1) - max(ay0, by0))
    inter = inter_w * inter_h
    union = a.area + b.area - inter
    return inter / union if union > 0 else 0.0


def filter_regions(
    raw: Iterable[PictureRegion],
    page_width: int,
    page_height: int,
    min_area: float = 0.02,
    max_area: float = 0.60,
    min_score: float = 0.3,
    max_iou: float = 0.6,
) -> list[PictureRegion]:
    """Filter layout proposals into usable picture crops.

    - keep only picture-like labels and confident boxes;
    - drop boxes that are too small or cover most of the page (the layout
      model's characteristic "whole page" false positive on collage pages);
    - deduplicate overlapping proposals, keeping the highest score;
    - sort top-to-bottom, left-to-right.
    """
    page_area = float(page_width * page_height)
    kept: list[PictureRegion] = []
    for region in raw:
        if region.label.lower() not in PICTURE_LABELS:
            continue
        area_ratio = region.area / page_area if page_area else 0.0
        if not (min_area <= area_ratio <= max_area):
            continue
        if region.width < 40 or region.height < 40:
            continue
        ratio = region.width / region.height if region.height else 0.0
        if not (0.1 <= ratio <= 10.0):
            continue
        if region.score < min_score:
            continue
        kept.append(region)

    kept.sort(key=lambda region: region.score, reverse=True)
    deduped: list[PictureRegion] = []
    for region in kept:
        if all(_iou(region, other) <= max_iou for other in deduped):
            deduped.append(region)
    deduped.sort(key=lambda region: (region.bbox[1], region.bbox[0]))
    return deduped


def assign_text_blocks(
    blocks: Sequence[dict[str, Any]],
    regions: Sequence[PictureRegion],
    page_width: int,
    page_height: int,
    margin: float = 0.10,
) -> list[list[int]]:
    """Assign OCR text-block indices to picture regions.

    A block belongs to the region containing its centre; otherwise to the
    nearest region whose edge is within `margin` × page diagonal. A block is
    assigned at most once; blocks with no picture stay page-level.
    """
    if not regions:
        return [[] for _ in blocks]
    diagonal = (page_width**2 + page_height**2) ** 0.5
    limit = margin * diagonal
    owned: list[list[int]] = [[] for _ in regions]
    for index, block in enumerate(blocks):
        bbox = block.get("bbox_px") or []
        if len(bbox) != 4:
            continue
        cx = (bbox[0] + bbox[2]) / 2
        cy = (bbox[1] + bbox[3]) / 2
        choice = None
        choice_distance = float("inf")
        for position, region in enumerate(regions):
            x0, y0, x1, y1 = region.bbox
            if x0 <= cx <= x1 and y0 <= cy <= y1:
                choice = position
                choice_distance = 0.0
                break
            dx = max(x0 - cx, 0.0, cx - x1)
            dy = max(y0 - cy, 0.0, cy - y1)
            distance = (dx * dx + dy * dy) ** 0.5
            if distance <= limit and distance < choice_distance:
                choice = position
                choice_distance = distance
        if choice is not None:
            owned[choice].append(index)
    return owned


def _parse_layout_result(result: Any) -> list[PictureRegion]:
    data = getattr(result, "json", None)
    if callable(data):
        data = data()
    if not isinstance(data, dict) or "res" not in data:
        return []
    regions: list[PictureRegion] = []
    for box in data["res"].get("boxes", []):
        coords = [float(value) for value in box.get("coordinate", [])]
        if len(coords) != 4:
            continue
        regions.append(
            PictureRegion(
                bbox=(coords[0], coords[1], coords[2], coords[3]),
                score=float(box.get("score", 0.0)),
                label=str(box.get("label", "")),
            )
        )
    return regions


class LayoutPictureDetector:
    """Tier 2 picture proposals from PaddleOCR's document layout model."""

    def __init__(
        self,
        model_name: str = "PP-DocLayout_plus-L",
        device: str = "gpu:0",
        quiet: bool = False,
    ) -> None:
        import logging
        import os

        from .engine import models_dir

        # PaddleX reads the cache home at import time; keep models project-local.
        os.environ.setdefault("PADDLE_PDX_CACHE_HOME", str(models_dir() / "paddlex"))
        from paddleocr import LayoutDetection

        for noisy in ("httpx", "httpcore", "urllib3", "huggingface_hub", "filelock"):
            logging.getLogger(noisy).setLevel(logging.ERROR)
        if quiet:
            logging.getLogger("paddlex").setLevel(logging.WARNING)
        self.model_name = model_name
        self.model = LayoutDetection(model_name=model_name, device=device)

    def detect(self, image_path: Path) -> list[PictureRegion]:
        results = self.model.predict(str(image_path))
        regions: list[PictureRegion] = []
        for result in results:
            regions.extend(_parse_layout_result(result))
        return regions
