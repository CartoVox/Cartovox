"""Short Markdown printed as plain pages: a hex key booklet, a session sheet.

A game master prints what they read from at the table. The app writes its
booklets as Markdown (headings, bullet lines, paragraphs, a line in
*italics*); this sets that same text on A4 or Letter pages with matplotlib,
already a dependency, its fonts embedded so the text stays selectable. Lines
are wrapped by the font's own measured widths, a heading never ends a page,
and each page carries its title and number at the foot. Only the subset the
app writes is read: anything else prints as the plain text it is.
"""
from __future__ import annotations

import io
import os
import re
from typing import List, Optional, Sequence, Tuple

from .glyph_fallback import font_length

#: Page sizes in inches, portrait.
PAPERS = {"a4": (8.27, 11.69), "letter": (8.5, 11.0)}
MARGIN_IN = 0.7
#: Each kind of line: its size in points, whether bold, the space above it
#: (in lines of its own size) and its indent in inches.
STYLES = {
    "h1": (16.0, True, 1.2, 0.0),
    "h2": (11.5, True, 0.9, 0.0),
    "h3": (10.0, True, 0.6, 0.0),
    "p": (9.0, False, 0.35, 0.0),
    "li": (9.0, False, 0.0, 0.22),
}
LEADING = 1.32
MAX_PAGES = 400
#: How far a sheet meant for one page may shrink its type to stay on it:
#: 9-point body text down to about 6.5 points, still readable at the table.
FIT_SCALES = (1.0, 0.93, 0.86, 0.79, 0.72)
_EMPHASIS = re.compile(r"(\*\*|\*|__|`)(.+?)\1")


def _font_path(bold: bool) -> str:
    import matplotlib
    name = "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
    return os.path.join(matplotlib.get_data_path(), "fonts", "ttf", name)


def blocks(text: str) -> List[Tuple[str, str]]:
    """The Markdown as (kind, text) lines: h1, h2, h3, li, p, or a blank
    ("", "") between paragraphs. Emphasis marks are dropped."""
    out: List[Tuple[str, str]] = []
    for raw in str(text or "").splitlines():
        line = raw.rstrip()
        stripped = line.strip()
        if not stripped:
            if out and out[-1] != ("", ""):
                out.append(("", ""))
            continue
        heading = re.match(r"^(#{1,3})\s+(.*)$", stripped)
        if heading:
            kind, body = f"h{len(heading.group(1))}", heading.group(2)
        elif re.match(r"^[-*]\s+", stripped):
            kind, body = "li", re.sub(r"^[-*]\s+", "", stripped)
        else:
            kind, body = "p", stripped
        out.append((kind, _EMPHASIS.sub(r"\2", body)))
    return out


def _wrap(text: str, width_pt: float, measure) -> List[str]:
    """Greedy word wrap by measured width; a word longer than a line is cut."""
    lines: List[str] = []
    current = ""
    for word in text.split(" "):
        trial = f"{current} {word}" if current else word
        if measure(trial) <= width_pt:
            current = trial
            continue
        if current:
            lines.append(current)
        while measure(word) > width_pt and len(word) > 1:
            cut = len(word)
            while cut > 1 and measure(word[:cut]) > width_pt:
                cut -= 1
            lines.append(word[:cut])
            word = word[cut:]
        current = word
    if current or not lines:
        lines.append(current)
    return lines


def layout(text: str, paper: str = "a4", scale: float = 1.0) -> List[List[Tuple[float, float, str, float, bool]]]:
    """The pages, each a list of (x, y, text, size, bold): inches from the
    page's top-left corner to the top of the line. ``scale`` sets every
    size, and so every line's height, smaller or larger."""
    from PIL import ImageFont

    if paper not in PAPERS:
        raise ValueError("Choose A4 or Letter pages")
    page_w, page_h = PAPERS[paper]
    usable_w = page_w - 2 * MARGIN_IN
    bottom = page_h - MARGIN_IN - 0.35
    fonts = {}

    def measure_for(size: float, bold: bool):
        key = (size, bold)
        if key not in fonts:
            # Measured at ten times the size for sub-point precision.
            fonts[key] = ImageFont.truetype(_font_path(bold), int(round(size * 10)))
        font = fonts[key]
        return lambda value: font_length(value, font) / 10.0

    pages: List[List[Tuple[float, float, str, float, bool]]] = [[]]
    y = MARGIN_IN
    items = blocks(text)
    gap = False
    for index, (kind, body) in enumerate(items):
        if not kind:
            gap = True
            continue
        size, bold, above, indent = STYLES[kind]
        size = round(size * scale, 2)
        height = size * LEADING / 72.0
        bullet = kind == "li"
        rows = _wrap(body, (usable_w - indent) * 72.0, measure_for(size, bold))
        space = (above + (0.35 if gap and kind in ("p", "li") else 0.0)) * height if pages[-1] else 0.0
        gap = False
        # A short block stays whole; a long one needs its first two lines here.
        need = (len(rows) if len(rows) <= 3 else 2) * height
        # A heading keeps the first lines of what follows it on its page.
        if kind.startswith("h") and index + 1 < len(items):
            need += STYLES["p"][0] * scale * LEADING / 72.0 * 2.6
        if y + space + need > bottom and pages[-1]:
            if len(pages) >= MAX_PAGES:
                raise ValueError(f"That would print more than {MAX_PAGES} pages")
            pages.append([])
            y, space = MARGIN_IN, 0.0
        y += space
        for number, row in enumerate(rows):
            if y + height > bottom and pages[-1]:
                if len(pages) >= MAX_PAGES:
                    raise ValueError(f"That would print more than {MAX_PAGES} pages")
                pages.append([])
                y = MARGIN_IN
            if bullet and number == 0:
                pages[-1].append((MARGIN_IN + indent - 0.14, y, "•", size, False))
            pages[-1].append((MARGIN_IN + indent, y, row, size, bold))
            y += height
    return pages


