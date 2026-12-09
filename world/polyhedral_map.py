"""The polyhedral world map as a sheet to print, cut out and fold.

Export › Polyhedral world map… draws the whole world on the icosahedron's
twenty triangles (world/icosahedral.py) the way the role-playing games'
world maps are drawn: the land on each face, a hex grid laid over each
triangle and lined up with its edges, the climate bands named down the left
side (Arctic … Tropical … Antarctic, at the world's own tilt), the names of
realms, seas, continents, ranges and towns, and a title. Glue tabs on one
side of every cut edge turn the sheet into a globe.

The sheet is the layered vector map (world/vector_map.py) in the
icosahedron, with the polyhedral layers added: written as SVG or PDF it is
paths and live text; as PNG it is that drawing rasterised at the size asked
for. The land is either the look on screen -- relief, satellite, political,
biomes or any map drawn on request, warped onto the faces -- under the
vector layers, or the vector map's own fills.

Two turns of the solid are offered: a corner on each pole (the Traveller
sheet, the only one whose climate bands run across the page), or Fuller's
choice, the turn whose cut edges cross the least land.
"""
from __future__ import annotations

import io
import math
import os
import tempfile
from typing import Any, Dict, Mapping, Optional

import numpy as np
from PIL import Image

from . import icosahedral as ico
from . import vector_map as vm
from .windows_safe import replace_file

FORMATS = ("png", "svg", "pdf")
#: PNG widths on offer.
PNG_SIZES = {"2k": 2048, "4k": 4096, "8k": 8192}
LAND_MODES = ("picture", "bands", "biomes", "flat")
#: The look on screen is warped this wide into an SVG or a PDF.
VECTOR_PICTURE_PX = 4096
HEX_INK = "#2b2621"
BAND_INK = "#3a3530"
TAB_FILL = "#f1ece1"
#: How far a glue tab reaches beyond its edge, in face edges.
TAB_DEPTH = 0.12


def clean_options(*, fmt: Any = "png", size: Any = None, land: Any = None, hexes: Any = None,
                  hex_numbers: Any = False, bands: Any = True, names: Any = True,
                  tabs: Any = False, orientation: Any = None, folds: Any = True,
                  lang: Any = None) -> Dict[str, Any]:
    """Validated choices; raises ValueError with an author-facing reason."""
    fmt = str(fmt or "png").strip().lower()
    if fmt not in FORMATS:
        raise ValueError("The polyhedral map is written as PNG, SVG or PDF.")
    if fmt == "png":
        size = str(size or "4k").strip().lower()
        if size not in PNG_SIZES:
            raise ValueError("A polyhedral PNG is 2K, 4K or 8K pixels wide.")
    else:
        size = str(size or vm.DEFAULT_SIZE).strip().lower()
        if size not in vm.PAPER_MM:
            raise ValueError("The sheet is sized to A4, A3, A2, A1 or A0 paper, US Letter, "
                             "US Tabloid, or a 24 or 36 inch poster.")
    land = str(land or "picture").strip().lower()
    if land not in LAND_MODES:
        raise ValueError("Land is the map on screen, elevation bands, biomes or one flat colour.")
    raw = 0 if hexes in (None, "", "0", 0, "off") else hexes
    try:
        count = int(raw)
    except (TypeError, ValueError):
        raise ValueError("Hexes per face edge is a whole number.") from None
    if count and count not in ico.HEX_COUNTS:
        raise ValueError("Hexes per face edge are " + ", ".join(str(n) for n in ico.HEX_COUNTS) + ".")
    orientation = str(orientation or "pole").strip().lower()
    if orientation not in (*ico.ORIENTATIONS, "dymaxion"):
        raise ValueError("The icosahedron is turned with a corner on each pole or "
                         "so that the fewest cuts cross land.")
    return {"format": fmt, "size": size, "land": land, "hexes": count,
            "hex_numbers": _flag(hex_numbers) and bool(count), "bands": _flag(bands),
            "names": _flag(names), "tabs": _flag(tabs), "folds": _flag(folds), "lang": vm.language(lang),
            "orientation": orientation}


