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

Two kinds of colour. **Screen** (the default) is sRGB throughout, which is
what CartoVox draws in. **Print (CMYK)** separates the bound file for offset
printing on coated paper and embeds that profile as its output intent
(world/pdf_cmyk.py); it is not a certified PDF/X file, and the colophon says
so rather than implying a preflighted one.

Plate numerals, running heads and the legend
--------------------------------------------

Plates are numbered I onwards in printing order. The numeral is in each
plate's caption (``PLATE IV``) and its running head (the world's name on
the left, the section and plate on the right, set where the gazetteer's
head is set), in the contents beside the page, and it is what the gazetteer
cites. The plate gives up 7 mm at its top for the head rather than running
under it.

The legend follows the contents and is measured, not printed from a list
(world/atlas_legend.py): only the marks the bound plates draw, with their
plates, each plate's scale at the size it prints on this paper, and the
projection it was drawn in. It moves every later page by its own page count
and nothing else.

The gazetteer
-------------

A printed atlas is read from the back as often as the front: a reader with a
name in mind wants the page, not a hunt across eleven plates. So the book ends
with an index of every named place the plates letter -- settlements, realms,
continents, oceans and seas, lakes, rivers, ranges and places of power -- each
with what it is and the numerals of the plates that show it. Deserts and natural
regions have names and positions too, but no plate letters them
(``atlas._draw_labels``): listed, they sent a reader to a page that does not
name them, and at six hundred to nine hundred a world they were most of the
index.

Which plate shows a place is read from the plate's own saved window: every
entry in ``world_summary.json``'s ``atlas_plates`` records the ``region``
(``lat_min, lat_max, lon_min, lon_max``) the renderer cropped to, so the test
is a point in a box rather than a guess. A place is cited on every continental
and regional plate that holds it, and on the world plate only when no closer
plate does: the world plate holds almost everything and letters little of it,
so citing it beside a regional plate sends the reader to the page where the
name is least likely to be printed. A place on no plate at all (an ocean named
beyond the band the world plate was cropped to) is left out rather than
pointed at a page that does not show it.
"""

from __future__ import annotations

import json
import os
import re
import unicodedata
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from .atlas_legend import numeral_list, record as legend_record, roman
from .glyph_fallback import matplotlib_face_for_text
from .sheet_files import is_sheet, sheet_stem
from .windows_safe import replace_file, replacing
from .ui_text import Text

#: What the finished file weighs, measured on a 19-page A4 book of 12 plates
#: (13.3 MB of WebP: 17.6 MB in RGB, 27.2 MB in Print CMYK). A PDF holds its
#: pictures deflated, which is larger than the lossless WebP they are saved as,
#: and a fourth ink on coated paper compresses worse than three.
WEBP_IN_PDF = 1.3
CMYK_IN_PDF = 1.55
#: Type, the legend's swatches and the index.
TYPE_BYTES = 400_000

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
#: The file's colour: screen sRGB, or CMYK for coated paper (world/pdf_cmyk.py).
COLOURS = ("srgb", "cmyk")
DEFAULT_COLOUR = "srgb"

#: The running head's baseline, below the top of the trim: where the
#: gazetteer's has always stood, so every headed page in the book agrees.
RUNNING_HEAD_MM = 14.0
#: The head's rule sits this far under its baseline.
RUNNING_RULE_MM = 2.5
#: What a plate gives up at its top for the head: it starts 2.5 mm under
#: the rule rather than at the 12 mm margin.
HEAD_BAND_MM = RUNNING_HEAD_MM + RUNNING_RULE_MM + 2.5 - MARGIN_MM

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

#: Gazetteer kinds (world/gazetteer.py): what the plates letter, in the order
#: the cap gives them room. Settlements come last, and the gazetteer lists
#: capitals before towns, so a cap would cut the smallest towns first.
GAZETTEER_KINDS = ("realms", "continents", "oceans", "waters", "lakes",
                   "rivers", "ranges", "powers", "cities")

#: The most places the gazetteer lists. Settlements stop at 441 on the saved
#: worlds of 2026-10 and the lettered features add a few dozen more, so the
#: cap is a bound for a larger grid, not a cut every world takes: 2,000 is ten
#: A4 pages or twenty-one A5 ones, an index rather than a second book. What is
#: left out is said on the gazetteer's first page and in the colophon.
GAZETTEER_CAP = 2000

#: How a kind reads in an entry, where the index's own label is too long for
#: a column. Settlements read their tier, seas their own subtitle (``sea``,
#: ``gulf``).
_GAZETTEER_WORDS = {
    "realms": "realm", "continents": "continent", "oceans": "ocean",
    "lakes": "lake", "rivers": "river", "ranges": "mountains",
    "powers": "place of power",
}
_TIER_WORDS = {"Capital": "capital", "Regional centre": "city", "Town": "town"}

#: A place this close to a plate's edge, as a share of the plate's span, is
#: not on that plate: its symbol and its name would be cut by the frame.
GAZETTEER_EDGE_INSET = 0.01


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

    A region world's atlas is of its region, not of the planet it lies on:
    its sheets come from world/region_book.py, drawn or still to draw.
    """
    if plates_dir is None:
        from .region_book import author_book
        book = author_book(world_dir, labelled=labelled)
        if book is not None:
            return book.sheets()
    plates_dir = plates_dir or os.path.join(world_dir, "plates")
    # Numeric slots are stable when a canon name changes; their old filename
    # is not the title of the freshly redrawn sheet.
    from .atlas_freshness import _json
    saved_titles = _json(world_dir, 'atlas-provenance.json').get('plates') or {}
    try:
        files = sorted(os.listdir(plates_dir))
    except OSError:
        return []
    sequence = []
    for filename in files:
        if not is_sheet(filename):
            continue
        stem = sheet_stem(filename)
        is_unlabelled = stem.endswith("-unlabelled")
        if is_unlabelled == labelled:
            continue
        slug = stem[:-len("-unlabelled")] if is_unlabelled else stem
        sequence.append({
            "file": filename,
            "path": os.path.join(plates_dir, filename),
            "slug": slug,
            "title": (saved_titles.get(filename) or {}).get('title') or _title_from_slug(slug),
            "kind": _plate_kind(slug),
        })
    # World first, then continents, then regions; the filename order already
    # encodes that, and sorting on it keeps a hand-added plate in its place.
    sequence.sort(key=lambda row: row["slug"])
    # Unless the author put them in an order of their own, and titled them
    # (world/atlas_plate_edits.py).
    from . import atlas_plate_edits
    plate_edits = atlas_plate_edits.load(world_dir)
    if not atlas_plate_edits.is_empty(plate_edits):
        removed = set(plate_edits["removed"])
        sequence = [row for row in sequence if row["slug"] not in removed]
        sequence = atlas_plate_edits.ordered(sequence, plate_edits, lambda row: row["slug"])
        for row in sequence:
            row["title"] = atlas_plate_edits.title_for(plate_edits, row["slug"]) or row["title"]
            if atlas_plate_edits.is_added(row["slug"]):
                row["kind"] = "region"
    # Plates are numbered in that order, I onwards: the numeral a plate is
    # captioned with, headed with, and cited by in the contents, the legend
    # and the gazetteer.
    for number, row in enumerate(sequence, 1):
        row["number"] = number
        row["numeral"] = roman(number)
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
    from .manifest import load_world_brief
    brief = load_world_brief(world_dir) or {}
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


def _check_colour(colour: str) -> str:
    if colour not in COLOURS:
        raise ValueError("Choose screen colour (sRGB) or print colour (CMYK)")
    return colour


def atlas_plan(world_dir: str, *, page: str = DEFAULT_PAGE,
               labelled: bool = True,
               edges: str = DEFAULT_EDGES,
               colour: str = DEFAULT_COLOUR,
               plates_dir: Optional[str] = None,
               facts: Optional[Dict[str, Any]] = None,
               places: Optional[Sequence[Mapping[str, Any]]] = None,
               plate_regions: Optional[Mapping[str, Sequence[float]]] = None,
               legend: Optional[Mapping[str, Any]] = None,
               allow_older: bool = False
               ) -> Dict[str, Any]:
    """What binding this world would produce, before anyone waits for it.

    ``facts`` replaces what the title page and colophon say of the world.
    ``places`` and ``plate_regions`` replace what the gazetteer indexes and
    where each plate lies (see `_gazetteer`); an empty ``places`` binds the
    book without one. ``legend`` replaces what the legend measures (see
    `_legend`).
    """
    return _plan(world_dir, page=page, labelled=labelled, edges=edges, colour=colour,
                 plates_dir=plates_dir, facts=facts, places=places,
                 plate_regions=plate_regions, legend=legend, allow_older=allow_older)[0]


#: What a region's sheet not drawn yet is taken to weigh.
SHEET_BYTES = 5_000_000
#: The front matter before the legend: the cover and the contents.
FRONT_PAGES = 2


