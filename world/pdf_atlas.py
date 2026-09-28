"""The illustrated plates, bound as one print-ready PDF.

CartoVox already draws the expensive artefact: world, continent and regional
plates with their own lettering, borders, compass and scale. Until now they left
as a folder of loose PNGs, which is a set of pictures rather than an atlas. What
was missing was the binding -- a title page, a contents list, a page per plate
at a real paper size, and a colophon saying how the world was made.

That is the artefact a novelist prints, sells, or puts in a Kickstarter, and it
is the one deliverable this category most obviously under-supplies: the nearest
competitor charges a subscription largely for a single large PNG.

Why matplotlib rather than a PDF toolkit
----------------------------------------

`pypdf` is already a dependency but it edits existing PDFs; it is not a layout
engine. Matplotlib is also already a dependency, draws every map in the product,
writes multi-page PDFs, embeds TrueType subsets (`pdf.fonttype` 42) so the text
stays selectable and printable, and places images at exact page coordinates in
inches. Adding a third dependency to draw six text runs would be the wrong
trade.

What "print-ready" is claimed to mean
-------------------------------------

Real paper sizes in millimetres, an even margin, embedded fonts, and plates
placed at their native pixel density with the effective DPI reported per page.

Two kinds of edge. **Margins** (the default) print on white paper inside the
margin, which any printer can do. **Bleed** is for a print shop: the atlas's
parchment runs 3 mm past every trim edge, crop marks sit outside that, and each
page carries a TrimBox and a BleedBox saying where it is cut. The plates and the
text keep exactly the margins layout inside the trim, because a plate pushed to
the edge would lose a third of a 2:1 world on A4 and cut its own frame line
wherever the knife wandered.

Neither is a claim of CMYK separation or ICC colour management: CartoVox works
in sRGB throughout and says so in the colophon rather than implying a
press-ready file it has not produced.
"""

from __future__ import annotations

import json
import os
from typing import Any, Dict, List, Optional, Tuple

#: Paper, in millimetres, long edge second. Chosen because they are the sizes a
#: print shop quotes without a conversation.
PAGE_SIZES_MM: Dict[str, Tuple[float, float]] = {
    "a5": (148.0, 210.0),
    "a4": (210.0, 297.0),
    "a3": (297.0, 420.0),
    "letter": (215.9, 279.4),
    "tabloid": (279.4, 431.8),
}

DEFAULT_PAGE = "a4"

#: Margin in millimetres. Wide enough to survive a trim and a binding gutter.
MARGIN_MM = 12.0

MM_PER_INCH = 25.4

#: How a page ends. See the module docstring.
EDGES = ("margins", "bleed")
DEFAULT_EDGES = "margins"

#: Printed colour past the trim, the usual print-shop request.
BLEED_MM = 3.0

#: Crop marks start where the bleed ends, so a cut that drifts never shows
#: one, and run this far outwards.
CROP_MARK_MM = 6.0

#: Paper beyond the trim on each side: bleed, marks, and a millimetre spare.
SLUG_MM = BLEED_MM + CROP_MARK_MM + 1.0

#: 0.25 pt hairlines, as marks conventionally are.
CROP_MARK_WIDTH_PT = 0.25

#: The paper the plates themselves draw their bands on, carried to the bleed.
PRINT_PAPER = "#eee4ca"

#: Plate files are named ``<order>-<slug>``; the order decides the sequence and
#: the slug becomes the printed title.
WORLD_PREFIX = "00"

#: The most dots per inch a page will be rendered at. Matplotlib resamples an
#: image to the *figure's* resolution, so the figure has to be told to work at
#: the plate's own density or the embedded picture is quietly reduced -- at the
#: default 100 dpi a 4,800-pixel plate embeds as 1,560. The ceiling exists
#: because the page buffer is allocated at this density; 600 dpi on A3 is about
#: 350 megapixels of working memory, which is already generous for print.
MAX_PAGE_DPI = 600


