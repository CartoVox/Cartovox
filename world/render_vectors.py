"""The sheet's geography as editable vectors, beside its raster layers.

A Render Studio bundle has always carried its stamps, captions, labels and
lighting as SVG, and its terrain and water only as pixels, so a sheet taken
into a vector editor for finishing had a coastline nobody could restyle.
``geography.svg`` holds the lines the chosen layers draw -- the coastline,
lakes, rivers, realm borders, elevation contours and graticule -- in the
sheet's own pixel space, one group per layer, in the layers' own order.

They are the same lines the raster draws: the same cached polylines in
source-cell units, mapped to the sheet by the same factors, split at the
date line the same way, so a vector laid over the PNG sits on it.
"""

from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional, Sequence
import xml.etree.ElementTree as ET

import numpy as np

#: Layers this file can carry, in the order the sheet composites them.
VECTOR_LAYERS = ("lakes", "contours", "coastline", "rivers", "borders", "graticule")
BORDER_INK = (168, 74, 62, 220)
SALT_PAN = (226, 222, 208)
SVG = "http://www.w3.org/2000/svg"


def _hex(colour: Sequence[int]) -> str:
    return "#{:02x}{:02x}{:02x}".format(*[int(value) for value in colour[:3]])


def _paths(polylines: Iterable[np.ndarray], plan_data: Dict[str, Any], *,
           closed: bool = False, centres: bool = True) -> List[str]:
    """SVG path data for polylines in cell units, in sheet pixels.

    Most lines here are traced on the grid's own lattice, a cell's centre at
    whole numbers; the PNG fills under it sample cell ``i`` across
    ``[i, i + 1)``, so the points move half a cell to land on them. Lines
    measured on the fills' own lattice (``centres=False``: the water lines
    and shore hatching) stay where they are.
    """
    from .render_studio import CELL_CENTRE, sheet_factors
    fx, fy, x0, y0 = sheet_factors(plan_data)
    if centres:
        x0, y0 = x0 - CELL_CENTRE, y0 - CELL_CENTRE
    width = plan_data["resolution"]["width"]
    height = plan_data["resolution"]["height"]
    out = []
    for points in polylines:
        points = np.asarray(points, dtype=np.float64)
        if len(points) < 2:
            continue
        xs = (points[:, 0] - x0) * fx
        ys = (points[:, 1] - y0) * fy
        # The antimeridian is a jump across half the sheet, not a segment.
        breaks = np.nonzero(np.abs(np.diff(xs)) > width * 0.5)[0]
        for piece in np.split(np.column_stack([xs, ys]), breaks + 1):
            if len(piece) < 2:
                continue
            # A window keeps only what reaches its sheet.
            if (piece[:, 0].max() < 0 or piece[:, 0].min() > width
                    or piece[:, 1].max() < 0 or piece[:, 1].min() > height):
                continue
            body = " ".join(f'{"M" if k == 0 else "L"}{x:.1f} {y:.1f}'
                            for k, (x, y) in enumerate(piece))
            shut = closed and len(breaks) == 0 and np.allclose(points[0], points[-1])
            out.append(body + (" Z" if shut else ""))
    return out


def _group(root: ET.Element, layer: str, label: str, style: Dict[str, str],
           paths: List[str]) -> None:
    if not paths:
        return
    group = ET.SubElement(root, "g", {"id": layer, "data-layer": layer, **style})
    ET.SubElement(group, "title").text = label
    for d in paths:
        ET.SubElement(group, "path", {"d": d})


