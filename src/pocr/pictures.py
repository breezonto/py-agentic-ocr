"""Picture-region detection for album cards.

The OCR pipeline finds text; this module finds *pictures* so a page card can
carry cropped sub-pictures (`pictures[]`) with their own captions.

Tier 2 is deliberately model-based but document-oriented: PaddleOCR's
PP-DocLayout detector proposes `image`/`figure` regions. It is cheap, runs on
the same GPU/pipeline family as OCR, and is useful as a semantic prior, but it
is not an instance segmentation model — dense collages can be missed or merged.
The filtering here removes the most common failure mode (a page-spanning box).

The hybrid backend keeps the layout proposals (so recall/locality do not
change) and asks SAM 2 for a mask inside each box. A mask is accepted only when
its score and fill ratio look sane; otherwise the card keeps the rectangular
layout crop.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Protocol, Sequence

PICTURE_LABELS = {"image", "figure"}


class PictureDetector(Protocol):
    """A backend that proposes picture rectangles for one page image."""

    def detect(self, image_path: Path) -> list["PictureRegion"]: ...


@dataclass
class PictureRegion:
    """A detected picture rectangle in page-image pixels."""

    bbox: tuple[float, float, float, float]
    score: float
    label: str
    mask: Any = None
    mask_score: float | None = None
    mask_bbox: tuple[float, float, float, float] | None = None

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
    allowed_labels: set[str] | None = PICTURE_LABELS,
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
        if allowed_labels is not None and region.label.lower() not in allowed_labels:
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

    allowed_labels: set[str] | None = PICTURE_LABELS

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


class Sam2PictureDetector:
    """Tier 3a: class-agnostic SAM 2 masks, filtered into panel-like rectangles."""

    allowed_labels: set[str] | None = None

    def __init__(
        self,
        checkpoint: str | Path,
        config: str = "configs/sam2.1/sam2.1_hiera_t.yaml",
        device: str = "cuda",
        points_per_side: int = 64,
        quiet: bool = False,
    ) -> None:
        import logging

        import torch
        from sam2.automatic_mask_generator import SAM2AutomaticMaskGenerator
        from sam2.build_sam import build_sam2

        if quiet:
            for noisy in ("sam2", "httpx", "huggingface_hub", "urllib3"):
                logging.getLogger(noisy).setLevel(logging.ERROR)
        self._torch = torch
        self.device = device
        self.model = build_sam2(config, str(checkpoint), device=device)
        self.generator = SAM2AutomaticMaskGenerator(
            self.model,
            points_per_side=points_per_side,
            pred_iou_thresh=0.8,
            stability_score_thresh=0.85,
            box_nms_thresh=0.7,
            crop_n_layers=0,
        )

    def detect(self, image_path: Path) -> list[PictureRegion]:
        import numpy as np
        from PIL import Image

        image = np.array(Image.open(image_path).convert("RGB"))
        height, width = image.shape[:2]
        masks = self.generator.generate(image)

        candidates: list[tuple[float, dict[str, Any]]] = []
        for mask in masks:
            x, y, w, h = (float(value) for value in mask["bbox"])
            area = float(mask["area"])
            ratio = area / (width * height)
            rectangularity = area / max(1.0, w * h)
            if not (0.02 <= ratio <= 0.60):
                continue
            if w < 40 or h < 40 or rectangularity < 0.60:
                continue
            candidates.append((area, mask))

        # Panels are large; keep the largest mask in each overlapping cluster so
        # sub-object masks (faces, lettering) do not win over the panel.
        candidates.sort(key=lambda item: item[0], reverse=True)
        kept: list[tuple[float, dict[str, Any]]] = []
        for area, mask in candidates:
            box = _mask_box(mask)
            if any(_contains_or_overlaps(box, _mask_box(other), area, other_area)
                   for other_area, other in kept):
                continue
            kept.append((area, mask))

        regions: list[PictureRegion] = []
        for _, mask in kept:
            box = _mask_box(mask)
            score = 0.5 * float(mask["predicted_iou"]) + 0.5 * float(mask["stability_score"])
            regions.append(PictureRegion(bbox=box, score=score, label="sam2"))
        return regions


class GroundingDinoPictureDetector:
    """Tier 3b: zero-shot grounding boxes (optionally mask-refined later)."""

    allowed_labels: set[str] | None = None

    def __init__(
        self,
        model_id: str = "IDEA-Research/grounding-dino-tiny",
        prompt: str = "manga cover. illustration.",
        threshold: float = 0.2,
        device: str = "cuda",
        quiet: bool = False,
    ) -> None:
        import logging

        import torch
        from transformers import AutoModelForZeroShotObjectDetection, AutoProcessor

        if quiet:
            for noisy in ("transformers", "httpx", "huggingface_hub", "urllib3"):
                logging.getLogger(noisy).setLevel(logging.ERROR)
        self._torch = torch
        self.device = device
        self.prompt = prompt
        self.threshold = threshold
        self.processor = AutoProcessor.from_pretrained(model_id)
        self.model = AutoModelForZeroShotObjectDetection.from_pretrained(model_id).to(device).eval()

    def detect(self, image_path: Path) -> list[PictureRegion]:
        from PIL import Image

        image = Image.open(image_path).convert("RGB")
        inputs = self.processor(images=image, text=self.prompt, return_tensors="pt").to(self.device)
        with self._torch.no_grad():
            outputs = self.model(**inputs)
        results = self.processor.post_process_grounded_object_detection(
            outputs,
            inputs.input_ids,
            threshold=self.threshold,
            text_threshold=self.threshold,
            target_sizes=[image.size[::-1]],
        )[0]
        labels = results.get("text_labels") or results.get("labels") or []
        regions: list[PictureRegion] = []
        for index, (score, box) in enumerate(zip(results["scores"], results["boxes"])):
            coords = [float(value) for value in box]
            label = str(labels[index]) if index < len(labels) else "object"
            regions.append(
                PictureRegion(
                    bbox=(coords[0], coords[1], coords[2], coords[3]),
                    score=float(score),
                    label=label,
                )
            )
        return regions


class HybridPictureDetector:
    """Tier 2 proposals refined by SAM 2 box-prompted masks.

    Layout supplies *where* (and therefore recall/locality identical to Tier 2);
    SAM supplies the picture silhouette inside each accepted box. The crop is
    the *bounding box of that mask* (an opaque rectangle, not an alpha cutout);
    rejected or failed masks fall back to the rectangular layout crop, so every
    proposal is still usable.
    """

    allowed_labels: set[str] | None = PICTURE_LABELS

    def __init__(
        self,
        checkpoint: str | Path,
        config: str = "configs/sam2.1/sam2.1_hiera_t.yaml",
        device: str = "cuda",
        layout_device: str = "gpu:0",
        min_mask_score: float = 0.5,
        quiet: bool = False,
    ) -> None:
        import logging

        from sam2.build_sam import build_sam2
        from sam2.sam2_image_predictor import SAM2ImagePredictor

        if quiet:
            for noisy in ("sam2", "httpx", "huggingface_hub", "urllib3"):
                logging.getLogger(noisy).setLevel(logging.ERROR)
        self.layout = LayoutPictureDetector(device=layout_device, quiet=quiet)
        self.model = build_sam2(config, str(checkpoint), device=device)
        self.predictor = SAM2ImagePredictor(self.model)
        self.min_mask_score = min_mask_score

    def detect(self, image_path: Path) -> list[PictureRegion]:
        return self.layout.detect(image_path)

    def refine(
        self,
        image_path: Path,
        regions: list[PictureRegion],
    ) -> list[PictureRegion]:
        import numpy as np
        from PIL import Image

        if not regions:
            return regions
        image = np.array(Image.open(image_path).convert("RGB"))
        height, width = image.shape[:2]
        self.predictor.set_image(image)
        refined: list[PictureRegion] = []
        for region in regions:
            x0, y0, x1, y1 = region.bbox
            box = np.array([x0, y0, x1, y1], dtype=np.float32)
            masks, scores, _ = self.predictor.predict(box=box, multimask_output=False)
            mask = np.asarray(masks).reshape(-1, height, width)[0].astype(bool)
            score = float(np.asarray(scores).reshape(-1)[0])
            x0i, y0i = max(0, int(x0)), max(0, int(y0))
            x1i, y1i = min(width, int(round(x1))), min(height, int(round(y1)))
            inside = mask[y0i:y1i, x0i:x1i]
            fill = float(inside.sum()) / max(1.0, float((x1i - x0i) * (y1i - y0i)))
            # Refuse only clearly degenerate masks; an accepted mask tightens
            # the crop bbox to the mask silhouette (still inside the prompt).
            if score < self.min_mask_score or not (0.15 <= fill <= 1.25):
                refined.append(region)
                continue
            tight = _mask_subject_box(inside, x0i, y0i)
            if tight is None:
                refined.append(region)
                continue
            refined.append(
                PictureRegion(
                    bbox=tight,
                    score=region.score,
                    label=region.label,
                    mask=mask,
                    mask_score=score,
                    mask_bbox=tight,
                )
            )
        return refined


def _mask_subject_box(
    mask: Any,
    offset_x: int = 0,
    offset_y: int = 0,
    min_size: int = 20,
) -> tuple[float, float, float, float] | None:
    """Tight page-pixel bbox of a boolean mask slice, or None if degenerate."""
    import numpy as np

    ys, xs = np.nonzero(mask)
    if xs.size == 0:
        return None
    x0 = offset_x + int(xs.min())
    y0 = offset_y + int(ys.min())
    x1 = offset_x + int(xs.max()) + 1
    y1 = offset_y + int(ys.max()) + 1
    if x1 - x0 < min_size or y1 - y0 < min_size:
        return None
    return float(x0), float(y0), float(x1), float(y1)


def _mask_box(mask: dict[str, Any]) -> tuple[float, float, float, float]:
    x, y, w, h = (float(value) for value in mask["bbox"])
    return x, y, x + w, y + h


def _contains_or_overlaps(
    box: tuple[float, float, float, float],
    other: tuple[float, float, float, float],
    area: float,
    other_area: float,
) -> bool:
    x0 = max(box[0], other[0])
    y0 = max(box[1], other[1])
    x1 = min(box[2], other[2])
    y1 = min(box[3], other[3])
    inter = max(0.0, x1 - x0) * max(0.0, y1 - y0)
    if inter <= 0:
        return False
    union = area + other_area - inter
    if union > 0 and inter / union > 0.5:
        return True
    return inter / max(1.0, min(area, other_area)) > 0.8
