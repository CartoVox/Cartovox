"""The World map's land views on a sharpened window (web/map-sharpen.js).

A re-simulated window (world/downscale.py) solves finer ground: its relief,
its land and lakes, its temperature and rainfall on that relief, its biomes
and its water. The World map's soils, vegetation, natural colour, Köppen
climates, snow, aridity, terrain roughness and growing seasons are each a
reading of those fields, so each is read again here on the window's fine
cells by the world's own rules, and painted by the World map's own painter
(world/dynamic_maps.py ``paint_view``): the same classes, ramps and key.

What the window solved is used as it is. What it did not solve comes from
the saved world, carried onto the fine cells the way the window's own
fields were: a season's temperature is the world's, moved by the lapse
over the fine ground's height as the annual mean was; a season's rainfall
follows the annual rain's redistribution; anything else is the world's
value, smoothly between cell centres or, for a class, its cell's. No view
costs more than a light reclassification of fields already in hand, and
the planet-scale views (currents, winds, cyclones, sea ice) stay at world
detail.

Nothing here writes: a plate is returned as PNG bytes.
"""

from __future__ import annotations

import io
import os
from functools import lru_cache
from typing import Any, Dict, Mapping, Optional

import numpy as np

#: The views drawn on a window here, beside the four world/downscale.py
#: MAP_STYLES draws itself. web/map-sharpen.js VIEWS lists them too.
VIEWS = ("soils", "soil_properties", "vegetation_types", "natural_colour", "koppen",
         "aridity", "snow_depth", "snow_season", "rugosity", "agricultural_calendar")
#: Bumped when a view's reading or drawing here changes: kept plates go.
#: 2: the natural colour's cover softened between fine cells (SOFTEN_CELLS).
#: 3: the sea under a view quiet, its shelf one tone to a crisp edge
#: (world/map_tiles.py ``_sea_tone``); the natural colour's open water over
#: the drawn floor; the rainfall over the map's own sea.
VERSION = 3
#: How far, in fine cells, the natural colour is softened once a plate draws
#: a fine cell three or more pixels wide: its forest and grass step from
#: cell to cell, and drawn that large each cell was a square.
SOFTEN_CELLS = 0.45

#: Seasonal fields by kind, as the archive keeps them.
SEASONS = ("midwinter", "spring", "midsummer", "autumn")
SEASON_TEMPERATURES = tuple(f"season_{s}_temperature" for s in SEASONS)
SEASON_RAIN = tuple(f"season_{s}_precip_raw" for s in SEASONS)
#: Fields that are a temperature on the world's ground: moved by the lapse
#: over the fine relief, as the window moved its annual mean.
LAPSED = ("temp_warmest", "temp_coldest", *SEASON_TEMPERATURES)

#: What each view reads beyond the window's own fields.
WORLD_INPUTS: Dict[str, tuple] = {
    "soils": ("soil_id", "soil_depth_m", "soil_rockiness", "soil_organic_carbon",
              "soil_fertility", "soil_drainage", "bedrock_id", "drainage_km2"),
    "vegetation_types": ("canopy", *SEASON_RAIN),
    "natural_colour": ("canopy", "ice_fraction", "snowpack_mm", "snow_reflection_model_version",
                       "snow_reflection_midwinter_fraction", "snow_reflection_spring_fraction",
                       "snow_reflection_midsummer_fraction", "snow_reflection_autumn_fraction",
                       "snow_reflection_annual_fraction"),
    "koppen": ("aridity", *SEASON_RAIN),
    "aridity": ("aridity",),
    "snow": (*SEASON_RAIN,),
    "rugosity": (),
    "agricultural_calendar": ("groundwater_storage_mm", "farming_potential", "wild_crop_count",
                              *SEASON_RAIN),
}
WORLD_INPUTS["soil_properties"] = WORLD_INPUTS["soils"]
WORLD_INPUTS["snow_depth"] = WORLD_INPUTS["snow_season"] = WORLD_INPUTS["snow"]
WORLD_INPUTS["agricultural_calendar"] += WORLD_INPUTS["soils"]

#: Measures the world keeps on land alone: carried between land cells only.
LAND_MEASURES = frozenset(("soil_depth_m", "soil_rockiness", "soil_organic_carbon",
                           "soil_fertility", "soil_drainage", "canopy", "groundwater_storage_mm",
                           "farming_potential", "wild_crop_count", "snowpack_mm"))

#: Hill light under each view, as the World map lights it: the dynamic
#: views' (world/dynamic_map_paint.py ``_neutral_geography``) and the
#: natural colour's (world/natural_colour.py ``paint``).
VERT_EXAG = 2.8
NATURAL_VERT_EXAG = 3.0


# ---------------------------------------------------------------------------
# The world's fields on the window's fine cells
# ---------------------------------------------------------------------------

class WindowCells:
    """Where a re-simulated window lies on the world's grid, and the world's
    fields carried onto its fine cells as the window carried its own: over
    the padded window and cropped, so the values at the reported cells are
    the ones the window's solve saw."""

    def __init__(self, result: Mapping[str, Any], world_shape, sheet=None):
        from . import downscale as ds

        height, width = int(world_shape[0]), int(world_shape[1])
        self.sheet = sheet
        self.scale = int(result["scale"])
        self.lat_step, self.lon_step = 180.0 / height, 360.0 / width
        row0, row1, col0, col1 = ds._window_slice(
            result["bounds"], height, width, self.lat_step, self.lon_step, ds.MARGIN_CELLS)
        self.rows = np.arange(row0, row1)
        columns = np.arange(col0, col1)
        self.cols = (columns % width if sheet is None or sheet.wraps
                     else np.clip(columns, 0, width - 1))
        self.row0 = row0
        self.trim = ds.MARGIN_CELLS * self.scale
        # Beside a pole the window has no margin rows there to trim, only
        # the pole (downscale ``_pole_margins``), as its own fields have.
        top, bottom = ds._pole_margins(result["bounds"], height, self.lat_step, ds.MARGIN_CELLS)
        if sheet is not None and sheet.wraps_y:
            # Joined north and south edges supply the rest of the margin.
            self.row0 -= ds.MARGIN_CELLS - top
            self.rows = np.arange(self.row0, row1 + ds.MARGIN_CELLS - bottom) % height
            top = bottom = ds.MARGIN_CELLS
        self.top, self.bottom = top * self.scale, bottom * self.scale
        self.shape = tuple(np.shape(result["elevation"]))
        self.world_shape = (height, width)

    def _crop(self, field: np.ndarray) -> np.ndarray:
        trim = self.trim
        return field[self.top:-self.bottom or None, trim:-trim or None]

    def smooth(self, field) -> np.ndarray:
        """A measure between cell centres (downscale._bilinear)."""
        from . import downscale as ds
        coarse = np.asarray(field, dtype=float)[np.ix_(self.rows, self.cols)]
        return self._crop(ds._bilinear(coarse, self.scale))

    def smooth_over(self, field, valid) -> np.ndarray:
        """A measure between the centres of the ``valid`` cells only, as the
        World map resamples a land-only field (field_source
        ``resample_global``): the sea's zeros never dilute the coast's
        value. A fine cell out of reach of any takes its own cell's."""
        weight = self.smooth(np.asarray(valid, dtype=float))
        total = self.smooth(np.where(valid, field, 0.0))
        return np.where(weight > 1e-3, total / np.maximum(weight, 1e-3),
                        self.cells(np.asarray(field, dtype=float)))

    def cells(self, field) -> np.ndarray:
        """A class or a yes-or-no, its cell's on every fine cell."""
        from . import downscale as ds
        coarse = np.asarray(field)[np.ix_(self.rows, self.cols)]
        return self._crop(ds._expand(coarse, self.scale))

    def cell_aspect(self):
        """East-west over north-south cell length at each refined row."""
        if self.sheet is not None:
            h, w = self.world_shape
            return self.sheet.dx_km(w) / self.sheet.dy_km(h)
        lat = np.deg2rad(np.clip(self.fine_lat(), -89.0, 89.0))[:, None]
        return (self.lon_step / self.lat_step) * np.cos(lat)

    def neighbour_classes(self, values, dy, dx):
        rows, cols = self.rows - dy, self.cols - dx
        h, w = self.world_shape
        if self.sheet is None or self.sheet.wraps:
            rows = rows % h if self.sheet is None or self.sheet.wraps_y else rows.clip(0, h - 1)
            cols = cols % w
        else:
            rows, cols = rows.clip(0, h - 1), cols.clip(0, w - 1)
        from .downscale import _expand
        return self._crop(_expand(values[np.ix_(rows, cols)], self.scale))

    def fine_lat(self) -> np.ndarray:
        """Each reported fine row's latitude, in degrees."""
        from . import downscale as ds
        first = self.row0 + self.top / self.scale
        return 90.0 - (first + (np.arange(self.shape[0]) + 0.5) / self.scale) * self.lat_step


