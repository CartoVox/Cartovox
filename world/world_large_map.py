"""The whole world as a large map (Export › Large map… on the World map).

world/large_maps.py exports a continent or a region on its own equal-area
frame. This is its third subject: the whole world, on a sheet in one of the
World map's projections -- the stretched grid, Equal Earth, Robinson,
Mollweide, Mercator, the two hemispheres, the butterflies or the polyhedral
icosahedron, pole up or turned for the fewest cuts -- drawn by the same
banded, tile-by-tile writer at up to 16,384 pixels.

* **The raster, pixel by pixel.** Each export pixel's centre goes back
  through the projection to a longitude and latitude, and the world's saved
  fields are sampled there (bilinear for measures, the nearest cell for
  classes; across the date line too), then coloured as a continent map's
  view is (world/continent_views.py ``colour``). Pixels off the world are
  paper. Only a tile's pixels are ever worked on at once.
* **The vectors on the sheet.** The coast (the zero of the signed height,
  traced on the world's grid), the rivers and the realm borders are lines
  in degrees, cut where the projection is cut (world/vector_map.py ``Lens``:
  the date line, the hemispheres, the icosahedron's faces) and broken
  wherever a line would jump across the sheet (the butterflies' wings).
* **The sheet as a frame.** :class:`SheetFrame` stands where a continent's
  frame stands, so the layout, the estimate, the bands and the writers are
  the continent's own. A sheet unit is one world cell along the equator.

A flat world (docs/design/flat-worlds.md section 15) has no projection to
choose: its whole world is the plain sheet in km, its frame degrees linear
(the stretched grid's arithmetic at the sheet's own shape and cell), with a
km grid in place of the graticule and the continent's scale bars.

Symbols and roads are a continent's and a region's; the whole world offers
its coast, rivers, borders, its geographic names (world/world_labels.py, as
the World map letters them, set again through the projection), the author's
story pins with their icons, a graticule and its title.
"""
from __future__ import annotations

import math
import os
from functools import cached_property
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from . import continent_views as cv

#: What the whole world can draw over its raster.
WORLD_LAYERS = ("coast", "rivers", "borders", "labels", "pins", "graticule", "furniture")
#: Fields derived from the saved ones (the continent's own rules).
DERIVED = ("_signed", "_shade", "_koppen", "_natural", "_vegetation", "_sea_floor")
#: Paper round the world on the shaped sheets.
PAPER_RGB = np.array((246, 242, 232), dtype=np.float32)
#: A line that moves this share of the sheet's width between two points is
#: cut there: it crossed a seam of the projection.
JUMP_SHARE = 0.03


def projections() -> List[Dict[str, str]]:
    """The World map's projections, as the dialog offers them."""
    from .presentation import PROJECTIONS
    return [{"id": key, "label": spec["short"]} for key, spec in PROJECTIONS.items()]


def clean_projection(value: Any) -> str:
    """A projection the whole world can be drawn in, or a LargeMapError."""
    from .large_maps import LargeMapError
    from .presentation import PROJECTIONS, normalise_projection
    raw = str(value or "equirectangular").strip().lower().replace("_", "-")
    if raw not in PROJECTIONS and normalise_projection(raw) != raw:
        raise LargeMapError("The whole world is drawn in one of the World map's projections")
    return normalise_projection(raw)