def geography_svg(source: Any, plan_data: Dict[str, Any], layer_ids: Sequence[str],
                  cache: Dict[str, Any]) -> Optional[str]:
    """The document, or None when the sheet shows none of these layers."""
    from . import cartography
    from .render_studio import (INK, coast_polylines, contour_polylines,
                                river_buckets, sheet_factors, stroke_weight, water_inks)
    chosen = [layer for layer in layer_ids if layer in VECTOR_LAYERS]
    if not chosen or plan_data.get("coordinates", {}).get("space") == "local":
        return None
    width = plan_data["resolution"]["width"]
    height = plan_data["resolution"]["height"]
    weight = stroke_weight(width)
    inks = water_inks(plan_data.get("map_style"), plan_data)
    ET.register_namespace("", SVG)
    root = ET.Element("svg", {"xmlns": SVG, "width": str(width), "height": str(height),
                              "viewBox": f"0 0 {width} {height}"})
    ET.SubElement(root, "title").text = "Geography as vectors"
    ET.SubElement(root, "desc").text = (
        "The lines these layers draw on the PNGs, in the sheet's pixel space. "
        "Equirectangular; see the render manifest for the window in degrees.")

    def width_of(layer: str, factor: float) -> str:
        return f"{weight * factor * cartography.style(plan_data, layer).get('width', 1):.2f}"

    for layer in chosen:
        if layer == "lakes":
            water = np.asarray(source.lake, dtype=bool)
            pans = np.asarray(source.salt_pan, dtype=bool) & ~water
            _group(root, "lakes", "Lakes", {"fill": _hex(inks["lake"]), "fill-rule": "evenodd",
                                            "stroke": "none"},
                   _paths(contour_polylines(water.astype(float), 0.5), plan_data, closed=True)
                   if water.any() else [])
            _group(root, "salt-pans", "Salt pans", {"fill": _hex(SALT_PAN), "fill-rule": "evenodd",
                                                    "stroke": "none"},
                   _paths(contour_polylines(pans.astype(float), 0.5), plan_data, closed=True)
                   if pans.any() else [])
        elif layer == "coastline":
            colour = INK if plan_data["base"] != "mono" else (0, 0, 0)
            _group(root, "coastline", "Coastline",
                   {"fill": "none", "stroke": _hex(colour), "stroke-width": width_of("coastline", 1.4),
                    "stroke-linejoin": "round", "stroke-linecap": "round"},
                   _paths(coast_polylines(source, cache, plan_data), plan_data))
            _coast_look(root, source, plan_data, cache, colour, float(width_of("coastline", 1.4)))
        elif layer == "contours":
            lines = cartography.contour_lines(source, plan_data["appearance"]["contour_interval"], cache)
            ink = cartography.CONTOUR_INK
            _group(root, "contours", "Elevation contours",
                   {"fill": "none", "stroke": _hex(ink), "stroke-opacity": f"{ink[3] / 255:.3f}",
                    "stroke-width": width_of("contours", 1.0)},
                   _paths(lines, plan_data))
        elif layer == "borders":
            _borders(root, source, plan_data, cache, float(width_of("borders", 1.2)))
        elif layer == "rivers":
            buckets = river_buckets(source, plan_data, cache)
            if not buckets:
                continue
            group = ET.SubElement(root, "g", {"id": "rivers", "data-layer": "rivers", "fill": "none",
                                              "stroke-linecap": "round", "stroke-linejoin": "round"})
            ET.SubElement(group, "title").text = "Rivers"
            casing = max(1, int(round(weight)))
            for part, ink, extra, opacity in (("casing", inks["river_casing"], casing, 190 / 255),
                                              ("channel", inks["river"], 0, 1.0)):
                for stroke in sorted(buckets):
                    paths = _paths(buckets[stroke], plan_data)
                    if not paths:
                        continue
                    run = ET.SubElement(group, "g", {"data-part": part, "stroke": _hex(ink),
                                                     "stroke-opacity": f"{opacity:.3f}",
                                                     "stroke-width": f"{stroke + extra:.2f}"})
                    for d in paths:
                        ET.SubElement(run, "path", {"d": d})
        elif layer == "graticule":
            step = float(plan_data.get("appearance", {}).get("graticule_step", 30))
            fx, fy, x0, y0 = sheet_factors(plan_data)
            lines = []
            longitude = -180.0
            while longitude <= 180.0 + 1e-6:
                x = ((longitude + 180.0) / 360.0 * source.columns - x0) * fx
                if 0 <= x <= width:
                    lines.append(f"M{x:.1f} 0 L{x:.1f} {height}")
                longitude += step
            latitude = -90.0
            while latitude <= 90.0 + 1e-6:
                y = ((90.0 - latitude) / 180.0 * source.rows - y0) * fy
                if 0 <= y <= height:
                    lines.append(f"M0 {y:.1f} L{width} {y:.1f}")
                latitude += step
            _group(root, "graticule", "Graticule",
                   {"fill": "none", "stroke": _hex(INK), "stroke-opacity": f"{70 / 255:.3f}",
                    "stroke-width": width_of("graticule", 1.0)}, lines)
    if len(root) <= 2:
        return None
    return ET.tostring(root, encoding="unicode")


