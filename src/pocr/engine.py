"""OCR engine wrapper around PaddleOCR, tuned for unattended/agent use.

Responsibilities:
  * locate and pin the model cache inside this project,
  * select the GPU when one is visible (with optional CPU fallback),
  * render PDF pages to images,
  * normalize PaddleOCR results into a small, stable JSON schema.

The JSON schema produced here is the contract the CLI documents; keep it stable.
"""

from __future__ import annotations

import bisect
import os
import tempfile
import time
import warnings
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

# PaddleOCR's model downloads are extremely chatty on stderr; tame C++/Paddle logs
# before any paddle import happens.
os.environ.setdefault("GLOG_minloglevel", "2")
os.environ.setdefault("FLAGS_minloglevel", "2")
os.environ.setdefault("FLAGS_call_stack_level", "0")
os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")
# Keep model-download chatter out of stderr.
os.environ.setdefault("HF_HUB_VERBOSITY", "error")
os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
# Paddle warns about a missing ccache on every import; irrelevant for inference.
warnings.filterwarnings("ignore", message="No ccache found.*")

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp", ".gif"}
PDF_SUFFIXES = {".pdf"}
SUPPORTED_SUFFIXES = IMAGE_SUFFIXES | PDF_SUFFIXES

# PaddleOCR language codes accepted by `lang=` in v3.8.
LANGS = (
    "ch", "en", "japan", "korean", "chinese_cht", "ta", "te", "ka", "latin",
    "arabic", "cyrillic", "devanagari",
)
OCR_VERSIONS = ("PP-OCRv6", "PP-OCRv5", "PP-OCRv4", "PP-OCRv3")
LAYOUT_MODES = ("none", "auto", "columns")


def project_root() -> Path:
    """Repository root: <root>/src/pocr/engine.py -> <root>."""
    env = os.environ.get("POCR_HOME")
    if env:
        return Path(env).expanduser().resolve()
    return Path(__file__).resolve().parents[2]


def models_dir() -> Path:
    env = os.environ.get("POCR_MODELS_DIR")
    if env:
        return Path(env).expanduser().resolve()
    return project_root() / "models"


def _pin_model_cache() -> Path:
    """Force PaddleX to keep downloaded models inside this project."""
    target = models_dir() / "paddlex"
    target.mkdir(parents=True, exist_ok=True)
    os.environ["PADDLE_PDX_CACHE_HOME"] = str(target)
    return target


@dataclass
class PageResult:
    index: int
    width: int
    height: int
    lines: list[dict[str, Any]] = field(default_factory=list)
    layout: dict[str, Any] = field(default_factory=lambda: {"mode": "none", "gutters": []})
    elapsed_s: float = 0.0

    @property
    def text(self) -> str:
        return "\n".join(line["text"] for line in self.lines)

    def to_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "width": self.width,
            "height": self.height,
            "text": self.text,
            "lines": self.lines,
            "layout": self.layout,
            "elapsed_s": round(self.elapsed_s, 3),
        }


@dataclass
class FileResult:
    path: str
    kind: str
    pages: list[PageResult] = field(default_factory=list)
    elapsed_s: float = 0.0

    @property
    def text(self) -> str:
        return "\n\n".join(page.text for page in self.pages if page.text)

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "kind": self.kind,
            "pages": [page.to_dict() for page in self.pages],
            "elapsed_s": round(self.elapsed_s, 3),
        }


class OcrError(RuntimeError):
    """An error with a CLI exit code attached."""

    exit_code = 4


class InputError(OcrError):
    exit_code = 3


def expand_inputs(paths: Iterable[str], recursive: bool = False) -> list[Path]:
    """Expand files and directories into a deduplicated, ordered file list."""
    found: list[Path] = []
    for raw in paths:
        path = Path(raw).expanduser()
        if path.is_dir():
            pattern = "**/*" if recursive else "*"
            found.extend(
                sorted(
                    p for p in path.glob(pattern)
                    if p.is_file() and p.suffix.lower() in SUPPORTED_SUFFIXES
                )
            )
        elif path.is_file():
            found.append(path)
        else:
            raise InputError(f"no such file or directory: {raw}")
    unique: list[Path] = []
    seen: set[Path] = set()
    for path in found:
        resolved = path.resolve()
        if resolved not in seen:
            seen.add(resolved)
            unique.append(resolved)
    if not unique:
        raise InputError("no supported input files (images: "
                         + ", ".join(sorted(IMAGE_SUFFIXES)) + "; pdf)")
    return unique