def _mm_to_inch(value: float) -> float:
    return value / MM_PER_INCH


def _title_from_slug(slug: str) -> str:
    """``12-empire-of-tonoshima`` -> ``Empire of Tonoshima``."""
    _order, _, rest = slug.partition("-")
    words = [word for word in rest.split("-") if word]
    if not words:
        return "The world"
    small = {"of", "the", "and", "in", "on", "at", "to"}
    titled = [words[0].capitalize()]
    titled += [word if word in small else word.capitalize() for word in words[1:]]
    return " ".join(titled)


def _plate_kind(name: str) -> str:
    order = name.split("-", 1)[0]
    if order == WORLD_PREFIX:
        return "world"
    return "continent" if order.isdigit() and int(order) < 10 else "region"


def plate_sequence(world_dir: str, *, labelled: bool = True,
                   plates_dir: Optional[str] = None) -> List[Dict[str, Any]]:
    """Every plate that would be bound, in printing order.

    The unlabelled variants are a separate product -- a map to letter yourself --
    so an atlas takes one or the other rather than both. ``plates_dir`` binds
    plates drawn elsewhere, as a campaign's player copy is.
    """
    plates_dir = plates_dir or os.path.join(world_dir, "plates")
    try:
        files = sorted(os.listdir(plates_dir))
    except OSError:
        return []
    sequence = []
    for filename in files:
        if not filename.lower().endswith(".png"):
            continue
        stem = filename[:-4]
        is_unlabelled = stem.endswith("-unlabelled")
        if is_unlabelled == labelled:
            continue
        slug = stem[:-len("-unlabelled")] if is_unlabelled else stem
        sequence.append({
            "file": filename,
            "path": os.path.join(plates_dir, filename),
            "slug": slug,
            "title": _title_from_slug(slug),
            "kind": _plate_kind(slug),
        })
    # World first, then continents, then regions; the filename order already
    # encodes that, and sorting on it keeps a hand-added plate in its place.
    sequence.sort(key=lambda row: row["slug"])
    return sequence


def _world_facts(world_dir: str) -> Dict[str, Any]:
    def read(name):
        try:
            with open(os.path.join(world_dir, name), encoding="utf-8") as handle:
                return json.load(handle)
        except (OSError, ValueError):
            return {}

    summary = read("world_summary.json")
    manifest = read("world.json")
    config = read("world_config.json")
    brief = manifest.get("brief") or read("world_brief.json") or {}
    names = summary.get("names") or {}
    return {
        "name": (names.get("world") or manifest.get("name")
                 or "An unnamed world"),
        "thesis": str(brief.get("thesis") or "").strip(),
        "seed": manifest.get("seed", config.get("seed")),
        "grid": (config.get("width"), config.get("height")),
        "preset": manifest.get("preset") or "balanced",
        "revision": manifest.get("active_revision") or "",
    }


def _check_edges(edges: str) -> str:
    if edges not in EDGES:
        raise ValueError("Choose page edges of margins or bleed")
    return edges