def _plan(world_dir: str, *, page: str, labelled: bool, edges: str,
          plates_dir: Optional[str], facts: Optional[Dict[str, Any]],
          colour: str = DEFAULT_COLOUR,
          places: Optional[Sequence[Mapping[str, Any]]],
          plate_regions: Optional[Mapping[str, Sequence[float]]],
          legend: Optional[Mapping[str, Any]] = None,
          allow_older: bool = False, source_fingerprint=None, book=None
          ) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """The plan, and the legend and gazetteer typeset for it.

    Their page counts are part of the plan, and the only way to know them is
    to set the type, so the binding reuses the setting rather than measuring
    a thousand names twice.
    """
    if page not in PAGE_SIZES_MM:
        raise ValueError(
            f"Choose a page size of {', '.join(sorted(PAGE_SIZES_MM))}")
    _check_edges(edges)
    _check_colour(colour)
    from . import pdf_cmyk
    from .region_book import author_book, contents as book_contents, freshness as book_freshness
    if book is None and plates_dir is None:
        book = author_book(world_dir, labelled=labelled)
    plates = (book.sheets() if book is not None
              else plate_sequence(world_dir, labelled=labelled, plates_dir=plates_dir))
    from .atlas_freshness import freshness, binding_fingerprint, older_facts, saved_editions
    if book is not None:
        # Its sheets are named by what they are drawn from, so one that is
        # kept is current; the rest are drawn as the book is bound.
        allow_older = False
        facts = {**book.facts(), **(facts or {})}
        places = book.places() if places is None else places
        plate_regions = book.windows()
        legend = {"skip": True}
    fresh = book_freshness(plates) if book is not None else freshness(
        world_dir, plates, labelled=labelled) if plates_dir is None else {
        "status": "external", "current": True, "not_drawn": 0, "plates": [],
        "message": "Caller-supplied plates and reference data.", "can_refresh": False}
    older = bool(allow_older and (not fresh['current'] or fresh['not_drawn']))
    if older:
        facts = older_facts(world_dir, plates)
        places, plate_regions = [], {}
        # An older image must not key or index the current world's fields.
        legend = {"inputs": None, "modes": {}}
    facts = {**_world_facts(world_dir), **(facts or {})}
    source_bytes = 0
    image_bytes = 0.0
    density = []
    printed_width: Dict[str, float] = {}
    from PIL import Image
    for plate in plates:
        try:
            plate_bytes = os.path.getsize(plate["path"])
            source_bytes += plate_bytes
            with Image.open(plate["path"]) as image:
                pixel_width, pixel_height = image.size
                image_bytes += plate_bytes * (WEBP_IN_PDF if image.format == "WEBP" else 1.0)
            plate["pixel_width"] = pixel_width
            placement = _plate_placement(
                page, pixel_width, pixel_height)
            printed_width[plate["file"]] = placement["printed_inches"][0]
            density.append({
                "file": plate["file"],
                "title": plate["title"],
                "pixels": [pixel_width, pixel_height],
                "dpi": placement["dpi"],
                "native_dpi": placement["native_dpi"],
                "reduced": placement["reduced"],
            })
        except OSError:
            if book is not None:
                source_bytes += SHEET_BYTES
                placement = _plate_placement(page, *plate["size"])
                density.append({"file": plate["file"], "title": plate["title"], "pixels": plate["size"],
                                "dpi": placement["dpi"], "native_dpi": placement["native_dpi"],
                                "reduced": placement["reduced"]})
            continue
    key = (_legend(world_dir, page, plates, plates_dir=plates_dir,
                  plate_regions=plate_regions, printed_width=printed_width,
                  legend=legend) if not older and not (legend or {}).get("skip") else
           {"facts": {"rows": [], "scales": [], "projections": [], "source": "none"},
            "layout": {"pages": []}, "seed": 0, "variants": 6, "palette": "atlas"})
    first_plate = FRONT_PAGES + 1 + len(key["layout"]["pages"])
    for plate in plates:
        plate["page"] = first_plate + plate["number"] - 1
    gazetteer = _gazetteer(world_dir, page, plates, labelled=labelled,
                           plates_dir=plates_dir, places=places,
                           plate_regions=plate_regions)
    # Cover, contents, legend, one page a plate, the gazetteer and the colophon.
    pages = (first_plate - 1 + len(plates) + len(gazetteer["pages"]) + 1
             if plates else 0)
    bleed = edges == "bleed"
    cmyk = colour == "cmyk"
    short_mm, long_mm = PAGE_SIZES_MM[page]
    plan = {
        "page": page,
        "page_mm": list(PAGE_SIZES_MM[page]),
        "edges": edges,
        "colour": colour,
        # Whether this copy carries the coated-paper profile Print (CMYK) needs.
        "cmyk_available": pdf_cmyk.available(),
        # The finished page; with bleed the file is larger than this.
        "trim_mm": [short_mm, long_mm],
        "bleed_mm": BLEED_MM if bleed else 0.0,
        "media_mm": ([round(short_mm + 2 * SLUG_MM, 1), round(long_mm + 2 * SLUG_MM, 1)]
                     if bleed else [short_mm, long_mm]),
        "labelled": labelled,
        "plates": len(plates),
        "pages": pages,
        "world": facts["name"],
        **({"region_grid": list(facts["grid"])} if book is not None else {}),
        "counts": {
            kind: sum(1 for plate in plates if plate["kind"] == kind)
            for kind in ("world", "continent", "region")
        },
        # A region world's book: how many of its sheets are of what, and how
        # many are still to be drawn before it is bound (world/region_book.py).
        "region_book": None if book is None else book_contents(plates),
        "source_bytes": source_bytes,
        "estimated_bytes": int(image_bytes * (CMYK_IN_PDF if cmyk else 1.0)) + TYPE_BYTES,
        "density": {
            "minimum_dpi": min((row["dpi"] for row in density), default=0),
            "maximum_dpi": max((row["dpi"] for row in density), default=0),
            "ceiling_dpi": MAX_PAGE_DPI,
            "reduced_plates": sum(1 for row in density if row["reduced"]),
            "plates": density,
        },
        "limitations": [
            "Plates keep their saved pixels up to the PDF's 600 DPI page ceiling.",
            ("Every page is trimmed with 3 mm of parchment bleed and crop marks."
             if bleed else "The pages have margins, with no bleed or crop marks."),
            ("Colour is separated to CMYK for coated paper (FOGRA39), with that profile "
             "embedded as the output intent; it is not a certified PDF/X file."
             if cmyk else "Colour is sRGB, with no CMYK separation or ICC profile."),
        ],
        "plate_numerals": [{"file": plate["file"], "numeral": plate["numeral"],
                            "page": plate["page"], "title": plate["title"]}
                           for plate in plates],
        "first_plate_page": first_plate if plates else None,
        "legend": legend_record(key["facts"], key["layout"], FRONT_PAGES + 1),
        "gazetteer": _gazetteer_record(gazetteer, first_plate + len(plates)),
        "available": bool(plates),
        "freshness": fresh,
        "edition": "saved_sheets" if older else "current",
        "source_fingerprint": (source_fingerprint if source_fingerprint is not None
                               else binding_fingerprint(world_dir, plates)),
        "ready": bool(plates) and (book is not None or allow_older or (fresh['current'] and not fresh['not_drawn'])),
    }
    plan["saved_editions"] = saved_editions(world_dir, plan['source_fingerprint']) if plates_dir is None else []
    if older:
        plan["limitations"].append("Older or unverified saved sheets. Current gazetteer and measured legend are omitted; their labels are not certified current.")
    return plan, {"gazetteer": gazetteer, "legend": key, "plates": plates}


def _saved_plate_modes(world_dir: str, plates: Sequence[Mapping[str, Any]],
                       plates_dir: Optional[str]) -> Dict[str, str]:
    """The drawing language each author plate was rendered in, by file.

    Read from ``atlas_plates`` (the renderer chooses it by scale); a plate
    with no saved record, or one bound from elsewhere, falls back to its kind.
    """
    saved: Dict[str, str] = {}
    if plates_dir is None:
        try:
            with open(os.path.join(world_dir, "world_summary.json"),
                      encoding="utf-8") as handle:
                summary = json.load(handle)
            saved = {str(row.get("file")): str(row.get("mode") or "")
                     for row in (summary.get("atlas_plates") or [])
                     if isinstance(row, Mapping)}
        except (OSError, ValueError):
            saved = {}
    return {plate["file"]: saved.get(plate["slug"]) or plate["kind"] for plate in plates}