def _to_bgr(image: Any) -> Any:
    """Normalise a PIL image or an RGB ndarray to a BGR uint8 array for PaddleOCR."""
    import numpy as np

    if hasattr(image, "convert"):
        image = image.convert("RGB")
    array = np.asarray(image)
    if array.ndim == 2:
        array = np.stack([array] * 3, axis=-1)
    if array.shape[-1] == 4:
        array = array[..., :3]
    if array.dtype != np.uint8:
        array = array.astype(np.uint8)
    return np.ascontiguousarray(array[:, :, ::-1])


def _payload(result: Any) -> dict[str, Any]:
    """Extract a flat dict from a PaddleOCR result object across 3.x versions."""
    data: Any = getattr(result, "json", None)
    if callable(data):
        data = data()
    if not isinstance(data, dict) and hasattr(result, "to_dict"):
        data = result.to_dict()
    if not isinstance(data, dict):
        raise OcrError(f"unsupported OCR result type: {type(result)!r}")
    inner = data.get("res")
    if isinstance(inner, dict):
        data = inner
    return data


def _xy(points: Any) -> list[list[float]]:
    out: list[list[float]] = []
    for point in points:
        x, y = float(point[0]), float(point[1])
        out.append([round(x, 1), round(y, 1)])
    return out


def _order_reading_order(lines: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Sort lines top-to-bottom, left-to-right, tolerating slight vertical jitter."""
    if not lines:
        return lines
    heights = [max(p[1] for p in line["box"]) - min(p[1] for p in line["box"]) for line in lines]
    tolerance = max(4.0, 0.5 * sorted(heights)[len(heights) // 2])
    lines = sorted(lines, key=lambda line: min(p[1] for p in line["box"]))
    ordered: list[dict[str, Any]] = []
    band: list[dict[str, Any]] = []
    band_center: float | None = None
    for line in lines:
        center = sum(p[1] for p in line["box"]) / len(line["box"])
        if band_center is None or abs(center - band_center) <= tolerance:
            band.append(line)
            band_center = center if band_center is None else (band_center * (len(band) - 1) + center) / len(band)
        else:
            ordered.extend(sorted(band, key=lambda item: min(p[0] for p in item["box"])))
            band, band_center = [line], center
    ordered.extend(sorted(band, key=lambda item: min(p[0] for p in item["box"])))
    return ordered


def _line_span(line: dict[str, Any]) -> tuple[float, float, float, float] | None:
    """Return (x0, y0, x1, y1) for a line, or None when it has no usable box."""
    box = line.get("box") or []
    if len(box) < 2:
        return None
    xs = [float(point[0]) for point in box]
    ys = [float(point[1]) for point in box]
    return min(xs), min(ys), max(xs), max(ys)


def _y_center(line: dict[str, Any]) -> float:
    span = _line_span(line)
    if span is None:
        return 0.0
    return (span[1] + span[3]) / 2.0


def _detect_gutter(
    lines: list[dict[str, Any]],
    page_width: float,
    strict: bool = True,
) -> float | None:
    """Find the x position of a vertical gutter splitting the page into columns.

    Geometry only. Full-width lines (titles, figures, tables) are excluded from
    the coverage sweep, so they do not hide a real gutter; they are reinserted at
    their vertical position by `_order_columns`. Returns None when no reliable
    gutter exists, so the caller can fall back to plain top-to-bottom order.
    """
    spans = [span for span in (_line_span(line) for line in lines) if span is not None]
    if len(spans) < 8:
        return None

    content_x0 = min(span[0] for span in spans)
    content_x1 = max(span[2] for span in spans)
    content_width = content_x1 - content_x0
    if content_width <= 0:
        return None

    # Lines that could belong to a column; full-width lines are spanners.
    narrow = [span for span in spans if (span[2] - span[0]) < 0.75 * content_width]
    if len(narrow) < 6:
        return None

    # Sweep the x axis over narrow lines to find low-coverage valleys. A page
    # number or rule sitting in the gutter is a few lines deep, so requiring
    # zero coverage would hide real gutters; the valley is validated below.
    events: list[tuple[float, int]] = []
    for span in narrow:
        events.append((span[0], 1))
        events.append((span[2], -1))
    events.sort()
    limit = max(1, int(0.05 * len(narrow)))
    valleys: list[tuple[float, float]] = []
    coverage = 0
    previous: float | None = None
    for position, delta in events:
        if previous is not None and position > previous and coverage <= limit:
            if valleys and abs(valleys[-1][1] - previous) < 1e-6:
                valleys[-1] = (valleys[-1][0], position)
            else:
                valleys.append((previous, position))
        coverage += delta
        previous = position

    # `auto` uses conservative thresholds; `columns` accepts weaker evidence on
    # pages where the conservative detector bails out.
    min_gap = max(24.0, 0.02 * page_width) if strict else max(16.0, 0.015 * page_width)
    min_side = max(3, int((0.10 if strict else 0.06) * len(spans)))
    max_crossing = max(2, int((0.08 if strict else 0.15) * len(spans)))
    candidates: list[tuple[float, float]] = []
    for left_edge, right_edge in valleys:
        if right_edge - left_edge < 1:
            continue
        center = (left_edge + right_edge) / 2.0
        if not (content_x0 + 0.20 * content_width <= center <= content_x0 + 0.80 * content_width):
            continue
        left = [span for span in narrow if span[2] <= center]
        right = [span for span in narrow if span[0] >= center]
        crossing = len(narrow) - len(left) - len(right)
        if crossing > max_crossing:
            continue
        if len(left) < min_side or len(right) < min_side:
            continue
        # Effective gutter: distance between the facing edges of the two blocks,
        # ignoring the few sparse lines sitting inside the valley.
        width = min(span[0] for span in right) - max(span[2] for span in left)
        if width < min_gap:
            continue
        left_top = min(span[1] for span in left)
        left_bottom = max(span[3] for span in left)
        right_top = min(span[1] for span in right)
        right_bottom = max(span[3] for span in right)
        overlap = min(left_bottom, right_bottom) - max(left_top, right_top)
        if overlap <= 0:
            continue
        smaller = min(left_bottom - left_top, right_bottom - right_top)
        if overlap < (0.5 if strict else 0.35) * smaller:
            continue
        candidates.append((width, center))

    if not candidates:
        return None
    # Widest gutter wins; center is the tiebreaker via tuple comparison.
    return max(candidates, key=lambda item: item[0])[1]


def _order_columns(
    lines: list[dict[str, Any]],
    page_width: float,
    depth: int,
    strict: bool = True,
) -> tuple[list[dict[str, Any]], list[float]]:
    """Order lines column-major, recursing up to `depth` levels (3+ columns).

    Lines crossing the gutter are emitted at the segment boundary closest to
    their vertical position, so headers, captions, and figures keep their place.
    """
    fallback = _order_reading_order(lines)
    if depth <= 0 or len(lines) < 8:
        return fallback, []
    gutter = _detect_gutter(lines, page_width, strict=strict)
    if gutter is None:
        return fallback, []

    spanners: list[dict[str, Any]] = []
    flow: list[dict[str, Any]] = []
    for line in lines:
        span = _line_span(line)
        if span is not None and span[0] < gutter < span[2]:
            spanners.append(line)
        else:
            flow.append(line)

    spanners.sort(key=_y_center)
    boundaries = [_y_center(line) for line in spanners]
    segments: list[list[dict[str, Any]]] = [[] for _ in range(len(spanners) + 1)]
    for line in flow:
        segments[bisect.bisect_left(boundaries, _y_center(line))].append(line)

    ordered: list[dict[str, Any]] = []
    gutters: list[float] = []
    for index, segment in enumerate(segments):
        left: list[dict[str, Any]] = []
        right: list[dict[str, Any]] = []
        for line in segment:
            span = _line_span(line)
            # A line without geometry cannot be placed in a column; keep it on
            # the left exactly once rather than duplicating it into both sides.
            if span is None or span[2] <= gutter:
                left.append(line)
            else:
                right.append(line)
        left_ordered, left_gutters = _order_columns(left, page_width, depth - 1, strict=strict)
        right_ordered, right_gutters = _order_columns(right, page_width, depth - 1, strict=strict)
        ordered.extend(left_ordered)
        ordered.extend(right_ordered)
        gutters.extend(left_gutters)
        gutters.extend(right_gutters)
        if index < len(spanners):
            ordered.append(spanners[index])
    return ordered, [gutter, *gutters]


def order_lines(
    lines: list[dict[str, Any]],
    layout: str = "none",
    page_width: float | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Order lines according to `layout`; return (lines, layout metadata)."""
    if not lines or layout == "none":
        return _order_reading_order(lines), {"mode": "none", "gutters": []}
    width = page_width or max(
        (span[2] for span in (_line_span(line) for line in lines) if span is not None),
        default=1.0,
    )
    # A single split: two-column papers and reports. Recursing into the sides
    # also splits tables into their numeric cell columns, which reads worse than
    # the band order, so 3+ column layouts remain future work (REQ-1).
    ordered, gutters = _order_columns(lines, width, depth=1, strict=layout == "auto")
    if not gutters:
        return ordered, {"mode": "none", "gutters": []}
    unique = sorted({round(gutter, 1) for gutter in gutters})
    return ordered, {"mode": "columns", "gutters": unique}


class OcrEngine:
    """Single PaddleOCR pipeline reused across files and pages."""

    def __init__(
        self,
        lang: str = "ch",
        ocr_version: str | None = None,
        device: str | None = None,
        allow_cpu_fallback: bool = True,
        use_doc_orientation_classify: bool = False,
        use_doc_unwarping: bool = False,
        use_textline_orientation: bool = False,
        score_thresh: float | None = None,
        drop_below: float | None = None,
        quiet: bool = False,
        layout: str = "none",
        det_limit_side_len: int | None = None,
    ) -> None:
        if layout not in LAYOUT_MODES:
            raise ValueError(f"invalid layout mode: {layout!r}")
        self.lang = lang
        self.ocr_version = ocr_version
        self.allow_cpu_fallback = allow_cpu_fallback
        self.drop_below = drop_below
        self.quiet = quiet
        self.layout = layout
        self.det_limit_side_len = det_limit_side_len
        self.cache_home = _pin_model_cache()

        self.requested_device = device or "auto"
        self._flags = dict(
            lang=lang,
            ocr_version=ocr_version,
            use_doc_orientation_classify=use_doc_orientation_classify,
            use_doc_unwarping=use_doc_unwarping,
            use_textline_orientation=use_textline_orientation,
            text_rec_score_thresh=score_thresh if score_thresh is not None else 0.0,
        )
        if det_limit_side_len is not None:
            self._flags["text_det_limit_side_len"] = det_limit_side_len
        self.pipeline = None
        self.device = "cpu"
        self.fallback_reason: str | None = None
        self.init_elapsed_s = 0.0

    # -- device handling -------------------------------------------------
    @staticmethod
    def gpu_count() -> int:
        try:
            import paddle  # noqa: F401
            return int(paddle.device.cuda.device_count())
        except Exception:
            return 0

    @staticmethod
    def gpu_name() -> str | None:
        try:
            import paddle
            if paddle.device.cuda.device_count() > 0:
                return str(paddle.device.cuda.get_device_name(0))
        except Exception:
            pass
        return None

    def _device_candidates(self) -> list[str]:
        auto = self.requested_device == "auto"
        want_gpu = auto or self.requested_device.startswith("gpu")
        candidates: list[str] = []
        if want_gpu and (auto or self.requested_device in ("gpu", "gpu:0")):
            if self.gpu_count() > 0:
                candidates.append("gpu:0")
        if not candidates and want_gpu and not auto:
            candidates.append(self.requested_device)
        if auto or want_gpu:
            candidates.append("cpu")
        elif not candidates:
            candidates.append(self.requested_device)
        return candidates

    def load(self) -> "OcrEngine":
        """Instantiate the pipeline, trying GPU first and falling back if asked."""
        start = time.perf_counter()
        errors: list[str] = []
        for device in self._device_candidates():
            try:
                engine = self._make_pipeline(device)
                self.pipeline = engine
                self.device = device
                break
            except Exception as exc:  # paddlex raises a variety of exception types
                errors.append(f"{device}: {type(exc).__name__}: {exc}")
                if device == "cpu" or not self.allow_cpu_fallback:
                    raise OcrError("PaddleOCR failed to initialise (" + "; ".join(errors) + ")") from exc
        if self.pipeline is None:
            raise OcrError("PaddleOCR failed to initialise (" + "; ".join(errors) + ")")
        self.init_elapsed_s = time.perf_counter() - start
        return self

    def _make_pipeline(self, device: str):
        import logging

        from paddleocr import PaddleOCR  # imported lazily: slow and GPU-dependent

        # PaddleX installs a verbose root logger; keep HTTP/model chatter off stderr.
        for noisy in ("httpx", "httpcore", "urllib3", "huggingface_hub", "filelock"):
            logging.getLogger(noisy).setLevel(logging.ERROR)
        if self.quiet:
            logging.getLogger("paddlex").setLevel(logging.WARNING)

        kwargs: dict[str, Any] = {k: v for k, v in self._flags.items() if v is not None}
        kwargs["use_doc_orientation_classify"] = self._flags["use_doc_orientation_classify"]
        kwargs["use_doc_unwarping"] = self._flags["use_doc_unwarping"]
        kwargs["use_textline_orientation"] = self._flags["use_textline_orientation"]
        kwargs["device"] = device
        if device == "cpu":
            # Paddle 3.x oneDNN PIR path crashes on some CPUs
            # ("ConvertPirAttribute2RuntimeAttribute not support"); plain CPU works.
            kwargs["enable_mkldnn"] = False
        return PaddleOCR(**kwargs)

    # -- inference -------------------------------------------------------
    def run_image(self, image: Any, index: int = 0) -> PageResult:
        """OCR a single PIL image / ndarray and return one normalised page."""
        return self._run_image(image, index)

    def run_file(self, path: Path, pdf_dpi: float = 200.0) -> FileResult:
        from PIL import Image

        start = time.perf_counter()
        suffix = path.suffix.lower()
        result = FileResult(path=str(path), kind="pdf" if suffix in PDF_SUFFIXES else "image")

        if suffix in PDF_SUFFIXES:
            for index, image in enumerate(_render_pdf(path, pdf_dpi)):
                result.pages.append(self._run_image(image, index))
        else:
            with Image.open(path) as image:
                rgb = image.convert("RGB")
                result.pages.append(self._run_image(rgb, 0))
        result.elapsed_s = time.perf_counter() - start
        return result

    def _run_image(self, image: Any, index: int) -> PageResult:
        start = time.perf_counter()
        array = _to_bgr(image)
        height, width = array.shape[:2]
        raw = self.pipeline.predict(array)
        payloads = [_payload(item) for item in raw]

        lines: list[dict[str, Any]] = []
        for payload in payloads:
            texts = payload.get("rec_texts") or []
            scores = payload.get("rec_scores") or []
            polys = payload.get("rec_polys")
            if polys is None:
                polys = payload.get("dt_polys") or []
            for i, text in enumerate(texts):
                text = str(text)
                if not text.strip():
                    continue
                score = float(scores[i]) if i < len(scores) else 0.0
                if self.drop_below is not None and score < self.drop_below:
                    continue
                box = _xy(polys[i]) if i < len(polys) else []
                lines.append({"text": text, "score": round(score, 4), "box": box})

        ordered, layout_meta = order_lines(lines, self.layout, page_width=width)
        page = PageResult(
            index=index,
            width=width,
            height=height,
            lines=ordered,
            layout=layout_meta,
            elapsed_s=time.perf_counter() - start,
        )
        return page

    # -- descriptive metadata -------------------------------------------
    def env_info(self) -> dict[str, Any]:
        from importlib.metadata import PackageNotFoundError, version

        def ver(name: str) -> str | None:
            try:
                return version(name)
            except PackageNotFoundError:
                return None

        import paddle

        cuda_version = getattr(paddle.version, "cuda", None)
        if callable(cuda_version):
            cuda_version = cuda_version()
        cudnn_version = getattr(paddle.version, "cudnn", None)
        if callable(cudnn_version):
            cudnn_version = cudnn_version()

        return {
            "device": self.device,
            "requested_device": self.requested_device,
            "gpu_count": self.gpu_count(),
            "gpu_name": self.gpu_name(),
            "paddle_version": ver("paddlepaddle-gpu") or paddle.__version__,
            "paddleocr_version": ver("paddleocr"),
            "compiled_with_cuda": bool(paddle.device.is_compiled_with_cuda()),
            "cuda_version": cuda_version,
            "cudnn_version": cudnn_version,
            "model_cache": str(self.cache_home),
            "lang": self.lang,
            "ocr_version": self.ocr_version,
            "init_elapsed_s": round(self.init_elapsed_s, 2),
        }


def _render_pdf(path: Path, dpi: float) -> Iterable[Any]:
    """Yield PIL RGB images for each PDF page using the bundled pypdfium2."""
    try:
        import pypdfium2 as pdfium
    except ImportError as exc:  # pragma: no cover
        raise OcrError("PDF input requires pypdfium2; run `uv sync` in the project") from exc

    document = pdfium.PdfDocument(str(path))
    try:
        for index in range(len(document)):
            page = document[index]
            bitmap = page.render(scale=dpi / 72.0)
            yield bitmap.to_pil().convert("RGB")
            page.close()
    finally:
        document.close()


def write_outputs(result: FileResult, out_dir: Path) -> Path:
    """Persist one file's JSON next to the others, mirroring its name."""
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / (Path(result.path).stem + ".json")
    import json

    target.write_text(json.dumps(result.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
    return target
