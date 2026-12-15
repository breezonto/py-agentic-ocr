"""Artbook ("album") mode: page scans -> card model + human-readable markdown.

Design notes
------------
Artbooks are picture-oriented: pages are usually one full-page scan, text is
sparse (captions, cover copy, colophons), and there is no text layer. The
default card model treats **a page as a card**: the extracted page image is the
asset, and OCR text blocks are attached to it with their pixel boxes and
normalised anchors, preserving the picture/text proximity. With
`--cards picture`, the model instead emits **one card per cropped picture**
(full-page fallback when nothing was detected), which is the node shape a
canvas such as dsh-plaza's PureRef consumes.

Page images are taken from the PDF's embedded JPEG when one image covers the
page (these books are 1:1 scans), so no rasterisation loss or render cost is
incurred; otherwise the page is rendered at `--dpi`.

The output is deliberately self-contained per album:

    <out>/<album>/
        album.md
        cards.json
        images/0001.jpg ...

Cards expose stable ids (`p0001`, or `p0001-01` for a crop) and neighbour links
so a canvas (e.g. dsh-plaza's PureRef view) can lay them out without re-parsing
the markdown.
"""

from __future__ import annotations

import io
import json
import re
import time
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from PIL import Image

from . import __version__
from .engine import OcrEngine, _line_span, _order_reading_order
from .pictures import PictureDetector, assign_text_blocks, filter_regions

CARDS_SCHEMA_VERSION = 1
TRANSLATION_LOCALES = {"en-US", "zh-Hans", "ja-JP", "es-ES"}

# Lightweight, dependency-free word lists used only to break the English/Spanish
# tie after script classification. They are intentionally small: the dominant
# language decision is global and script counts carry the hard cases.
_EN_STOPWORDS = frozenset(
    "the and of to in is for with on that this as by from at be are it or an "
    "you we they he she his her their not but was were have has had will would "
    "can could about into over after before all any some more most other".split()
)
_ES_STOPWORDS = frozenset(
    "el la los las de del que y en un una unos unas es son por para con sin "
    "sobre entre al se su sus lo como mas más pero este esta estos estas ese "
    "esa fue ser estar hay muy también tambien cuando donde desde hasta todo "
    "toda todos todas otro otra no sí".split()
)


# --------------------------------------------------------------------- helpers


def album_slug(stem: str) -> str:
    match = re.search(r"vol(?:ume)?\.?\s*(\d+)\s*$", stem, re.IGNORECASE)
    if match:
        return f"vol-{int(match.group(1))}"
    slug = re.sub(r"[^a-z0-9]+", "-", stem.lower()).strip("-")
    return slug[:60] or "album"