def _legend(world_dir: str, page: str, plates: Sequence[Mapping[str, Any]], *,
            plates_dir: Optional[str],
            plate_regions: Optional[Mapping[str, Sequence[float]]],
            printed_width: Mapping[str, float],
            legend: Optional[Mapping[str, Any]]) -> Dict[str, Any]:
    """The legend this book would carry, measured and set for its paper.

    ``legend`` may carry ``inputs`` (the saved fields to measure, already
    filtered for a player's copy), ``modes`` (each plate's drawing language
    by file), ``fogged`` and ``player``. Without ``inputs`` the author's own
    saved fields are read; a book bound from other plates without them keys
    only its scales and projections.
    """
    from . import atlas_legend

    empty = {"facts": {"rows": [], "scales": [], "projections": [], "source": "none"},
             "layout": {"pages": []}, "seed": 0, "variants": 6, "palette": "atlas"}
    if not plates:
        return empty
    options = dict(legend or {})
    if "inputs" in options:
        inputs = options["inputs"]
    else:
        inputs = atlas_legend.legend_inputs(world_dir) if plates_dir is None else None
    regions = _plate_windows(world_dir, plates, plates_dir, plate_regions)
    modes = dict(options.get("modes") or _saved_plate_modes(world_dir, plates, plates_dir))
    keyed = [{**plate, "mode": modes.get(plate["file"]) or plate["kind"]} for plate in plates]
    try:
        from .presentation import load_presentation, with_world_meridian
        projection = with_world_meridian(world_dir, load_presentation(world_dir)["projection"])
    except (OSError, ValueError, KeyError, TypeError):
        projection = "equirectangular"
    facts = atlas_legend.measure(world_dir, keyed, regions, printed_width,
                                 inputs=inputs, projection=projection,
                                 fogged=bool(options.get("fogged")))
    layout = atlas_legend.typeset(facts, page, _font_properties(world_dir, enforce_embed=False),
                                  player=bool(options.get("player")))
    cfg = (inputs or {}).get("cfg")
    return {"facts": facts, "layout": layout,
            "seed": int(getattr(cfg, "seed", 0) or 0),
            "variants": int(getattr(cfg, "brush_variants", 6) or 6),
            "palette": str(getattr(cfg, "palette", "atlas") or "atlas")}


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
    with replacing(path) as temporary, open(temporary, "wb") as handle:
        writer.write(handle)


def _plate_placement(page: str, pixel_width: int,
                     pixel_height: int) -> Dict[str, Any]:
    """Physical size and density shared by planning and PDF rendering."""
    landscape = pixel_width >= pixel_height
    width, height = _page_inches(page, landscape)
    caption = 0.32
    margin = _mm_to_inch(MARGIN_MM)
    frame_w = width - margin * 2
    # The running head stands above the plate, so the plate starts below it.
    frame_h = height - margin * 2 - caption - _mm_to_inch(HEAD_BAND_MM)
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


def _font_properties(world_dir: Optional[str] = None, *, enforce_embed: bool = True):
    """Static print faces whose embedded text remains searchable.

    The on-screen atlas uses bundled variable fonts. Matplotlib 3.11 can embed
    those in a PDF, but their variable advance widths make current PDF readers
    insert spaces inside some words (for example, ``T onoshima``). The static
    faces bundled with Matplotlib preserve exact extraction on every supported
    platform while retaining the atlas's serif print treatment.

    When the author has chosen one of their own imported fonts for the atlas
    (``atlas_label_edits.json``), verify its OS/2 ``fsType`` allows PDF
    embedding (refusing with a plain message if not) and embed that face.
    """
    import matplotlib
    from matplotlib import font_manager

    if world_dir:
        from . import atlas_label_edits, author_fonts
        chosen = atlas_label_edits.load(world_dir).get("font") or ""
        if author_fonts.is_author_font(chosen):
            if enforce_embed:
                info = author_fonts.require_pdf_embeddable(chosen)
                path = info["path"] if info else None
            else:
                path = author_fonts.font_path(chosen)
            if path:
                prop = font_manager.FontProperties(fname=path)
                return {"display": prop, "body": prop, "italic": prop}

    font_dir = os.path.join(matplotlib.get_data_path(), "fonts", "ttf")
    return {
        "display": font_manager.FontProperties(
            fname=os.path.join(font_dir, "DejaVuSerif.ttf")),
        "body": font_manager.FontProperties(
            fname=os.path.join(font_dir, "STIXGeneral.ttf")),
        # What a gazetteer entry is, set apart from its name as an index
        # conventionally does.
        "italic": font_manager.FontProperties(
            fname=os.path.join(font_dir, "STIXGeneralItalic.ttf")),
    }


def _text_page(pdf, page: str, draw, edges: str = DEFAULT_EDGES,
               sheets: Optional[List[Dict[str, float]]] = None,
               dpi: Optional[float] = None) -> None:
    import matplotlib.pyplot as plt

    sheet = _sheet(page, False, edges)
    figure, trim = _new_sheet(sheet, dpi=dpi)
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
                    edges: str = DEFAULT_EDGES, colour: str = DEFAULT_COLOUR,
                    progress=None, plates_dir: Optional[str] = None,
                    facts: Optional[Dict[str, Any]] = None,
                    places: Optional[Sequence[Mapping[str, Any]]] = None,
                    plate_regions: Optional[Mapping[str, Sequence[float]]] = None,
                    legend: Optional[Mapping[str, Any]] = None,
                    allow_older: bool = False, stop=None, _proof=None, book=None
                    ) -> Dict[str, Any]:
    """Bind the rendered plates into ``out_path`` and describe the result.

    ``plates_dir`` and ``facts`` bind other plates under another title page,
    ``places`` and ``plate_regions`` index them and ``legend`` keys them, as
    a campaign's player copy does (world/player_atlas.py). ``book`` binds a
    region world's drawn book as it is (world/region_book.py).
    """
    import matplotlib
    matplotlib.use("Agg", force=False)
    import matplotlib.pyplot as plt
    from matplotlib.backends.backend_pdf import PdfPages
    from PIL import Image

    from .atlas_freshness import BindingProof, AtlasSourceChanged, AtlasNeedsReview, older_facts
    if plates_dir is None and _proof is None and book is None:
        progress = _draw_region_book(world_dir, labelled, progress, stop)
    def sequence():
        return (book.sheets() if book is not None
                else plate_sequence(world_dir, labelled=labelled, plates_dir=plates_dir))
    proof = _proof or BindingProof(world_dir, sequence())
    def guard():
        if stop is not None:
            stop()
        if not proof.check(sequence()):
            raise AtlasSourceChanged("The saved world or plates changed while binding. Review the new plan and retry; the previous PDF was kept.")

    guard()
    plan, typeset = _plan(world_dir, page=page, labelled=labelled,
                          edges=edges, colour=colour, plates_dir=plates_dir, facts=facts,
                          places=places, plate_regions=plate_regions,
                          legend=legend, allow_older=allow_older,
                          source_fingerprint=proof.fingerprint, book=book)
    gazetteer, key = typeset["gazetteer"], typeset["legend"]
    if plan["region_book"] is not None:
        facts = {**(facts or {}), "name": plan["world"], "grid": tuple(plan["region_grid"])}
    if not plan["available"]:
        raise FileNotFoundError(
            "This world has no illustrated plates to bind. Draw the atlas "
            "first, then export the book.")
    if not plan['ready']:
        raise AtlasNeedsReview(plan['freshness']['message'] + " Review freshness before exporting.")
    if colour == "cmyk" and not plan["cmyk_available"]:
        from .pdf_cmyk import UNAVAILABLE
        raise FileNotFoundError(UNAVAILABLE)
    guard()

    plates = typeset["plates"]
    facts = (older_facts(world_dir, plates) if plan['edition'] == 'saved_sheets'
             else {**_world_facts(world_dir), **(facts or {})})
    faces = _font_properties(world_dir, enforce_embed=True)
    margin = _mm_to_inch(MARGIN_MM)

    # Selectable, embeddable text rather than outlines: a printer asks for the
    # fonts, and a reader expects to be able to search the contents page.
    with plt.rc_context({"pdf.fonttype": 42, "pdf.compression": 6}):
        sheets: List[Dict[str, float]] = []
        with PdfPages(out_path) as pdf:
            _title_page(pdf, page, facts, faces, plates, margin, edges, sheets,
                        plan.get("gazetteer"))
            contents = _contents_page(pdf, page, facts, faces, plates, margin,
                                      edges, sheets, plan["gazetteer"],
                                      plan["legend"])
            if key["layout"]["pages"]:
                from .atlas_legend import draw_pages as draw_legend
                draw_legend(pdf, page, faces, key["layout"], FRONT_PAGES + 1,
                            facts["name"], edges, sheets, seed=key["seed"],
                            variants=key["variants"], palette=key["palette"])
            effective = []
            for index, plate in enumerate(plates):
                guard()
                if progress is not None:
                    progress((index + 1) / (len(plates) + 2),
                             Text("Binding {title}", title=plate['title']))
                effective.append(
                    _plate_page(pdf, page, plate, faces, margin, Image,
                                plate["page"], edges, sheets, world=facts["name"]))
            if gazetteer["pages"]:
                if progress is not None:
                    progress((len(plates) + 1) / (len(plates) + 2),
                             Text("Setting the gazetteer"))
                _gazetteer_pages(pdf, page, faces, gazetteer,
                                 plan["gazetteer"]["first_page"], edges, sheets)
            _colophon_page(pdf, page, facts, faces, plan, effective, margin,
                           edges, sheets)
            info = pdf.infodict()
            info["Title"] = f"{facts['name']} — an atlas"
            info["Author"] = "CartoVox"
            info["Subject"] = "Illustrated atlas of a simulated world"
            info["Creator"] = "CartoVox"
    guard()
    if edges == "bleed":
        _print_boxes(out_path, sheets)
    if colour == "cmyk":
        if progress is not None:
            progress(1.0, Text("Separating the colour for print"))
        from .pdf_cmyk import convert_pdf
        convert_pdf(out_path)

    result = dict(plan)
    result.update({
        "path": out_path,
        "bytes": os.path.getsize(out_path),
        "contents": contents,
        "effective_dpi": effective,
    })
    return result


