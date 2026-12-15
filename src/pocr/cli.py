"""`pocr` command line interface.

Designed for both humans and agents:
  * one stable JSON document per run (`--json`), documented in README/SKILL;
  * machine-checkable exit codes;
  * no interactive prompts, no TTY-dependent output;
  * all diagnostics on stderr so stdout stays parseable.

Usage:
    pocr run IMAGE_OR_PDF... [options]
    pocr info
    pocr warmup
"""

from __future__ import annotations

import argparse
import json
import platform
import sys
import time
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any

from . import __version__
from .album import album_slug, process_album, write_index
from .engine import (
    IMAGE_SUFFIXES,
    LAYOUT_MODES,
    LANGS,
    OCR_VERSIONS,
    FileResult,
    InputError,
    OcrEngine,
    OcrError,
    expand_inputs,
    models_dir,
    project_root,
    write_outputs,
)
from .pictures import (
    GroundingDinoPictureDetector,
    HybridPictureDetector,
    LayoutPictureDetector,
    Sam2PictureDetector,
)

SCHEMA_VERSION = 1
COMMANDS = {"run", "album", "info", "warmup", "version"}


def _eprint(*args: object, **kwargs: object) -> None:
    print(*args, file=sys.stderr, **kwargs)


def _package_version(name: str) -> str | None:
    try:
        return version(name)
    except PackageNotFoundError:
        return None


def _snapshot() -> dict[str, Any]:
    """Environment facts that do not require importing paddle/torch."""
    data: dict[str, Any] = {
        "pocr_version": __version__,
        "python": platform.python_version(),
        "platform": sys.platform,
        "project_root": str(project_root()),
        "model_cache": str(models_dir() / "paddlex"),
        "packages": {
            "paddlepaddle-gpu": _package_version("paddlepaddle-gpu"),
            "paddleocr": _package_version("paddleocr"),
            "pypdfium2": _package_version("pypdfium2"),
        },
    }
    try:
        import paddle

        cuda_version = getattr(paddle.version, "cuda", None)
        if callable(cuda_version):
            cuda_version = cuda_version()
        cudnn_version = getattr(paddle.version, "cudnn", None)
        if callable(cudnn_version):
            cudnn_version = cudnn_version()
        data.update(
            {
                "paddle_runtime_version": paddle.__version__,
                "compiled_with_cuda": bool(paddle.device.is_compiled_with_cuda()),
                "cuda_version": cuda_version,
                "cudnn_version": cudnn_version,
                "gpu_count": int(paddle.device.cuda.device_count()),
                "gpu_name": (
                    str(paddle.device.cuda.get_device_name(0))
                    if paddle.device.cuda.device_count() > 0
                    else None
                ),
            }
        )
        if paddle.device.cuda.device_count() > 0:
            data["device_ready"] = True
            data["device"] = "gpu:0"
        else:
            data["device_ready"] = False
            data["device"] = "cpu"
    except Exception as exc:  # paddle may be importable but unusable
        data["paddle_error"] = f"{type(exc).__name__}: {exc}"
        data["device_ready"] = False
        data["device"] = "cpu"
    return data


def _engine(args: argparse.Namespace) -> OcrEngine:
    engine = OcrEngine(
        lang=args.lang,
        ocr_version=args.ocr_version,
        device=args.device,
        allow_cpu_fallback=not args.no_fallback,
        drop_below=getattr(args, "min_confidence", None),
        quiet=getattr(args, "quiet", False),
        layout=getattr(args, "layout", "none"),
    )
    engine.load()
    return engine


# --------------------------------------------------------------------------- output


def _emit_text(results: list[FileResult], streams: list[Any] | None = None) -> None:
    multiple = len(results) > 1
    for item in results:
        if multiple:
            print(f"== {item.path} ==")
        for page in item.pages:
            if len(item.pages) > 1:
                print(f"-- page {page.index + 1} --")
            if page.text:
                print(page.text)
        if multiple:
            print()


def _emit_markdown(results: list[FileResult]) -> None:
    for item in results:
        print(f"# {Path(item.path).name}")
        print()
        for page in item.pages:
            if len(item.pages) > 1:
                print(f"## page {page.index + 1}")
                print()
            print(page.text if page.text else "_(no text detected)_")
            print()


