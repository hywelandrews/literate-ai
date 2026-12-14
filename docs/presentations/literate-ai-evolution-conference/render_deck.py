#!/usr/bin/env python3
"""Rasterize the conference evolution PPTX with Pillow for visual QA.

LibreOffice is not required. Draws fills, strokes, connectors, images, and text
from python-pptx shapes into ignored _build/conference-deck/rendered/ so every
slide can be inspected visually and checked for text-frame overlaps.
"""

from __future__ import annotations

import argparse
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE, MSO_SHAPE_TYPE

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
DECK = HERE / "literate-ai-evolution-conference.pptx"
DEFAULT_OUT = REPO / "_build/conference-deck/rendered"
EMU_PER_PX = 9525
W, H = 1280, 720


def _px(value) -> int:
    return int(round(int(value) / EMU_PER_PX))


def _rgb(color) -> tuple[int, int, int] | None:
    if color is None:
        return None
    try:
        return (int(color[0]), int(color[1]), int(color[2]))
    except (TypeError, IndexError, ValueError):
        return None


def _fill_rgba(shape) -> tuple[int, int, int, int] | None:
    fill = getattr(shape, "fill", None)
    if fill is None:
        return None
    try:
        if fill.type is None:
            return None
        rgb = _rgb(fill.fore_color.rgb)
    except (AttributeError, TypeError, ValueError):
        return None
    return (*rgb, 255) if rgb else None


def _line_rgb(shape) -> tuple[int, int, int] | None:
    line = getattr(shape, "line", None)
    if line is None:
        return None
    try:
        return _rgb(line.color.rgb)
    except (AttributeError, TypeError, ValueError):
        return None


def _font(size_pt: float, bold: bool, mono: bool) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    size = max(8, int(round(size_pt * 96 / 72)))
    if mono:
        candidates = [
            "/System/Library/Fonts/Supplemental/Courier New Bold.ttf" if bold else "/System/Library/Fonts/Supplemental/Courier New.ttf",
        ]
    else:
        candidates = [
            "/System/Library/Fonts/Supplemental/Arial Bold.ttf" if bold else "/System/Library/Fonts/Supplemental/Arial.ttf",
            "/Library/Fonts/Arial.ttf",
        ]
    for path in candidates:
        if Path(path).is_file():
            try:
                return ImageFont.truetype(path, size)
            except OSError:
                continue
    return ImageFont.load_default()


def _wrap(draw: ImageDraw.ImageDraw, text: str, font, max_width: int) -> list[str]:
    lines: list[str] = []
    for paragraph in text.replace("\x0b", "\n").split("\n"):
        if not paragraph:
            lines.append("")
            continue
        words = paragraph.split(" ")
        current = ""
        for word in words:
            trial = word if not current else f"{current} {word}"
            if draw.textlength(trial, font=font) <= max_width or not current:
                current = trial
            else:
                lines.append(current)
                current = word
        lines.append(current)
    return lines or [""]