#: The cover's ink and furniture: a double neatline, as a printed atlas has,
#: and the world plate framed beneath the world's name.
_COVER_INK = "#241c14"
_COVER_RULE = "#8a7355"
_COVER_QUIET = "#6d5a45"
#: The cover's picture is the world plate at no more than this many pixels
#: across. The plate is bound at full density on its own page; the cover only
#: needs enough for its width at print resolution, not a second full copy.
COVER_IMAGE_PX = 2000
#: The world's name starts at this size and shrinks until it fits the measure.
COVER_NAME_PT = 40.0
COVER_NAME_MIN_PT = 18.0
COVER_THESIS_PT = 11.0
COVER_THESIS_LINES = 4


def cover_plate(plates: Sequence[Mapping[str, Any]]) -> Optional[Mapping[str, Any]]:
    """The plate the cover shows: the world plate, else the first one bound."""
    return next((plate for plate in plates if plate.get("kind") == "world"),
                plates[0] if plates else None)


def _fit_size(text: str, face: str, room_pt: float, measure,
              start: float, smallest: float) -> float:
    size = start
    while size > smallest and measure(text, face, size) > room_pt:
        size -= 1.0
    return max(size, smallest)


def _wrap_words(text: str, face: str, size: float, room_pt: float, measure,
                limit: int) -> List[str]:
    """Break ``text`` to ``room_pt``; past ``limit`` lines the last ends in an ellipsis."""
    lines: List[str] = []
    line = ""
    for word in str(text or "").split():
        trial = f"{line} {word}" if line else word
        if line and measure(trial, face, size) > room_pt:
            lines.append(line)
            line = word
        else:
            line = trial
    if line:
        lines.append(line)
    if len(lines) > limit:
        lines = lines[:limit]
        last = lines[-1]
        while last and measure(last + " …", face, size) > room_pt:
            last = last.rsplit(" ", 1)[0] if " " in last else last[:-1]
        lines[-1] = last + " …"
    return lines


def _cover_image(plate: Optional[Mapping[str, Any]], Image) -> Any:
    if plate is None:
        return None
    try:
        with Image.open(plate["path"]) as source:
            image = source.convert("RGB")
    except OSError:
        return None
    if image.width > COVER_IMAGE_PX:
        image = image.resize((COVER_IMAGE_PX, max(1, round(image.height * COVER_IMAGE_PX / image.width))),
                             Image.LANCZOS)
    return image


def _title_page(pdf, page, facts, faces, plates, margin,
                edges=DEFAULT_EDGES, sheets=None, gazetteer=None) -> None:
    """The cover: the world's name, its world plate, and what the book holds.

    It is page one, in place of a bare title page, so every page number the
    contents and the gazetteer cite is the same with it as without it. With
    margins it is a parchment panel inside them, which any printer can print;
    with bleed the parchment already runs past the trim.
    """
    from PIL import Image
    from matplotlib.patches import Rectangle
    import numpy as np

    measure = _measurer(faces)
    picture = _cover_image(cover_plate(plates), Image)
    sheets_bound = len(plates)
    indexed = int((gazetteer or {}).get("entries") or 0)

    def draw(_figure, axes, width, height):
        inset = margin * (0.0 if edges == "bleed" else 1.0)
        if edges != "bleed":
            axes.add_patch(Rectangle((inset / width, inset / height),
                                     1 - 2 * inset / width, 1 - 2 * inset / height,
                                     facecolor=PRINT_PAPER, edgecolor="none", zorder=0))
        # The neatline: a heavier outer rule and a hairline inside it.
        for gap, weight in ((margin * 0.55, 1.1), (margin * 0.55 + 0.06, 0.4)):
            edge = inset + gap
            axes.add_patch(Rectangle((edge / width, edge / height),
                                     1 - 2 * edge / width, 1 - 2 * edge / height,
                                     fill=False, edgecolor=_COVER_RULE,
                                     linewidth=weight, zorder=1))
        measure_in = width - 2 * (inset + margin * 1.4)
        room_pt = measure_in * 72.0

        name_pt = _fit_size(facts["name"], "display", room_pt, measure,
                            COVER_NAME_PT, COVER_NAME_MIN_PT)
        axes.text(0.5, 0.85, facts["name"], ha="center", va="center",
                  fontproperties=faces["display"], fontsize=name_pt, color=_COVER_INK)
        # The rules either side stand clear of the words at every paper size.
        half = measure("AN ATLAS", "display", 11) / 72.0 / width / 2
        clear, rule = half + 0.25 / width, 0.85 / width
        axes.plot([0.5 - clear - rule, 0.5 - clear], [0.795, 0.795], color=_COVER_RULE, linewidth=0.8)
        axes.plot([0.5 + clear, 0.5 + clear + rule], [0.795, 0.795], color=_COVER_RULE, linewidth=0.8)
        axes.text(0.5, 0.795, "AN ATLAS", ha="center", va="center",
                  fontproperties=faces["display"], fontsize=11, color=_COVER_QUIET)

        # The plate and the thesis sit as one block, centred in the band
        # between the title and the footer. The plate brings its own frame.
        thesis = (_wrap_words(facts["thesis"], "italic", COVER_THESIS_PT, room_pt * 0.9,
                              measure, COVER_THESIS_LINES) if facts.get("thesis") else [])
        step = COVER_THESIS_PT * 1.5 / 72.0 / height
        shown_w = shown_h = 0.0
        if picture is not None:
            shown_w = measure_in
            shown_h = shown_w * picture.height / picture.width
            most = height * 0.46
            if shown_h > most:
                shown_h, shown_w = most, most * picture.width / picture.height
        gap = 0.05 if picture is not None and thesis else 0.0
        block = shown_h / height + gap + len(thesis) * step
        band_top, band_bottom = 0.75, 0.16
        top = band_top - max(0.0, (band_top - band_bottom - block) / 2)
        if picture is not None:
            x0 = (width - shown_w) / 2 / width
            bottom = top - shown_h / height
            axes.imshow(np.asarray(picture), extent=(x0, x0 + shown_w / width, bottom, top),
                        aspect="auto", interpolation="none", zorder=2)
            axes.set_xlim(0, 1)
            axes.set_ylim(0, 1)
            top = bottom - gap
        for line in thesis:
            axes.text(0.5, top, line, ha="center", va="top",
                      fontproperties=matplotlib_face_for_text(faces["italic"], line, italic=True),
                      fontsize=COVER_THESIS_PT, color="#4a3f34")
            top -= step

        holds = f"{sheets_bound} plate{'s' if sheets_bound != 1 else ''}"
        if indexed:
            holds += f" · {indexed:,} places in the gazetteer"
        axes.text(0.5, 0.115, holds, ha="center", va="center",
                  fontproperties=matplotlib_face_for_text(faces["body"], holds),
                  fontsize=9, color=_COVER_QUIET)
        axes.text(0.5, 0.085, "drawn by CartoVox", ha="center", va="center",
                  fontproperties=faces["body"], fontsize=8.5, color=_COVER_QUIET)

    _text_page(pdf, page, draw, edges, sheets)


def _contents_page(pdf, page, facts, faces, plates, margin,
                   edges=DEFAULT_EDGES, sheets=None,
                   gazetteer: Optional[Mapping[str, Any]] = None,
                   legend: Optional[Mapping[str, Any]] = None
                   ) -> List[Dict[str, Any]]:
    """The contents: the legend, each plate by its numeral, the gazetteer."""
    entries = []
    if legend and legend.get("pages"):
        entries.append({"title": "Legend", "kind": "legend", "numeral": "",
                        "page": legend["first_page"]})
    entries += [{"title": plate["title"], "kind": plate["kind"],
                 "numeral": plate.get("numeral") or roman(index + 1),
                 "page": plate.get("page") or index + FRONT_PAGES + 1}
                for index, plate in enumerate(plates)]
    if gazetteer and gazetteer.get("pages"):
        entries.append({"title": "Gazetteer", "kind": "gazetteer", "numeral": "",
                        "page": gazetteer["first_page"]})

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
            if entry["numeral"]:
                # The plate's numeral in its own column, set flush right so
                # the titles start on one line whatever the numeral's width.
                axes.text(0.17, y, entry["numeral"], ha="right", va="center",
                          fontproperties=faces["display"], fontsize=9,
                          color="#6d5a45")
            axes.text(0.19, y, label, ha="left", va="center",
                      fontproperties=matplotlib_face_for_text(faces["body"], label),
                      fontsize=10.5, color="#31281f")
            axes.text(0.88, y, str(entry["page"]), ha="right", va="center",
                      fontproperties=faces["body"], fontsize=10.5,
                      color="#6d5a45")
            axes.plot([0.12, 0.88], [y - step * 0.45, y - step * 0.45],
                      color="#d9cdb8", linewidth=0.4)

    _text_page(pdf, page, draw, edges, sheets)
    return entries