def _emit_json(results: list[FileResult], engine: OcrEngine, elapsed: float) -> None:
    pages = [page for item in results for page in item.pages]
    document = {
        "ok": True,
        "schema_version": SCHEMA_VERSION,
        "engine": {
            "name": "paddleocr",
            "paddleocr_version": _package_version("paddleocr"),
            "device": engine.device,
            "gpu_name": engine.gpu_name(),
            "lang": engine.lang,
            "ocr_version": engine.ocr_version,
            "layout": engine.layout,
            "model_cache": str(engine.cache_home),
            "init_elapsed_s": round(engine.init_elapsed_s, 3),
        },
        "inputs": [item.to_dict() for item in results],
        "totals": {
            "files": len(results),
            "pages": len(pages),
            "lines": sum(len(page.lines) for page in pages),
            "elapsed_s": round(elapsed, 3),
        },
    }
    print(json.dumps(document, ensure_ascii=False, indent=2))


def _emit_jsonl(results: list[FileResult], engine: OcrEngine) -> None:
    meta = {
        "engine": {
            "name": "paddleocr",
            "device": engine.device,
            "gpu_name": engine.gpu_name(),
            "lang": engine.lang,
            "ocr_version": engine.ocr_version,
        }
    }
    for position, item in enumerate(results):
        record = {"schema_version": SCHEMA_VERSION, **item.to_dict()}
        if position == 0:
            record["meta"] = meta
        print(json.dumps(record, ensure_ascii=False))


def _emit_error(args: argparse.Namespace, message: str, code: int) -> int:
    if getattr(args, "json", False) or getattr(args, "format", "text") == "json":
        print(
            json.dumps(
                {
                    "ok": False,
                    "schema_version": SCHEMA_VERSION,
                    "error": {"message": message, "exit_code": code},
                },
                ensure_ascii=False,
            )
        )
    _eprint(f"pocr: error: {message}")
    return code


# --------------------------------------------------------------------------- commands


def cmd_run(args: argparse.Namespace) -> int:
    started = time.perf_counter()
    try:
        inputs = expand_inputs(args.inputs, recursive=args.recursive)
        if not args.quiet:
            _eprint(f"pocr: {len(inputs)} file(s), initialising PaddleOCR ...")
        engine = _engine(args)
        if not args.quiet:
            _eprint(f"pocr: using {engine.device} ({engine.gpu_name() or 'CPU'}), "
                    f"init {engine.init_elapsed_s:.1f}s")

        results: list[FileResult] = []
        for position, path in enumerate(inputs, 1):
            if not args.quiet:
                _eprint(f"pocr: [{position}/{len(inputs)}] {path}")
            results.append(engine.run_file(path, pdf_dpi=args.pdf_dpi))

        if args.out:
            out_dir = Path(args.out).expanduser().resolve()
            for item in results:
                write_outputs(item, out_dir)
            if not args.quiet:
                _eprint(f"pocr: wrote JSON to {out_dir}")

        elapsed = time.perf_counter() - started
        if args.format == "json":
            _emit_json(results, engine, elapsed)
        elif args.format == "jsonl":
            _emit_jsonl(results, engine)
        elif args.format == "markdown":
            _emit_markdown(results)
        else:
            _emit_text(results)
        return 0
    except OcrError as exc:
        return _emit_error(args, str(exc), exc.exit_code)
    except KeyboardInterrupt:
        return 130


def cmd_info(args: argparse.Namespace) -> int:
    snapshot = _snapshot()
    if args.json:
        print(json.dumps(snapshot, ensure_ascii=False, indent=2))
        return 0
    width = max(len(key) for key in snapshot) + 1
    for key, value in snapshot.items():
        if isinstance(value, dict):
            print(f"{key}:")
            for sub, sub_value in value.items():
                print(f"  {sub}: {sub_value}")
        else:
            print(f"{key}:".ljust(width + 1), value)
    return 0