def _stamp(path: str) -> tuple:
    try:
        stat = os.stat(path)
    except OSError:
        return (0, 0)
    return (stat.st_mtime_ns, stat.st_size)


def _read(path: str, names) -> Dict[str, np.ndarray]:
    """The saved arrays ``names`` the archive has, read once each."""
    with np.load(path, allow_pickle=False) as data:
        return {name: np.asarray(data[name]) for name in names if name in data.files}


@lru_cache(maxsize=2)
def _world_seasons(path: str, stamp: tuple) -> Dict[str, np.ndarray]:
    """The world's four season temperatures and rainfall samples on its own
    grid, as every season reader grows them (seasonal_temperature
    ``season_temperature_grids``, grid_sampling ``linear_grid``): read
    once per saved world, kept for the windows that follow."""
    del stamp
    from .grid_sampling import linear_grid
    from .seasonal_temperature import season_temperature_grids
    saved = _read(path, ("temp_annual", *SEASON_TEMPERATURES, *SEASON_RAIN))
    if "temp_annual" not in saved:
        return {}
    shape = saved["temp_annual"].shape
    out = {f"season_{s}_temperature": grid.astype(np.float32)
           for s, grid in season_temperature_grids(saved).items()}
    for name in SEASON_RAIN:
        if name in saved:
            out[name] = linear_grid(np.asarray(saved[name], dtype=float), shape).astype(np.float32)
    return out


@lru_cache(maxsize=1)
def _world_water_access(world_dir: str, stamp: tuple) -> Dict[str, Any]:
    """The Agricultural calendar's reach to water on the world's own grid
    (decision_maps ``growing_conditions``): how near surface water is, read
    across hundreds of kilometres and so the world's in any window, and
    the world's irrigation sources by kind (``irrigation_sources``), which
    a window waters its own fields from."""
    del stamp
    from .decision_maps import _surface_water_distance, irrigation_sources
    from .field_source import WorldFieldSource
    from .species_ranges import saved_radius_km
    from .grid_for import grid_for
    source = WorldFieldSource(world_dir)
    data = source.fields()
    radius_km = saved_radius_km(world_dir)
    land = np.asarray(data["land"], dtype=bool)
    grid = grid_for(world_dir, land.shape[1], land.shape[0], radius_km)
    distance = _surface_water_distance(data, land.shape, grid)
    river = np.asarray(data["is_river"], dtype=bool)
    gathered = np.asarray(data["drainage_km2"], dtype=float)[river]
    return {"surface_access": np.exp(-distance / 250.0).astype(np.float32),
            # The least land a river of the world's drains.
            "channel_km2": float(gathered.min()) if gathered.size else 0.0,
            "sources": tuple((value, np.asarray(mask, dtype=bool), float(reach))
                             for _kind, value, mask, reach in irrigation_sources(data))}