def _build_blocks(
    lines: list[dict[str, Any]],
    width: int,
    height: int,
) -> tuple[list[dict[str, Any]], float]:
    """Group OCR lines into spatially coherent blocks and attach geometry."""
    if not lines:
        return [], 0.0

    spans = [_line_span(line) for line in lines]
    heights = [span[3] - span[1] for span in spans if span]
    median_height = sorted(heights)[len(heights) // 2] if heights else 8.0
    threshold = max(8.0, 1.5 * median_height)

    parent = list(range(len(lines)))

    def find(index: int) -> int:
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    for i in range(len(lines)):
        a = spans[i]
        if a is None:
            continue
        for j in range(i + 1, len(lines)):
            b = spans[j]
            if b is None:
                continue
            x_overlap = min(a[2], b[2]) - max(a[0], b[0])
            y_overlap = min(a[3], b[3]) - max(a[1], b[1])
            x_gap = max(0.0, max(a[0], b[0]) - min(a[2], b[2]))
            y_gap = max(0.0, max(a[1], b[1]) - min(a[3], b[3]))
            stacked = y_gap <= threshold and x_overlap > 0
            side_by_side = x_gap <= threshold and y_overlap > 0
            if stacked or side_by_side:
                union(i, j)

    groups: dict[int, list[int]] = {}
    for index in range(len(lines)):
        groups.setdefault(find(index), []).append(index)

    blocks: list[dict[str, Any]] = []
    text_area = 0.0
    for members in groups.values():
        member_lines = [lines[index] for index in members]
        member_spans = [spans[index] for index in members if spans[index] is not None]
        if not member_spans:
            continue
        x0 = min(span[0] for span in member_spans)
        y0 = min(span[1] for span in member_spans)
        x1 = max(span[2] for span in member_spans)
        y1 = max(span[3] for span in member_spans)
        text_area += (x1 - x0) * (y1 - y0)

        # Orientation belongs to the lines, not the bounding box: a stacked
        # strip of horizontal lines is tall but still reads top-to-bottom.
        widths = [span[2] - span[0] for span in member_spans]
        line_heights = [span[3] - span[1] for span in member_spans]
        vertical = sorted(line_heights)[len(line_heights) // 2] > \
            1.5 * sorted(widths)[len(widths) // 2]
        if vertical:
            member_lines.sort(key=lambda line: (-min(p[0] for p in line["box"]),
                                                min(p[1] for p in line["box"])))
        else:
            member_lines = _order_reading_order(member_lines)
        text = "\n".join(line["text"] for line in member_lines)
        blocks.append(
            {
                "zone": _zone((x0, y0, x1, y1), width, height),
                "bbox_px": [round(x0, 1), round(y0, 1), round(x1, 1), round(y1, 1)],
                "anchor": [round((x0 + x1) / 2 / width, 4), round((y0 + y1) / 2 / height, 4)],
                "text": text,
                "lines": member_lines,
            }
        )

    blocks.sort(key=lambda block: (block["bbox_px"][1], block["bbox_px"][0]))
    ratio = min(1.0, text_area / max(1.0, width * height))
    return blocks, ratio


def _zone(box: tuple[float, float, float, float], width: int, height: int) -> str:
    x0, y0, x1, y1 = box
    if y1 <= 0.16 * height:
        return "top"
    if y0 >= 0.84 * height:
        return "bottom"
    if x1 <= 0.16 * width:
        return "left"
    if x0 >= 0.84 * width:
        return "right"
    return "center"


def _extract_page_image(page: Any, target: Path, dpi: float) -> tuple[Image.Image, str, float | None]:
    """Save one page image and return (PIL image, source, effective dpi).

    Prefers the page's single embedded JPEG (byte-exact, no rendering). Falls
    back to rendering the page when the layout is not a simple full-page scan.
    """
    import pypdfium2 as pdfium

    page_width, page_height = page.get_size()
    images = [obj for obj in page.get_objects() if isinstance(obj, pdfium.PdfImage)]
    if len(images) == 1 and images[0].get_filters() == ["DCTDecode"]:
        data = bytes(images[0].get_data())
        target.write_bytes(data)
        image = Image.open(io.BytesIO(data))
        image.load()
        effective_dpi = image.width / (page_width / 72.0)
        return image.convert("RGB"), "embedded", effective_dpi

    rendered = page.render(scale=dpi / 72.0).to_pil().convert("RGB")
    rendered.save(target, "JPEG", quality=92)
    return rendered, "render", dpi


def _image_relative(path: Path, album_dir: Path) -> str:
    try:
        return path.relative_to(album_dir).as_posix()
    except ValueError:  # pragma: no cover - defensive
        return path.as_posix()


def _clean_translations(value: Any) -> dict[str, str] | None:
    if not isinstance(value, dict):
        return None
    translations = {
        locale: text
        for locale, text in value.items()
        if locale in TRANSLATION_LOCALES and isinstance(text, str) and text.strip() != ""
    }
    return translations or None


def _load_existing_translations(album_dir: Path) -> dict[str, tuple[str, dict[str, str]]]:
    """Index translations from an existing cards.json by id + original text."""
    path = album_dir / "cards.json"
    if not path.is_file():
        return {}
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    cards = document.get("cards") if isinstance(document, dict) else None
    if not isinstance(cards, list):
        return {}
    table: dict[str, tuple[str, dict[str, str]]] = {}
    for card in cards:
        if not isinstance(card, dict):
            continue
        translations = _clean_translations(card.get("translations"))
        if isinstance(card.get("id"), str) and isinstance(card.get("text"), str) and translations:
            table[card["id"]] = (card["text"], translations)
        pictures = card.get("pictures")
        if not isinstance(pictures, list):
            continue
        for picture in pictures:
            if not isinstance(picture, dict):
                continue
            translations = _clean_translations(picture.get("translations"))
            if isinstance(picture.get("id"), str) and isinstance(picture.get("text"), str) and translations:
                table[picture["id"]] = (picture["text"], translations)
    return table


def _restore_translations(cards: list[dict[str, Any]], table: dict[str, tuple[str, dict[str, str]]]) -> None:
    """Keep translations only where the id and original text still match."""
    if not table:
        return
    for card in cards:
        match = table.get(card.get("id"))
        if match is not None and match[0] == card.get("text"):
            card["translations"] = dict(match[1])
        for picture in card.get("pictures") or []:
            match = table.get(picture.get("id"))
            if match is not None and match[0] == picture.get("text"):
                picture["translations"] = dict(match[1])


def _script_counts(texts: list[str]) -> tuple[int, int, int]:
    """Count Japanese kana, CJK ideographs, and Latin letters across texts."""
    kana = 0
    han = 0
    latin = 0
    for text in texts:
        for char in text:
            code = ord(char)
            if 0x3040 <= code <= 0x30FF or 0x31F0 <= code <= 0x31FF:
                kana += 1
            elif (
                0x3400 <= code <= 0x4DBF
                or 0x4E00 <= code <= 0x9FFF
                or 0xF900 <= code <= 0xFAFF
                or 0x20000 <= code <= 0x2FA1F
            ):
                han += 1
            elif char.isalpha() and unicodedata.name(char, "").startswith("LATIN"):
                latin += 1
    return kana, han, latin


def _latin_language_scores(texts: list[str]) -> tuple[int, int]:
    """Score English vs Spanish using stopwords and Spanish-only marks."""
    english = 0
    spanish = 0
    for text in texts:
        for word in re.findall(r"[a-záéíóúüñ]+", text.lower()):
            if word in _EN_STOPWORDS:
                english += 1
            if word in _ES_STOPWORDS:
                spanish += 1
        spanish += 2 * sum(text.count(mark) for mark in "ñ¿¡")
    return english, spanish


def _dominant_language(cards: list[dict[str, Any]]) -> str | None:
    """Decide one supported locale for the whole album, after cards exist.

    The decision is global on purpose: a single text piece may mix languages
    (for example Japanese with English titles), so per-piece detection would
    assign different source languages to neighbouring cards. Script counts over
    all card text choose Japanese (kana present), Chinese (CJK without kana),
    or English/Spanish (Latin text + stopwords). The dominant locale is then
    the slot that holds the original text in the translation pass; the other
    three locales receive translations.
    """
    texts = [
        card["text"]
        for card in cards
        if isinstance(card, dict) and isinstance(card.get("text"), str) and card["text"].strip()
    ]
    if not texts:
        return None
    kana, han, latin = _script_counts(texts)
    if kana > 0:
        return "ja-JP"
    if han > 0 and (latin == 0 or han >= latin * 0.2):
        return "zh-Hans"
    if latin > 0:
        english, spanish = _latin_language_scores(texts)
        return "es-ES" if spanish > english and spanish > 0 else "en-US"
    return None


# ------------------------------------------------------------------- pipeline


def _picture_card_from_page(
    page_card: dict[str, Any],
    picture: dict[str, Any],
) -> dict[str, Any]:
    """Turn a page's cropped picture into its own card.

    The picture card keeps the crop's own image geometry and associated text.
    Page-relative geometry lives in additive fields (`bbox_px`, `source_page`)
    so the crop stays self-describing without borrowing the page's overlays.
    """
    page_image = page_card["image"]
    page_bbox = page_card["bbox_pt"]
    crop = picture["bbox_px"]
    width = max(1, int(round(crop[2] - crop[0])))
    height = max(1, int(round(crop[3] - crop[1])))
    scale_x = (page_bbox[2] - page_bbox[0]) / max(1, page_image["width"])
    scale_y = (page_bbox[3] - page_bbox[1]) / max(1, page_image["height"])

    owned_ids = set(picture.get("text_block_ids") or [])
    source_blocks = [
        block for block in page_card["text_blocks"] if block.get("id") in owned_ids
    ]
    card: dict[str, Any] = {
        "id": picture["id"],
        "page": page_card["page"],
        "classification": "picture",
        "image": {
            "path": picture["image"],
            "width": width,
            "height": height,
            "source": "crop",
            "dpi": page_image.get("dpi"),
        },
        "bbox_pt": [
            round(page_bbox[0] + crop[0] * scale_x, 2),
            round(page_bbox[1] + crop[1] * scale_y, 2),
            round(page_bbox[0] + crop[2] * scale_x, 2),
            round(page_bbox[1] + crop[3] * scale_y, 2),
        ],
        "bbox_px": crop,
        "anchor": picture["anchor"],
        "label": picture["label"],
        "mode": picture["mode"],
        "score": picture["score"],
        "text": picture["text"],
        "text_block_ids": picture["text_block_ids"],
        "text_blocks": [],
        "stats": {
            "lines": sum(len(block.get("lines") or []) for block in source_blocks),
            "blocks": len(source_blocks),
            "text_area_ratio": 0.0,
        },
        "neighbors": {},
        "source_page": page_card["id"],
    }
    if "mask" in picture:
        card["mask"] = picture["mask"]
    if "sam_score" in picture:
        card["sam_score"] = picture["sam_score"]
    if picture.get("fallback"):
        card["fallback"] = True
    return card


def _page_picture_card(page_card: dict[str, Any]) -> dict[str, Any]:
    """Represent a page with no detected sub-picture as one full-page card."""
    image = page_card["image"]
    card: dict[str, Any] = {
        "id": page_card["id"],
        "page": page_card["page"],
        "classification": "picture",
        "image": image,
        "bbox_pt": page_card["bbox_pt"],
        "bbox_px": [0, 0, image["width"], image["height"]],
        "anchor": [0.5, 0.5],
        "label": "page",
        "mode": "page",
        "text": page_card["text"],
        "text_blocks": [],
        "stats": dict(page_card["stats"]),
        "neighbors": {},
        "source_page": page_card["id"],
        "fallback": True,
    }
    return card


def _build_picture_cards(page_cards: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Emit one node per cropped picture, with a full-page fallback per page."""
    cards: list[dict[str, Any]] = []
    for page_card in page_cards:
        pictures = page_card.get("pictures") or []
        if pictures:
            cards.extend(_picture_card_from_page(page_card, picture) for picture in pictures)
        else:
            cards.append(_page_picture_card(page_card))
    return cards


def process_album(
    source: Path,
    out_root: Path,
    engine: OcrEngine,
    slug: str | None = None,
    dpi: float = 200.0,
    limit: int | None = None,
    min_confidence: float = 0.5,
    detector: PictureDetector | None = None,
    picture_min_area: float = 0.02,
    picture_max_area: float = 0.60,
    picture_min_score: float = 0.3,
    card_unit: str = "page",
    log: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Process one PDF into `<out_root>/<slug>/{album.md,cards.json,images/}`."""
    import pypdfium2 as pdfium

    started = time.perf_counter()
    album_dir = out_root / (slug or album_slug(source.stem))
    images_dir = album_dir / "images"
    images_dir.mkdir(parents=True, exist_ok=True)

    document = pdfium.PdfDocument(str(source))
    try:
        total = len(document)
        pages = total if limit is None else min(limit, total)
        page_cards: list[dict[str, Any]] = []
        for index in range(pages):
            page = document[index]
            page_width, page_height = page.get_size()
            target = images_dir / f"{index + 1:04d}.jpg"
            image, origin, effective_dpi = _extract_page_image(page, target, dpi)
            page.close()

            result = engine.run_image(image, index)
            image_width, image_height = result.width, result.height
            blocks, text_ratio = _build_blocks(result.lines, image_width, image_height)
            for block_index, block in enumerate(blocks):
                block["id"] = f"b{block_index + 1:02d}"

            text = "\n\n".join(block["text"] for block in blocks)
            if not blocks:
                classification = "artwork"
            elif len(result.lines) >= 20 or text_ratio >= 0.15:
                classification = "text"
            else:
                classification = "captioned"

            pictures: list[dict[str, Any]] = []
            if detector is not None:
                proposals = detector.detect(target)
                regions = filter_regions(
                    proposals,
                    image_width,
                    image_height,
                    allowed_labels=getattr(detector, "allowed_labels", None),
                    min_area=picture_min_area,
                    max_area=picture_max_area,
                    min_score=picture_min_score,
                )
                fallback_picture = False
                if card_unit == "picture" and not regions:
                    # A page-spanning illustration is filtered out in page mode
                    # (it would duplicate the page image). In picture mode it is
                    # exactly the crop we want, so recover the largest such
                    # layout proposal as a fallback illustration.
                    relaxed = filter_regions(
                        proposals,
                        image_width,
                        image_height,
                        allowed_labels=getattr(detector, "allowed_labels", None),
                        min_area=picture_min_area,
                        max_area=1.0,
                        min_score=picture_min_score,
                    )
                    if relaxed:
                        regions = [max(relaxed, key=lambda region: region.area)]
                        fallback_picture = True
                refine = getattr(detector, "refine", None)
                if refine is not None:
                    regions = refine(target, regions)
                owned_blocks = assign_text_blocks(blocks, regions, image_width, image_height)
                for picture_index, (region, owned) in enumerate(zip(regions, owned_blocks)):
                    crop_box = region.bbox
                    x0 = max(0, int(round(crop_box[0])))
                    y0 = max(0, int(round(crop_box[1])))
                    x1 = min(image_width, int(round(crop_box[2])))
                    y1 = min(image_height, int(round(crop_box[3])))
                    if x1 - x0 < 20 or y1 - y0 < 20:
                        continue
                    stem = f"{index + 1:04d}-{picture_index + 1:02d}"
                    crop = image.crop((x0, y0, x1, y1))
                    crop_path = images_dir / f"{stem}.jpg"
                    crop.save(crop_path, "JPEG", quality=92)
                    mode = "layout"
                    mask_path: Path | None = None
                    if region.mask is not None:
                        mask_array = region.mask[y0:y1, x0:x1].astype("uint8") * 255
                        mask_path = images_dir / f"{stem}-mask.png"
                        Image.fromarray(mask_array).save(mask_path)
                        mode = "sam2"
                    owned_text = "\n\n".join(blocks[position]["text"] for position in owned)
                    picture = {
                        "id": f"p{index + 1:04d}-{picture_index + 1:02d}",
                        "label": region.label,
                        "score": round(region.score, 4),
                        "mode": mode,
                        "bbox_px": [x0, y0, x1, y1],
                        "anchor": [
                            round((x0 + x1) / 2 / image_width, 4),
                            round((y0 + y1) / 2 / image_height, 4),
                        ],
                        "image": _image_relative(crop_path, album_dir),
                        "text": owned_text,
                        "text_block_ids": [blocks[position]["id"] for position in owned],
                    }
                    if mode == "sam2":
                        picture["sam_score"] = round(region.mask_score or 0.0, 4)
                        picture["mask"] = _image_relative(mask_path, album_dir)
                    if fallback_picture:
                        picture["fallback"] = True
                    pictures.append(picture)

            page_cards.append(
                {
                    "id": f"p{index + 1:04d}",
                    "page": index + 1,
                    "classification": classification,
                    "image": {
                        "path": _image_relative(target, album_dir),
                        "width": image_width,
                        "height": image_height,
                        "source": origin,
                        "dpi": round(effective_dpi, 1) if effective_dpi else None,
                    },
                    "bbox_pt": [0.0, 0.0, round(page_width, 2), round(page_height, 2)],
                    "text": text,
                    "pictures": pictures,
                    "text_blocks": blocks,
                    "stats": {
                        "lines": len(result.lines),
                        "blocks": len(blocks),
                        "text_area_ratio": round(text_ratio, 4),
                    },
                    "neighbors": {},
                }
            )
            image.close()
            if log is not None:
                log(f"  {source.name} page {index + 1}/{pages} "
                    f"({classification}, {len(blocks)} blocks)")
    finally:
        document.close()

    cards = page_cards if card_unit == "page" else _build_picture_cards(page_cards)
    for position, card in enumerate(cards):
        card["neighbors"] = {
            "prev": cards[position - 1]["id"] if position > 0 else None,
            "next": cards[position + 1]["id"] if position + 1 < len(cards) else None,
        }
    _restore_translations(cards, _load_existing_translations(album_dir))
    dominant_language = _dominant_language(cards)

    volume_match = re.search(r"vol(?:ume)?\.?\s*(\d+)", source.stem, re.IGNORECASE)
    album = {
        "title": source.stem,
        "source": str(source.resolve()),
        "volume": int(volume_match.group(1)) if volume_match else None,
        "pages": pages,
        "cards": len(cards),
        "card_unit": card_unit,
        "lang": engine.lang,
        "min_confidence": min_confidence,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "generator": {"name": "pocr", "version": __version__},
    }
    if dominant_language is not None:
        album["dominant_language"] = dominant_language
    cards_document = {
        "schema_version": CARDS_SCHEMA_VERSION,
        "kind": "artbook-cards",
        "album": album,
        "cards": cards,
    }
    (album_dir / "cards.json").write_text(
        json.dumps(cards_document, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    _write_markdown(album_dir, album, cards)

    summary = {
        "title": source.stem,
        "dir": album_dir.name,
        "source": str(source),
        "pages": pages,
        "cards": len(cards),
        "card_unit": card_unit,
        "with_text": sum(1 for card in cards if card["text"]),
        "dominant_language": dominant_language,
        "text_pages": sum(1 for card in page_cards if card["classification"] == "text"),
        "pictures": sum(len(card["pictures"]) for card in page_cards),
        "pages_with_pictures": sum(1 for card in page_cards if card["pictures"]),
        "images": pages,
        "elapsed_s": round(time.perf_counter() - started, 1),
    }
    return summary


def _write_markdown(album_dir: Path, album: dict[str, Any], cards: list[dict[str, Any]]) -> None:
    out: list[str] = [
        f"# {album['title']}",
        "",
        f"> Artbook · {album['pages']} pages · {album['cards']} cards · "
        f"OCR `{album['lang']}` · generated by pocr {__version__}",
        "",
        f"Source: `{album['source']}`",
        "",
    ]
    for card in cards:
        out.append(f'<a id="{card["id"]}"></a>')
        out.append("")
        if card["classification"] == "picture":
            label = card.get("label") or "picture"
            out.append(
                f'<!-- pocr-card id={card["id"]} classification=picture '
                f'page={card["page"]} label={label} source_page={card.get("source_page", "")} -->'
            )
            out.append("")
            out.append(f"## Picture {card['id']} (page {card['page']})")
            out.append("")
            out.append(f"![{card['id']}]({card['image']['path']})")
            out.append("")
            if card["text"]:
                for line in card["text"].splitlines():
                    out.append(f"> {line}")
                out.append("")
            out.append("---")
            out.append("")
            continue
        out.append(
            f'<!-- pocr-card id={card["id"]} classification={card["classification"]} '
            f'blocks={len(card["text_blocks"])} pictures={len(card["pictures"])} -->'
        )
        out.append("")
        out.append(f"## Page {card['page']}")
        out.append("")
        out.append(f"![Page {card['page']}]({card['image']['path']})")
        out.append("")
        # With sub-pictures, captions are shown under their picture; only text
        # that belongs to no picture is repeated at page level.
        assigned = {block_id for picture in card["pictures"]
                    for block_id in picture["text_block_ids"]}
        if card["pictures"]:
            page_text = "\n\n".join(
                block["text"] for block in card["text_blocks"] if block["id"] not in assigned
            )
        else:
            page_text = card["text"]
        if page_text:
            out.append("")
            for block in card["text_blocks"]:
                if card["pictures"] and block["id"] in assigned:
                    continue
                for line in block["text"].splitlines():
                    out.append(f"> {line}")
                out.append(">")
            out.pop()  # drop the trailing empty quote marker
            out.append("")
        if card["pictures"]:
            out.append("### Pictures")
            out.append("")
            for picture_index, picture in enumerate(card["pictures"], start=1):
                out.append(
                    f'<!-- pocr-picture id={picture["id"]} label={picture["label"]} '
                    f'score={picture["score"]} -->'
                )
                out.append("")
                out.append(f"#### Picture {picture_index}")
                out.append("")
                out.append(f'![Picture {picture_index}]({picture["image"]})')
                out.append("")
                if picture["text"]:
                    for line in picture["text"].splitlines():
                        out.append(f"> {line}")
                    out.append("")
        out.append("---")
        out.append("")
    (album_dir / "album.md").write_text("\n".join(out), encoding="utf-8")


def write_index(out_root: Path, summaries: list[dict[str, Any]]) -> Path:
    total_pages = sum(item["pages"] for item in summaries)
    total_cards = sum(item["cards"] for item in summaries)
    rows = [
        f"| [{item['title']}]({item['dir']}/album.md) | {item['pages']} | "
        f"{item['cards']} | {item['with_text']} | {item['pictures']} |"
        for item in summaries
    ]
    body = [
        "# Artbook albums",
        "",
        f"> {len(summaries)} album(s) · {total_pages} pages · {total_cards} cards · "
        f"generated by pocr {__version__}",
        "",
        "Each album has `album.md` (human-readable) and `cards.json` "
        "(card model; one card per page or, with `--cards picture`, per crop).",
        "",
        "| Album | Pages | Cards | Cards with text | Pictures |",
        "|---|---|---|---|---|",
        *rows,
        "",
    ]
    target = out_root / "index.md"
    target.write_text("\n".join(body), encoding="utf-8")
    return target