class SheetFrame:
    """A whole-world sheet, read as large_maps reads a frame: ``w`` by ``h``
    sheet cells of ``cell_km``, plane km x to the east and y up from the
    bottom-left corner."""

    wraps = False
    lat0 = 0.0
    lon0 = 0.0

    def __init__(self, projection: str, columns: int, radius_km: float, sheet=None):
        from .presentation import forward_fraction, projection_base, sheet_aspect
        self.projection = projection
        self.radius_km = float(radius_km)
        self.w = int(columns)
        #: A flat world's sheet (world/planar_grid.py ``Sheet``): the frame
        #: is the sheet itself, its own shape and cells.
        self.sheet = sheet
        if sheet is not None:
            self.h = self.w * sheet.height_km / sheet.width_km
            self.cell_km = sheet.width_km / self.w
            self.x_min_km = 0.0
            self.y_max_km = self.h * self.cell_km
            self.shape = (int(round(self.h)), self.w)
            return
        # Not rounded: the export's own pixels keep the sheet's exact shape.
        self.h = self.w / sheet_aspect(projection)
        # One sheet cell is one world cell along the equator: the equator's
        # length on the sheet, in cells, against its length on the ground.
        lon = np.linspace(-179.5, 179.5, 721)
        fx, fy = forward_fraction(projection, lon, np.zeros_like(lon))
        steps = np.hypot(np.diff(fx) * self.w, np.diff(fy) * self.h)
        length = float(steps[steps < JUMP_SHARE * self.w].sum()) * 360.0 / 359.0
        self.cell_km = (math.pi * self.radius_km / self.w
                        if projection_base(projection) == "orthographic"
                        else 2.0 * math.pi * self.radius_km / max(length, 1.0))
        self.x_min_km = 0.0
        self.y_max_km = self.h * self.cell_km
        self.shape = (int(round(self.h)), self.w)

    def forward_km(self, lat, lon):
        from .presentation import forward_fraction
        fx, fy = forward_fraction(self.projection, np.asarray(lon, dtype=float),
                                  np.asarray(lat, dtype=float))
        return fx * self.w * self.cell_km, (1.0 - fy) * self.h * self.cell_km

    def inverse_km(self, x, y):
        from .presentation import inverse_fraction
        fx = np.asarray(x, dtype=float) / (self.w * self.cell_km)
        fy = 1.0 - np.asarray(y, dtype=float) / (self.h * self.cell_km)
        lon, lat, valid = inverse_fraction(self.projection, fx, fy)
        return np.where(valid, lat, np.nan), np.where(valid, lon, np.nan)

    def fractions(self, lat, lon):
        from .presentation import forward_fraction
        return forward_fraction(self.projection, np.asarray(lon, dtype=float),
                                np.asarray(lat, dtype=float))

    def same_grid(self, _other) -> bool:
        return False


def _sample(field: np.ndarray, lon: np.ndarray, lat: np.ndarray, *, nearest: bool) -> np.ndarray:
    """A world field (equirectangular, any size) at longitudes and latitudes:
    bilinear, or the nearest cell; columns wrap across the date line."""
    h, w = field.shape[:2]
    col = (np.asarray(lon, dtype=np.float64) + 180.0) / 360.0 * w - 0.5
    row = np.clip((90.0 - np.asarray(lat, dtype=np.float64)) / 180.0 * h - 0.5, 0.0, h - 1.0)
    if nearest:
        r = np.clip(np.floor(row + 0.5).astype(np.int64), 0, h - 1)
        c = np.floor(col + 0.5).astype(np.int64) % w
        return field[r, c]
    r0 = np.minimum(np.floor(row).astype(np.int64), max(h - 2, 0))
    r1 = np.minimum(r0 + 1, h - 1)
    c0 = np.floor(col).astype(np.int64)
    fr = (row - r0).astype(np.float32)
    fc = (col - c0).astype(np.float32)
    c1 = (c0 + 1) % w
    c0 = c0 % w
    f = np.asarray(field, dtype=np.float32)
    if f.ndim == 3:
        fr, fc = fr[..., None], fc[..., None]
    top = f[r0, c0] * (1 - fc) + f[r0, c1] * fc
    bottom = f[r1, c0] * (1 - fc) + f[r1, c1] * fc
    return top * (1 - fr) + bottom * fr


def _split_jumps(points: np.ndarray, width: float) -> List[np.ndarray]:
    """A sheet line broken wherever it jumps: across a cut of the sheet."""
    points = np.asarray(points, dtype=float)
    if len(points) < 2:
        return []
    step = np.hypot(*np.diff(points, axis=0).T)
    cuts = np.flatnonzero(step > JUMP_SHARE * width) + 1
    return [part for part in np.split(points, cuts) if len(part) >= 2]


