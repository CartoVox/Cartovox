"""A big picture printed as a poster across ordinary A4 or Letter pages.

A table map is often wanted larger than any home printer prints. This splits
a picture (a large map, an illustrated hex map or a city plan) across pages
at a chosen scale (``px_per_inch``: an illustrated hex map at "one hex to the
inch" is printed at its hex width in pixels per inch) or to fill a chosen
number of pages across and down. Neighbouring pages overlap by a strip, so
they can be trimmed and taped; each page carries corner marks at its
printable edge, dashed lines where the next page's strip begins, and its row
and column. The first page is an index: the whole picture with the pages
drawn and numbered over it. Each page is written with Pillow as it is drawn
and the pages are joined with pypdf, so a hundred pages are never held as
pictures at once and nothing is added to the app. The picture is only read.
"""
from __future__ import annotations

import io
import math
from typing import Any, Dict, Optional, Tuple

from .glyph_fallback import ScriptDraw

#: Page sizes in inches, portrait.
PAPERS = {"a4": (8.27, 11.69), "letter": (8.5, 11.0)}
ORIENTATIONS = ("portrait", "landscape")
#: The unprinted edge every page keeps, and the strip neighbours share.
MARGIN_IN = 0.4
OVERLAP_IN = 0.4
MAX_PAGES = 100
#: Pages are drawn at the picture's own density, between these.
DPI = (72, 300)
#: The largest picture read whole: a 16K square map (Pillow's own limit is
#: lower, set against decompression bombs, not against our own maps).
MAX_PIXELS = 16384 * 16384


def open_picture(path: str):
    """A saved picture of this app's own, opened past Pillow's bomb limit."""
    from PIL import Image
    with Image.open(path) as probe:
        width, height = probe.size
    if width * height > MAX_PIXELS:
        raise ValueError("The picture is too large to print as a poster")
    limit, Image.MAX_IMAGE_PIXELS = Image.MAX_IMAGE_PIXELS, None
    try:
        picture = Image.open(path)
        picture.load()
    finally:
        Image.MAX_IMAGE_PIXELS = limit
    return picture


def options(query_value) -> Dict[str, Any]:
    """A poster's choices from a request's query (``query_value(name, default)``)."""
    out: Dict[str, Any] = {"paper": query_value("paper", "a4"), "orientation": query_value("orientation", "portrait")}
    if query_value("across", "") and query_value("down", ""):
        out.update(across=int(query_value("across", "")), down=int(query_value("down", "")))
    elif query_value("px_per_inch", ""):
        out["px_per_inch"] = float(query_value("px_per_inch", ""))
    else:
        out.update(across=2, down=2)
    return out


def _page(paper: str, orientation: str) -> Tuple[float, float]:
    if paper not in PAPERS:
        raise ValueError("Choose A4 or Letter pages")
    if orientation not in ORIENTATIONS:
        raise ValueError("Choose portrait or landscape pages")
    width, height = PAPERS[paper]
    return (height, width) if orientation == "landscape" else (width, height)


def plan(width_px: int, height_px: int, paper: str = "a4", orientation: str = "portrait", *,
         px_per_inch: Optional[float] = None, across: Optional[int] = None,
         down: Optional[int] = None) -> Dict[str, Any]:
    """How a picture falls across pages: the scale and the pages each way.

    Give ``px_per_inch`` to print at a scale, or ``across`` and ``down`` to
    fill that many pages (the scale is then the largest that fits both).
    """
    page_w, page_h = _page(paper, orientation)
    usable_w, usable_h = page_w - 2 * MARGIN_IN, page_h - 2 * MARGIN_IN
    step_w, step_h = usable_w - OVERLAP_IN, usable_h - OVERLAP_IN
    if px_per_inch is None:
        if not (isinstance(across, int) and isinstance(down, int) and 1 <= across <= 20 and 1 <= down <= 20):
            raise ValueError("Fill 1 to 20 pages across and down, or print at a scale")
        covered_w, covered_h = across * step_w + OVERLAP_IN, down * step_h + OVERLAP_IN
        px_per_inch = max(width_px / covered_w, height_px / covered_h)
    px_per_inch = float(px_per_inch)
    if not (math.isfinite(px_per_inch) and 1 <= px_per_inch <= 2400):
        raise ValueError("Print at 1 to 2,400 pixels to the inch")
    picture_w, picture_h = width_px / px_per_inch, height_px / px_per_inch
    across = max(1, math.ceil((picture_w - OVERLAP_IN) / step_w - 1e-9))
    down = max(1, math.ceil((picture_h - OVERLAP_IN) / step_h - 1e-9))
    pages = across * down
    return {"paper": paper, "orientation": orientation, "page_in": [page_w, page_h],
            "px_per_inch": round(px_per_inch, 3), "picture_in": [round(picture_w, 2), round(picture_h, 2)],
            "across": across, "down": down, "pages": pages, "within_limit": pages <= MAX_PAGES,
            "dpi": int(min(DPI[1], max(DPI[0], round(px_per_inch))))}