def _plate_page(pdf, page, plate, faces, margin, Image, page_number,
                edges=DEFAULT_EDGES, sheets=None, world: str = "") -> Dict[str, Any]:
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
        head = _mm_to_inch(HEAD_BAND_MM)
        left = (off + (width - drawn_w) / 2) / sw
        bottom = (off + (height - drawn_h + caption - head) / 2) / sh
        axes = figure.add_axes([left, bottom, drawn_w / sw, drawn_h / sh])
        # No smoothing: the plate is already drawn at the size it is placed at.
        axes.imshow(image, interpolation="none", resample=False)
        axes.set_axis_off()

        label = figure.add_axes(trim)
        label.set_axis_off()
        label.set_xlim(0, 1)
        label.set_ylim(0, 1)
        label.patch.set_alpha(0)
        _running_head(label, faces, width, height, margin, world,
                      f"{plate.get('section') or PLATE_SECTIONS.get(plate['kind'], 'Plates')} · "
                      f"Plate {plate['numeral']}")
        foot = (margin * 0.45) / height
        _plate_caption(label, faces, width, foot + 0.018, plate, margin)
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


#: What a plate's running head calls the part of the book it is in.
PLATE_SECTIONS = {"world": "The world", "continent": "Continents", "region": "Regions"}
CAPTION_TITLE_PT = 13.0
CAPTION_NUMERAL_PT = 9.0


def _running_head(axes, faces, width, height, side, left_text, right_text) -> None:
    """The world on the left, where the reader is on the right, ruled beneath.

    Set where the gazetteer's running head is set, so the headed pages of the
    book share one line.
    """
    y = 1.0 - _mm_to_inch(RUNNING_HEAD_MM) / height
    for x, text, ha in ((side / width, left_text, "left"),
                        (1.0 - side / width, right_text, "right")):
        axes.text(x, y, text, ha=ha, va="baseline", fontproperties=faces["display"],
                  fontsize=8.5, color=_QUIET_INK)
    rule = y - _mm_to_inch(RUNNING_RULE_MM) / height
    axes.plot([side / width, 1.0 - side / width], [rule, rule], color=_RULE,
              linewidth=0.6)


def plate_caption(plate: Mapping[str, Any]) -> Tuple[str, str]:
    """A plate's caption as printed: its numeral, then its title."""
    return f"PLATE {plate['numeral']}", str(plate["title"])


def _plate_caption(axes, faces, width, y, plate, side) -> None:
    """``PLATE IV`` in small capitals, then the title, centred as one line."""
    measure = _measurer(faces)
    numeral, title = plate_caption(plate)
    gap = 9.0
    room = (width - 2 * side) * 72.0
    numeral_w = measure(numeral, "display", CAPTION_NUMERAL_PT)
    title_pt = _fit_size(title, "display", room - numeral_w - gap, measure,
                         CAPTION_TITLE_PT, 8.0)
    title_w = measure(title, "display", title_pt)
    start = 0.5 - (numeral_w + gap + title_w) / 72.0 / width / 2
    axes.text(start, y, numeral, ha="left", va="baseline",
              fontproperties=faces["display"], fontsize=CAPTION_NUMERAL_PT,
              color=_QUIET_INK)
    axes.text(start + (numeral_w + gap) / 72.0 / width, y, title, ha="left",
              va="baseline", fontproperties=faces["display"], fontsize=title_pt,
              color="#241c14")


def colophon_lines(facts: Mapping[str, Any], plan: Mapping[str, Any],
                   effective: Sequence[Mapping[str, Any]],
                   edges: str = DEFAULT_EDGES) -> List[str]:
    """The colophon's paragraphs; an empty one is a space between them."""
    lowest = min((row["dpi"] for row in effective), default=0)
    width, height = plan["page_mm"]
    return [
        ("Older or unverified saved sheets; the current gazetteer and measured legend are omitted. "
         "Labels are not certified current." if plan.get('edition') == 'saved_sheets'
         else "An edition of the saved world, verified against its drawing inputs."),
        (f"Simulated and drawn by CartoVox from seed {facts['seed']}"
         + (f", preset {facts['preset']}" if facts["preset"] else "") + "."
        ) if facts['seed'] is not None else "Saved drawings bound by CartoVox; original seed unverified.",
        f"Grid {facts['grid'][0]} x {facts['grid'][1]} cells."
        if all(facts["grid"]) else "",
        f"{plan['plates']} plates bound at {plan['page'].upper()} "
        f"({width:.0f} x {height:.0f} mm).",
        f"Plates print at {lowest} dots per inch or better." if lowest else "",
        *_gazetteer_colophon(plan.get("gazetteer") or {}),
        "",
        (f"Each page is trimmed to {width:.0f} x {height:.0f} mm with "
         f"{BLEED_MM:.0f} mm of bleed on every side and crop marks outside it; "
         "the file's TrimBox and BleedBox say the same.")
        if edges == "bleed" else
        "The pages have margins and no bleed or crop marks; a press that "
        "prints to the edge will ask for those.",
        ("Colour is separated to CMYK for offset printing on coated paper "
         "(ISO Coated v2, FOGRA39), and that profile is embedded as the file's "
         "output intent. It is not a certified PDF/X file: transparency is "
         "left live and no preflight was run.")
        if plan.get("colour") == "cmyk" else
        ("Colour is sRGB throughout, with no CMYK separation and no ICC "
         "profile, so a press will convert it or ask for one."),
        "",
        "The coast and the heights here are the Earth's own, as measured; the "
        "settlements, roads, borders and names are the simulation's."
        if facts.get("measured") else
        "Every coastline, river, desert and settlement here is a consequence "
        "of the simulation, not a decoration placed by hand.",
    ]


def _colophon_page(pdf, page, facts, faces, plan, effective, margin,
                   edges=DEFAULT_EDGES, sheets=None) -> None:
    lines = colophon_lines(facts, plan, effective, edges)

    def draw(_figure, axes, width, height):
        axes.text(0.5, 0.9, "Colophon", ha="center", va="center",
                  fontproperties=faces["display"], fontsize=18,
                  color="#241c14")
        y = 0.78
        for row in colophon_layout(lines, faces, width, height):
            if row is None:
                y -= COLOPHON_GAP * COLOPHON_SIZE / 72.0 / height
                continue
            axes.text(COLOPHON_SIDE, y, row, ha="left", va="top",
                      fontproperties=matplotlib_face_for_text(faces["body"], row),
                      fontsize=COLOPHON_SIZE,
                      color="#31281f")
            y -= COLOPHON_LEADING * COLOPHON_SIZE / 72.0 / height

    _text_page(pdf, page, draw, edges, sheets)


#: The colophon's type and measure. Its text runs between the same side
#: margins at every paper size; matplotlib's own ``wrap`` wraps to the edge
#: of the figure, not the margin, so a long paragraph ran off an A4 page and
#: each paragraph took one fixed step down however many lines it filled.
COLOPHON_SIZE = 9.5
COLOPHON_SIDE = 0.12
COLOPHON_LEADING = 1.45
COLOPHON_GAP = 0.8


def colophon_layout(paragraphs: Sequence[str], faces: Mapping[str, Any],
                    width_in: float, height_in: float) -> List[Optional[str]]:
    """The colophon as printed lines; ``None`` is the space between paragraphs.

    Each paragraph is broken by measuring its words in the font the page
    embeds, to the width between the side margins.
    """
    measure = _measurer(faces)
    room = (1.0 - 2 * COLOPHON_SIDE) * width_in * 72.0
    rows: List[Optional[str]] = []
    for paragraph in paragraphs:
        if not paragraph:
            rows.append(None)
            continue
        line = ""
        for word in paragraph.split():
            trial = f"{line} {word}" if line else word
            if line and measure(trial, "body", COLOPHON_SIZE) > room:
                rows.append(line)
                line = word
            else:
                line = trial
        if line:
            rows.append(line)
    return rows


# --------------------------------------------------------------------------
# The gazetteer
# --------------------------------------------------------------------------