def _window_irrigation(fields, cells: WindowCells, reach, km: float) -> np.ndarray:
    """What waters each fine cell's fields (decision_maps
    ``irrigation_classes``), the strongest source in reach: a river or lake
    the world counts as reliable or flooding waters the land within reach
    of the window's own channel and shore beside it, its channels as large
    as the world's own rivers; an oasis or spring is the world's. Reach is
    measured on the fine cells."""
    import cv2
    from .decision_maps import IRRIGATION_CREDITS
    river = np.asarray(fields.get("is_river", np.zeros(cells.shape)), dtype=bool)
    gathered = np.asarray(fields.get("drainage_km2", np.zeros(cells.shape)), dtype=float)
    water = (river & (gathered >= reach["channel_km2"])) | np.asarray(fields["lake"], dtype=bool)
    across = km * float(np.mean(cells.cell_aspect()))
    cell_km = float(np.sqrt(km * max(across, 1e-6)))
    beside = np.ones((3, 3), dtype=np.uint8)
    out = np.zeros(cells.shape, dtype=np.int8)
    middle = np.zeros((cells.scale, cells.scale), dtype=bool)
    middle[cells.scale // 2, cells.scale // 2] = True
    for value, mask, within in reversed(reach["sources"]):
        if value in (1, 3):
            near = cells.cells(cv2.dilate(mask.astype(np.uint8), beside)).astype(bool)
            found = near & water
        else:
            # A spring stands at its cell's middle, and waters its own cell
            # at least, as the world's reach to a source's own cell does.
            found = cells.cells(mask).astype(bool) & np.tile(
                middle, (cells.shape[0] // cells.scale + 1, cells.shape[1] // cells.scale + 1)
            )[:cells.shape[0], :cells.shape[1]]
            within = max(within, 0.5 * km * cells.scale)
        if not found.any():
            continue
        distance = cv2.distanceTransform((~found).astype(np.uint8), cv2.DIST_L2, 5)
        out[distance * cell_km <= within] = value
    credits = np.array([IRRIGATION_CREDITS[key] for key in sorted(IRRIGATION_CREDITS)],
                       dtype=np.float32)
    return credits[out]


def window_fields(result: Mapping[str, Any], world_dir: str, names=()) -> Dict[str, np.ndarray]:
    """The window's own fields and the world's ``names`` on its fine cells.

    The window's: ``elevation``, ``land``, ``lake``, ``biome_id``,
    ``temp_annual``, ``precip_annual``, ``is_river`` and ``drainage_km2``.
    A temperature the world saves (its warmest and coldest months, each
    season) is the world's moved by the lapse over the fine ground's
    height, the very correction the window made to its annual mean; a
    season's rainfall sample is the world's, its rate set by the window's
    own annual rain; ``aridity`` is that rain over the world's dry line
    moved by the fine ground's warmth; anything else is the world's.
    """
    path = os.path.join(world_dir, "world_data.npz")
    names = set(names) | set(LAPSED)
    plain = sorted(names - set(LAPSED) - set(SEASON_RAIN) - {"aridity"})
    saved = _read(path, ["elevation", "land", "temp_annual", "precip_annual", "aridity",
                         "temp_warmest", "temp_coldest", *plain])
    from .planar_grid import sheet_of
    cells = WindowCells(result, saved["elevation"].shape, sheet_of(world_dir))
    land = np.asarray(result["land"], dtype=bool)
    out: Dict[str, np.ndarray] = {
        "elevation": np.asarray(result["elevation"], dtype=float),
        "land": land,
        "lake": (np.zeros(land.shape, dtype=bool) if result.get("lake") is None
                 else np.asarray(result["lake"], dtype=bool)),
    }
    if result.get("biome_id") is not None:
        out["biome_id"] = np.asarray(result["biome_id"], dtype=np.int16)
    if result.get("is_river") is not None:
        out["is_river"] = np.asarray(result["is_river"], dtype=bool)
    if result.get("flow_accumulation_km2") is not None:
        out["drainage_km2"] = np.asarray(result["flow_accumulation_km2"], dtype=float)
    temperature = result.get("temperature_c")
    rain = result.get("precip_mm")
    if temperature is not None:
        out["temp_annual"] = np.asarray(temperature, dtype=float)
    if rain is not None:
        out["precip_annual"] = _softened_rain(rain, int(result["scale"]))
    for name in plain:
        if name in out or name not in saved:
            continue
        value = saved[name]
        if value.ndim != 2 or value.shape != saved["elevation"].shape:
            # A scalar (a model version) or another grid: as saved.
            out[name] = value
        elif value.dtype.kind == "f" and name in LAND_MEASURES and "land" in saved:
            out[name] = cells.smooth_over(value, np.asarray(saved["land"]) > 0.5)
        elif value.dtype.kind == "f":
            out[name] = cells.smooth(value)
        else:
            out[name] = cells.cells(value)
    if temperature is not None and "temp_annual" in saved:
        # The lapse the window put on the annual mean, read back: every
        # temperature of the year moves with it.
        lapse = out["temp_annual"] - cells.smooth(saved["temp_annual"])
        seasons = _world_seasons(path, _stamp(path))
        for name in LAPSED:
            grid = saved.get(name) if name in ("temp_warmest", "temp_coldest") else seasons.get(name)
            if grid is not None:
                out[name] = cells.smooth(grid) + lapse
    if names & set(SEASON_RAIN):
        seasons = _world_seasons(path, _stamp(path))
        for name in SEASON_RAIN:
            if name in seasons:
                out[name] = np.maximum(cells.smooth(seasons[name]), 0.0)
        if cells.sheet is not None and rain is not None:
            annual = np.maximum(cells.smooth(saved["precip_annual"]), 0.0)
            for name in SEASON_RAIN:
                if name in out:
                    share = np.divide(out[name], annual, out=np.ones_like(annual), where=annual > 0)
                    out[name] = share * out["precip_annual"]
    if "aridity" in names and rain is not None and "aridity" in saved:
        out["aridity"] = _fine_aridity(out, saved, cells, world_dir)
    return out


def _softened_rain(rain, scale: int) -> np.ndarray:
    """The window's rain read over half a saved cell, as its rainfall plate
    reads it (downscale ``_map_colours``): read cell by cell, every
    hillside's windward face and lee striped the classes that read it."""
    import cv2
    rain = np.maximum(np.asarray(rain, dtype=np.float32), 0.0)
    if scale <= 1:
        return rain.astype(float)
    return cv2.GaussianBlur(rain, (0, 0), 0.5 * scale,
                            borderType=cv2.BORDER_REFLECT).astype(float)


def _fine_aridity(out, saved, cells: WindowCells, world_dir: str) -> np.ndarray:
    """Rain over Köppen's dry line (biomes ``dry_line``) on the fine cells.
    The world's line is its rain over its aridity; the line rises 20 mm a
    year for every degree warmer (``R = 20T + offset``), so on the fine
    ground it moves with the lapse, floored where the world floors it."""
    from .config import load_saved_config
    from .manifest import read_json
    cfg, _report = load_saved_config(read_json(os.path.join(world_dir, "world_config.json"), {})
                                     or {})
    scale = float(getattr(cfg, "dry_line_scale", 1.0))
    even = float(getattr(cfg, "koppen_offset_even_mm", 140.0))
    aridity = np.asarray(saved["aridity"], dtype=float)
    rain = np.maximum(np.asarray(saved["precip_annual"], dtype=float), 0.0)
    warmth = np.asarray(saved["temp_annual"], dtype=float)
    # Where the world's rain or aridity is too small to divide, its line is
    # the even-rain line at its own warmth.
    known = (aridity > 1e-3) & (rain > 1.0)
    line = np.where(known, rain / np.maximum(aridity, 1e-3),
                    np.maximum(20.0 * warmth + even, 60.0) * scale)
    warmer = out["temp_annual"] - cells.smooth(warmth)
    fine_line = np.maximum(cells.smooth(line) + 20.0 * scale * warmer, 60.0 * scale)
    return out["precip_annual"] / np.maximum(fine_line, 1e-6)


def window_source(fields: Mapping[str, np.ndarray], result: Mapping[str, Any], world_dir: str):
    """The fine fields as a field source on the window's own frame, its
    documents (config, orbit) the world's: what the world's classifiers
    read (koppen, vegetation_types, hazard_maps)."""
    from .field_source import MemoryFieldSource
    from .frames import GlobalFrame, LAEAFrame
    from .species_ranges import saved_radius_km

    from .planar_grid import sheet_of
    cells = WindowCells(result, _world_shape(world_dir), sheet_of(world_dir))
    if cells.sheet is not None:
        north, south, west, east = result["extent"]
        h, w = cells.shape
        frame = LAEAFrame((north + south) / 2, (west + east) / 2,
                          cells.sheet.dx_km(cells.world_shape[1]) / cells.scale,
                          w, h, cells.sheet.radius_km, sheet=cells.sheet)
        return MemoryFieldSource(fields, frame, world_dir=world_dir)
    frame = GlobalFrame(cells.world_shape[1] * cells.scale, cells.world_shape[0] * cells.scale,
                        saved_radius_km(world_dir))
    first = (cells.row0 + _margin()) * cells.scale
    height, width = cells.shape
    col0 = int(round((result["extent"][2] + 180.0) / cells.lon_step)) * cells.scale % frame.shape[1]
    frame = frame.window(slice(first, first + height), slice(col0, col0 + width))
    return MemoryFieldSource(fields, frame, world_dir=world_dir)


def _margin() -> int:
    from .downscale import MARGIN_CELLS
    return MARGIN_CELLS


@lru_cache(maxsize=8)
def _shape_of(path: str, stamp: tuple) -> tuple:
    del stamp
    with np.load(path, allow_pickle=False) as data:
        return tuple(np.asarray(data["elevation"]).shape)


def _world_shape(world_dir: str) -> tuple:
    path = os.path.join(world_dir, "world_data.npz")
    return _shape_of(path, _stamp(path))


# ---------------------------------------------------------------------------
# Each view read on the fine cells
# ---------------------------------------------------------------------------

def _smoothstep(edge0, edge1, x):
    from .sphere import smoothstep
    return smoothstep(edge0, edge1, x)


def _baseline_slope(elevation: np.ndarray, cells: WindowCells, km: float) -> np.ndarray:
    """The steepest fall from each fine cell to the ground a world cell away
    in any of eight directions (terrain_metrics ``maximum_descent``, the
    world's own slope, measured between world cells): the grade the world's
    soil rules were written for, read at every fine cell."""
    z = np.asarray(elevation, dtype=float)
    step = cells.scale
    dy = km * 1000.0
    dx = dy * cells.cell_aspect()
    padded = np.pad(z, step, mode="edge")
    height, width = z.shape
    best = np.zeros(z.shape)
    for oy, ox in ((-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1)):
        other = padded[step + oy * step:step + oy * step + height,
                       step + ox * step:step + ox * step + width]
        distance = np.hypot(oy * dy, ox * dx)
        np.maximum(best, (z - other) / distance, out=best)
    return best


def _soil_terms(fields, cells: WindowCells, world_km: float, smooth_z: np.ndarray):
    """The terms of the world's soil profile (surface.SurfaceGeology
    ``_profiles``) that read the ground, on the fine cells and on the
    world's own ground smoothed onto them: how steep, how much water
    gathers, how warm and wet. Their differences move the saved soil."""
    from .sphere import smoothstep
    area = world_km * world_km

    def terms(z, gathered, warmth_c, rain_mm):
        slope = _baseline_slope(z, cells, world_km)
        upstream = np.maximum(gathered, 0.0) / max(area, 1e-6)
        warmth = smoothstep(-8.0, 22.0, warmth_c) * smoothstep(38.0, 26.0, warmth_c)
        moisture = smoothstep(160.0, 1250.0, rain_mm)
        return {
            "slope": slope,
            "erosion": smoothstep(0.008, 0.055, slope),
            "deposition": smoothstep(4.0, 24.0, upstream) * smoothstep(0.012, 0.0012, slope),
            "weathering": np.clip(warmth * (0.28 + 0.72 * moisture), 0.0, 1.0),
            "leaching": smoothstep(1300.0, 3000.0, rain_mm) * smoothstep(18.0, 28.0, warmth_c),
            "drains": smoothstep(0.001, 0.035, slope),
        }

    fine = terms(fields["elevation"], fields.get("drainage_km2", np.zeros(cells.shape)),
                 fields["temp_annual"], fields["precip_annual"])
    world = terms(smooth_z, fields["_world_drainage"], fields["_world_temp"],
                  fields["_world_rain"])
    return fine, world


def soil_fields(fields: Mapping[str, np.ndarray], cells: WindowCells, world_km: float,
                smooth_z: np.ndarray) -> Dict[str, np.ndarray]:
    """The soil and its properties on the fine cells.

    The world's soil is read where the window's ground changes the terms
    the world's soil rules read (surface.SurfaceGeology ``_profiles``): a
    steeper fall wears the profile thin and rocky, gathered water on a
    gentle grade lays alluvium, warmth and rain weather and leach it, and
    the climate-zone soil follows the fine biome. Each property is the
    saved one moved by those terms' differences, by the world's own
    weights; each class rule is the world's, on the moved properties.
    """
    from .biomes import BIOME_INDEX
    from .sphere import smoothstep
    from .surface import BEDROCK_INDEX, SOIL_INDEX

    land = np.asarray(fields["land"], dtype=bool)
    lake = np.asarray(fields["lake"], dtype=bool)
    fine, world = _soil_terms(fields, cells, world_km, smooth_z)
    d_erosion = fine["erosion"] - world["erosion"]
    d_deposition = fine["deposition"] - world["deposition"]

    # Profile depth: weathering and deposit build it, wear thins it
    # (depth = base (0.30 + 0.72 weathering + 0.58 deposition ...)(1 - 0.58 erosion)).
    build_fine = (0.30 + 0.72 * fine["weathering"] + 0.58 * fine["deposition"]) \
        * (1.0 - 0.58 * fine["erosion"])
    build_world = (0.30 + 0.72 * world["weathering"] + 0.58 * world["deposition"]) \
        * (1.0 - 0.58 * world["erosion"])
    depth = np.clip(fields["soil_depth_m"] * build_fine / np.maximum(build_world, 1e-3),
                    0.04, 8.0)
    rockiness = np.clip(fields["soil_rockiness"] + 0.56 * d_erosion - 0.38 * d_deposition,
                        0.0, 1.0)
    drainage = np.clip(fields["soil_drainage"] + 0.48 * (fine["drains"] - world["drains"])
                       + 0.24 * (smoothstep(0.3, 1.8, depth)
                                 - smoothstep(0.3, 1.8, fields["soil_depth_m"])), 0.0, 1.0)
    # The biome's own share of the organic matter, and the heat that burns it.
    biome = np.asarray(fields["biome_id"], dtype=np.int64)
    world_biome = np.asarray(fields["_world_biome"], dtype=np.int64)

    def cover(classes):
        grass = np.isin(classes, [BIOME_INDEX[k] for k in (
            "temperate_grass", "cold_steppe", "savanna", "tall_grass_prairie",
            "short_grass_prairie", "flooded_grassland", "montane_grassland")])
        forest = np.isin(classes, [BIOME_INDEX[k] for k in (
            "temperate_forest", "temperate_rain", "taiga", "swamp")])
        wetland = np.isin(classes, [BIOME_INDEX[k] for k in (
            "marsh", "swamp", "bog", "salt_marsh", "mangrove")])
        bog = classes == BIOME_INDEX["bog"]
        return grass, 0.54 * grass + 0.24 * forest + 0.40 * wetland + 0.40 * bog

    grass, organic_fine = cover(biome)
    _grass, organic_world = cover(world_biome)
    organic = np.clip(fields["soil_organic_carbon"] + organic_fine - organic_world
                      - 0.34 * (smoothstep(27.0, 36.0, fields["temp_annual"])
                                - smoothstep(27.0, 36.0, fields["_world_temp"])), 0.0, 1.0)
    fertility = np.clip(fields["soil_fertility"] + 0.34 * d_deposition
                        + 0.24 * (organic - fields["soil_organic_carbon"])
                        - 0.38 * (fine["leaching"] - world["leaching"])
                        - 0.32 * (rockiness - fields["soil_rockiness"])
                        - 0.20 * (smoothstep(0.72, 0.25, drainage)
                                  - smoothstep(0.72, 0.25, fields["soil_drainage"])), 0.0, 1.0)

    # The classes, by the world's rules in the world's order.
    carried = np.asarray(fields["soil_id"], dtype=np.int16)
    zone_soils = [SOIL_INDEX[k] for k in ("brown_earth", "podzol", "black_earth", "laterite", "arid")]
    covers = np.isin(carried, [SOIL_INDEX[k] for k in ("permafrost", "peat", "volcanic")])
    aridity = fields.get("aridity", np.ones(land.shape))
    zone = np.full(land.shape, SOIL_INDEX["brown_earth"], dtype=np.int16)
    zone[np.isin(biome, (BIOME_INDEX["taiga"], BIOME_INDEX["cold_desert"]))] = SOIL_INDEX["podzol"]
    zone[grass & (organic > 0.42) & (aridity > 0.62)] = SOIL_INDEX["black_earth"]
    zone[np.isin(biome, (BIOME_INDEX["tropical_rain"], BIOME_INDEX["monsoon_forest"]))
         & (fine["leaching"] > 0.44)] = SOIL_INDEX["laterite"]
    zone[np.isin(biome, (BIOME_INDEX["hot_desert"], BIOME_INDEX["cold_desert"],
                         BIOME_INDEX["semi_arid"], BIOME_INDEX["sand_dunes"]))] = SOIL_INDEX["arid"]
    # The climate-zone soil is the world's own choice for the fine biome:
    # its cell's where the biome is its cell's, else that of the nearest
    # world cell round it with that biome and a zone soil (the cell the
    # window's biome was drawn from, downscale ``_window_biomes``). Only
    # where none has does the world's zone rule pick it afresh.
    chosen = np.zeros(land.shape, dtype=bool)
    soil = zone.copy()
    for near_soil, near_biome in fields["_analogues"]:
        match = ~chosen & (near_biome == biome) & np.isin(near_soil, zone_soils)
        soil = np.where(match, near_soil, soil)
        chosen |= match
    soil = np.where(covers, carried, soil)
    shield = np.asarray(fields["bedrock_id"]) == BEDROCK_INDEX["ancient_shield"]
    rocky = (depth < 0.34) | (rockiness > 0.72) | (shield & (depth < 1.15) & (rockiness > 0.36))
    soil = np.where(rocky & ~covers, SOIL_INDEX["rocky"], soil)
    soil = np.where(fine["deposition"] > 0.54, SOIL_INDEX["alluvial"], soil)
    soil = np.where(biome == BIOME_INDEX["bog"], SOIL_INDEX["peat"], soil)
    soil = np.where(land & ~lake, soil, SOIL_INDEX["water"]).astype(np.int16)

    def on_land(values):
        return np.where(land, values, 0.0).astype(np.float32)

    return {"soil_id": soil, "soil_depth_m": on_land(depth), "soil_rockiness": on_land(rockiness),
            "soil_drainage": on_land(drainage), "soil_organic_carbon": on_land(organic),
            "soil_fertility": on_land(fertility)}


def _carried_cells(cells: WindowCells, classes, world_land, land: np.ndarray) -> np.ndarray:
    """A class field on the fine cells, each side's class carried across
    the coast: fine land under a world sea cell takes the land beside it."""
    from .downscale import _carried
    fine = cells.cells(classes)
    known = cells.cells(world_land).astype(bool)
    on_land = _carried(fine, known, steps=2 * cells.scale)
    on_sea = _carried(fine, ~known, steps=2 * cells.scale)
    return np.where(land, on_land, on_sea)


def rugosity_fields(elevation: np.ndarray, cells: WindowCells, km: float) -> Dict[str, np.ndarray]:
    """Local relief and slope as the World map's key reads them (environment
    _maps ``relief_and_slope``): the height range across three world cells
    and the grade across a world cell either side, read about every fine
    cell, so each ridge and valley of the finer ground shows where it lies."""
    import cv2
    z = np.asarray(elevation, dtype=np.float32)
    # A round reach, eased over half a world cell: a square one drew the
    # range as overlapping squares.
    reach = 2 * cells.scale + 1
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (reach, reach))
    relief = (cv2.dilate(z, kernel, borderType=cv2.BORDER_REPLICATE)
              - cv2.erode(z, kernel, borderType=cv2.BORDER_REPLICATE))
    relief = cv2.GaussianBlur(relief, (0, 0), 0.5 * cells.scale, borderType=cv2.BORDER_REFLECT)
    return {"local_relief_m": relief.astype(np.float32),
            "surface_slope": _central_baseline_slope(z, cells, km).astype(np.float32)}


def calendar_fields(fields: Dict[str, np.ndarray], cells: WindowCells, world_dir: str,
                    km: float) -> Dict[str, np.ndarray]:
    """The Agricultural calendar on the fine cells (decision_maps
    ``agricultural_calendar_fields``): each season's growing score from the
    fine seasons, soil and slope; reach to water is the world's."""
    from .decision_maps import agricultural_calendar_fields
    from .species_ranges import saved_radius_km

    reach = _world_water_access(os.path.realpath(world_dir),
                                _stamp(os.path.join(world_dir, "world_data.npz")))
    # The slope between ground a world cell apart, as the calendar reads it
    # on any frame (environment_maps ``plane_relief_and_slope``).
    slope = _central_baseline_slope(fields["elevation"], cells, km)
    return agricultural_calendar_fields(
        fields, radius_km=saved_radius_km(world_dir),
        season_weights=_season_weights(world_dir),
        measured={"slope": slope, "surface_access": cells.smooth(reach["surface_access"]),
                  "irrigated": _window_irrigation(fields, cells, reach, km)})


def _central_baseline_slope(elevation, cells: WindowCells, km: float) -> np.ndarray:
    """Slope across a world cell either side, at every fine cell."""
    z = np.asarray(elevation, dtype=float)
    step = cells.scale
    padded = np.pad(z, step, mode="edge")
    height, width = z.shape
    dy = km * 1000.0 * step
    dx = dy * cells.cell_aspect()
    east = (padded[step:step + height, 2 * step:2 * step + width]
            - padded[step:step + height, :width]) / (2.0 * dx)
    south = (padded[2 * step:2 * step + height, step:step + width]
             - padded[:height, step:step + width]) / (2.0 * dy)
    return np.hypot(east, south)


def _season_weights(world_dir: str):
    from .decision_maps import season_weights_for
    return season_weights_for(world_dir)


def _flat_koppen(result, world_dir, sheet):
    """Reclassify the sheet's twelve months on the refined relief and rainfall."""
    from .config import load_saved_config
    from .flat_climate import koppen
    from .manifest import read_json

    saved = _read(os.path.join(world_dir, "world_data.npz"),
                  ("flat_temp_monthly", "flat_precip_monthly", "flat_inside", "flat_koppen"))
    land = np.asarray(result["land"], dtype=bool)
    lake = np.zeros_like(land) if result.get("lake") is None else np.asarray(result["lake"], bool)
    base = {"land": land, "lake": lake, "elevation": result["elevation"]}
    if "flat_koppen" not in saved:
        raise ValueError("This world saves no flat climate map to sharpen")
    cells = WindowCells(result, saved["flat_koppen"].shape, sheet)
    if "flat_inside" in saved:
        base["flat_inside"] = cells.cells(saved["flat_inside"])
    if "flat_temp_monthly" not in saved or "flat_precip_monthly" not in saved:
        return {**base, "koppen_class": np.where(land, cells.cells(saved["flat_koppen"]), -1)}
    temperatures = np.stack([cells.smooth(month) for month in saved["flat_temp_monthly"]])
    temperatures += result["temperature_c"] - temperatures.mean(axis=0)
    rain = np.stack([cells.smooth(month) for month in saved["flat_precip_monthly"]])
    total = rain.sum(axis=0)
    # A formerly dry cell receiving fine rain has no saved seasonal preference.
    shares = np.divide(rain, total, out=np.full_like(rain, 1.0 / 12), where=total > 0)
    rain = shares * _softened_rain(result["precip_mm"], cells.scale)
    cfg, _ = load_saved_config(read_json(os.path.join(world_dir, "world_config.json"), {}) or {})
    classes, _ = koppen(temperatures, rain, land, cfg)
    return {**base, "koppen_class": classes}


def read_view(view: str, result: Mapping[str, Any], world_dir: str,
              season: str = "annual", *, palette="earth") -> Dict[str, np.ndarray]:
    """The view's field on the window's fine cells, by name: its class
    (``soil_id``, ``koppen_class``, ...), its measures, or for the natural
    colour ``natural_colour_rgb``; with ``elevation``, ``land`` and ``lake``."""
    if view not in VIEWS:
        raise ValueError(f"{view} is not drawn on a sharpened window")
    if result.get("temperature_c") is None or result.get("precip_mm") is None:
        raise ValueError("This world saves no climate to read the view from")
    if view == "koppen":
        from .planar_grid import sheet_of
        sheet = sheet_of(world_dir)
        if sheet is not None:
            return _flat_koppen(result, world_dir, sheet)
    if result.get("biome_id") is None:
        raise ValueError("The window was solved without its biomes")
    from .upsample import SCALED_VIEW_REGISTRY

    fields = window_fields(result, world_dir, WORLD_INPUTS[view])
    from .planar_grid import sheet_of
    cells = WindowCells(result, _world_shape(world_dir), sheet_of(world_dir))
    km = float(result.get("km_per_cell") or 1.0)
    base = {name: fields[name] for name in ("elevation", "land", "lake")}
    if cells.sheet is not None:
        inside = _read(os.path.join(world_dir, "world_data.npz"), ["flat_inside"]).get("flat_inside")
        if inside is not None:
            base["flat_inside"] = cells.cells(inside)
    if view in ("soils", "soil_properties", "agricultural_calendar"):
        saved = _read(os.path.join(world_dir, "world_data.npz"),
                      ("elevation", "land", "biome_id", "temp_annual", "precip_annual",
                       "drainage_km2", "soil_id"))
        world_land = np.asarray(saved["land"]) > 0.5
        fields["soil_id"] = _carried_cells(cells, saved["soil_id"], world_land, fields["land"])
        fields["_world_biome"] = cells.cells(saved["biome_id"])
        # Each fine cell's own world cell first, then the four beside it,
        # then the corners.
        fields["_analogues"] = [
            (cells.neighbour_classes(saved["soil_id"], dy, dx),
             cells.neighbour_classes(saved["biome_id"], dy, dx))
            for dy, dx in ((0, 0), (1, 0), (-1, 0), (0, 1), (0, -1),
                           (1, 1), (1, -1), (-1, 1), (-1, -1))]
        fields["_world_temp"] = cells.smooth(saved["temp_annual"])
        fields["_world_rain"] = np.maximum(cells.smooth(saved["precip_annual"]), 0.0)
        fields["_world_drainage"] = cells.smooth(saved["drainage_km2"])
        world_km = km * cells.scale
        fields.update(soil_fields(fields, cells, world_km, cells.smooth(saved["elevation"])))
        if view == "soils":
            return {**base, "soil_id": fields["soil_id"]}
        if view == "soil_properties":
            return {**base, **{name: fields[name] for name in (
                "soil_fertility", "soil_depth_m", "soil_drainage", "soil_rockiness",
                "soil_organic_carbon")}}
        return {**base, **calendar_fields(fields, cells, world_dir, km)}
    if view == "koppen":
        from .koppen import classify_source
        return {**base, "koppen_class": classify_source(window_source(fields, result, world_dir))}
    if view == "vegetation_types":
        from .vegetation_types import classify_source
        return {**base, "vegetation_class": classify_source(window_source(fields, result, world_dir))}
    if view in ("snow_depth", "snow_season"):
        from .hazard_maps import snow_from
        snow = snow_from(window_source(fields, result, world_dir))
        name = "depth_class" if view == "snow_depth" else "season_class"
        return {**base, SCALED_VIEW_REGISTRY[view]["primary_field"]: np.asarray(snow[name])}
    if view == "aridity":
        return {**base, "aridity": np.where(fields["land"], fields["aridity"], np.nan)}
    if view == "rugosity":
        return {**base, **rugosity_fields(fields["elevation"], cells, km)}
    # The natural colour: the world's recipe on the fine biomes, heights,
    # lakes and seasons. Its rivers are the window's lines, not cells.
    from .natural_colour import native_rgb
    from .species_ranges import saved_radius_km
    bundle = {name: value for name, value in fields.items() if name != "is_river"}
    if "flat_inside" in base:
        bundle["flat_inside"] = base["flat_inside"]
    return {**base, "natural_colour_rgb": native_rgb(_Bundle(bundle), season,
                                                     radius_km=saved_radius_km(world_dir),
                                                     palette=palette, world_dir=world_dir,
                                                     origin=(np.repeat(cells.rows, cells.scale)[cells.top:][:cells.shape[0]],
                                                             np.repeat(cells.cols, cells.scale)[cells.trim:][:cells.shape[1]]))}


class _Bundle(dict):
    """Arrays by name that read like an open archive (``files``)."""

    @property
    def files(self):
        return tuple(self)


# ---------------------------------------------------------------------------
# Drawing a view's plate as the World map draws the view
# ---------------------------------------------------------------------------

def choices(world_dir: str, view: str, options: Mapping[str, Any]) -> Dict[str, Any]:
    """The view's choices as the World map's picture of it was drawn with
    them (world/dynamic_maps.py ``render_dynamic_map``): its property, the
    classes shown, its season and gradient, whether it shows rivers and
    lakes, and the map's look. ``options`` is the picture's query as
    studio_routes reads it (``_dynamic_map_options``)."""
    from .dynamic_map_controls import _category, dynamic_map_spec
    from .planar_grid import sheet_of
    from .upsample import validate_view_variant

    spec = dynamic_map_spec(world_dir, view)
    if not spec:
        raise ValueError(f"{view} is unavailable for this saved world")
    if view == "koppen" and sheet_of(world_dir) is not None:
        # Refined relief can produce a climate absent from the native sheet.
        from .koppen import KOPPEN_CLASSES
        spec = {**spec, "categories": [
            _category(code, f"{code} · {name}", colour, index)
            for index, (code, name, colour) in enumerate(KOPPEN_CLASSES)]}
    chosen = {"variant": str(validate_view_variant(view, options.get("variant")) or ""),
              "season": "annual", "palette": "default"}
    for parameter in spec.get("parameters") or []:
        key = str(parameter.get("key") or "")
        if key not in ("season", "palette"):
            continue
        allowed = {str(row.get("key")) for row in parameter.get("options") or []}
        value = str(options.get(key) or parameter.get("default") or chosen[key])
        if value not in allowed:
            raise ValueError(f"{key} must be one of " + ", ".join(sorted(allowed)))
        chosen[key] = value
    overlays = {row["key"]: row.get("default", True) for row in spec.get("overlays", [])}
    rivers, lakes = (options.get(name) for name in ("rivers", "lakes"))
    chosen["rivers"] = bool(overlays.get("rivers", False) if rivers is None else rivers)
    chosen["lakes"] = bool(overlays.get("lakes", False) if lakes is None else lakes)
    if spec.get("mode") in {"scalar", "variants"}:
        # A field plate shows the field alone, as the World map's does.
        chosen["rivers"] = chosen["lakes"] = False
    if view == "natural_colour":
        # Its rivers are part of its picture.
        chosen["rivers"] = True
    selected = options.get("selected_keys")
    if selected is None:
        selected = [row["key"] for row in spec["categories"] if row.get("default", True)]
    chosen["selected"] = tuple(sorted({str(key) for key in selected if key}))
    chosen["look"] = (spec["map_style"], spec.get("shallows", "glow"))
    return {"spec": spec, **chosen}


def _shade(elevation: np.ndarray, gradients, dy_km: float, dx_km, vert_exag: float) -> np.ndarray:
    """The World map's hill light (render ``hillshade``) on a window's
    pixels: its slopes per fine cell, each axis over its own ground."""
    from types import SimpleNamespace

    from .render import hillshade
    gy, gx = gradients if gradients is not None else np.gradient(elevation)
    slopes = (np.asarray(gx, dtype=float) / (dx_km * 1000.0),
              np.asarray(gy, dtype=float) / (dy_km * 1000.0))
    return hillshade(SimpleNamespace(terrain_slopes=slopes), elevation, vert_exag=vert_exag)


def _part_of(result: Mapping[str, Any], fields: Mapping[str, Any], lat: np.ndarray,
             part, factor: int):
    """The window, its fine ``fields`` and its rows' latitudes cut to part
    ``part`` of its plate and a few fine cells beyond (downscale
    ``part_crop``), with the box that is the part's own plate."""
    from . import downscale as ds

    piece, (rows, columns), box = ds.part_crop(result, part, factor)
    shape = tuple(np.shape(result["land"]))
    cut = {name: (value[rows, columns] if isinstance(value, np.ndarray)
                  and value.shape[:2] == shape else value)
           for name, value in fields.items()}
    return piece, cut, lat[rows], box


def draw(result: Mapping[str, Any], world_dir: str, view: str, chosen: Mapping[str, Any],
         pixels: Optional[int] = None, part=None) -> bytes:
    """The view over the window as a PNG, at least ``pixels`` wide
    (downscale ``drawing_factor``): the window's fine readings painted by
    the World map's own painter over its plain ground, at the pixels the
    window's coast and rivers are drawn for (downscale ``window_geography``).

    With ``part`` (column, row, count), only that part of a plate up to
    MAX_PARTED_WIDTH wide: the view is read on the whole window and painted
    on the part and a few fine cells beyond, pixel for pixel the whole
    plate's there (downscale ``render_part``)."""
    import cv2
    from PIL import Image

    from . import downscale as ds
    from . import planet_palette
    from .dynamic_map_paint import _paint_lakes, neutral_colours
    from .dynamic_map_types import _FieldBundle
    from .dynamic_maps import paint_view
    from .map_tiles import _extend

    palette = (chosen.get("spec") or {}).get("planet_palette", planet_palette.EARTH)
    read = read_view(view, result, world_dir, chosen.get("season", "annual"), palette=palette)
    cells = WindowCells(result, _world_shape(world_dir))
    lat = cells.fine_lat()
    widest = ds.MAX_PARTED_WIDTH if part else ds.MAX_DRAWN_WIDTH
    factor = ds.drawing_factor(result, pixels, widest) if pixels else 1
    box = None
    if part:
        result, read, lat, box = _part_of(result, read, lat, part, factor)
    drawn = ds._drawn(result, factor)
    land = np.asarray(read["land"], dtype=bool)
    drawn_land = np.asarray(drawn["land"], dtype=bool)
    height, width = drawn_land.shape
    size = (width, height)
    sx, sy = np.meshgrid((np.arange(width) + 0.5) / factor - 0.5,
                         (np.arange(height) + 0.5) / factor - 0.5)

    def nearest(field):
        return cv2.resize(np.asarray(field).astype(np.float32), size,
                          interpolation=cv2.INTER_NEAREST)

    def measure(field, soften=False):
        """A measure at the pixels, each side of the coast read from its own
        side's cells, unknown (NaN) where its cell is. ``soften``: a measure
        that steps from cell to cell (the natural colour's cover) is
        softened by SOFTEN_CELLS, or each cell is a square of its own."""
        values = np.asarray(field, dtype=float)
        if factor <= 1:
            return values
        known = np.isfinite(values)
        sides = []
        for side in (land, ~land):
            mask = known & side
            carried = _extend(np.where(mask, values, 0.0), mask, wrap=False)
            drawn_side = cv2.resize(carried.astype(np.float32), size,
                                    interpolation=cv2.INTER_CUBIC)
            if soften and factor >= 3:
                drawn_side = cv2.GaussianBlur(drawn_side, (0, 0), SOFTEN_CELLS * factor,
                                              borderType=cv2.BORDER_REPLICATE)
            sides.append(drawn_side)
        out = np.where(drawn_land, sides[0], sides[1]).astype(float)
        return np.where(nearest(known) > 0.5, out, np.nan)

    def classes(field):
        if factor <= 1:
            return np.asarray(field)
        return ds._drawn_classes(np.asarray(field, dtype=np.int64), land, drawn_land, sx, sy,
                                 nearest, origin=result.get("drawn_origin", (0, 0)),
                                 columns=result.get("drawn_columns"))

    lat = np.interp((np.arange(height) + 0.5) / factor - 0.5, np.arange(lat.size), lat)
    km = float(result.get("km_per_cell") or 1.0)
    elevation = np.asarray(drawn["elevation"], dtype=float)
    exag = NATURAL_VERT_EXAG if view == "natural_colour" else VERT_EXAG
    from .planar_grid import sheet_of
    sheet = sheet_of(world_dir)
    if sheet is None:
        dx = km * (cells.lon_step / cells.lat_step) * np.maximum(np.cos(np.deg2rad(lat)), 0.01)[:, None]
    else:
        dx = sheet.dx_km(cells.world_shape[1]) / cells.scale
    shade = _shade(elevation, drawn.get("gradients"), km, dx, exag)
    if view == "natural_colour":
        from .natural_colour import ICE_RGB, open_water
        fine_rgb = np.asarray(read["natural_colour_rgb"], dtype=float)
        colour = np.stack([measure(fine_rgb[..., k], soften=True) for k in range(3)], -1)
        # The open water over the floor the plate draws, whitened where the
        # sea's own colour is its ice: read from the fine cells' colours, its
        # depth tint stepped from cell to cell in rings round every basin.
        fine_water = planet_palette.tint(open_water(np.asarray(result["elevation"], dtype=float)),
                                        palette, "ocean")
        reach = np.asarray(ICE_RGB) - fine_water
        ice = np.sum((fine_rgb - fine_water) * reach, axis=-1) / np.maximum(
            np.sum(reach * reach, axis=-1), 1e-6)
        frozen = np.clip(np.nan_to_num(measure(np.where(land, np.nan, np.clip(ice, 0.0, 1.0)))),
                         0.0, 1.0)[..., None]
        # Tinted by the floor softened over a fine cell: the canyons and
        # hills finer than that show in the light, not as spikes of tint.
        softened = cv2.GaussianBlur(elevation.astype(np.float32), (0, 0), max(1.0, float(factor)),
                                    borderType=cv2.BORDER_REPLICATE)
        water = (planet_palette.tint(open_water(softened), palette, "ocean") * (1.0 - frozen)
                 + np.asarray(ICE_RGB) * frozen)
        colour = np.where(drawn_land[..., None], np.nan_to_num(colour), water)
        rgb = colour * np.where(drawn_land, 0.78 + 0.30 * shade, 1.0)[..., None]
    else:
        bundle = {"elevation": elevation, "land": drawn_land}
        if drawn.get("lake") is not None:
            bundle["lake"] = np.asarray(drawn["lake"], dtype=bool)
        for name, value in read.items():
            if name in ("elevation", "land", "lake", "flat_inside"):
                continue
            value = np.asarray(value)
            bundle[name] = classes(value) if value.dtype.kind in "iub" else measure(value)
        # The sea quiet under a data map, its shelf one tone to a crisp
        # edge, as the World map's tiles draw it (map_tiles ``_sea_tone``).
        from .map_tiles import _sea_tone
        floor = cv2.GaussianBlur(elevation.astype(np.float32), (0, 0), max(0.5, 0.5 * factor),
                                 borderType=cv2.BORDER_REPLICATE)
        tone = _sea_tone(elevation, floor, chosen["look"][1], quiet=True)
        rgb = neutral_colours(elevation if tone is None else np.where(drawn_land, elevation, tone),
                              drawn_land, shade, *chosen["look"])
        if palette != planet_palette.EARTH:
            rgb[~drawn_land] = planet_palette.tint(rgb[~drawn_land], palette, "ocean")
        sea = rgb.copy()
        rgb = paint_view(view, rgb, shade, _FieldBundle(bundle), chosen["spec"],
                         set(chosen["selected"]), drawn_land, frame=None, world_dir=world_dir,
                         variant_key=chosen.get("variant") or "",
                         palette_key=chosen.get("palette") or "default")
        if view == "precipitation":
            rgb = np.where(drawn_land[..., None], rgb, sea)
        rgb = _paint_lakes(rgb, _FieldBundle(bundle), bool(chosen.get("lakes")), palette=palette)
    if "flat_inside" in read:
        from .flat_world import VOID_RGB
        rgb[nearest(read["flat_inside"]) < 0.5] = VOID_RGB
    if box is not None:
        rgb = rgb[box[1]:box[3], box[0]:box[2]]
    buffer = io.BytesIO()
    Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8), "RGB").save(
        buffer, format="PNG", compress_level=4)
    return buffer.getvalue()


