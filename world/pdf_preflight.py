"""What a finished PDF is, measured from the file the way a print shop checks it.

A print shop asks five things of a poster: the page at the size ordered, every
picture at least 300 pixels to the inch where it is printed, the colour it was
separated for, every font in the file, and one flat page with no optional
layers. Each answer here is read from the PDF itself, never from the choices
that made it, so the line the export panel shows ("24 x 36 in landscape,
shaded relief 300 dpi, CMYK, fonts embedded, one flat page") is a measurement.

Where a picture is printed is found by following the page's drawing: every
``cm`` from the outermost ``q`` to the picture's ``Do`` (the scan skips string
literals, so a name in a label cannot read as an operator). A picture's
resolution is its pixels over the inches it is drawn across.
"""
from __future__ import annotations

import math
import os
import re
from typing import Any, Dict, Iterable, List, Optional, Tuple

#: Operators that place things, the names that precede ``Do``, the colour
#: operators that say whether the page is still in RGB, and string literals
#: (matched only to be stepped over).
_TOKENS = re.compile(
    rb"\((?:[^()\\]|\\.)*\)"
    rb"|/([^\s/\[\]()<>{}%]+)"
    rb"|(?<![A-Za-z0-9.*'\"])(q|Q|cm|Do|rg|RG|k|K|sc|scn|SC|SCN|cs|CS)(?![A-Za-z0-9*'\"])",
    re.S)
_NUMBER = re.compile(rb"[-+]?(?:\d+\.?\d*|\.\d+)")

Matrix = Tuple[float, float, float, float, float, float]
_IDENTITY: Matrix = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


def _concat(m: Matrix, ctm: Matrix) -> Matrix:
    """``m cm`` applied to the current matrix: m x CTM."""
    a, b, c, d, e, f = m
    A, B, C, D, E, F = ctm
    return (a * A + b * C, a * B + b * D, c * A + d * C, c * B + d * D,
            e * A + f * C + E, e * B + f * D + F)


def _placements(content: bytes) -> Tuple[List[Tuple[str, Matrix]], Dict[str, int]]:
    """Every ``Do`` with the matrix it was drawn under, and counts of the
    colour operators met on the way."""
    stack: List[Matrix] = []
    ctm = _IDENTITY
    name: Optional[str] = None
    placed: List[Tuple[str, Matrix]] = []
    counts: Dict[str, int] = {}
    for match in _TOKENS.finditer(content):
        if match.group(1) is not None:
            name = "/" + match.group(1).decode("latin-1")
            continue
        operator = match.group(2)
        if operator is None:
            continue  # a string literal
        if operator == b"q":
            stack.append(ctm)
        elif operator == b"Q":
            ctm = stack.pop() if stack else _IDENTITY
        elif operator == b"cm":
            numbers = _NUMBER.findall(content[max(0, match.start() - 200):match.start()])
            if len(numbers) >= 6:
                ctm = _concat(tuple(float(value) for value in numbers[-6:]), ctm)
        elif operator == b"Do":
            if name is not None:
                placed.append((name, ctm))
        else:
            key = operator.decode("ascii")
            counts[key] = counts.get(key, 0) + 1
    return placed, counts


def _font_embedded(font: Any) -> Tuple[str, str, bool]:
    """(name, subtype, embedded): a Type 3 font's glyphs are drawings in the
    file (outlines), so it counts as embedded; any other needs a font file."""
    subtype = str(font.get("/Subtype", ""))
    name = str(font.get("/BaseFont", font.get("/Name", "")))
    if subtype == "/Type3":
        return name, subtype, True
    descriptor = None
    if subtype == "/Type0":
        descendants = font.get("/DescendantFonts")
        if descendants:
            descriptor = descendants.get_object()[0].get_object().get("/FontDescriptor")
    else:
        descriptor = font.get("/FontDescriptor")
    descriptor = descriptor.get_object() if descriptor is not None else None
    embedded = bool(descriptor) and any(key in descriptor
                                        for key in ("/FontFile", "/FontFile2", "/FontFile3"))
    return name, subtype, embedded