def _make_picture_detector(args: argparse.Namespace, device: str) -> object | None:
    if args.pictures == "none":
        return None
    if not args.quiet:
        _eprint(f"pocr album: initialising picture detector ({args.pictures}) ...")
    accelerator = "cuda" if device.startswith("gpu") else "cpu"
    if args.pictures == "layout":
        return LayoutPictureDetector(
            model_name=args.picture_model,
            device=device,
            quiet=args.quiet,
        )
    if args.pictures in ("sam2", "layout+sam2"):
        checkpoint = args.sam2_checkpoint or str(
            models_dir() / "sam2" / "sam2.1_hiera_tiny.pt"
        )
        if not Path(checkpoint).is_file():
            raise InputError(
                f"SAM 2 checkpoint not found: {checkpoint} "
                "(download sam2.1_hiera_tiny.pt into models/sam2/)"
            )
        if args.pictures == "layout+sam2":
            return HybridPictureDetector(
                checkpoint=checkpoint,
                config=args.sam2_config,
                device=accelerator,
                layout_device=device,
                min_mask_score=args.hybrid_mask_min_score,
                quiet=args.quiet,
            )
        return Sam2PictureDetector(
            checkpoint=checkpoint,
            config=args.sam2_config,
            device=accelerator,
            points_per_side=args.sam2_points,
            quiet=args.quiet,
        )
    return GroundingDinoPictureDetector(
        model_id=args.grounding_model,
        prompt=args.grounding_prompt,
        threshold=args.grounding_threshold,
        device=accelerator,
        quiet=args.quiet,
    )


def cmd_album(args: argparse.Namespace) -> int:
    started = time.perf_counter()
    try:
        sources = [Path(item).expanduser().resolve() for item in args.inputs]
        missing = [str(path) for path in sources if not path.is_file()]
        if missing:
            raise InputError("no such file: " + ", ".join(missing))
        unsupported = [str(path) for path in sources if path.suffix.lower() != ".pdf"]
        if unsupported:
            raise InputError("album mode expects PDF files: " + ", ".join(unsupported))

        out_root = Path(args.out).expanduser().resolve()
        out_root.mkdir(parents=True, exist_ok=True)
        if not args.quiet:
            _eprint(f"pocr album: {len(sources)} album(s) -> {out_root}")

        engine = OcrEngine(
            lang=args.lang,
            device=args.device,
            allow_cpu_fallback=not args.no_fallback,
            drop_below=args.min_confidence,
            quiet=args.quiet,
            det_limit_side_len=args.det_limit_side_len,
        ).load()

        detector = _make_picture_detector(args, engine.device)

        summaries = []
        used: set[str] = set()
        for source in sources:
            slug = album_slug(source.stem)
            candidate, suffix = slug, 2
            while candidate in used:
                candidate = f"{slug}-{suffix}"
                suffix += 1
            used.add(candidate)
            if not args.quiet:
                _eprint(f"pocr album: {source.name}")
            summary = process_album(
                source,
                out_root,
                engine,
                slug=candidate,
                dpi=args.dpi,
                limit=args.limit,
                min_confidence=args.min_confidence,
                detector=detector,
                picture_min_area=args.picture_min_area,
                picture_max_area=args.picture_max_area,
                picture_min_score=args.picture_min_score,
                card_unit=args.cards,
                log=(lambda message: _eprint(f"pocr:{message}")) if not args.quiet else None,
            )
            summaries.append(summary)
            if not args.quiet:
                _eprint(
                    f"pocr album: {candidate}: {summary['pages']} pages, "
                    f"{summary['with_text']} with text, {summary['elapsed_s']}s"
                )

        index = write_index(out_root, summaries)
        elapsed = time.perf_counter() - started
        totals = {
            "albums": len(summaries),
            "pages": sum(item["pages"] for item in summaries),
            "cards": sum(item["cards"] for item in summaries),
            "with_text": sum(item["with_text"] for item in summaries),
            "pictures": sum(item["pictures"] for item in summaries),
            "elapsed_s": round(elapsed, 1),
        }
        if args.json:
            print(
                json.dumps(
                    {
                        "ok": True,
                        "album_mode": True,
                        "schema_version": 1,
                        "out": str(out_root),
                        "index": str(index),
                        "albums": summaries,
                        "totals": totals,
                    },
                    ensure_ascii=False,
                    indent=2,
                )
            )
        else:
            print(
                f"album: {totals['albums']} book(s), {totals['pages']} pages, "
                f"{totals['cards']} cards ({totals['with_text']} with text) "
                f"{totals['pictures']} pictures "
                f"-> {out_root} [{elapsed:.1f}s]"
            )
            for summary in summaries:
                print(
                    f"  {summary['dir']}: {summary['pages']} pages, "
                    f"{summary['with_text']} with text, "
                    f"{summary['text_pages']} text pages, "
                    f"{summary['pictures']} pictures"
                )
        return 0
    except OcrError as exc:
        return _emit_error(args, str(exc), exc.exit_code)
    except KeyboardInterrupt:
        return 130