def fitted(text: str, paper: str = "a4", pages: int = 1) -> List[List[Tuple[float, float, str, float, bool]]]:
    """The layout at the largest of ``FIT_SCALES`` that keeps it to
    ``pages``; past the smallest, the smallest, breaking between blocks as
    any layout does (a heading never ends a page)."""
    for scale in FIT_SCALES:
        laid = layout(text, paper, scale)
        if len(laid) <= pages:
            return laid
    return laid


def picture_frame(size: Tuple[int, int], paper: str = "a4") -> Tuple[Tuple[float, float], Tuple[float, float, float, float]]:
    """Where a picture prints on a page of its own: the page (portrait, or
    turned landscape for a picture wider than tall) and the picture's box,
    ``left, top, width, height`` in inches, as large as the margins allow
    below a heading line, centred across."""
    page_w, page_h = PAPERS[paper]
    if size[0] > size[1]:
        page_w, page_h = page_h, page_w
    top = MARGIN_IN + STYLES["h1"][0] * LEADING / 72.0 * 1.6
    room_w, room_h = page_w - 2 * MARGIN_IN, page_h - top - MARGIN_IN - 0.35
    scale = min(room_w / size[0], room_h / size[1])
    width, height = size[0] * scale, size[1] * scale
    return (page_w, page_h), ((page_w - width) / 2, top, width, height)


def markdown_pdf(text: str, *, title: str = "", paper: str = "a4", fit_pages: Optional[int] = None,
                 pictures: Sequence[Tuple[bytes, str]] = ()) -> bytes:
    """The Markdown as a PDF of plain pages, numbered at the foot.
    ``fit_pages`` shrinks the type, a step at a time, to keep the text to
    that many pages (``fitted``). ``pictures`` (PNG bytes and a heading)
    come first, each on a page of its own turned to suit it
    (``picture_frame``), at the resolution they were drawn."""
    import matplotlib
    matplotlib.use("Agg", force=False)
    import matplotlib.pyplot as plt
    import numpy as np
    from matplotlib.backends.backend_pdf import PdfPages
    from matplotlib.font_manager import FontProperties
    from PIL import Image

    pages = fitted(text, paper, fit_pages) if fit_pages else layout(text, paper)
    page_w, page_h = PAPERS[paper]
    faces = {bold: FontProperties(fname=_font_path(bold)) for bold in (False, True)}
    total = len(pictures) + len(pages)

    def foot(figure, number, height):
        words = f"{title} · {number} / {total}" if title else f"{number} / {total}"
        figure.text(0.5, MARGIN_IN * 0.6 / height, words, fontsize=7.5, ha="center", va="bottom",
                    fontproperties=faces[False], color="#6b6256")

    stream = io.BytesIO()
    with matplotlib.rc_context({"pdf.fonttype": 42}):
        with PdfPages(stream, metadata={"Title": title or "CartoVox", "Creator": "CartoVox"}) as pdf:
            for number, (data, heading) in enumerate(pictures, 1):
                image = Image.open(io.BytesIO(data)).convert("RGB")
                (width, height), (left, top, across, down) = picture_frame(image.size, paper)
                figure = plt.figure(figsize=(width, height))
                try:
                    figure.text(MARGIN_IN / width, 1 - MARGIN_IN / height, heading, fontsize=STYLES["h1"][0],
                                va="top", ha="left", fontproperties=faces[True], color="#1f1b16")
                    axes = figure.add_axes((left / width, 1 - (top + down) / height, across / width, down / height))
                    axes.imshow(np.asarray(image), interpolation="none")
                    axes.set_axis_off()
                    foot(figure, number, height)
                    pdf.savefig(figure)
                finally:
                    plt.close(figure)
            for number, rows in enumerate(pages, len(pictures) + 1):
                figure = plt.figure(figsize=(page_w, page_h))
                try:
                    for x, y, value, size, bold in rows:
                        figure.text(x / page_w, 1 - y / page_h, value, fontsize=size, va="top", ha="left",
                                    fontproperties=faces[bold], color="#1f1b16")
                    foot(figure, number, page_h)
                    pdf.savefig(figure)
                finally:
                    plt.close(figure)
    return stream.getvalue()


def page_count(data: bytes) -> Optional[int]:
    """How many pages a PDF holds, for tests and notes."""
    from pypdf import PdfReader
    return len(PdfReader(io.BytesIO(data)).pages)