def _walk_resources(resources: Any, seen: set) -> Iterable[Tuple[str, Any, Any]]:
    """("font" or "image" or "form", name, object) under ``resources``,
    forms followed into their own resources, each object once."""
    if not resources:
        return
    resources = resources.get_object()
    for name, reference in (resources.get("/Font") or {}).items():
        font = reference.get_object()
        if id(font) not in seen:
            seen.add(id(font))
            yield "font", name, font
    for name, reference in (resources.get("/XObject") or {}).items():
        xobject = reference.get_object()
        if id(xobject) in seen:
            continue
        seen.add(id(xobject))
        if xobject.get("/Subtype") == "/Form":
            yield "form", name, xobject
            yield from _walk_resources(xobject.get("/Resources"), seen)
        elif xobject.get("/Subtype") == "/Image":
            yield "image", name, xobject


def _colour_space(xobject: Any) -> str:
    space = xobject.get("/ColorSpace")
    space = space.get_object() if space is not None else None
    if isinstance(space, list) and space:
        if str(space[0]) == "/Indexed" and len(space) > 1:
            return "Indexed " + str(space[1].get_object() if hasattr(space[1], "get_object")
                                    else space[1]).lstrip("/")
        return str(space[0]).lstrip("/")
    return str(space or "").lstrip("/")


def inspect_pdf(path: str) -> Dict[str, Any]:
    """The facts a print shop checks, read from the PDF at ``path``."""
    from pypdf import PdfReader

    reader = PdfReader(path)
    root = reader.trailer["/Root"].get_object()
    pages = len(reader.pages)
    page = reader.pages[0]
    media = [float(value) for value in page.mediabox]
    trim = [float(value) for value in page.trimbox]
    seen: set = set()
    fonts: List[Dict[str, Any]] = []
    images: Dict[str, Any] = {}
    for kind, name, value in _walk_resources(page.get("/Resources"), seen):
        if kind == "font":
            font_name, subtype, embedded = _font_embedded(value)
            fonts.append({"name": font_name.lstrip("/"), "subtype": subtype.lstrip("/"),
                          "embedded": embedded})
        elif kind == "image":
            images[str(name)] = value
    contents = page.get_contents()
    placed, counts = _placements(contents.get_data() if contents is not None else b"")
    pictures = []
    for name, (a, b, c, d, _e, _f) in placed:
        image = images.get(name)
        if image is None:
            continue
        across, down = math.hypot(a, b), math.hypot(c, d)
        columns, rows = int(image.get("/Width", 0)), int(image.get("/Height", 0))
        dpi = min(columns / (across / 72.0) if across > 0 else 0.0,
                  rows / (down / 72.0) if down > 0 else 0.0)
        pictures.append({"name": name.lstrip("/"), "pixels": [columns, rows],
                         "printed_in": [round(across / 72.0, 3), round(down / 72.0, 3)],
                         "dpi": round(dpi, 1), "colour_space": _colour_space(image)})
    intents = root.get("/OutputIntents")
    intent = None
    if intents:
        first = intents.get_object()[0].get_object()
        profile = first.get("/DestOutputProfile")
        intent = {"condition": str(first.get("/OutputConditionIdentifier", "")),
                  "components": int(profile.get_object().get("/N", 0)) if profile is not None else 0}
    rgb_operators = sum(counts.get(key, 0) for key in ("rg", "RG"))
    cmyk_operators = sum(counts.get(key, 0) for key in ("k", "K"))
    rgb_images = [picture for picture in pictures if "RGB" in picture["colour_space"]]
    if intent and intent["components"] == 4 and not rgb_operators and not rgb_images:
        colour = "cmyk"
    elif not cmyk_operators and not intent:
        colour = "rgb"
    else:
        colour = "mixed"
    return {
        "pages": pages,
        "page_in": [round((media[2] - media[0]) / 72.0, 3), round((media[3] - media[1]) / 72.0, 3)],
        "trim_in": [round((trim[2] - trim[0]) / 72.0, 3), round((trim[3] - trim[1]) / 72.0, 3)],
        "images": pictures,
        "min_image_dpi": min((picture["dpi"] for picture in pictures), default=None),
        "fonts": fonts,
        "fonts_embedded": all(font["embedded"] for font in fonts),
        "optional_content": "/OCProperties" in root,
        "output_intent": intent,
        "colour": colour,
        "bytes": os.path.getsize(path),
    }