def cmd_warmup(args: argparse.Namespace) -> int:
    started = time.perf_counter()
    try:
        engine = _engine(args)
        # Exercise one real inference so CUDA context and models are fully validated.
        import numpy as np

        probe = np.full((32, 32, 3), 255, dtype=np.uint8)
        engine._run_image(probe, 0)
        elapsed = round(time.perf_counter() - started, 2)
        info = {
            "ok": True,
            "device": engine.device,
            "gpu_name": engine.gpu_name(),
            "lang": engine.lang,
            "model_cache": str(engine.cache_home),
            "init_elapsed_s": round(engine.init_elapsed_s, 2),
            "probe_elapsed_s": elapsed,
        }
        if args.json:
            print(json.dumps(info, ensure_ascii=False, indent=2))
        else:
            print(f"ready: {engine.device} ({engine.gpu_name() or 'CPU'}) in {elapsed}s")
            print(f"models: {engine.cache_home}")
        return 0
    except OcrError as exc:
        return _emit_error(args, str(exc), exc.exit_code)
    except Exception as exc:  # e.g. CUDA runtime failure during probe
        return _emit_error(args, f"warmup failed: {type(exc).__name__}: {exc}", 4)


def cmd_version(args: argparse.Namespace) -> int:
    print(__version__)
    return 0