def _kind_word(kind: str, subtitle: Any) -> str:
    first = str(subtitle or "").split(" · ")[0].strip()
    if kind == "cities":
        return _TIER_WORDS.get(first, "settlement")
    if kind == "waters":
        return first.lower() or "sea"
    return _GAZETTEER_WORDS.get(kind, kind)


def gazetteer_places(world_dir: str) -> List[Dict[str, Any]]:
    """Every named place with a position, from the writer's gazetteer.

    One source for the Write tab's World panel and the printed index, so a
    renamed town is renamed in both. Returned in the cap's order: by kind as
    `GAZETTEER_KINDS` ranks them, then as the gazetteer lists them, which is
    capitals before towns.
    """
    from .gazetteer import build_gazetteer_index

    try:
        entries = build_gazetteer_index(world_dir).get("entries") or []
    except Exception:  # noqa: BLE001 - a book binds without its index rather than not at all
        return []
    rank = {kind: index for index, kind in enumerate(GAZETTEER_KINDS)}
    places = []
    for order, row in enumerate(entries):
        kind = row.get("kind")
        name = str(row.get("name") or "").strip()
        if kind not in rank or not name or row.get("lat") is None or row.get("lon") is None:
            continue
        places.append({"id": row.get("id"), "source": kind, "name": name,
                       "kind": _kind_word(kind, row.get("subtitle")),
                       "lat": float(row["lat"]), "lon": float(row["lon"]),
                       "priority": (rank[kind], order)})
    places.sort(key=lambda place: place["priority"])
    return places


def _plate_windows(world_dir: str, plates: Sequence[Mapping[str, Any]],
                   plates_dir: Optional[str],
                   plate_regions: Optional[Mapping[str, Sequence[float]]]
                   ) -> Dict[str, Tuple[float, float, float, float]]:
    """Each bound plate's saved window, by its file name.

    The author's plates are found in ``atlas_plates`` by their slug, which is
    the saved ``file`` (an unlabelled plate shares its lettered twin's
    window). Plates bound from elsewhere are renamed as they are drawn, so
    their caller says where each lies; without that they are not indexed,
    because a page reference to a guessed window is worse than none. A plate
    added by hand has no window and is never cited.
    """
    if plate_regions is None:
        if plates_dir is not None:
            return {}
        try:
            with open(os.path.join(world_dir, "world_summary.json"),
                      encoding="utf-8") as handle:
                summary = json.load(handle)
        except (OSError, ValueError):
            return {}
        saved = {str(row.get("file")): row.get("region")
                 for row in (summary.get("atlas_plates") or [])
                 if isinstance(row, Mapping)}
        plate_regions = {plate["file"]: saved.get(plate["slug"]) for plate in plates}
    windows = {}
    for plate in plates:
        region = plate_regions.get(plate["file"])
        if hasattr(region, "holds"):
            windows[plate["file"]] = region
            continue
        try:
            lat_min, lat_max, lon_min, lon_max = (float(value) for value in region)
        except (TypeError, ValueError):
            continue
        windows[plate["file"]] = (lat_min, lat_max, lon_min, lon_max)
    return windows


def place_on_plate(lat: float, lon: float, region: Sequence[float],
                   inset: float = GAZETTEER_EDGE_INSET) -> bool:
    """Whether a point lies inside a plate's window, clear of its frame.

    Windows are ``(lat_min, lat_max, lon_min, lon_max)``. A plate across the
    date line is saved with its eastern edge past 180 degrees
    (`world.atlas.plate_window`), and a window whose western edge lies east
    of its eastern one is read as crossing it too rather than as empty;
    longitude is compared round the circle, so a place at -179.5 degrees and
    a window running from 170 to 190 agree. A pole, or a window that goes all the way
    round, is not an edge the frame cuts, so it takes no inset.
    """
    if hasattr(region, "holds"):
        # A region's plate lies on the region's own plane (world/region_book.py).
        return region.holds(lat, lon)
    lat_min, lat_max, lon_min, lon_max = (float(value) for value in region)
    lat_span = lat_max - lat_min
    if lat_span <= 0:
        return False
    south = lat_min + (inset * lat_span if lat_min > -90.0 else 0.0)
    north = lat_max - (inset * lat_span if lat_max < 90.0 else 0.0)
    if not south <= float(lat) <= north:
        return False
    span = lon_max - lon_min
    if span >= 360.0 - 1e-9:
        return True
    span %= 360.0
    if span <= 0:
        return False
    offset = (float(lon) - lon_min) % 360.0
    return inset * span <= offset <= span - inset * span


#: Letters a fold cannot reach by stripping accents.
_FOLDS = str.maketrans({
    "ø": "o", "Ø": "O", "æ": "ae", "Æ": "Ae", "œ": "oe", "Œ": "Oe",
    "ß": "ss", "þ": "th", "Þ": "Th", "ð": "d", "Ð": "D", "ł": "l",
    "Ł": "L", "đ": "d", "Đ": "D", "ı": "i",
})
_LEADING_ARTICLE = re.compile(r"^(the)\s+(?=\S)", re.IGNORECASE)


def _fold(text: str) -> str:
    """The sorting form of a name: accents, case and punctuation set aside.

    ``Ærendal`` files with the As and ``Dul'Gund`` beside ``Dulgard``; a
    hyphen separates words as a space does.
    """
    text = unicodedata.normalize("NFKD", str(text).translate(_FOLDS))
    text = "".join(char for char in text if not unicodedata.combining(char))
    text = text.casefold().replace("-", " ")
    return " ".join("".join(char for char in text
                            if char.isalnum() or char.isspace()).split())


def _index_name(name: str) -> Tuple[str, str]:
    """How a name is printed in the index and how it is sorted.

    ``The Xal'Ulhu`` is printed ``Xal'Ulhu, The`` and filed under X, as a
    printed index does: a reader looks a river up by its name, not by its
    article, and the letter heading above it then agrees with what follows.
    """
    match = _LEADING_ARTICLE.match(name)
    display = f"{name[match.end():]}, {match.group(1)}" if match else name
    return display, _fold(display)


def _letter(key: str) -> str:
    first = key[:1]
    if not first:
        return "#"
    if first.isdigit():
        return "0–9"
    return first.upper()