def _flag(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return bool(value)


def _tilt(world_dir: str) -> float:
    from .manifest import read_json
    config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    try:
        tilt = abs(float(config.get("axial_tilt_deg", 24.5))) % 180.0
    except (TypeError, ValueError):
        tilt = 24.5
    # A world turned past 90° has the same bands as one tilted the other way.
    return 180.0 - tilt if tilt > 90.0 else tilt


def warp_picture(source_path: str, solid: ico.Icosahedron, width: int) -> bytes:
    """An equirectangular sheet drawn onto the net, ``width`` pixels wide,
    transparent between the triangles."""
    from .projection import _sample_projection_row
    with Image.open(source_path) as image:
        source = np.asarray(image.convert("RGBA"), dtype=np.float32)
    width = max(16, int(width))
    height = max(2, int(round(width / solid.aspect)))
    out = np.zeros((height, width, 4), dtype=np.uint8)
    fx = (np.arange(width, dtype=np.float64) + 0.5) / width
    for row in range(height):
        lon, lat, valid = solid.inverse(fx, np.full(width, (row + 0.5) / height))
        out[row] = _sample_projection_row(source, np.radians(lon), np.radians(lat), valid)
    buffer = io.BytesIO()
    Image.fromarray(out, mode="RGBA").save(buffer, format="PNG", optimize=True)
    return buffer.getvalue()


class _Builder(vm._Builder):
    """The vector map in the icosahedron, with the polyhedral layers."""

    def __init__(self, world_dir: str, options: Mapping[str, Any], *,
                 picture: Optional[str] = None):
        self.poly = dict(options)
        land = options["land"]
        layers = ["settlements", "labels"] if options["names"] else []
        if land != "picture":
            layers += ["ocean", "sea-depths", "land", "lakes", "realm-borders", "coastline", "rivers"]
        paper = "a3" if options["format"] == "png" else options["size"]
        base = vm.clean_options(projection="icosahedron", land="bands" if land == "picture" else land,
                                layers=layers or ["ocean"], size=paper, fmt="svg", lang=options["lang"])
        if land == "picture" and not options["names"]:
            base["layers"] = []
        super().__init__(world_dir, base)
        self.picture_path = picture if land == "picture" else None
        if options["orientation"] == "fewest-cuts":
            # The world's own turn, as the World map draws it (kept beside
            # its fields and found again when the land changes).
            from .presentation import fewest_cuts_turn
            record = fewest_cuts_turn(world_dir)
            if record:
                self.solid = ico.turned(record["projection"])
            else:
                from .sea_basins import land_heights
                self.solid = ico.Icosahedron(ico.fewest_cuts_rotation(land_heights(self.source) > 0.0))
        elif options["orientation"] == "dymaxion":
            from .dymaxion import solid
            from .presentation import load_presentation
            self.projection = load_presentation(world_dir).get("dymaxion_net", "dymaxion")
            self.solid = solid(self.projection)
        else:
            self.solid = ico.Icosahedron()
        # The sheet: a title band on top, the band names down the left, the
        # equator's name on the right and room for the glue tabs all round.
        self.width = vm.PAPER_MM[paper] * vm.PT_PER_MM
        width = self.width
        pad = TAB_DEPTH + 0.01 if options["tabs"] else 0.03
        left = width * (0.10 if self.band_names else 0.03)
        right = width * (0.075 if self.band_names else 0.03)
        title = width * 0.075
        map_width = (width - left - right) / (1.0 + 2.0 * pad / (self.solid.right - self.solid.left))
        unit = map_width / (self.solid.right - self.solid.left)
        map_height = map_width / self.solid.aspect
        self.box = (left + pad * unit, title + pad * unit, map_width, map_height)
        self.height = round(title + map_height + 2.0 * pad * unit + width * 0.03, 2)
        self.width_mm = vm.PAPER_MM[paper]
        self.height_mm = self.height / vm.PT_PER_MM
        self.scale = map_width / 1130.0
        cell = map_width / self.shape[1]
        self.tolerance = float(np.clip(cell * 0.35, 0.12, 0.2 * vm.PT_PER_MM))
        self.min_area = max(0.02, (cell * 0.6) ** 2)
        self.class_min_area = max(self.min_area, 3.0 * cell ** 2)
        self.cell = cell
        self.unit = unit
        self.lens = vm.Lens(self.projection, 0.0, self.box, self.tolerance, solid=self.solid)

    @property
    def band_names(self) -> bool:
        """Bands are named down the side only when they run across the page."""
        return bool(self.poly["bands"] and self.poly["orientation"] == "pole")

    def net_to_sheet(self, xy: np.ndarray) -> np.ndarray:
        return self.lens._net_to_sheet(np.asarray(xy, dtype=np.float64).reshape(-1, 2))

    # -- the polyhedral layers -------------------------------------------

    def picture_layer(self, width_px: int) -> Optional[vm.Layer]:
        if not self.picture_path:
            return None
        left, top, width, height = self.box
        layer = vm.Layer(self.ids("Map"), "Map")
        layer.items.append(vm.Picture(self.ids("map picture"), "Map", warp_picture(
            self.picture_path, self.solid, width_px), left, top, width, height))
        return layer

    def tabs_layer(self) -> Optional[vm.Layer]:
        if not self.poly["tabs"]:
            return None
        layer = vm.Layer(self.ids("Glue tabs"), "Glue tabs")
        rings = [self.net_to_sheet(tab) for tab in ico.fold_tabs(self.solid, depth=TAB_DEPTH)]
        # The first side is the base, which stays attached to the face.
        dymaxion = self.poly["orientation"] == "dymaxion"
        outside = [ring[[1, 2, 3, 0]] for ring in rings]
        rings = [ring if vm.signed_area(ring) > 0 else ring[::-1] for ring in rings]
        layer.items.append(vm.Area(self.ids("tabs"), "Glue tabs", rings, TAB_FILL,
                                   stroke=None if dymaxion else vm.INK, stroke_width=self.width_of(0.4)))
        if dymaxion:
            layer.items.append(vm.Lines(self.ids("tab edges"), "Glue tabs", outside, vm.INK, self.width_of(0.7)))
        return layer

    def hex_layer(self) -> Optional[vm.Layer]:
        count = self.poly["hexes"]
        if not count:
            return None
        layer = vm.Layer(self.ids("Hex grid"), "Hex grid")
        segments = ico.hex_segments(self.solid, count)
        lines = [self.net_to_sheet(segment) for segment in segments]
        layer.items.append(vm.Lines(self.ids("hexes"), f"{count} hexes to a face edge", lines,
                                    HEX_INK, self.width_of(0.3 if count <= 10 else 0.22),
                                    opacity=0.32, cap="butt"))
        if self.poly["hex_numbers"]:
            numbers = vm.Layer(self.ids("Hex numbers"), "Hex numbers")
            step = self.unit / count
            size = round(max(1.2, step * 0.2), 2)
            for face in self.solid.faces:
                centre = face.net.mean(axis=0)
                cx, cy = self.net_to_sheet(centre)[0]
                numbers.items.append(vm.Label(self.ids(f"face {face.index + 1}"), str(face.index + 1),
                                              cx, cy + size * 1.2, round(size * 2.6, 2), vm.INK,
                                              anchor="middle", bold=True))
                for row, col, x, y in ico.hex_centres(face, count, inside_only=True):
                    if math.hypot(x - centre[0], y - centre[1]) < 0.75 / count:
                        continue
                    sx, sy = self.net_to_sheet(np.array([x, y]))[0]
                    numbers.items.append(vm.Label(
                        self.ids(f"hex {face.index + 1}-{row:02d}{col:02d}"), f"{row:02d}{col:02d}",
                        sx, sy - step * 0.18, size, vm.INK, anchor="middle"))
            layer.sublayers.append(numbers)
        return layer

    def bands_layer(self) -> Optional[vm.Layer]:
        if not self.poly["bands"]:
            return None
        layer = vm.Layer(self.ids("Climate bands"), "Climate bands")
        bands = ico.latitude_bands(_tilt(self.world_dir))
        edges = sorted({round(south, 6) for _name, south, _north in bands} - {-90.0})
        lons = np.linspace(-180.0, 180.0, 721)
        lines = [np.column_stack([lons, np.full_like(lons, lat)]) for lat in edges]
        sheet = self.lens.lines(lines)
        if sheet:
            layer.items.append(vm.Lines(self.ids("band edges"), "Band edges", sheet, BAND_INK,
                                        self.width_of(0.45), opacity=0.55, dash=(4.0, 3.0),
                                        exact_dash=True, cap="butt"))
        if not self.band_names:
            return layer
        names = vm.Layer(self.ids("Band names"), "Band names")
        size = self.size(6.2)
        # Clear of the glue tabs on the outer edges when there are any.
        gap = self.unit * (0.08 + (TAB_DEPTH if self.poly["tabs"] else 0.0))
        for name, south, north in bands:
            middle = (south + north) / 2.0
            x, y, _faces = self.solid.forward_net(lons, np.full_like(lons, middle))
            first = int(np.argmin(x))
            low, _high = ico.net_bounds_at(float(y[first]))
            sx, sy = self.net_to_sheet(np.array([low, y[first]]))[0]
            names.items.append(vm.Label(self.ids(f"band {name} {middle:.0f}"), name.upper(),
                                        sx - gap, sy + size * 0.35, size, vm.INK, anchor="end",
                                        bold=True, spacing=round(size * 0.08, 2)))
        x, y, _faces = self.solid.forward_net(lons, np.zeros_like(lons))
        last = int(np.argmax(x))
        _low, high = ico.net_bounds_at(float(y[last]))
        sx, sy = self.net_to_sheet(np.array([high, y[last]]))[0]
        names.items.append(vm.Label(self.ids("band Equator"), "EQUATOR", sx + gap, sy + size * 0.35,
                                    size, vm.INK, anchor="start", bold=True,
                                    spacing=round(size * 0.08, 2)))
        layer.sublayers.append(names)
        return layer

    def faces_layer(self) -> vm.Layer:
        layer = vm.Layer(self.ids("Faces"), "Faces")
        edges = []
        folds = []
        for row in self.solid.edges():
            for side, (_, p, q) in enumerate(row["sides"][:1 if row["joined"] else 2]):
                line = self.net_to_sheet(np.array([p, q]))
                tab_base = self.poly["tabs"] and side == 0
                if self.poly["orientation"] == "dymaxion" and (row["joined"] or tab_base):
                    if self.poly["folds"]:
                        folds.append(line)
                else:
                    edges.append(line)
        layer.items.append(vm.Lines(self.ids("face edges"), "Face edges", edges, vm.INK,
                                    self.width_of(0.7)))
        if folds:
            layer.items.append(vm.Lines(self.ids("fold lines"), self.t("Fold lines"), folds, vm.INK,
                                        self.width_of(0.5), dash=(3.0, 2.0), exact_dash=True))
        return layer

    def continent_labels(self, target: vm.Layer) -> None:
        from .gazetteer import _parse_coord
        continents = self.names.get("continents") or {}
        for index, row in enumerate(self.source.summary.get("landmasses") or [], 1):
            name = str(continents.get(f"L{index}") or "").strip()
            if not name or not isinstance(row, Mapping):
                continue
            lat, lon = _parse_coord(row.get("centroid"))
            if lat is None or lon is None:
                continue
            x, y = self.lens.point(lon, lat)
            size = self.name_size(10.0)
            text = name.upper()
            spacing = round(size * 0.22, 2)
            if self._centred(text, x, y, size, spacing=spacing, caps=True):
                target.items.append(vm.Label(self.ids(f"continent name {name}"), text, x, y + size * 0.3,
                                             size, "#4a3b2c", anchor="middle", bold=True,
                                             spacing=spacing))

    def title(self) -> vm.Layer:
        world = str(self.names.get("world") or "").strip() or "Untitled world"
        layer = vm.Layer(self.ids("Title"), "Title")
        middle = self.width / 2.0
        size = self.size(20.0)
        if self.poly["orientation"] == "dymaxion":
            size = min(size, .94 * self.width / max(1, vm._measured_width(world, bold=True)))
        layer.items.append(vm.Label(self.ids("title"), world, middle, self.width * 0.042, size,
                                    vm.INK, anchor="middle", bold=True, italic=True))
        layer.items.append(vm.Label(self.ids("subtitle"), self.t("Dymaxion (Fuller)") if self.poly["orientation"] == "dymaxion" else "Polyhedral world map", middle,
                                    self.width * 0.042 + size * 0.95, self.size(8.0), vm.INK,
                                    anchor="middle", italic=True, spacing=round(self.size(8.0) * 0.1, 2)))
        return layer

    def build_sheet(self, width_px: int) -> vm.VectorMap:
        document = self.build()
        # The vector map names the world at the top; the sheet has its own title.
        for layer in document.layers:
            if layer.label == "Labels":
                layer.sublayers = [sub for sub in layer.sublayers if sub.label != "World name"]
                if self.poly["names"]:
                    continents = vm.Layer(self.ids("Continent-names"), "Continent names")
                    self.continent_labels(continents)
                    self.style_names(continents)
                    layer.sublayers.insert(0, continents)
        under = [layer for layer in (self.tabs_layer(), self.picture_layer(width_px)) if layer]
        over = [layer for layer in (self.bands_layer(), self.hex_layer()) if layer]
        labels = [layer for layer in document.layers if layer.label == "Labels"]
        rest = [layer for layer in document.layers if layer.label != "Labels"]
        document.layers = under + rest + over + [self.faces_layer()] + labels + [self.title()]
        document.layers = [layer for layer in document.layers if not layer.empty()]
        document.width_pt = round(self.width, 2)
        document.height_pt = round(self.height, 2)
        document.width_mm = round(self.width_mm, 2)
        document.height_mm = round(self.height_mm, 2)
        world = str(self.names.get("world") or "").strip() or "Untitled world"
        if self.poly["orientation"] == "dymaxion":
            document.title = f"{world} — {self.t('Dymaxion (Fuller)')}"
            document.description = self.t("Twenty equal-area faces with editable seams.")
            return document
        turn = ("with a corner on each pole" if self.poly["orientation"] == "pole"
                else "turned so its cut edges cross as little land as possible")
        hexes = (f", {self.poly['hexes']} hexes to a face edge" if self.poly["hexes"] else "")
        document.title = f"{world} — polyhedral world map"
        document.description = (
            f"{world}, drawn by CartoVox on the twenty faces of an icosahedron {turn}{hexes}. "
            "Each face is Snyder's equal-area polyhedral projection, so areas are true. "
            + ("Cut round the outline, fold every edge and glue the tabs under the faces they "
               "meet to make a globe. " if self.poly["tabs"] else "")
            + "One drawing unit is one point (1/72 inch).")
        return document


def build_polyhedral_map(world_dir: str, *, picture: Optional[str] = None,
                         **options: Any) -> vm.VectorMap:
    cleaned = clean_options(**options)
    width_px = (PNG_SIZES[cleaned["size"]] if cleaned["format"] == "png" else VECTOR_PICTURE_PX)
    builder = _Builder(world_dir, cleaned, picture=picture)
    box_px = int(round(width_px * builder.box[2] / builder.width))
    return builder.build_sheet(box_px)


def export_polyhedral_map(world_dir: str, *, picture: Optional[str] = None,
                          **options: Any) -> Dict[str, Any]:
    """Write the sheet under ``exports/`` and say what it is."""
    cleaned = clean_options(**options)
    if cleaned["land"] == "picture" and not picture:
        raise ValueError("Choose a map look to draw on the faces, or draw the land as vector fills.")
    document = build_polyhedral_map(world_dir, picture=picture, **options)
    fmt = cleaned["format"]
    if fmt == "svg":
        payload = vm.to_svg(document).encode("utf-8")
    elif fmt == "pdf":
        payload = vm.to_pdf(document)
    else:
        payload = vm.to_png(document, PNG_SIZES[cleaned["size"]])
    directory = os.path.join(world_dir, "exports")
    os.makedirs(directory, exist_ok=True)
    target = os.path.join(directory, f"polyhedral_map.{fmt}")
    handle, temporary = tempfile.mkstemp(dir=directory, suffix=".tmp")
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(payload)
        replace_file(temporary, target)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    types = {"svg": "image/svg+xml", "pdf": "application/pdf", "png": "image/png"}
    return {"path": target, "format": fmt, "bytes": len(payload), "content_type": types[fmt],
            "orientation": cleaned["orientation"], "hexes": cleaned["hexes"]}