# --------------------------------------------------------------------------- parser


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="pocr",
        description="GPU PaddleOCR for humans and agents (images and PDFs -> text/JSON).",
        epilog=(
            "Exit codes: 0 success, 2 usage, 3 bad input, 4 OCR engine failure. "
            "Examples: pocr scan.png --json | jq .   pocr invoice.pdf --out out/   pocr info --json"
        ),
    )
    parser.add_argument("--version", action="version", version=f"pocr {__version__}")
    sub = parser.add_subparsers(dest="command")

    def add_run_flags(target: argparse.ArgumentParser) -> None:
        target.add_argument("inputs", nargs="+", metavar="INPUT",
                            help="image/PDF files or directories")
        target.add_argument("--lang", default="ch", choices=LANGS,
                            help="language model (default: ch, handles Chinese + English)")
        target.add_argument("--ocr-version", default=None, choices=OCR_VERSIONS,
                            help="pin a model generation (default: PaddleOCR's default, PP-OCRv6)")
        target.add_argument("--device", default="auto", choices=["auto", "gpu", "gpu:0", "cpu"],
                            help="auto uses GPU when visible, else CPU")
        target.add_argument("--no-fallback", action="store_true",
                            help="fail instead of silently degrading to CPU")
        target.add_argument("--pdf-dpi", type=float, default=200.0,
                            help="PDF rasterisation DPI (default: 200)")
        target.add_argument("--layout", default="none", choices=list(LAYOUT_MODES),
                            help="reading order: none = geometric bands (default), "
                                 "columns = detect vertical gutters, auto = columns with fallback")
        target.add_argument("--min-confidence", type=float, default=None,
                            help="drop recognised lines below this score")
        target.add_argument("--format", default="text", choices=["text", "json", "jsonl", "markdown"],
                            help="stdout format (default: text)")
        target.add_argument("--json", action="store_true", help="shorthand for --format json")
        target.add_argument("--out", default=None, metavar="DIR",
                            help="also write one <name>.json per input into DIR")
        target.add_argument("-r", "--recursive", action="store_true",
                            help="recurse into directories")
        target.add_argument("-q", "--quiet", action="store_true", help="suppress progress on stderr")

    run = sub.add_parser("run", help="OCR inputs and print text or JSON")
    add_run_flags(run)
    run.set_defaults(handler=cmd_run)

    info = sub.add_parser("info", help="show environment, GPU, and model-cache facts")
    add_info_flags(info)
    info.set_defaults(handler=cmd_info)

    warmup = sub.add_parser("warmup", help="download/verify models and run a GPU probe")
    warmup.add_argument("--lang", default="ch", choices=LANGS)
    warmup.add_argument("--ocr-version", default=None, choices=OCR_VERSIONS)
    warmup.add_argument("--device", default="auto", choices=["auto", "gpu", "gpu:0", "cpu"])
    warmup.add_argument("--no-fallback", action="store_true")
    warmup.add_argument("--json", action="store_true")
    warmup.add_argument("-q", "--quiet", action="store_true")
    warmup.set_defaults(handler=cmd_warmup)

    album = sub.add_parser(
        "album",
        help="artbook mode: page scans -> cards.json + album.md",
        description="Turn picture-heavy PDFs (artbooks, albums) into a card JSON "
                    "model (per page, or per cropped picture with --cards picture) "
                    "and human-readable markdown with images and captions.",
    )
    album.add_argument("inputs", nargs="+", metavar="PDF", help="artbook PDF file(s)")
    album.add_argument("--out", required=True, metavar="DIR",
                       help="output directory for cards.json, album.md, and images/")
    album.add_argument("--lang", default="japan", choices=LANGS,
                       help="OCR language (default: japan; Japanese + Latin)")
    album.add_argument("--dpi", type=float, default=200.0,
                       help="fallback render DPI when a page is not a single embedded JPEG")
    album.add_argument("--limit", type=int, default=None, metavar="N",
                       help="only process the first N pages (testing)")
    album.add_argument("--min-confidence", type=float, default=0.5,
                       help="drop OCR lines below this score (default: 0.5)")
    album.add_argument("--pictures", default="none",
                       choices=["none", "layout", "layout+sam2", "sam2", "grounding"],
                       help="extract sub-pictures per page: none (default), layout "
                            "(PP-DocLayout), layout+sam2 (layout boxes + SAM 2 masks), "
                            "sam2 (automatic masks), grounding (Grounding DINO)")
    album.add_argument("--cards", default="page", choices=["page", "picture"],
                       help="what each cards.json card represents: page (default) "
                            "keeps one card per PDF page; picture emits one card per "
                            "cropped picture (full page when no sub-picture is found)")
    album.add_argument("--picture-model", default="PP-DocLayout_plus-L",
                       help="layout model used by --pictures layout")
    album.add_argument("--picture-min-score", type=float, default=0.3,
                       help="minimum layout-detection score (default: 0.3)")
    album.add_argument("--picture-min-area", type=float, default=0.02,
                       help="drop picture boxes smaller than this page fraction (default: 0.02)")
    album.add_argument("--picture-max-area", type=float, default=0.60,
                       help="drop picture boxes larger than this page fraction (default: 0.60)")
    album.add_argument("--sam2-checkpoint", default=None,
                       help="SAM 2 checkpoint (default: models/sam2/sam2.1_hiera_tiny.pt)")
    album.add_argument("--sam2-config", default="configs/sam2.1/sam2.1_hiera_t.yaml",
                       help="SAM 2 model config")
    album.add_argument("--sam2-points", type=int, default=64,
                       help="SAM 2 automatic-mask grid points per side (default: 64)")
    album.add_argument("--hybrid-mask-min-score", type=float, default=0.5,
                       help="minimum SAM 2 mask score for layout+sam2 refinement (default: 0.5)")
    album.add_argument("--grounding-model", default="IDEA-Research/grounding-dino-tiny",
                       help="Grounding DINO model id")
    album.add_argument("--grounding-prompt", default="manga cover. illustration.",
                       help="Grounding DINO text prompt")
    album.add_argument("--grounding-threshold", type=float, default=0.2,
                       help="Grounding DINO box threshold")
    album.add_argument("--det-limit-side-len", type=int, default=1280,
                       help="text detector long-side limit (default: 1280, native scan size)")
    album.add_argument("--device", default="auto", choices=["auto", "gpu", "gpu:0", "cpu"])
    album.add_argument("--no-fallback", action="store_true")
    album.add_argument("--json", action="store_true", help="machine-readable run summary")
    album.add_argument("-q", "--quiet", action="store_true")
    album.set_defaults(handler=cmd_album)

    ver = sub.add_parser("version", help="print pocr version")
    ver.set_defaults(handler=cmd_version)
    return parser


def add_info_flags(target: argparse.ArgumentParser) -> None:
    target.add_argument("--json", action="store_true", help="machine-readable output")


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    # `pocr photo.png --json` is accepted as an alias for `pocr run photo.png --json`.
    if argv and not argv[0].startswith("-") and argv[0] not in COMMANDS:
        argv.insert(0, "run")
    if not argv:
        print(build_parser().format_help(), file=sys.stderr)
        return 2
    args = build_parser().parse_args(argv)
    if getattr(args, "json", False) and getattr(args, "format", None) is not None:
        args.format = "json"
    try:
        return int(args.handler(args))
    except KeyboardInterrupt:
        _eprint("pocr: interrupted")
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