def gazetteer_entries(places: Sequence[Mapping[str, Any]],
                      plates: Sequence[Mapping[str, Any]],
                      windows: Mapping[str, Sequence[float]],
                      cap: Optional[int] = None
                      ) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Each place with the plates that show it, in index order.

    A place is cited by the numerals of the plates that hold it, as the
    captions and the contents name them, with their pages kept beside them
    for a reader of the record: on every continental and regional plate
    holding it, and on the world plate only when none does; a place on no
    plate is left out. ``places`` arrive in the cap's order, so the cap
    keeps the first ``cap`` that are on a plate. Two rows with the same
    name, kind and plates are one place listed twice by its sources, and
    print once.
    """
    cap = max(0, int(GAZETTEER_CAP if cap is None else cap))
    numbered = [(int(plate.get("number") or index + 1),
                 int(plate.get("page") or index + FRONT_PAGES + 1), plate)
                for index, plate in enumerate(plates) if plate["file"] in windows]
    placed, unplotted = [], 0
    for place in places:
        holding = [(number, page, plate["kind"]) for number, page, plate in numbered
                   if place_on_plate(place["lat"], place["lon"], windows[plate["file"]])]
        closer = [(number, page) for number, page, kind in holding if kind not in ("world", "home")]
        cited = closer or [(number, page) for number, page, _kind in holding]
        if not cited:
            unplotted += 1
            continue
        placed.append((place, cited))
    kept, left_out = placed[:cap], placed[cap:]
    rows: Dict[Tuple[str, str, Tuple[int, ...]], Dict[str, Any]] = {}
    for place, cited in kept:
        display, key = _index_name(str(place["name"]))
        numbers = [number for number, _page in cited]
        rows.setdefault((display, str(place["kind"]), tuple(numbers)), {
            "name": display, "kind": str(place["kind"]), "plates": numbers,
            "pages": [page for _number, page in cited],
            "key": key, "letter": _letter(key), "source": place.get("source"),
        })
    entries = sorted(rows.values(),
                     key=lambda row: (row["key"], row["kind"], row["name"], row["plates"]))
    return entries, {
        "places": len(placed), "listed": len(entries), "omitted": len(left_out),
        "omitted_kinds": sorted({str(place.get("source")) for place, _pages in left_out}),
        "unplotted": unplotted, "cap": cap,
        **({"region": True} if any(plate["kind"] == "home" for plate in plates) else {}),
    }


def _gazetteer_style(page: str) -> Dict[str, float]:
    """Columns and type for one paper, every measure in inches or points.

    Two columns on A5, three on A4 and Letter, four on A3 and Tabloid: each
    column is 53-62 mm wide, room for a long name and its kind on one line,
    and the type grows on the large papers so a sheet held at arm's length
    still reads.
    """
    short_mm, long_mm = PAGE_SIZES_MM[page]
    side_mm = MARGIN_MM * 1.5
    text_mm = short_mm - 2 * side_mm
    columns = 2 if text_mm < 150 else 3 if text_mm < 220 else 4
    size = {2: 7.0, 3: 7.5, 4: 8.5}[columns]
    gutter_mm = 5.0
    return {
        "columns": columns, "size": size, "kind_size": round(size * 0.92, 2),
        "head_size": round(size * 1.6, 2), "intro_size": size + 1.0,
        "line": size * 1.32 / 72.0,
        "side": _mm_to_inch(side_mm), "gutter": _mm_to_inch(gutter_mm),
        "text_w": _mm_to_inch(text_mm),
        "col_w": _mm_to_inch((text_mm - gutter_mm * (columns - 1)) / columns),
        "width": _mm_to_inch(short_mm), "height": _mm_to_inch(long_mm),
        # Clear of the page number, which sits in the foot margin as a
        # plate's does.
        "bottom": _mm_to_inch(MARGIN_MM * 1.5),
        "running_top": _mm_to_inch(long_mm - 21.0),
        "indent": 9.0, "pages_gap": 7.0,
    }


def _measurer(faces: Mapping[str, Any]):
    """Text width in points, from the same font files the page embeds.

    `TextToPath` lays text out unhinted from the font's own advances, which
    is what the PDF backend writes, so a column measured here is the column
    printed.
    """
    from matplotlib.textpath import TextToPath

    engine = TextToPath()
    cache: Dict[Tuple[str, str, float], float] = {}
    sized: Dict[Tuple[str, float], Any] = {}

    def width(text: str, face: str, size: float) -> float:
        key = (text, face, size)
        if key not in cache:
            prop = sized.get((face, size))
            if prop is None:
                prop = sized[(face, size)] = faces[face].copy()
                prop.set_size(size)
            cache[key] = engine.get_text_width_height_descent(
                text, prop, ismath=False)[0]
        return cache[key]

    return width


def _wrap(words: Sequence[Tuple[str, str, float]], room: float, indent: float,
          measure) -> List[List[Tuple[str, str, float, float]]]:
    """Words into lines no wider than ``room`` points, continuations indented.

    Each line is a list of ``(text, face, size, x)`` runs with ``x`` in
    points from the column's edge. A single word wider than a whole line is
    shortened with an ellipsis rather than allowed into the next column.
    """
    lines: List[List[Tuple[str, str, float, float]]] = [[]]
    x = 0.0
    for text, face, size in words:
        space = measure("x x", face, size) - measure("xx", face, size)
        word = measure(text, face, size)
        if lines[-1] and x + space + word > room:
            lines.append([])
            x = indent
        start = x + space if lines[-1] else x
        while word > room - start and len(text) > 2:
            text = text[:-2] + "…"
            word = measure(text, face, size)
        lines[-1].append((text, face, size, start))
        x = start + word
    return lines


def _set_entries(entries: Sequence[Mapping[str, Any]], style: Mapping[str, float],
                 measure) -> List[Dict[str, Any]]:
    """Letter headings and entries as blocks a column can stack.

    An entry is its name, then its kind in italic, then the numerals of its
    plates set flush right on its last line. The numerals' own width is kept
    clear on every line, so a long name wraps under itself rather than
    running into them.
    """
    line = style["line"]
    size, small = style["size"], style["kind_size"]
    col_pt = style["col_w"] * 72.0
    blocks: List[Dict[str, Any]] = []
    letter = None
    for entry in entries:
        if entry["letter"] != letter:
            letter = entry["letter"]
            blocks.append({"type": "head", "letter": letter, "height": 2.1 * line})
        pages = numeral_list(entry["plates"])
        room = col_pt - measure(pages, "body", size) - style["pages_gap"]
        words = ([(word, "body", size) for word in entry["name"].split()]
                 + [(word, "italic", small) for word in entry["kind"].split()])
        lines = _wrap(words, room, style["indent"], measure)
        blocks.append({"type": "entry", "letter": letter, "lines": lines,
                       "pages": pages, "height": len(lines) * line})
    return blocks


def _fill(blocks: Sequence[Mapping[str, Any]], start: int, limit: float) -> int:
    """Where a column starting at ``start`` ends, given ``limit`` inches.

    A column always takes one block, so nothing is ever unplaceable, and
    never ends on a letter heading: the heading goes to the top of the next
    column with the entries it heads.
    """
    used, end = 0.0, start
    while end < len(blocks) and used + blocks[end]["height"] <= limit + 1e-9:
        used += blocks[end]["height"]
        end += 1
    if end == start and end < len(blocks):
        end += 1
    while end - start > 1 and blocks[end - 1]["type"] == "head":
        end -= 1
    return end


def _paginate(blocks: Sequence[Mapping[str, Any]], columns: int,
              first_height: float, height: float, line: float
              ) -> List[List[Tuple[int, int]]]:
    """Blocks into pages of columns, each column a ``(start, end)`` slice.

    Full pages fill column by column. The last page is balanced: its
    columns are set to the shortest equal height that still holds what is
    left, so the index ends level instead of in one long column and two
    short ones.
    """
    pages: List[List[Tuple[int, int]]] = []
    start = 0
    while start < len(blocks):
        room = first_height if not pages else height

        def lay(limit):
            spans, end = [], start
            for _column in range(columns):
                spans.append((end, _fill(blocks, end, limit)))
                end = spans[-1][1]
            return spans, end

        spans, end = lay(room)
        if end >= len(blocks):
            rest = sum(block["height"] for block in blocks[start:])
            limit = min(room, max(rest / columns,
                                  max(block["height"] for block in blocks[start:])))
            while limit < room:
                balanced, reached = lay(limit)
                if reached >= len(blocks):
                    spans = balanced
                    break
                limit += line / 4.0
        pages.append(spans)
        start = spans[-1][1]
    return pages


def _intro(stats: Mapping[str, Any]) -> str:
    text = ("Every named place on the plates, with what it is and the plates "
            "that show it, by the numeral each plate carries at its head and in "
            "the contents. A place is cited on the closest plates that hold it, "
            + ("and on the plate of the whole region only when no other does."
               if stats.get("region") else "and on the world plate only when no other does."))
    if stats.get("omitted"):
        text += (f" The index stops at {int(stats.get('cap') or GAZETTEER_CAP):,} places; "
                 f"{_omitted_words(stats)} are left out.")
    return text


def _omitted_words(stats: Mapping[str, Any]) -> str:
    count = int(stats.get("omitted") or 0)
    if list(stats.get("omitted_kinds") or []) == ["cities"]:
        return f"{count:,} of the smallest towns"
    return f"{count:,} lesser places, the smallest towns first"


def _typeset(entries: Sequence[Mapping[str, Any]], stats: Mapping[str, Any],
             page: str, faces: Mapping[str, Any]) -> Dict[str, Any]:
    """The whole gazetteer set in type: every page's columns and blocks.

    Pure layout, with no figure drawn, so the plan can count the pages a
    binding will print without waiting for it.
    """
    style = _gazetteer_style(page)
    measure = _measurer(faces)
    line = style["line"]
    intro_size = style["intro_size"]
    intro_words = [(word, "italic", intro_size) for word in _intro(stats).split()]
    intro = _wrap(intro_words, style["text_w"] * 72.0, 0.0, measure)
    intro_line = intro_size * 1.4 / 72.0
    # The heading sits where the contents page's does; the introduction
    # follows it and the columns start under a rule.
    heading_y = style["height"] * 0.92
    intro_top = heading_y - 0.42
    rule_y = intro_top - (len(intro) - 1) * intro_line - 0.16
    first_top = rule_y - 0.12
    later_top = style["running_top"]
    blocks = _set_entries(entries, style, measure)
    spans = _paginate(blocks, style["columns"], first_top - style["bottom"],
                      later_top - style["bottom"], line)
    pages = []
    for number, columns in enumerate(spans):
        laid = [blocks[start:end] for start, end in columns]
        letters = [block["letter"] for column in laid for block in column]
        pages.append({"columns": laid, "top": first_top if number == 0 else later_top,
                      "letters": (letters[0], letters[-1]) if letters else ("", "")})
    return {"style": style, "pages": pages, "intro": intro,
            "heading_y": heading_y, "intro_top": intro_top,
            "intro_line": intro_line, "rule_y": rule_y}


def _gazetteer(world_dir: str, page: str, plates: Sequence[Mapping[str, Any]], *,
               labelled: bool, plates_dir: Optional[str],
               places: Optional[Sequence[Mapping[str, Any]]],
               plate_regions: Optional[Mapping[str, Sequence[float]]]
               ) -> Dict[str, Any]:
    """The gazetteer this book would carry, set for its paper, or why none.

    An unlabelled book carries none: its plates letter nothing, so an index
    of names would send a reader to a page where the name is not printed.
    """
    stats = {"places": 0, "listed": 0, "omitted": 0, "omitted_kinds": [],
             "unplotted": 0, "cap": GAZETTEER_CAP}

    def none(reason: str) -> Dict[str, Any]:
        return {"pages": [], "entries": [], "stats": stats, "reason": reason}

    if not plates:
        return none("There are no plates to index.")
    if not labelled:
        return none("The plates carry no names, so there is nothing to index.")
    windows = _plate_windows(world_dir, plates, plates_dir, plate_regions)
    if not windows:
        return none("No plate records the window it was drawn from.")
    if places is None:
        places = gazetteer_places(world_dir)
    entries, stats = gazetteer_entries(places, plates, windows)
    if not entries:
        return none("No named place lies on a plate.")
    layout = _typeset(entries, stats, page, _font_properties())
    return {**layout, "entries": entries, "stats": stats, "reason": ""}


def _gazetteer_record(gazetteer: Mapping[str, Any], first_page: int) -> Dict[str, Any]:
    """What the plan says of the gazetteer: the numbers, not the type."""
    stats = gazetteer["stats"]
    count = len(gazetteer["pages"])
    return {
        "pages": count,
        "first_page": first_page if count else None,
        "entries": stats["listed"],
        "places": stats["places"],
        "cap": stats["cap"],
        "capped": bool(stats["omitted"]),
        "omitted": stats["omitted"],
        "unplotted": stats["unplotted"],
        "reason": gazetteer.get("reason") or "",
    }


def _gazetteer_colophon(record: Mapping[str, Any]) -> List[str]:
    if not record.get("pages"):
        return []
    pages = int(record["pages"])
    listed = f"{int(record['entries']):,}"
    if record.get("capped"):
        listed += f" of {int(record['places']):,}"
    return [f"The gazetteer indexes {listed} named places "
            f"on {pages} page{'s' if pages != 1 else ''}."]


_INK = "#31281f"
_QUIET_INK = "#6d5a45"
_RULE = "#d9cdb8"


def _gazetteer_pages(pdf, page: str, faces: Mapping[str, Any],
                     gazetteer: Mapping[str, Any], first_number: int,
                     edges: str = DEFAULT_EDGES, sheets=None) -> None:
    """Draw the set gazetteer, one figure a page, numbered with the book."""
    style = gazetteer["style"]
    line = style["line"]

    for index, laid in enumerate(gazetteer["pages"]):
        number = first_number + index

        def draw(_figure, axes, width, height, laid=laid, index=index, number=number):
            def put(x, y, text, face, size, color=_INK, ha="left", va="baseline"):
                axes.text(x / width, y / height, text, ha=ha, va=va,
                          fontproperties=matplotlib_face_for_text(
                              faces[face], text, italic=face == "italic"),
                          fontsize=size, color=color)

            def rule(x0, x1, y, weight=0.4):
                axes.plot([x0 / width, x1 / width], [y / height, y / height],
                          color=_RULE, linewidth=weight)

            side, text_w = style["side"], style["text_w"]
            if index == 0:
                axes.text(0.5, gazetteer["heading_y"] / height, "Gazetteer",
                          ha="center", va="center", fontproperties=faces["display"],
                          fontsize=20, color="#241c14")
                for row, runs in enumerate(gazetteer["intro"]):
                    y = gazetteer["intro_top"] - row * gazetteer["intro_line"]
                    for text, face, size, x in runs:
                        put(side + x / 72.0, y, text, face, size, _QUIET_INK)
                rule(side, side + text_w, gazetteer["rule_y"], 0.6)
            else:
                first, last = laid["letters"]
                head_y = style["height"] - _mm_to_inch(14.0)
                put(side, head_y, "Gazetteer", "display", 8.5, _QUIET_INK)
                put(side + text_w, head_y, first if first == last else f"{first}–{last}",
                    "display", 8.5, _QUIET_INK, ha="right")
                rule(side, side + text_w, head_y - _mm_to_inch(2.5), 0.6)

            for column, blocks in enumerate(laid["columns"]):
                left = side + column * (style["col_w"] + style["gutter"])
                right = left + style["col_w"]
                y = laid["top"]
                for block in blocks:
                    if block["type"] == "head":
                        base = y - 1.45 * line
                        put(left, base, block["letter"], "display",
                            style["head_size"], "#241c14")
                        rule(left, right, base - 0.32 * line)
                    else:
                        for row, runs in enumerate(block["lines"]):
                            base = y - (row + 0.8) * line
                            for text, face, size, x in runs:
                                put(left + x / 72.0, base, text, face, size,
                                    _INK if face == "body" else _QUIET_INK)
                        put(right, y - (len(block["lines"]) - 0.2) * line,
                            block["pages"], "body", style["size"], _QUIET_INK,
                            ha="right")
                    y -= block["height"]

            foot = (_mm_to_inch(MARGIN_MM) * 0.45) / height
            axes.text(0.5, foot, str(number), ha="center", va="top",
                      fontproperties=faces["body"], fontsize=8, color="#8a7355")

        _text_page(pdf, page, draw, edges, sheets)


def atlas_file_suffix(labelled: bool, edges: str = DEFAULT_EDGES,
                      colour: str = DEFAULT_COLOUR) -> str:
    """What tells two bindings of the same paper apart in a file name."""
    return (("" if labelled else "-unlabelled") + ("-print" if edges == "bleed" else "")
            + ("-cmyk" if colour == "cmyk" else ""))


def _draw_region_book(world_dir: str, labelled: bool, progress, stop):
    """Draw what a region world's book still lacks (world/region_book.py)
    before its sheets are read, and give the progress the binding goes on
    with. Every other world's plates are drawn by its own jobs."""
    from .region_book import author_book
    book = author_book(world_dir, labelled=labelled)
    if book is None or not book.missing():
        return progress

    def stopped() -> bool:
        if stop is not None:
            stop()
        return False
    said = progress or (lambda *_a: None)
    book.draw(progress=lambda fraction, message: said(0.85 * fraction, message), stop=stopped)
    return lambda fraction, message: said(0.85 + 0.15 * fraction, message)