# ---------------------------------------------------------------------------
# The Settlement view: a plate of suitability, its towns and routes as lines
# ---------------------------------------------------------------------------

#: The World map's Settlement view (world/map_catalog.py ``civilization``): a
#: sheet with its towns, roads, sea lanes and names printed in, so it is
#: never sharpened whole. On a window its suitability is a plate and its towns,
#: roads and sea lanes are lines over it (:func:`settlement_lines`), sharp at
#: any zoom. web/map-sharpen.js VIEWS lists it too.
SETTLEMENT = "civilization"
#: Bumped when the plate or its lines change: kept plates go.
SETTLEMENT_VERSION = 4

#: matplotlib's line styles, as dashes in line widths (its own scaling).
_DASHES = {"-": None, "--": (3.7, 1.6), "-.": (6.4, 1.6, 1.0, 1.6), ":": (1.0, 1.65)}


def _dash(style: Any, width: float) -> Optional[list]:
    """A matplotlib line style as an SVG dash array in screen pixels."""
    pattern = style[1] if isinstance(style, tuple) else _DASHES.get(style)
    return None if not pattern else [round(float(part) * max(width, 1.0), 2) for part in pattern]


def draw_settlement(result: Mapping[str, Any], world_dir: str,
                    pixels: Optional[int] = None, part=None) -> bytes:
    """The Settlement sheet's ground over a window as a PNG, at the pixels
    its lines are drawn for (downscale ``window_geography``): the world's
    settlement suitability carried onto the window's fine land between land
    cell centres (a land-only measure, as :meth:`WindowCells.smooth_over`
    carries one), in the sheet's ramp, with the sea coloured by depth.
    The coast, rivers, roads, sea lanes and towns are lines. With ``part``,
    only that part of a plate up to MAX_PARTED_WIDTH wide, as :func:`draw`
    cuts one."""
    import cv2
    from PIL import Image

    from . import downscale as ds
    from .render import suitability_colours
    from .map_appearance import ramp, ramp_stops, sea_colour_depth
    from .presentation import load_presentation

    from .planar_grid import sheet_of
    saved = _read(os.path.join(world_dir, "world_data.npz"), ("land", "suitability", "flat_inside"))
    if "suitability" not in saved:
        raise ValueError("This world saves no settlement suitability to sharpen")
    world_land = np.asarray(saved["land"]) > 0.5
    cells = WindowCells(result, world_land.shape, sheet_of(world_dir))
    suitability = cells.smooth_over(np.where(world_land, saved["suitability"], 0.0), world_land)
    widest = ds.MAX_PARTED_WIDTH if part else ds.MAX_DRAWN_WIDTH
    factor = ds.drawing_factor(result, pixels, widest) if pixels else 1
    box = None
    read = {"suitability": suitability}
    if "flat_inside" in saved:
        read["flat_inside"] = cells.cells(saved["flat_inside"])
    if part:
        result, read, _lat, box = _part_of(result, read,
                                           cells.fine_lat(), part, factor)
        suitability = read["suitability"]
    drawn = ds._drawn(result, factor)
    drawn_land = np.asarray(drawn["land"], dtype=bool)
    height, width = drawn_land.shape
    if suitability.shape != (height, width):
        suitability = cv2.resize(suitability.astype(np.float32), (width, height),
                                 interpolation=cv2.INTER_LINEAR)
    look = load_presentation(world_dir)
    depths = sea_colour_depth(drawn["elevation"], look["shallows"])
    sea = ramp(depths, ramp_stops(look["map_style"])[1])
    rgb = np.where(drawn_land[..., None], suitability_colours(suitability), sea)
    if "flat_inside" in read:
        from .flat_world import VOID_RGB
        inside = cv2.resize(np.asarray(read["flat_inside"], np.uint8), (width, height),
                            interpolation=cv2.INTER_NEAREST)
        rgb[inside == 0] = VOID_RGB
    if box is not None:
        rgb = rgb[box[1]:box[3], box[0]:box[2]]
    buffer = io.BytesIO()
    Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8), "RGB").save(
        buffer, format="PNG", compress_level=4)
    return buffer.getvalue()