def _marks(draw, box, page_px, ink, dpi):
    """Corner marks at the printable edge, outside the picture."""
    left, top, right, bottom = box
    length, gap = dpi * 0.18, dpi * 0.04
    for x, y, dx, dy in ((left, top, -1, -1), (right, top, 1, -1), (left, bottom, -1, 1), (right, bottom, 1, 1)):
        draw.line([(x + dx * gap, y), (x + dx * (gap + length), y)], fill=ink, width=max(1, dpi // 100))
        draw.line([(x, y + dy * gap), (x, y + dy * (gap + length))], fill=ink, width=max(1, dpi // 100))


def _dashed(draw, start, end, ink, dpi):
    (x0, y0), (x1, y1) = start, end
    length = math.hypot(x1 - x0, y1 - y0)
    dash = dpi * 0.08
    steps = int(length // (2 * dash))
    for index in range(steps + 1):
        a = index * 2 * dash / max(length, 1e-9)
        b = min(1.0, (index * 2 + 1) * dash / max(length, 1e-9))
        draw.line([(x0 + (x1 - x0) * a, y0 + (y1 - y0) * a), (x0 + (x1 - x0) * b, y0 + (y1 - y0) * b)],
                  fill=ink, width=max(1, dpi // 150))


def tile(picture: Any, paper: str = "a4", orientation: str = "portrait", *, px_per_inch: Optional[float] = None,
         across: Optional[int] = None, down: Optional[int] = None, title: str = "") -> Tuple[bytes, Dict[str, Any]]:
    """The poster as one PDF: an index page, then each page row by row."""
    from PIL import Image, ImageDraw, ImageFont
    source = picture if isinstance(picture, Image.Image) else Image.open(io.BytesIO(picture))
    shape = plan(source.width, source.height, paper, orientation, px_per_inch=px_per_inch, across=across, down=down)
    if not shape["within_limit"]:
        raise ValueError(f"That is {shape['pages']} pages; print at a smaller scale or on fewer pages "
                         f"(at most {MAX_PAGES}).")
    source = source.convert("RGB")
    dpi, ppi = shape["dpi"], shape["px_per_inch"]
    page_w, page_h = (round(n * dpi) for n in shape["page_in"])
    margin, overlap = MARGIN_IN * dpi, OVERLAP_IN * dpi
    usable_w, usable_h = page_w - 2 * margin, page_h - 2 * margin
    ink, guide = (40, 40, 40), (150, 150, 150)
    try:
        font = ImageFont.load_default(size=max(10, dpi // 9))
    except TypeError:  # an older Pillow without sized default fonts
        font = ImageFont.load_default()
    from pypdf import PdfReader, PdfWriter
    writer = PdfWriter()

    def keep(page):
        one = io.BytesIO()
        page.save(one, format="PDF", resolution=float(dpi))
        writer.append(PdfReader(io.BytesIO(one.getvalue())))
    # The index: the whole picture, with every page's share drawn and numbered.
    index = Image.new("RGB", (page_w, page_h), "white")
    scale = min(usable_w / source.width, (usable_h - dpi * 0.6) / source.height)
    thumb = source.resize((max(1, round(source.width * scale)), max(1, round(source.height * scale))))
    origin = (round(margin + (usable_w - thumb.width) / 2), round(margin + dpi * 0.6))
    index.paste(thumb, origin)
    draw = ScriptDraw(ImageDraw.Draw(index))
    heading = (title + " · " if title else "") + (f"{shape['across']} × {shape['down']} pages, "
                                                  f"{shape['picture_in'][0]:.1f} × {shape['picture_in'][1]:.1f} in, "
                                                  f"{paper.upper() if paper == 'a4' else 'Letter'} {orientation}")
    draw.text((margin, margin), heading, fill=ink, font=font)
    step_px = ((usable_w - overlap) / dpi * ppi, (usable_h - overlap) / dpi * ppi)
    for row in range(shape["down"]):
        for column in range(shape["across"]):
            x0, y0 = column * step_px[0] * scale + origin[0], row * step_px[1] * scale + origin[1]
            x1 = min(origin[0] + thumb.width, x0 + usable_w / dpi * ppi * scale)
            y1 = min(origin[1] + thumb.height, y0 + usable_h / dpi * ppi * scale)
            draw.rectangle([x0, y0, x1, y1], outline=(180, 40, 30), width=max(1, dpi // 100))
            draw.text((x0 + dpi * 0.05, y0 + dpi * 0.03), f"{row + 1}.{column + 1}", fill=(180, 40, 30), font=font)
    keep(index)
    for row in range(shape["down"]):
        for column in range(shape["across"]):
            page = Image.new("RGB", (page_w, page_h), "white")
            # This page's share of the picture, in source pixels.
            sx, sy = column * step_px[0], row * step_px[1]
            box = (round(sx), round(sy), round(min(source.width, sx + usable_w / dpi * ppi)),
                   round(min(source.height, sy + usable_h / dpi * ppi)))
            if box[2] > box[0] and box[3] > box[1]:
                part = source.crop(box)
                size = (max(1, round(part.width / ppi * dpi)), max(1, round(part.height / ppi * dpi)))
                page.paste(part.resize(size, Image.LANCZOS), (round(margin), round(margin)))
            draw = ScriptDraw(ImageDraw.Draw(page))
            _marks(draw, (margin, margin, page_w - margin, page_h - margin), (page_w, page_h), ink, dpi)
            # Where the next page's strip begins: trim one page along it.
            if column + 1 < shape["across"]:
                _dashed(draw, (page_w - margin - overlap, margin), (page_w - margin - overlap, page_h - margin), guide, dpi)
            if row + 1 < shape["down"]:
                _dashed(draw, (margin, page_h - margin - overlap), (page_w - margin, page_h - margin - overlap), guide, dpi)
            draw.text((margin, page_h - margin + dpi * 0.08),
                      f"Row {row + 1} of {shape['down']}, column {column + 1} of {shape['across']}"
                      + (f" · {title}" if title else ""), fill=ink, font=font)
            keep(page)
    stream = io.BytesIO()
    writer.write(stream)
    return stream.getvalue(), shape