class WorldSubject:
    """The whole world on a projected sheet (a large_maps subject)."""

    kind = "world"
    variant: Optional[str] = None
    choices: Any = None
    #: Summits' heights after their names (large_maps.Subject.peak_heights).
    peak_heights: Optional[str] = None
    LAYERS = WORLD_LAYERS

    def __init__(self, world_dir: str, projection: str):
        from .field_source import WorldFieldSource
        from .large_maps import LargeMapError, _map_style
        from .presentation import describe
        self.world_dir = os.path.realpath(world_dir)
        from .presentation import split_meridian, with_world_meridian
        # A flat sheet is drawn about the world's own central meridian, as
        # the World map shows it.
        self.projection = with_world_meridian(self.world_dir, clean_projection(projection))
        self.data_path = os.path.join(self.world_dir, "world_data.npz")
        source = WorldFieldSource(self.world_dir)
        shapes = source.shapes()
        if "elevation" not in shapes or "land" not in shapes:
            raise LargeMapError("This world has no saved fields to draw")
        self.grid = tuple(shapes["elevation"])
        self.available = set(shapes)
        self.radius_km = float(source.frame.radius_km)
        from .planar_grid import sheet_of
        self.sheet = sheet_of(self.world_dir)
        if self.sheet is not None:
            # A flat world is its sheet: frame degrees read linearly.
            self.projection = "equirectangular"
        self.frame = SheetFrame(self.projection, self.grid[1], self.radius_km, self.sheet)
        from .icosahedral import is_turn_id
        self.projection_name = describe(self.projection)["short"]
        if self.sheet is not None:
            self.projection_name = "Flat sheet (no projection)"
        #: The icosahedron turned so its cuts cross the least land.
        self.turned = is_turn_id(self.projection)
        #: The meridian at the middle of a flat sheet (0 at the prime meridian).
        self.central_meridian = split_meridian(self.projection)[1]
        self.name = "The whole world"
        self.map_style = _map_style(self.world_dir)
        from .presentation import load_presentation
        look = load_presentation(self.world_dir)
        self.shallows = look["shallows"]
        self.planet_palette = look.get("planet_palette", "earth")
        self._fields: Dict[str, np.ndarray] = {}

    def choose(self, variant, choices) -> None:
        self.variant = variant or None
        self.choices = choices

    # -- what it can draw -------------------------------------------------

    def _stored(self, names: Sequence[str]) -> bool:
        needs = {
            "_signed": ("elevation", "land"), "_shade": ("elevation", "land"),
            "_sea_floor": ("elevation", "land"),
            "_koppen": cv.VIEWS["koppen"]["fields"], "_natural": cv.NATURAL_FIELDS,
            "_vegetation": cv.VEGETATION_FIELDS}
        for name in names:
            if name.startswith("_"):
                if name not in needs or not self._stored(
                        [n for n in needs[name] if n != name]):
                    return False
            elif name not in self.available:
                return False
        return True

    def views(self) -> List[Dict[str, Any]]:
        return [{"id": key, "title": spec["title"], "seasonal": bool(spec.get("seasonal"))}
                for key, spec in cv.VIEWS.items() if self._stored(spec["fields"])]

    def describe(self) -> Dict[str, Any]:
        return {"kind": self.kind, "name": self.name, "width": self.frame.w,
                "height": self.frame.shape[0], "cell_km": round(self.frame.cell_km, 6),
                "projection": self.projection, "projection_name": self.projection_name,
                "turned": self.turned, "central_meridian": self.central_meridian}

    # -- the fields ---------------------------------------------------------

    def field(self, name: str) -> np.ndarray:
        """A saved or derived field on the world's grid (kept while drawing)."""
        if name not in self._fields:
            if name.startswith("_"):
                self._fields[name] = self._derive(name)
            else:
                with np.load(self.data_path, allow_pickle=False) as data:
                    value = np.asarray(data[name])
                if name != "elevation" and value.shape[:2] != self.grid:
                    # A coarser seasonal frame, set onto the world's own grid.
                    lat = 90.0 - (np.arange(self.grid[0]) + 0.5) * 180.0 / self.grid[0]
                    lon = -180.0 + (np.arange(self.grid[1]) + 0.5) * 360.0 / self.grid[1]
                    value = _sample(value, lon[None, :], lat[:, None],
                                    nearest=name in cv._CLASS_FIELDS)
                self._fields[name] = value
        return self._fields[name]

    def _derive(self, name: str) -> np.ndarray:
        if name == "_signed":
            # A crisp island's edge traced as drawn (world/crisp_coasts.py).
            from .crisp_coasts import world_coast_heights
            return world_coast_heights(self.world_dir, cv.signed_height(
                self.field("elevation"), self.field("land")), self.field("land"))
        if name == "_shade":
            return cv.hill_shade(self.field("_signed"), self.frame.cell_km)
        if name == "_sea_floor":
            # The floor the relief colours its water by, softened as the
            # World map's tiles soften it (world/map_tiles.py), so a shelf
            # ends in a soft edge, not a staircase of pale cells; the saved
            # depths are unchanged.
            from .map_tiles import SEA_SOFTENING_CELLS, _extend, _smooth
            sea = ~np.asarray(self.field("land"), dtype=bool)
            return _smooth(_extend(np.asarray(self.field("elevation"), dtype=np.float32), sea),
                           SEA_SOFTENING_CELLS)
        if name == "_koppen":
            return cv.koppen_classes({n: self.field(n) for n in cv.VIEWS["koppen"]["fields"]},
                                     cv._season_weights(self.world_dir))
        if name == "_natural":
            return cv.natural_rgb({n: self.field(n) for n in cv.NATURAL_FIELDS}, self.radius_km)
        if name == "_vegetation":
            from .vegetation_types import classify_arrays
            f = {n: self.field(n) for n in cv.VEGETATION_FIELDS}
            return classify_arrays(
                land=f["land"], elevation=f["elevation"], biome_id=f["biome_id"],
                temp_coldest=f["temp_coldest"], temp_warmest=f["temp_warmest"],
                precip_annual=f["precip_annual"], canopy=f["canopy"],
                seasonal_precip=np.stack([np.asarray(f[f"season_{s}_precip_mm"], dtype=float)
                                          for s in cv.SEASONS]))
        raise KeyError(name)

    # -- the raster ---------------------------------------------------------

    @cached_property
    def _land_surface(self):
        """Extend heights ashore before finding the live map's relief envelope.
        An ocean trench beside a flat island must not give it mountains."""
        from .map_tiles import _extend
        from .relief_detail import envelope
        wrap = self.sheet is None or self.sheet.wraps
        surface = _extend(self.field("elevation"), self.field("land"), wrap=wrap)
        return surface, *envelope(surface, wrap=wrap)

    def _relief_at_pixels(self, sampled, lon, lat, ground, scale):
        """Light the bounded fine surface in geographic coordinates so tiles
        meet and even a cut or rotated projection has the same light."""
        from . import relief_detail, relief_light
        from .map_tiles import _sample_points
        rows, columns = self.grid
        x = (lon[ground] + 180.0) * (columns / 360.0) - 0.5
        y = (90.0 - lat[ground]) * (rows / 180.0) - 0.5
        surface, low, high = self._land_surface

        def height(gx, gy):
            if self.sheet is not None and not self.sheet.wraps:
                gx = np.clip(gx, 0, columns - 1)
            gy = np.clip(gy, 0, rows - 1)
            noise = relief_detail.detail(gx, gy, columns, scale)
            return relief_detail.add(_sample_points(surface, gx, gy), noise,
                                     _sample_points(low, gx, gy), _sample_points(high, gx, gy),
                                     relief_detail.LAND_SHARE)

        step = 1.0 / scale
        z = height(x, y)
        if self.sheet is None:
            km_x = (2 * math.pi * self.radius_km / columns
                    * np.maximum(np.cos(np.deg2rad(lat[ground])), 1e-6))
            km_y = math.pi * self.radius_km / rows
        else:
            km_x, km_y = self.sheet.width_km / columns, self.sheet.height_km / rows
        east = (height(x + step, y) - z) / (1000 * step * km_x)
        south = (height(x, y + step) - z) / (1000 * step * km_y)
        sampled["elevation"][ground] = z
        sampled["_shade"][ground] = relief_light.hillshade(east, south)

    def paint_pixels(self, layout, view: str, season: Optional[str], names: Sequence[str],
                     y0: int, rows_px: int, x0: int, width: int) -> np.ndarray:
        """RGB uint8 of a block of export pixels, sampled through the projection."""
        from .presentation import inverse_fraction
        fx = (x0 + np.arange(width) + 0.5) / layout.width
        fy = (y0 + np.arange(rows_px) + 0.5) / layout.height
        lon, lat, valid = inverse_fraction(self.projection, fx[None, :], fy[:, None])
        lon = np.broadcast_to(lon, valid.shape)
        lat = np.broadcast_to(lat, valid.shape)
        sampled = {name: _sample(self.field(name), lon, lat,
                                 nearest=name in cv._CLASS_FIELDS)
                   for name in names}
        land = sampled["_signed"] > 0
        if "elevation" not in sampled:
            sampled["elevation"] = sampled["_signed"]
        if view == "relief":
            from .relief_detail import shows
            if shows(layout.scale):
                ground = valid & land
                if "lake" in sampled:
                    ground &= ~sampled["lake"].astype(bool)
                if ground.any():
                    self._relief_at_pixels(sampled, lon, lat, ground, layout.scale)
        rgb = cv.colour(view, sampled, land, sampled["_shade"], season, style=self.map_style,
                        shallows=self.shallows)
        lake = None
        if "lake" in sampled:
            from .large_maps import LAKE_RGB
            lake = np.asarray(sampled["lake"]).astype(bool) & land
            if lake.any():
                rgb = np.where(lake[..., None], LAKE_RGB * (0.88 + 0.16 * sampled["_shade"][..., None]),
                               rgb)
        from .planet_palette import paint_view
        paint_view(rgb, self.planet_palette, view, sampled["elevation"], land,
                   biome_id=sampled.get("biome_id"), lake=lake)
        rgb = np.where(valid[..., None], rgb, PAPER_RGB)
        return np.clip(rgb + 0.5, 0, 255).astype(np.uint8)

    # -- the vectors --------------------------------------------------------

    def _lens(self):
        from .vector_map import Lens
        f = self.frame
        return Lens(self.projection, 0.0, (0.0, 0.0, f.w * f.cell_km, f.h * f.cell_km),
                    f.cell_km * 0.2)

    def sheet_lines(self, lines: Sequence[np.ndarray]) -> List[np.ndarray]:
        """Lines in degrees (lon, lat) as plane km pieces, cut at every seam."""
        from .vector_map import simplify
        lens = self._lens()
        f = self.frame
        out = []
        for line in lines:
            if len(line) < 2:
                continue
            # Cut at the jumps while the line is still dense, then thinned.
            for piece in lens.sheet_lines(np.asarray(line, dtype=float)):
                for part in _split_jumps(piece, f.w * f.cell_km):
                    part = simplify(part, lens.tolerance, False)
                    if len(part) >= 2:
                        out.append(np.stack([part[:, 0], f.h * f.cell_km - part[:, 1]], axis=1))
        return out

    def coast(self) -> List[np.ndarray]:
        from .vector_map import Tracer
        tracer = Tracer(self.grid)
        return self.sheet_lines(tracer.lines(tracer.generator(self.field("_signed")), 0.0))

    def rivers(self, km_per_px: float = 0.0) -> List[Tuple[np.ndarray, float]]:
        from .large_maps import _river_weight
        from .river_display import reaches_at
        from .sphere import Grid
        from .upsample import saved_river_reaches
        if self.sheet is not None:
            return self._sheet_rivers(km_per_px)
        height, width = self.grid
        out = []
        for reach in reaches_at(saved_river_reaches(self.world_dir, Grid(width, height, self.radius_km)),
                                km_per_px):
            geometry = reach.get("geometry_xy")
            points = np.asarray([] if geometry is None else geometry, dtype=float)
            if points.ndim != 2 or len(points) < 2:
                continue
            line = np.stack([points[:, 0] / width * 360.0 - 180.0,
                             90.0 - points[:, 1] / height * 180.0], axis=1)
            weight = _river_weight(max(int(reach.get("stream_order") or 1), 1),
                                   max(float(reach.get("mean_discharge_m3s") or 0.0), 0.01))
            out.extend((part, weight) for part in self.sheet_lines([line]))
        return out

    def borders(self) -> List[np.ndarray]:
        if "realm" not in self.available:
            return []
        height, width = self.grid
        lines = cv._realm_borders(np.asarray(self.field("realm")), self.field("land").astype(bool),
                                  height, width, lambda lat, _lon: np.ones(np.shape(lat), dtype=bool))
        return self.sheet_lines([np.asarray(line, dtype=float)[:, ::-1] for line in lines])

    def division_borders(self) -> List[Tuple[np.ndarray, str]]:
        return [(points, "realm") for points in self.borders()]

    def roads(self) -> List[Tuple[np.ndarray, str]]:
        return []

    def symbol_fields(self):
        return None

    def labels(self) -> Optional[Dict[str, Any]]:
        """The World map's geographic names, placed on the world's grid;
        ``geographic`` asks the export to carry each letter through the
        sheet's projection (world/large_maps.export_labels)."""
        from . import world_labels
        try:
            placed = world_labels.placed_names(self.world_dir, self.peak_heights)
        except (OSError, KeyError, ValueError):
            return None
        return {"placed": placed, "shape": tuple(placed["shape"]), "geographic": True}

    def graticule(self, step: float = 30.0) -> List[np.ndarray]:
        """Parallels and meridians every ``step`` degrees, cut at the seams;
        on a flat world's sheet a grid of round km from its middle."""
        if self.sheet is not None:
            return self._km_grid()
        lines = []
        for lat in np.arange(-90.0 + step, 90.0, step):
            lon = np.linspace(-180.0, 180.0, 721)
            lines.append(np.stack([lon, np.full_like(lon, lat)], axis=1))
        for lon in np.arange(-180.0, 180.0, step):
            lat = np.linspace(-89.5, 89.5, 359)
            lines.append(np.stack([np.full_like(lat, lon), lat], axis=1))
        return self.sheet_lines(lines)

    def _km_grid(self) -> List[np.ndarray]:
        """Lines every round km across and down the sheet from its middle
        (the atlas plates' step, world/atlas.py ``_km_grid``), in frame
        degrees."""
        from .map_furniture import _nice
        sheet = self.sheet
        step = _nice(min(sheet.width_km, sheet.height_km * 1.4) / 5.0)
        lines = []
        for x in np.arange(-(sheet.width_km // 2 // step) * step, sheet.width_km / 2, step):
            lon = float(x) / sheet.width_km * 360.0
            lat = np.linspace(-89.9, 89.9, 181)
            lines.append(np.stack([np.full_like(lat, lon), lat], axis=1))
        for y in np.arange(-(sheet.height_km // 2 // step) * step, sheet.height_km / 2, step):
            lat = float(y) / sheet.height_km * 180.0
            lon = np.linspace(-179.9, 179.9, 361)
            lines.append(np.stack([lon, np.full_like(lon, lat)], axis=1))
        return self.sheet_lines(lines)

    def _sheet_rivers(self, km_per_px: float) -> List[Tuple[np.ndarray, float]]:
        """A flat world's rivers: the reaches its build traced junction to
        junction (``atlas_source.json``, world/flat_atlas.py), cell by cell,
        thinned to what shows at ``km_per_px`` as the globe's are."""
        from .large_maps import _river_weight
        from .manifest import read_json
        source = read_json(os.path.join(self.world_dir, "atlas_source.json"), {}) or {}
        height, width = self.grid
        # The smallest drainage a river shows at this scale: about two
        # pixels' worth of the sheet's cells.
        least = (2.0 * km_per_px) ** 2 if km_per_px > 0 else 0.0
        out = []
        for reach in (source.get("hydrology") or {}).get("river_reaches") or []:
            path = np.asarray(reach.get("path") or [], dtype=np.int64)
            if len(path) < 2 or float(reach.get("drainage_km2") or 0.0) < least:
                continue
            rows, cols = np.divmod(path, width)
            line = np.stack([(cols + 0.5) / width * 360.0 - 180.0,
                             90.0 - (rows + 0.5) / height * 180.0], axis=1)
            weight = _river_weight(max(int(reach.get("stream_order") or 1), 1),
                                   max(float(reach.get("mean_discharge_m3s") or 0.0), 0.01))
            out.extend((part, weight) for part in self.sheet_lines([line]))
        return out

    def marked_lines(self) -> List[Tuple[List[np.ndarray], str, str]]:
        """The lines marked on the World map's grid (its tropics and polar
        circles, the author's own), each as its pieces, ink and name. A flat
        world's sheet has no latitudes to mark."""
        from .presentation import marked_lines
        if self.sheet is not None:
            return []
        out = []
        for row in marked_lines(self.world_dir):
            if row["axis"] == "lat":
                lon = np.linspace(-180.0, 180.0, 721)
                line = np.stack([lon, np.full_like(lon, row["value"])], axis=1)
            else:
                lat = np.linspace(-89.5, 89.5, 359)
                line = np.stack([np.full_like(lat, row["value"]), lat], axis=1)
            pieces = self.sheet_lines([line])
            if pieces:
                out.append((pieces, row["ink"], row["name"]))
        return out

    def fields_bytes(self, names: Sequence[str]) -> int:
        height, width = self.grid
        # Land heights and their two bounds are kept for a detailed relief.
        relief_fields = 3 if "_sea_floor" in names else 0
        return int(height * width * 4 * (len(names) + 4 + relief_fields))