def settlement_lines(world_dir: str, geography: Mapping[str, Any]) -> Dict[str, Any]:
    """The Settlement sheet's roads, sea lanes and towns over a window's
    plate, in the plate's pixels (``geography`` is the window's coast and
    rivers, with its ``width``, ``height`` and ``extent``).

    Roads and sea lanes are the world's saved routes (world/transport_facts.py
    ``saved_transport_features``), each road's ends at its towns' own sites;
    the towns are the ones the sheet marks (its capitals, its regional
    centres and the towns it letters, render ``_civilization_town_labels``),
    each at its site with its name and mark. Returns ``paths`` in the
    window's path shape and ``places`` (``x``, ``y``, ``name``, ``mark``)."""
    north, south, west, east = (float(value) for value in geography["extent"])
    width, height = float(geography["width"]), float(geography["height"])
    margin_lat = (north - south) * 0.05
    margin_lon = (east - west) * 0.05

    from .planar_grid import sheet_line_runs, sheet_of
    sheet = sheet_of(world_dir)

    def onto(points):
        """Visible copies of a route or site in the window's pixel frame."""
        if sheet is not None:
            bounds = (west - margin_lon, south - margin_lat, east + margin_lon, north + margin_lat)
            for run in sheet_line_runs(points, (360., 180.), bounds, sheet.wraps, sheet.wraps_y):
                yield np.column_stack(((run[:, 0] - west) * width / (east - west),
                                       (north - run[:, 1]) * height / (north - south)))
            return
        lon = np.degrees(np.unwrap(np.radians([float(point[0]) for point in points])))
        lat = np.asarray([float(point[1]) for point in points])
        lon += 360.0 * np.round((0.5 * (west + east) - lon.mean()) / 360.0)
        # A long wall or road can cross a close-up without a vertex inside it.
        if (lon.max() >= west - margin_lon and lon.min() <= east + margin_lon
                and lat.max() >= south - margin_lat and lat.min() <= north + margin_lat):
            yield np.column_stack([(lon - west) / (east - west) * width,
                                   (north - lat) / (north - south) * height])

    def path(xy):
        return "M" + " L".join(f"{x:.1f} {y:.1f}" for x, y in xy)

    routes, sites = settlement_ink(world_dir)
    from .route_kinds import wall_symbol, wall_ticks
    paths = []
    for points, stroke in routes:
        for xy in onto(points):
            paths.append({**stroke, "d": path(xy)})
            if "wall" in stroke:
                kind = stroke["wall"]
                # Separate strokes remain separate when projected to a curved sheet.
                for tooth in wall_ticks(xy, kind, 1.5, window=(-8, -8, width + 8, height + 8)):
                    paths.append({"kind": "walls", "colour": stroke["colour"],
                                  "width": 1.5 * wall_symbol(kind)[2], "d": path(tooth)})
    places = []
    for site in sites:
        for xy in onto([(site["lon"], site["lat"])]):
            places.append({"x": round(float(xy[0, 0]), 1), "y": round(float(xy[0, 1]), 1),
                           "name": site["name"], "mark": site["mark"]})
    return {"paths": paths, "places": places}