def _draw_text(base: Image.Image, shape, x: int, y: int, w: int, h: int) -> None:
    draw = ImageDraw.Draw(base)
    cursor_y = y
    for paragraph in shape.text_frame.paragraphs:
        runs = list(paragraph.runs)
        raw = paragraph.text
        if not raw and not runs:
            continue
        size = 14.0
        bold = False
        mono = False
        color = (16, 19, 23, 255)
        if runs:
            if runs[0].font.size is not None:
                size = runs[0].font.size.pt
            bold = bool(runs[0].font.bold)
            mono = (runs[0].font.name or "") == "Courier New"
            try:
                rgb = _rgb(runs[0].font.color.rgb)
                if rgb:
                    color = (*rgb, 255)
            except (AttributeError, TypeError, ValueError):
                pass
        font = _font(size, bold, mono)
        lines = _wrap(draw, raw, font, max(8, w - 4))
        align = str(getattr(paragraph, "alignment", "") or "")
        anchor = str(getattr(shape.text_frame, "vertical_anchor", "") or "")
        line_h = int(size * 96 / 72) + 2
        if "MIDDLE" in anchor and cursor_y == y:
            total_h = len(lines) * line_h
            cursor_y = y + max(0, (h - total_h) // 2)
        for line in lines:
            if cursor_y > y + h:
                break
            width = draw.textlength(line, font=font) if line else 0
            tx = x
            if "CENTER" in align:
                tx = x + max(0, (w - int(width)) // 2)
            elif "RIGHT" in align:
                tx = x + max(0, w - int(width))
            draw.text((tx, cursor_y), line, font=font, fill=color)
            cursor_y += line_h


def _draw_shape(base: Image.Image, shape) -> None:
    overlay = Image.new("RGBA", base.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    x, y = _px(shape.left), _px(shape.top)
    w, h = max(1, _px(shape.width)), max(1, _px(shape.height))
    if shape.shape_type == MSO_SHAPE_TYPE.PICTURE:
        picture = Image.open(BytesIO(shape.image.blob)).convert("RGBA")
        picture = picture.resize((w, h), Image.Resampling.LANCZOS)
        overlay.paste(picture, (x, y), picture)
        base.alpha_composite(overlay)
        return
    if shape.shape_type == MSO_SHAPE_TYPE.LINE:
        stroke = _line_rgb(shape) or (101, 112, 124)
        bx, by = _px(shape.begin_x), _px(shape.begin_y)
        ex, ey = _px(shape.end_x), _px(shape.end_y)
        draw.line([(bx, by), (ex, ey)], fill=(*stroke, 255), width=2)
        base.alpha_composite(overlay)
        return
    fill = _fill_rgba(shape)
    stroke = _line_rgb(shape)
    box = [x, y, x + w, y + h]
    if fill:
        auto = getattr(shape, "auto_shape_type", None)
        if auto == MSO_SHAPE.ROUNDED_RECTANGLE:
            radius = max(2, min(w, h) // 6)
            draw.rounded_rectangle(box, radius=radius, fill=fill, outline=stroke)
        else:
            draw.rectangle(box, fill=fill, outline=stroke)
    base.alpha_composite(overlay)
    if shape.has_text_frame:
        _draw_text(base, shape, x, y, w, h)


def text_box_overlaps(slide, page: int) -> list[str]:
    boxes: list[tuple[str, int, int, int, int]] = []
    for shape in slide.shapes:
        if not getattr(shape, "has_text_frame", False):
            continue
        raw = (shape.text_frame.text or "").strip()
        if not raw:
            continue
        x, y, w, h = _px(shape.left), _px(shape.top), _px(shape.width), _px(shape.height)
        boxes.append((raw.splitlines()[0][:40], x, y, x + w, y + h))
    hits: list[str] = []
    for i, (a, ax0, ay0, ax1, ay1) in enumerate(boxes):
        for b, bx0, by0, bx1, by1 in boxes[i + 1 :]:
            if ax0 < bx1 - 4 and bx0 < ax1 - 4 and ay0 < by1 - 4 and by0 < ay1 - 4:
                hits.append(f"slide {page}: {a!r} overlaps {b!r}")
    return hits


def render_slide(slide) -> Image.Image:
    canvas = Image.new("RGBA", (W, H), (255, 255, 255, 255))
    for shape in slide.shapes:
        try:
            _draw_shape(canvas, shape)
        except Exception:
            continue
    return canvas.convert("RGB")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()
    prs = Presentation(str(DECK))
    args.output.mkdir(parents=True, exist_ok=True)
    overlaps: list[str] = []
    for index, slide in enumerate(prs.slides, start=1):
        overlaps.extend(text_box_overlaps(slide, index))
        image = render_slide(slide)
        out_path = args.output / f"slide-{index:02d}.png"
        image.save(out_path, "PNG")
    print(f"rendered {len(prs.slides)} slides to {args.output}")
    if overlaps:
        print(f"{len(overlaps)} text-frame overlap(s):")
        for hit in overlaps:
            print(f"  {hit}")
        raise SystemExit(1)
    print("no text-frame overlaps detected")


if __name__ == "__main__":
    main()