def atlas_plan(world_dir: str, *, page: str = DEFAULT_PAGE,
               labelled: bool = True,
               edges: str = DEFAULT_EDGES,
               plates_dir: Optional[str] = None,
               facts: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """What binding this world would produce, before anyone waits for it.

    ``facts`` replaces what the title page and colophon say of the world.
    """
    if page not in PAGE_SIZES_MM:
        raise ValueError(
            f"Choose a page size of {', '.join(sorted(PAGE_SIZES_MM))}")
    _check_edges(edges)
    plates = plate_sequence(world_dir, labelled=labelled, plates_dir=plates_dir)
    facts = {**_world_facts(world_dir), **(facts or {})}
    source_bytes = 0
    density = []
    from PIL import Image
    for plate in plates:
        try:
            source_bytes += os.path.getsize(plate["path"])
            with Image.open(plate["path"]) as image:
                pixel_width, pixel_height = image.size
            placement = _plate_placement(
                page, pixel_width, pixel_height)
            density.append({
                "file": plate["file"],
                "title": plate["title"],
                "pixels": [pixel_width, pixel_height],
                "dpi": placement["dpi"],
                "native_dpi": placement["native_dpi"],
                "reduced": placement["reduced"],
            })
        except OSError:
            continue
    # Title, contents and colophon, plus one page a plate.
    pages = len(plates) + 3 if plates else 0
    bleed = edges == "bleed"
    short_mm, long_mm = PAGE_SIZES_MM[page]
    return {
        "page": page,
        "page_mm": list(PAGE_SIZES_MM[page]),
        "edges": edges,
        # The finished page; with bleed the file is larger than this.
        "trim_mm": [short_mm, long_mm],
        "bleed_mm": BLEED_MM if bleed else 0.0,
        "media_mm": ([round(short_mm + 2 * SLUG_MM, 1), round(long_mm + 2 * SLUG_MM, 1)]
                     if bleed else [short_mm, long_mm]),
        "labelled": labelled,
        "plates": len(plates),
        "pages": pages,
        "world": facts["name"],
        "counts": {
            kind: sum(1 for plate in plates if plate["kind"] == kind)
            for kind in ("world", "continent", "region")
        },
        "source_bytes": source_bytes,
        # The PDF embeds the PNGs rather than re-encoding them, so the file
        # lands close to the artwork it carries.
        "estimated_bytes": int(source_bytes * 1.05) + 120_000,
        "density": {
            "minimum_dpi": min((row["dpi"] for row in density), default=0),
            "maximum_dpi": max((row["dpi"] for row in density), default=0),
            "ceiling_dpi": MAX_PAGE_DPI,
            "reduced_plates": sum(1 for row in density if row["reduced"]),
            "plates": density,
        },
        "limitations": [
            "Plates keep their saved pixels up to the PDF's 600 DPI page ceiling.",
            ("Every page is trimmed with 3 mm of parchment bleed and crop marks; "
             "colour stays sRGB, with no CMYK separation or ICC profile.")
            if bleed else
            "The document is sRGB and does not add CMYK separation, bleed, or crop marks.",
        ],
        "ready": bool(plates),
    }


def _page_inches(page: str, landscape: bool) -> Tuple[float, float]:
    short_mm, long_mm = PAGE_SIZES_MM[page]
    width, height = (long_mm, short_mm) if landscape else (short_mm, long_mm)
    return _mm_to_inch(width), _mm_to_inch(height)


def _sheet(page: str, landscape: bool, edges: str) -> Dict[str, float]:
    """Where the trimmed page sits on the sheet the PDF actually describes.

    With margins the sheet is the page. With bleed the sheet grows by
    `SLUG_MM` on every side and the page (the trim) sits in its middle.
    """
    width, height = _page_inches(page, landscape)
    slug = _mm_to_inch(SLUG_MM) if edges == "bleed" else 0.0
    return {"trim_w": width, "trim_h": height, "offset": slug,
            "sheet_w": width + 2 * slug, "sheet_h": height + 2 * slug,
            "bleed": _mm_to_inch(BLEED_MM) if edges == "bleed" else 0.0}


def _new_sheet(sheet: Dict[str, float], dpi: Optional[float] = None):
    """A figure the size of the sheet, with the print-shop furniture on it.

    Returns the figure and the rectangle of the trim in figure fractions, the
    frame every page lays itself out in.
    """
    import matplotlib.pyplot as plt
    from matplotlib.patches import Rectangle

    figure = plt.figure(figsize=(sheet["sheet_w"], sheet["sheet_h"]),
                        **({"dpi": dpi} if dpi else {}))
    sw, sh, off = sheet["sheet_w"], sheet["sheet_h"], sheet["offset"]
    trim = [off / sw, off / sh, sheet["trim_w"] / sw, sheet["trim_h"] / sh]
    if sheet["bleed"]:
        furniture = figure.add_axes([0, 0, 1, 1], zorder=-1)
        furniture.set_axis_off()
        furniture.set_xlim(0, sw)
        furniture.set_ylim(0, sh)
        bleed = sheet["bleed"]
        furniture.add_patch(Rectangle(
            (off - bleed, off - bleed), sheet["trim_w"] + 2 * bleed,
            sheet["trim_h"] + 2 * bleed, facecolor=PRINT_PAPER,
            edgecolor="none"))
        _crop_marks(furniture, sheet)
    return figure, trim


def _crop_marks(axes, sheet: Dict[str, float]) -> None:
    """Two hairlines at each trim corner, on the trim lines, outside the bleed."""
    off, bleed = sheet["offset"], sheet["bleed"]
    length = _mm_to_inch(CROP_MARK_MM)
    left, bottom = off, off
    right, top = off + sheet["trim_w"], off + sheet["trim_h"]
    for x, y, sx, sy in ((left, bottom, -1, -1), (right, bottom, 1, -1),
                         (left, top, -1, 1), (right, top, 1, 1)):
        start, end = bleed, bleed + length
        axes.plot([x + sx * start, x + sx * end], [y, y], color="black",
                  linewidth=CROP_MARK_WIDTH_PT, solid_capstyle="butt")
        axes.plot([x, x], [y + sy * start, y + sy * end], color="black",
                  linewidth=CROP_MARK_WIDTH_PT, solid_capstyle="butt")


def _print_boxes(path: str, sheets: List[Dict[str, float]]) -> None:
    """Write each page's TrimBox and BleedBox, the boxes a press reads."""
    from pypdf import PdfWriter
    from pypdf.generic import RectangleObject

    writer = PdfWriter(clone_from=path)
    if len(writer.pages) != len(sheets):
        raise ValueError("The bound pages and their sheets disagree")
    for pdf_page, sheet in zip(writer.pages, sheets):
        pt, off, bleed = 72.0, sheet["offset"], sheet["bleed"]
        trim = [off * pt, off * pt, (off + sheet["trim_w"]) * pt,
                (off + sheet["trim_h"]) * pt]
        pdf_page.trimbox = RectangleObject(trim)
        pdf_page.bleedbox = RectangleObject([
            trim[0] - bleed * pt, trim[1] - bleed * pt,
            trim[2] + bleed * pt, trim[3] + bleed * pt])
    temporary = path + ".boxes"
    with open(temporary, "wb") as handle:
        writer.write(handle)
    os.replace(temporary, path)


def _plate_placement(page: str, pixel_width: int,
                     pixel_height: int) -> Dict[str, Any]:
    """Physical size and density shared by planning and PDF rendering."""
    landscape = pixel_width >= pixel_height
    width, height = _page_inches(page, landscape)
    caption = 0.32
    margin = _mm_to_inch(MARGIN_MM)
    frame_w = width - margin * 2
    frame_h = height - margin * 2 - caption
    scale = min(frame_w / pixel_width, frame_h / pixel_height)
    drawn_w, drawn_h = pixel_width * scale, pixel_height * scale
    native_dpi = pixel_width / max(drawn_w, 1e-6)
    page_dpi = min(native_dpi, MAX_PAGE_DPI)
    return {
        "landscape": landscape,
        "page_inches": [width, height],
        "caption_inches": caption,
        "printed_inches": [drawn_w, drawn_h],
        "dpi": int(round(page_dpi)),
        "native_dpi": int(round(native_dpi)),
        "reduced": bool(native_dpi > MAX_PAGE_DPI),
    }


def _font_properties():
    """Static print faces whose embedded text remains searchable.

    The on-screen atlas uses bundled variable fonts. Matplotlib 3.11 can embed
    those in a PDF, but their variable advance widths make current PDF readers
    insert spaces inside some words (for example, ``T onoshima``). The static
    faces bundled with Matplotlib preserve exact extraction on every supported
    platform while retaining the atlas's serif print treatment.
    """
    import matplotlib
    from matplotlib import font_manager

    font_dir = os.path.join(matplotlib.get_data_path(), "fonts", "ttf")
    return {
        "display": font_manager.FontProperties(
            fname=os.path.join(font_dir, "DejaVuSerif.ttf")),
        "body": font_manager.FontProperties(
            fname=os.path.join(font_dir, "STIXGeneral.ttf")),
    }


def _text_page(pdf, page: str, draw, edges: str = DEFAULT_EDGES,
               sheets: Optional[List[Dict[str, float]]] = None) -> None:
    import matplotlib.pyplot as plt

    sheet = _sheet(page, False, edges)
    figure, trim = _new_sheet(sheet)
    try:
        axes = figure.add_axes(trim)
        axes.set_axis_off()
        axes.set_xlim(0, 1)
        axes.set_ylim(0, 1)
        axes.patch.set_alpha(0)
        draw(figure, axes, sheet["trim_w"], sheet["trim_h"])
        pdf.savefig(figure)
        if sheets is not None:
            sheets.append(sheet)
    finally:
        plt.close(figure)


def build_pdf_atlas(world_dir: str, out_path: str, *,
                    page: str = DEFAULT_PAGE, labelled: bool = True,
                    edges: str = DEFAULT_EDGES,
                    progress=None, plates_dir: Optional[str] = None,
                    facts: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Bind the rendered plates into ``out_path`` and describe the result.

    ``plates_dir`` and ``facts`` bind other plates under another title page,
    as a campaign's player copy does (world/player_atlas.py).
    """
    import matplotlib
    matplotlib.use("Agg", force=False)
    import matplotlib.pyplot as plt
    from matplotlib.backends.backend_pdf import PdfPages
    from PIL import Image

    plan = atlas_plan(world_dir, page=page, labelled=labelled, edges=edges,
                      plates_dir=plates_dir, facts=facts)
    if not plan["ready"]:
        raise FileNotFoundError(
            "This world has no illustrated plates to bind. Draw the atlas "
            "first, then export the book.")

    plates = plate_sequence(world_dir, labelled=labelled, plates_dir=plates_dir)
    facts = {**_world_facts(world_dir), **(facts or {})}
    faces = _font_properties()
    margin = _mm_to_inch(MARGIN_MM)

    # Selectable, embeddable text rather than outlines: a printer asks for the
    # fonts, and a reader expects to be able to search the contents page.
    with plt.rc_context({"pdf.fonttype": 42, "pdf.compression": 6}):
        sheets: List[Dict[str, float]] = []
        with PdfPages(out_path) as pdf:
            _title_page(pdf, page, facts, faces, plates, margin, edges, sheets)
            contents = _contents_page(pdf, page, facts, faces, plates, margin,
                                      edges, sheets)
            effective = []
            for index, plate in enumerate(plates):
                if progress is not None:
                    progress((index + 1) / (len(plates) + 2),
                             f"Binding {plate['title']}")
                effective.append(
                    _plate_page(pdf, page, plate, faces, margin, Image,
                                index + 3, edges, sheets))
            _colophon_page(pdf, page, facts, faces, plan, effective, margin,
                           edges, sheets)
            info = pdf.infodict()
            info["Title"] = f"{facts['name']} — an atlas"
            info["Author"] = "CartoVox"
            info["Subject"] = "Illustrated atlas of a simulated world"
            info["Creator"] = "CartoVox"
    if edges == "bleed":
        _print_boxes(out_path, sheets)

    result = dict(plan)
    result.update({
        "path": out_path,
        "bytes": os.path.getsize(out_path),
        "contents": contents,
        "effective_dpi": effective,
    })
    return result


def _title_page(pdf, page, facts, faces, plates, margin,
                edges=DEFAULT_EDGES, sheets=None) -> None:
    def draw(_figure, axes, width, height):
        axes.text(0.5, 0.62, facts["name"], ha="center", va="center",
                  fontproperties=faces["display"], fontsize=34, color="#241c14")
        axes.plot([0.28, 0.72], [0.565, 0.565], color="#8a7355", linewidth=0.8)
        axes.text(0.5, 0.525, "AN ATLAS", ha="center", va="center",
                  fontproperties=faces["display"], fontsize=12,
                  color="#6d5a45")
        if facts["thesis"]:
            axes.text(0.5, 0.43, facts["thesis"], ha="center", va="top",
                      fontproperties=faces["body"], fontsize=11,
                      color="#4a3f34", wrap=True,
                      linespacing=1.6)
        sheets = len(plates)
        axes.text(0.5, 0.08,
                  f"{sheets} plate{'s' if sheets != 1 else ''} · drawn by CartoVox",
                  ha="center", va="center", fontproperties=faces["body"],
                  fontsize=8.5, color="#6d5a45")

    _text_page(pdf, page, draw, edges, sheets)


def _contents_page(pdf, page, facts, faces, plates, margin,
                   edges=DEFAULT_EDGES, sheets=None) -> List[Dict[str, Any]]:
    entries = [{"title": plate["title"], "kind": plate["kind"],
                "page": index + 3} for index, plate in enumerate(plates)]

    def draw(_figure, axes, width, height):
        axes.text(0.5, 0.92, "Contents", ha="center", va="center",
                  fontproperties=faces["display"], fontsize=20,
                  color="#241c14")
        top, step = 0.84, min(0.035, 0.72 / max(len(entries), 1))
        for position, entry in enumerate(entries):
            y = top - position * step
            if y < 0.06:
                break
            label = entry["title"]
            if entry["kind"] == "world":
                label = f"{label} — the known world"
            axes.text(0.12, y, label, ha="left", va="center",
                      fontproperties=faces["body"], fontsize=10.5,
                      color="#31281f")
            axes.text(0.88, y, str(entry["page"]), ha="right", va="center",
                      fontproperties=faces["body"], fontsize=10.5,
                      color="#6d5a45")
            axes.plot([0.12, 0.88], [y - step * 0.45, y - step * 0.45],
                      color="#d9cdb8", linewidth=0.4)

    _text_page(pdf, page, draw, edges, sheets)
    return entries


def _plate_page(pdf, page, plate, faces, margin, Image, page_number,
                edges=DEFAULT_EDGES, sheets=None) -> Dict[str, Any]:
    """One plate, placed as large as the paper allows without distortion."""
    import matplotlib.pyplot as plt

    with Image.open(plate["path"]) as handle:
        handle.load()
        image = handle.convert("RGB")
    pixel_width, pixel_height = image.size
    placement = _plate_placement(page, pixel_width, pixel_height)
    width, height = placement["page_inches"]
    caption = placement["caption_inches"]
    drawn_w, drawn_h = placement["printed_inches"]
    page_dpi = placement["dpi"]

    sheet = _sheet(page, placement["landscape"], edges)
    figure, trim = _new_sheet(sheet, dpi=page_dpi)
    try:
        # Laid out in the trim exactly as the margins edition is, so a plate
        # prints at the same size and density whichever edges are chosen.
        sw, sh, off = sheet["sheet_w"], sheet["sheet_h"], sheet["offset"]
        left = (off + (width - drawn_w) / 2) / sw
        bottom = (off + (height - drawn_h + caption) / 2) / sh
        axes = figure.add_axes([left, bottom, drawn_w / sw, drawn_h / sh])
        # No smoothing: the plate is already drawn at the size it is placed at.
        axes.imshow(image, interpolation="none", resample=False)
        axes.set_axis_off()

        label = figure.add_axes(trim)
        label.set_axis_off()
        label.set_xlim(0, 1)
        label.set_ylim(0, 1)
        label.patch.set_alpha(0)
        foot = (margin * 0.45) / height
        label.text(0.5, foot + 0.018, plate["title"], ha="center", va="bottom",
                   fontproperties=faces["display"], fontsize=13,
                   color="#241c14")
        label.text(0.5, foot, str(page_number), ha="center", va="top",
                   fontproperties=faces["body"], fontsize=8, color="#8a7355")
        pdf.savefig(figure)
        if sheets is not None:
            sheets.append(sheet)
    finally:
        plt.close(figure)

    return {"file": plate["file"], "page": page_number,
            "pixels": [pixel_width, pixel_height],
            "printed_inches": [round(drawn_w, 3), round(drawn_h, 3)],
            # The density actually written, not the one the plate could have
            # supported: a page held at the ceiling prints at the ceiling.
            "dpi": placement["dpi"],
            "native_dpi": placement["native_dpi"],
            "reduced": placement["reduced"]}


def _colophon_page(pdf, page, facts, faces, plan, effective, margin,
                   edges=DEFAULT_EDGES, sheets=None) -> None:
    lowest = min((row["dpi"] for row in effective), default=0)
    width, height = plan["page_mm"]
    lines = [
        f"Simulated and drawn by CartoVox from seed {facts['seed']}"
        + (f", preset {facts['preset']}" if facts["preset"] else "") + ".",
        f"Grid {facts['grid'][0]} x {facts['grid'][1]} cells."
        if all(facts["grid"]) else "",
        f"{plan['plates']} plates bound at {plan['page'].upper()} "
        f"({width:.0f} x {height:.0f} mm).",
        f"Plates print at {lowest} dots per inch or better." if lowest else "",
        "",
        (f"Each page is trimmed to {width:.0f} x {height:.0f} mm with "
         f"{BLEED_MM:.0f} mm of bleed on every side and crop marks outside it; "
         "the file's TrimBox and BleedBox say the same. Colour is sRGB "
         "throughout: there is no CMYK separation and no ICC profile, so a "
         "press will convert it or ask for one.")
        if edges == "bleed" else
        "Colour is sRGB throughout. This file carries no CMYK separation, "
        "no ICC profile, no crop marks and no bleed; a press will ask for "
        "those and CartoVox has not produced them.",
        "",
        "Every coastline, river, desert and settlement here is a consequence "
        "of the simulation, not a decoration placed by hand.",
    ]

    def draw(_figure, axes, _width, _height):
        axes.text(0.5, 0.9, "Colophon", ha="center", va="center",
                  fontproperties=faces["display"], fontsize=18,
                  color="#241c14")
        y = 0.78
        for line in lines:
            if line:
                axes.text(0.12, y, line, ha="left", va="top",
                          fontproperties=faces["body"], fontsize=9.5,
                          color="#31281f", wrap=True)
            y -= 0.045 if line else 0.022

    _text_page(pdf, page, draw, edges, sheets)


def atlas_file_suffix(labelled: bool, edges: str = DEFAULT_EDGES) -> str:
    """What tells two bindings of the same paper apart in a file name."""
    return ("" if labelled else "-unlabelled") + ("-print" if edges == "bleed" else "")


def export_pdf_atlas(world_dir: str, *, page: str = DEFAULT_PAGE,
                     labelled: bool = True, edges: str = DEFAULT_EDGES,
                     progress=None) -> Dict[str, Any]:
    """Bind into the world's own ``exports`` folder and return the record."""
    import tempfile

    _check_edges(edges)
    directory = os.path.join(world_dir, "exports")
    os.makedirs(directory, exist_ok=True)
    target = os.path.join(directory,
                          f"atlas-{page}{atlas_file_suffix(labelled, edges)}.pdf")
    handle, temporary = tempfile.mkstemp(dir=directory, suffix=".tmp")
    os.close(handle)
    try:
        result = build_pdf_atlas(world_dir, temporary, page=page,
                                 labelled=labelled, edges=edges,
                                 progress=progress)
        os.replace(temporary, target)
        result["path"] = target
        return result
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