def _coast_look(root: ET.Element, source: Any, plan_data: Dict[str, Any], cache: Dict[str, Any],
                colour: Sequence[int], stroke: float) -> None:
    """The coastline's water lines or hatched shore, beside its line."""
    from . import cartography
    from .render_studio import HATCH_OPACITY, shore_hatching, water_lines
    look = cartography.line_style(plan_data, "coastline", "coast_style")
    if look == "water_lines":
        group = ET.SubElement(root, "g", {"id": "water-lines", "data-layer": "coastline",
                                          "fill": "none", "stroke": _hex(colour),
                                          "stroke-width": f"{max(1.0, stroke * 0.7):.2f}",
                                          "stroke-linejoin": "round"})
        ET.SubElement(group, "title").text = "Water lines"
        for opacity, lines in water_lines(source, plan_data, cache):
            run = ET.SubElement(group, "g", {"stroke-opacity": f"{opacity:.3f}"})
            for d in _paths(lines, plan_data, centres=False):
                ET.SubElement(run, "path", {"d": d})
    elif look == "hatched":
        _group(root, "shore-hatching", "Hatched shore",
               {"data-layer": "coastline", "fill": "none", "stroke": _hex(colour),
                "stroke-opacity": f"{HATCH_OPACITY:.3f}",
                "stroke-width": f"{max(1.0, stroke * 0.5):.2f}"},
               _paths(shore_hatching(source, plan_data, cache), plan_data, centres=False))


def _borders(root: ET.Element, source: Any, plan_data: Dict[str, Any], cache: Dict[str, Any],
             stroke: float) -> None:
    """Realm borders in their chosen line, over their realms' tint bands."""
    from . import cartography
    from .render_studio import (BORDER_DASHES, BORDER_DOT_GAP, _realm_tint, border_polylines,
                                contour_polylines, frontier_polylines, offset_polylines,
                                realm_border_polylines, sheet_factors, stroke_weight)
    dash = cartography.line_style(plan_data, "borders", "dash")
    tint = float(cartography.line_style(plan_data, "borders", "tint"))
    colour = cartography.color(plan_data, "borders", BORDER_INK)
    if not tint and dash == "solid":
        colour = BORDER_INK
    if tint:
        # Each realm's band is its frontier stroked wide and clipped to the
        # realm itself, so only the inner half shows, as on the PNG.
        band = stroke_weight(plan_data["resolution"]["width"]) * 10.0 * tint
        opacity = float(cartography.line_style(plan_data, "borders", "tint_opacity"))
        realm = np.asarray(source.realm, dtype=np.int64)
        from .sea_basins import land_heights
        land = land_heights(source) > 0.0
        lines_of: Dict[int, List[np.ndarray]] = {}
        for identifier, line in realm_border_polylines(source, cache):
            lines_of.setdefault(identifier, []).append(line)
        bands = ET.SubElement(root, "g", {"id": "border-tint", "data-layer": "borders", "fill": "none",
                                          "stroke-linejoin": "round", "stroke-linecap": "round"})
        ET.SubElement(bands, "title").text = "Realm border tint"
        definitions = ET.SubElement(bands, "defs")
        for identifier, lines in lines_of.items():
            outline = _paths(contour_polylines(((realm == identifier) & land).astype(float), 0.5),
                             plan_data, closed=True)
            if not outline:
                continue
            clip = ET.SubElement(definitions, "clipPath", {"id": f"realm-{identifier}"})
            ET.SubElement(clip, "path", {"d": " ".join(outline), "clip-rule": "evenodd"})
            run = ET.SubElement(bands, "g", {"clip-path": f"url(#realm-{identifier})",
                                             "stroke": _hex(_realm_tint(identifier))})
            paths = _paths(lines, plan_data)
            for share in (1.0, 0.62, 0.3):
                width = ET.SubElement(run, "g", {"stroke-width": f"{band * 2 * share:.2f}",
                                                 "stroke-opacity": f"{opacity / 3:.3f}"})
                for d in paths:
                    ET.SubElement(width, "path", {"d": d})
    style = {"fill": "none", "stroke": _hex(colour), "stroke-opacity": f"{colour[3] / 255:.3f}",
             "stroke-width": f"{stroke:.2f}", "stroke-linejoin": "round"}
    if dash == "solid":
        lines = border_polylines(source, cache)
    else:
        lines = frontier_polylines(source, cache)
    if dash in BORDER_DASHES:
        style["stroke-dasharray"] = " ".join(f"{max(1.0, stroke * part):.2f}" for part in BORDER_DASHES[dash])
    elif dash == "dotted":
        style.update({"stroke-dasharray": f"0 {max(3.0, stroke * BORDER_DOT_GAP):.2f}",
                      "stroke-linecap": "round", "stroke-width": f"{max(1.8, stroke * 1.2):.2f}"})
    elif dash == "double":
        fx, fy, _, _ = sheet_factors(plan_data)
        gap = max(1.5, stroke * 1.1)
        lines = offset_polylines(lines, gap, fx, fy) + offset_polylines(lines, -gap, fx, fy)
        style["stroke-width"] = f"{max(1.0, stroke * 0.6):.2f}"
    _group(root, "borders", "Realm borders", style, _paths(lines, plan_data))