def export_pdf_atlas(world_dir: str, *, page: str = DEFAULT_PAGE,
                     labelled: bool = True, edges: str = DEFAULT_EDGES,
                     colour: str = DEFAULT_COLOUR,
                     progress=None, allow_older: bool = False, stop=None) -> Dict[str, Any]:
    """Bind into the world's own ``exports`` folder and return the record."""
    import tempfile

    _check_edges(edges)
    _check_colour(colour)
    from .atlas_freshness import BindingProof, AtlasSourceChanged, file_hash
    progress = _draw_region_book(world_dir, labelled, progress, stop)
    proof = BindingProof(world_dir, plate_sequence(world_dir, labelled=labelled))
    directory = os.path.join(world_dir, "exports")
    os.makedirs(directory, exist_ok=True)
    target = os.path.join(directory,
                          f"atlas-{page}{atlas_file_suffix(labelled, edges, colour)}.pdf")
    handle, temporary = tempfile.mkstemp(dir=directory, suffix=".tmp")
    os.close(handle)
    try:
        result = build_pdf_atlas(world_dir, temporary, page=page,
                                 labelled=labelled, edges=edges, colour=colour,
                                 progress=progress, allow_older=allow_older, stop=stop,
                                 _proof=proof)
        if stop is not None:
            stop()
        if not proof.check(plate_sequence(world_dir, labelled=labelled)):
            raise AtlasSourceChanged("The saved world changed before publication. Retry; the previous PDF was kept.")
        from .manifest import atomic_write_json
        from datetime import datetime, timezone
        record_path = temporary + '.json'
        atomic_write_json(record_path, {"source_fingerprint": result['source_fingerprint'], "labelled": labelled,
                          "edition": result['edition'], "freshness": result['freshness'],
                          "pdf_hash": file_hash(temporary), "saved_at": datetime.now(timezone.utc).isoformat()})
        if stop is not None:
            stop()
        if not proof.check(plate_sequence(world_dir, labelled=labelled)):
            raise AtlasSourceChanged("The saved world changed before publication. Retry; the previous PDF was kept.")
        # Publish the PDF and its provenance together; roll back both if a
        # disk error interrupts the pair of renames.
        previous = []
        published = []
        try:
            for destination in (target, target + '.json'):
                if os.path.isfile(destination):
                    backup = temporary + ('.previous-pdf' if destination == target else '.previous-record')
                    replace_file(destination, backup)
                    previous.append((backup, destination))
            for source, destination in ((temporary, target), (record_path, target + '.json')):
                replace_file(source, destination)
                published.append(destination)
        except BaseException:
            for destination in published:
                if os.path.exists(destination):
                    os.unlink(destination)
            for backup, destination in previous:
                replace_file(backup, destination)
            raise
        finally:
            for backup, _ in previous:
                if os.path.exists(backup):
                    os.unlink(backup)
        result["path"] = target
        return result
    finally:
        for path in (temporary, temporary + '.json'):
            if os.path.exists(path):
                os.unlink(path)