def settlement_ink(world_dir: str) -> tuple:
    """Saved routes in geographic coordinates and named places in lettering order."""
    from types import SimpleNamespace

    from .manifest import load_json
    from .render import (CIVILIZATION_ROAD_STYLE, CIVILIZATION_SEA_LANE_STYLE,
                         _civilization_town_labels)
    from .route_kinds import road_kind
    from .transport_facts import saved_transport_features, transport_kind

    # World summaries are optional; the saved routes and walls can still be drawn.
    try:
        summary = load_json(os.path.join(world_dir, "world_summary.json")) or {}
    except FileNotFoundError:
        summary = {}
    names = (summary.get("names") or {}).get("cities") or {}
    civ = SimpleNamespace(cradles=list(summary.get("cradles") or []),
                          secondary=list(summary.get("secondary_centres") or []),
                          towns=list(summary.get("towns") or []))
    sites = {f"{prefix}{index}": (float(row["lat"]), float(row["lon"]))
             for prefix, rows in (("C", civ.cradles), ("s", civ.secondary), ("t", civ.towns))
             for index, row in enumerate(rows, 1)}
    routes = []
    for feature in saved_transport_features(world_dir):
        kind = transport_kind(feature)
        if kind not in ("road", "sea_lane", "railway"):
            continue
        geometry = feature.get("geometry") or {}
        lines = geometry.get("coordinates") or []
        if geometry.get("type") == "LineString":
            lines = [lines]
        properties = feature.get("properties") or {}
        ends = [sites.get(str(end)) for end in properties.get("endpoints") or []]
        style = (CIVILIZATION_SEA_LANE_STYLE if kind == "sea_lane" else CIVILIZATION_ROAD_STYLE.get(
            road_kind(properties.get("road_kind") or properties.get("route_class")),
            CIVILIZATION_ROAD_STYLE["spur"]))
        line_width, line_style, colour, alpha = style
        for index, points in enumerate(lines):
            points = [list(point) for point in points if len(point) >= 2]
            if len(points) < 2:
                continue
            # A road ends at its towns' own sites (on a river bank or a
            # shore inside their cells), not at the cells' middles.
            if kind == "road" and len(ends) == 2:
                if index == 0 and ends[0] is not None:
                    points[0] = [ends[0][1], ends[0][0]]
                if index == len(lines) - 1 and ends[1] is not None:
                    points[-1] = [ends[1][1], ends[1][0]]
            if kind == "railway":
                from .route_kinds import RAIL_INK, RAIL_SYMBOL
                line, tie, length, gap = RAIL_SYMBOL.get(properties.get("route_class"), RAIL_SYMBOL["mainline"])
                routes.append((points, {"kind": "railways", "colour": RAIL_INK, "width": line}))
                routes.append((points, {"kind": "railways", "colour": RAIL_INK, "width": length,
                                        "dash": [tie, gap]}))
            else:
                stroke = {"kind": "roads" if kind == "road" else "sea_lanes",
                          "colour": colour, "width": line_width, "opacity": alpha}
                dash = _dash(line_style, line_width)
                if dash:
                    stroke["dash"] = dash
                routes.append((points, stroke))
    places = []
    marked = ([("C", index, row, "capital") for index, row in enumerate(civ.cradles, 1)]
              + [("s", index, row, "centre") for index, row in enumerate(civ.secondary, 1)]
              + [("t", index, row, "town") for index, row in _civilization_town_labels(civ)])
    for prefix, index, row, mark in marked:
        places.append({"lon": float(row["lon"]), "lat": float(row["lat"]),
                       "name": str(names.get(f"{prefix}{index}") or ""), "mark": mark})
    from .route_kinds import WALL_INK, wall_kind, wall_symbol
    from .walls import saved_walls, wall_segments
    for wall in saved_walls(world_dir):
        kind = wall_kind(wall.get("kind"))
        runs = wall_segments(wall["points"])
        for run in runs:
            routes.append((run, {"kind": "walls", "colour": WALL_INK[kind],
                                 "width": wall_symbol(kind)[0] * 1.5, "wall": kind}))
        if runs and wall.get("name"):
            longest = max(runs, key=len)
            lon, lat = longest[len(longest) // 2]
            places.append({"lon": lon, "lat": lat, "name": wall["name"], "mark": "wall"})
    return routes, places
