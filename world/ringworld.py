"""The developable inner surface of a rotating cylindrical habitat.

Distances on the unrolled band are Euclidean with one periodic axis. A lamp
at the centre illuminates the floor at normal incidence along the midline.
Shadow screens set the illuminated fraction independently of mechanical spin.
"""
from __future__ import annotations

import functools
import json
import math
from dataclasses import dataclass

import numpy as np

from .config import LIMITS, omit_unused_ring_choices
from .ui_text import Text

#: The rim walls a new ring gets: tall enough to hold 99 % of an Earth-like
#: atmosphere even on a warm belt (:func:`air_retained`); the 1.5 km walls
#: rings had before held about a sixth of it.
DEFAULT_RIM_M = 50000
#: The central lamp a new ring gets, W/m2 at the midline by day. A belt is
#: nearly one temperature rim to rim with no seasons, so it freezes all at
#: once when its coldest floor reaches the freezing ramp
#: (world/flat_climate.py RING_ALBEDO_PASSES). 700 W/m2 left the belt at
#: +4 °C, a few per cent above that edge, and any lamp moved off the plane
#: froze it. At 825 the belt averages about 22 °C; it stays temperate with
#: the lamp 10 % dimmer (about 10 °C), 20 degrees off the plane (about 7 °C,
#: the far rim near freezing) or swinging 20 degrees a year (about 16 °C),
#: and a snowball still waits below about 670 W/m2.
DEFAULT_LAMP_WM2 = 825
#: A ring orbiting a star (``ring_light_source`` "orbital") sees it 45
#: degrees above its plane. Its floor faces the axis, so a stretch of floor
#: catches the star only on the far side of each spin, at cos(45°) times
#: the positive half-cosine of where it is round the ring: averaged over
#: day and night, cos(45°) / pi = 0.225 of the starlight, where a globe
#: gets a quarter (its disc over its surface).
ORBITAL_GAIN = math.cos(math.pi / 4) / math.pi
#: Earth's sunlight, W/m2, and the star a ring orbiting it gets by default:
#: the distance at which its floor averages what Earth's globe does (1361 / 4,
#: 340 W/m2), about 0.95 AU from a Sun. At Earth's own 1361 the floor gets
#: 306 W/m2, only 5 % above the belt's snowball (:func:`snowball_floor_wm2`).
EARTH_WM2 = 1361
DEFAULT_ORBIT_WM2 = round(EARTH_WM2 / 4 / ORBITAL_GAIN)
#: A ring whose floor's light is less than this share above its snowball
#: line is near its freezing cliff (the Create page warns).
NEAR_SNOWBALL_SHARE = 0.10

DEFAULTS = {"flat_width_km": 12000, "flat_height_km": 2000, "gravity": 9.80665,
            "ring_rim_height_m": DEFAULT_RIM_M, "ring_rim_sea_percent": 2.0, "ring_daylight": 0.5, "day_length_hours": 24,
            "stellar_irradiance_wm2": DEFAULT_LAMP_WM2, "target_land_fraction": 0.35}


def _choices(name):
    from .config import SETTING_CHOICES
    return tuple(key for key, _label in SETTING_CHOICES[name])


LANDFORMS = _choices("ring_landform")

_SPIN_AND_ANGLES = ("ring_spin_hours", "ring_radius_km", "ring_inclination_deg", "ring_node_deg",
                    "ring_globe_phase_deg", "ring_lamp_offset_deg", "ring_lamp_swing_deg")
_TEXT_LENGTHS = {"ring_physics_note": 500, "ring_globe": 180}
_OPTIONAL_NUMBERS = {
    "ring_keel_thickness_km": LIMITS["ring_keel_thickness_km"],
    "ring_pattern_strength": LIMITS["ring_pattern_strength"],
    "craton_warp": (0, 0.5),
    "max_orogeny_m": (500, 12000),
    "flat_wind_turn_deg": LIMITS["flat_wind_turn_deg"],
    # Climate Lab can author these on a saved sheet, including a ring.
    "flat_spin_gradient": LIMITS["flat_spin_gradient"],
    "flat_sun_height_km": LIMITS["flat_sun_height_km"],
    "flat_sun_reach": LIMITS["flat_sun_reach"],
    "flat_season_swing": LIMITS["flat_season_swing"],
    # The flat tectonics solver adds this datum to its signed trench level.
    # At -4200 m there is no extra trench relief.
    "trench_depth_m": (-30000, -4200),
    "river_threshold_km2": LIMITS["river_threshold_km2"],
    "atmospheric_greenhouse_c": LIMITS["atmospheric_greenhouse_c"],
    "global_mean_precip_mm": (0, math.nextafter(math.inf, 0)),
    "year_length_days": LIMITS["year_length_days"],
    "dry_line_scale": LIMITS["dry_line_scale"],
    "coastal_erosion": LIMITS["coastal_erosion"],
}
_CHOICES = {
    "ring_landform": LANDFORMS,
    "ring_light_source": ("central", "orbital", "distributed"),
    "ring_air_holder": _choices("ring_air_holder"),
    "ring_edge_treatment": _choices("ring_edge_treatment"),
    "ring_wall_wear": _choices("ring_wall_wear"),
    "ring_globe_mode": _choices("ring_globe_mode"),
    "ring_globe_land_mode": _choices("ring_globe_land_mode"),
    "rotation_direction": ("prograde", "retrograde"),
    "generated_lore": ("suggestions", "none"),
    "civilisation": ("full", "authored", "none"),
    "realm_source": ("generated", "authored"),
}
WORKSHOP_FIELDS = (*DEFAULTS, *_SPIN_AND_ANGLES, *_TEXT_LENGTHS, *_OPTIONAL_NUMBERS, *_CHOICES,
                   "ring_sectors", "ring_screens", "generated_languages", "ring_spill_mountains",
                   "ring_transit_kmh", "ring_path_offsets", "fantasy_enabled")


def settings(raw):
    out = {"world_shape": "flat", "flat_edge": "ring", "flat_outline": "rectangle",
           "flat_season_swing": 0.0, "flat_wind_turn_deg": 0.0}
    for key, default in DEFAULTS.items():
        if key == "stellar_irradiance_wm2" and raw.get("ring_light_source") == "orbital":
            default = DEFAULT_ORBIT_WM2
        value = raw.get(key, default)
        low, high = (0.05, 0.9) if key == "target_land_fraction" else LIMITS[key]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
            raise ValueError(Text("A ringworld setting is outside its allowed range."))
        out[key] = float(value)
    if out["flat_height_km"] > out["flat_width_km"] / 2:
        raise ValueError(Text("The belt width must be at most half the mapped length."))
    for key in _SPIN_AND_ANGLES:
        value = raw.get(key, 0.0)
        low, high = LIMITS[key]
        if type(value) not in (float, int) or not math.isfinite(value) or not low <= value <= high:
            raise ValueError(Text("A ringworld setting is outside its allowed range."))
        if key in ("ring_spin_hours", "ring_radius_km") and 0 < value < 1e-6:
            raise ValueError(Text("A ringworld setting is outside its allowed range."))
        # The settings older than schema 55 keep the number type a saved
        # recipe sent, so their rings save the same config as before.
        out[key] = float(value) if key in ("ring_globe_phase_deg", "ring_lamp_offset_deg",
                                           "ring_lamp_swing_deg") else value
    for key, size in _TEXT_LENGTHS.items():
        value = raw.get(key, "")
        if not isinstance(value, str) or len(value) > size:
            raise ValueError(Text("A ringworld setting is outside its allowed range."))
        out[key] = value.strip()
    for key, (low, high) in _OPTIONAL_NUMBERS.items():
        if key in raw:
            value = raw[key]
            if type(value) not in (int, float) or not low <= value <= high:
                raise ValueError(Text("A ringworld setting is outside its allowed range."))
            out[key] = float(value)
    sectors = raw.get("ring_sectors", 4)
    if type(sectors) is not int or not 1 <= sectors <= 24:
        raise ValueError(Text("A ringworld setting is outside its allowed range."))
    out["ring_sectors"] = sectors
    screens = raw.get("ring_screens", 1)
    if type(screens) is not int or not 1 <= screens <= 32:
        raise ValueError(Text("A ringworld setting is outside its allowed range."))
    out["ring_screens"] = screens
    for key, allowed in _CHOICES.items():
        choice = raw.get(key, allowed[0])
        if choice not in allowed:
            raise ValueError(Text("A ringworld setting is outside its allowed range."))
        out[key] = choice
    if "ring_path_offsets" in raw:
        from .ring_path import BeltPath, offsets
        bends = offsets(raw["ring_path_offsets"])
        if any(bends):
            if not out["ring_globe"] or out["ring_globe_mode"] != "great_circle":
                raise ValueError(Text("Choose a saved globe and its great circle before bending the belt."))
            BeltPath(bends, math.pi * out["flat_height_km"] / out["flat_width_km"])
            out["ring_path_offsets"] = bends
    inherit = raw.get("ring_globe_biomes", False)
    if not isinstance(inherit, bool):
        raise ValueError(Text("A ringworld setting is outside its allowed range."))
    if inherit and not out["ring_globe_land_mode"].endswith("_biomes"):
        out["ring_globe_land_mode"] += "_biomes"
    if out["ring_globe_land_mode"].endswith("_biomes") and not out["ring_globe"]:
        raise ValueError(Text("Choose a saved globe with terrain."))
    languages = raw.get("generated_languages", True)
    if not isinstance(languages, bool):
        raise ValueError(Text("A ringworld setting is outside its allowed range."))
    out["generated_languages"] = languages
    if "fantasy_enabled" in raw:
        if type(raw["fantasy_enabled"]) is not bool:
            raise ValueError(Text("A ringworld setting is outside its allowed range."))
        out["fantasy_enabled"] = raw["fantasy_enabled"]
    spill = raw.get("ring_spill_mountains", False)
    if not isinstance(spill, bool):
        raise ValueError(Text("A ringworld setting is outside its allowed range."))
    out["ring_spill_mountains"] = spill and out["ring_air_holder"] != "field"
    if out["ring_air_holder"] == "field":
        out["ring_wall_wear"] = "none"
    inset = raw.get("ring_field_inset_km", 0.0)
    if (isinstance(inset, bool) or not isinstance(inset, (int, float)) or not math.isfinite(inset)
            or not 0.0 <= inset <= max_field_inset_km(out["flat_height_km"])):
        raise ValueError(Text("A ringworld setting is outside its allowed range."))
    # Only a field stands in from the edge; walls stand at it.
    out["ring_field_inset_km"] = float(inset) if out["ring_air_holder"] == "field" else 0.0
    transit = raw.get("ring_transit_kmh", DEFAULT_TRANSIT_KMH)
    low, high = LIMITS["ring_transit_kmh"]
    if isinstance(transit, bool) or not isinstance(transit, (int, float)) or not low <= transit <= high:
        raise ValueError(Text("A ringworld setting is outside its allowed range."))
    out["ring_transit_kmh"] = float(transit)
    return omit_unused_ring_choices(out)


def continent_count(grid, cfg):
    """The crust blobs a ring's land is raised from.

    A planet's count grows with its whole area (world/flat_tectonics.py).
    A belt's long way is its mapped length, so its lands are raised one per
    stretch of that length, with room for a second row across a wide belt
    rather than one continent stretched the whole way round. The blob radii
    then follow the area the land asks for, so on a ring they are sized to
    the belt's width.
    """
    along = grid.width_km / 4500.0
    extra = max(0.0, grid.height_km / 2500.0 - 0.6)
    count = round(along + extra)
    # Smaller crust blocks leave more room for passages between islands.
    if cfg.ring_landform in ("many", "isles"):
        count = round(count * 1.5)
    elif cfg.ring_landform == "inland":
        count = round(count * 1.2)
    return int(np.clip(count, 2, 16))


def continental_shelves(grid, cfg, coast_noise):
    """Distribute unequal shelves along one lap, with an island arc off each tip."""
    # At default land share a very narrow belt cannot support a major
    # continent every 4,500 km. Give its continents more length to grow.
    many = cfg.ring_landform == "many"
    # Only a shelf's dry, connected interior qualifies as a continent.
    # Allow room for bays and coastal islands above the 2M km² threshold.
    area_per_shelf = 3.4e6 if many else 3.2e6
    count = min(continent_count(grid, cfg), max(3, round(
        grid.world_area_km2 * cfg.target_land_fraction / area_per_shelf)))
    rng = np.random.default_rng(int(cfg.seed) + 2701)
    lengths = rng.uniform(0.85, 1.15, count) if many else rng.uniform(0.65, 1.35, count)
    lengths *= grid.width_km / lengths.sum()
    start = rng.uniform(0, grid.width_km)
    score = np.full(grid.inside.shape, -np.inf)
    for length in lengths:
        centre = (start + length / 2) % grid.width_km - grid.width_km / 2
        start += length
        east, north = grid.offsets_km(centre, rng.uniform(-0.10, 0.10) * grid.height_km)
        x = east / (length * rng.uniform(0.34, 0.42))
        y = north / (grid.height_km * rng.uniform(0.26, 0.34))
        # Tilt the mainland and bend its long axis. Offset lobes and
        # a narrower tip make capes and bays at the card's scale.
        y = y - rng.uniform(-0.65, 0.65) * x - rng.uniform(-0.65, 0.65) * np.sin(2.8 * x)
        mainland = np.hypot(x, y * np.clip(1 + 0.38 * x, 0.55, 1.6))
        side = rng.choice((-1, 1))
        lobe = np.hypot((x + 0.32) / 0.50, (y - side * 0.54) / 0.72)
        reach = np.minimum(mainland, lobe)
        for tip, offset, radius in ((1.07, 0.54, 0.23), (1.33, 0.77, 0.14)):
            island = np.hypot((x - tip) / radius, (y + side * offset) / (radius * 1.5))
            reach = np.minimum(reach, island)
        score = np.maximum(score, 1 - reach)
    return score + (0.38 + cfg.craton_warp * 1.8) * coast_noise


def continent_floor(grid, cfg, land):
    """The land used for named continents in the saved world and its preview."""
    if cfg.ring_rim_sea_percent > 0 and rim_height(cfg) > 0:
        return land & (wall_profile(grid, cfg.ring_air_holder) == 0)
    return land


def shape_continents(score, grid, cfg, coast_noise, province=None):
    """Bias continental crust before sea-level selection, periodic at the seam."""
    if cfg.ring_landform == "continental" or not cfg.ring_pattern_strength:
        return score
    from . import ring_landforms
    if cfg.ring_landform in ring_landforms.LAYOUTS:
        if province is None:
            province = ring_landforms.province_for(grid, cfg, coast_noise)
        strength = cfg.ring_pattern_strength
        return (1 - strength) * score + strength * (province.crust + .20 * coast_noise)
    seed = int(cfg.seed)
    phase = math.tau * ((cfg.seed * 0.618033988749895) % 1)
    angle = math.tau * grid.x2d_km / grid.width_km
    across = 2 * grid.y2d_km / grid.height_km
    section = cfg.ring_sectors * angle + phase
    wave = np.sin(section)
    # Each seed wanders and breaks its pattern differently, so two seeds of
    # one layout are two lands, not one land moved along the belt.
    centre = (0.20 + 0.06 * (seed % 5)) * wave + 0.20 * coast_noise
    peak = np.clip(np.cos(section), 0.0, 1.0)
    break_power = 5 + (seed * 3) % 4
    if cfg.ring_landform == "braided":
        ridges = np.minimum(abs(across - 0.62 * wave), abs(across + 0.62 * wave))
        # The two braids break into strands where the pattern peaks.
        pattern = -3 * ridges - 2.6 * peak ** break_power
    elif cfg.ring_landform == "strait":
        # Two rim bands broken into stretches, so a long belt is a series
        # of sound-crossed lands, not one band down each side.
        pattern = 1.6 * abs(across - centre) - 2.8 * peak ** break_power
    elif cfg.ring_landform == "many":
        # Narrow sounds at sector boundaries without cutting every mainland
        # in half when the author asks for more sectors than there are shelves.
        return score + cfg.ring_pattern_strength * (0.12 * wave - 0.35 * peak ** 5)
    elif cfg.ring_landform == "inland":
        # Raise the shore around each basin; its outer slopes meet
        # the open ocean. Shift basin centres with the underlying coast.
        basin = np.hypot(1.35 * np.sin(section / 2), (across - centre * 0.6) / 0.72)
        pattern = 1.4 - 4.5 * abs(basin - 0.68)
    else:  # engineered
        # Land laid out by its builders, not raised by plates: one broad,
        # square-shouldered plate per sector, kept off the rims, with a
        # straight sea lane across the whole belt between neighbours. The
        # lanes lie where the sectors meet, so they close round the seam.
        sector = section / math.tau
        along = 2 * np.abs(sector % 1.0 - 0.5)  # 0 mid-plate, 1 in a lane
        # A superellipse: flat in the middle, falling steeply at its sides.
        reach = (along ** 8 + np.abs(across / 0.85) ** 8) ** (1 / 8)
        pattern = 2.4 * (0.8 - reach)
    return (1 - 0.8 * cfg.ring_pattern_strength) * score + cfg.ring_pattern_strength * pattern


#: A field set in from the belt's edges leaves at least this share of the
#: belt's width in its air (each edge's inset is at most half the rest).
FIELD_AIR_SHARE = 0.2


def max_field_inset_km(width_km):
    """The farthest a field may stand in from each edge of a belt
    ``width_km`` wide: a band of :data:`FIELD_AIR_SHARE` of it stays in air."""
    return float(width_km) * (1.0 - FIELD_AIR_SHARE) / 2.0


def field_inset_km(cfg) -> float:
    """How far a field-held ring's field stands in from each edge, km; 0
    for walls, a roof or a field at the edge."""
    if getattr(cfg, "flat_edge", "ring") != "ring" or getattr(cfg, "ring_air_holder", "walls") != "field":
        return 0.0
    return max(0.0, float(getattr(cfg, "ring_field_inset_km", 0.0) or 0.0))


def airless(grid, cfg) -> np.ndarray:
    """The belt's cells outside a field set in from its edges: exposed to
    space, with no air above them (all False where the field stands at the
    edge, or the air is held by walls or a roof)."""
    inset = field_inset_km(cfg) if getattr(grid, "edge", None) == "ring" else 0.0
    if inset <= 0.0:
        return np.zeros((grid.h, grid.w), dtype=bool)
    from_edge = grid.height_km / 2.0 - np.abs(grid.y2d_km)
    return np.asarray(from_edge < inset) & grid.inside


def saved_airless(world_dir, cfg):
    """:func:`airless` for a saved world's grid, from its saved rows'
    distances (``flat_y_km``); None where no strip lies beyond a field."""
    import os
    inset = field_inset_km(cfg)
    path = os.path.join(world_dir, "world_data.npz")
    if inset <= 0.0 or not os.path.exists(path):
        return None
    with np.load(path, allow_pickle=False) as data:
        if "flat_y_km" not in data.files or "flat_inside" not in data.files:
            return None
        inside = np.asarray(data["flat_inside"], dtype=bool)
        rows = np.asarray(data["flat_y_km"], dtype=float).reshape(-1, 1)
    from_edge = float(cfg.flat_height_km) / 2.0 - np.abs(rows)
    space = np.broadcast_to(from_edge < inset, inside.shape) & inside
    return space if space.any() else None


def saved_world_airless(world_dir):
    """:func:`saved_airless` with the world's own saved settings, kept
    until its saved fields or settings change (the map tiles ask often)."""
    import os
    stamps = []
    for name in ("world_config.json", "world_data.npz"):
        try:
            stamps.append(os.stat(os.path.join(world_dir, name)).st_mtime_ns)
        except OSError:
            stamps.append(None)
    return _saved_world_airless(os.path.realpath(world_dir), tuple(stamps))


@functools.lru_cache(maxsize=8)
def _saved_world_airless(world_dir, _stamps):
    import os
    from .config import load_saved_config
    from .manifest import read_json
    cfg = load_saved_config(read_json(os.path.join(world_dir, "world_config.json"), {}) or {})[0]
    if field_inset_km(cfg) <= 0.0:
        return None
    space = saved_airless(world_dir, cfg)
    if space is not None:
        space.setflags(write=False)
    return space


def frame_airless(world_dir, frame, rows=None, cols=None):
    """Which of a continent's or region's ``frame`` cells lie on a ring's
    strip beyond its field, as its tiles' climate reads them: whole rows of
    the world's (world/continent_climate.py ``tile_climate``). ``rows`` and
    ``cols`` (fractional cell positions, centres at whole numbers) ask for
    those points only; the whole frame by default. None where the world has
    no strip, or none of the points lies on it."""
    space = saved_world_airless(world_dir)
    if space is None:
        return None
    strip_rows = space.any(axis=1)
    height = strip_rows.size
    rows = np.arange(frame.h, dtype=float) if rows is None else np.asarray(rows, dtype=float)
    cols = np.arange(frame.w, dtype=float) if cols is None else np.asarray(cols, dtype=float)
    x = frame.x_min_km + (cols + 0.5) * frame.cell_km
    out = np.empty((rows.size, cols.size), dtype=bool)
    # A few million points at a time: a finest region step is 16,384 across.
    chunk = max(1, 2_000_000 // max(cols.size, 1))
    for start in range(0, rows.size, chunk):
        y = frame.y_max_km - (rows[start:start + chunk] + 0.5) * frame.cell_km
        lat, _lon = frame.inverse_km(*np.meshgrid(x, y))
        row = np.floor((90.0 - np.nan_to_num(np.asarray(lat, dtype=float))) / (180.0 / height))
        out[start:start + chunk] = strip_rows[np.clip(row.astype(np.int64), 0, height - 1)]
    return out if out.any() else None


# Ground with no air over it: bare regolith (the Moon's: Bond albedo ~0.12,
# thermal inertia ~55 J m^-2 K^-1 s^-1/2) and a frozen sea's ice (bright and
# conductive). The interior's own heat seeps up at Earth's rate.
VACUUM_GROUND = {"regolith": (0.12, 55.0), "ice": (0.6, 2100.0)}
VACUUM_EMISSIVITY = 0.95
VACUUM_FLOOR_WM2 = 0.09
STEFAN_BOLTZMANN = 5.670374419e-8


def vacuum_day(flux_wm2, daylight, day_hours, ground="regolith", *, steps=192, days=40):
    """An airless surface's temperature through one day, K: shape (steps,)
    + the inputs' broadcast shape.

    With no air there is no greenhouse, no wind and no water vapour to carry
    heat sideways or hold it overnight. The sun (its daily mean ``flux``,
    up for a ``daylight`` share of the day) heats a skin of ground one
    diurnal thermal depth thick; it radiates as a grey body day and night.
    The skin's heat capacity per area is the thermal inertia times
    sqrt(day / pi). Stepped until the day repeats."""
    albedo, inertia = VACUUM_GROUND[ground]
    flux, lit, hours = np.broadcast_arrays(np.asarray(flux_wm2, float),
                                           np.clip(np.asarray(daylight, float), 1e-3, 1.0),
                                           np.asarray(day_hours, float))
    period = np.maximum(hours, 1.0) * 3600.0
    capacity = inertia * np.sqrt(period / math.pi)
    peak = (1.0 - albedo) * flux / lit
    dt = period / steps
    temp = np.maximum((((1.0 - albedo) * flux + VACUUM_FLOOR_WM2)
                       / (VACUUM_EMISSIVITY * STEFAN_BOLTZMANN)) ** 0.25, 30.0)
    phase = (np.arange(steps) + 0.5) / steps
    out = np.empty((steps,) + temp.shape)
    for _day in range(days):
        for step in range(steps):
            # Noon in the middle of the lit share of the day.
            gain = np.where(np.abs(phase[step] - 0.5) < lit / 2.0, peak, 0.0) + VACUUM_FLOOR_WM2
            loss = VACUUM_EMISSIVITY * STEFAN_BOLTZMANN * temp ** 4
            # Implicit in the loss, so a thin skin cannot overshoot.
            temp = temp + dt * (gain - loss) / (capacity + 4.0 * dt * loss / temp)
            out[step] = temp
    return out


def vacuum_months(flux_monthly, daylight_monthly, day_hours, ground="regolith"):
    """Each month's mean, coldest and warmest hour on airless ground, °C,
    for monthly flux and daylight arrays of any shape. Distinct inputs are
    solved once each (a belt's strip has few)."""
    flux = np.round(np.asarray(flux_monthly, float), 1)
    lit = np.round(np.asarray(daylight_monthly, float), 3)
    pairs, back = np.unique(np.stack([flux.ravel(), lit.ravel()]), axis=1, return_inverse=True)
    day = vacuum_day(pairs[0], pairs[1], float(day_hours), ground) - 273.15
    mean, low, high = day.mean(axis=0), day.min(axis=0), day.max(axis=0)
    back = np.asarray(back).ravel()
    return tuple(values[back].reshape(flux.shape) for values in (mean, low, high))


def wall_width_share(holder):
    return 0.08 if holder == "terraces" else 0.04


def wall_profile(grid, holder="walls"):
    """Fraction of full wall height across a rim, highest at the last cell."""
    inset = (grid.height_km - grid.cell_km) / 2 - np.abs(grid.y2d_km)
    slope = np.clip(1 - inset / (wall_width_share(holder) * grid.height_km), 0, 1)
    return np.ceil(4 * slope) / 4 if holder == "terraces" else slope


def rim_height(cfg):
    """The built wall height. A transparent field leaves the floor edge open."""
    if cfg.ring_air_holder == "field":
        return 0.0
    if cfg.ring_wall_wear == "weathered":
        return 0.90 * cfg.ring_rim_height_m
    if cfg.ring_wall_wear == "ancient":
        return 0.70 * cfg.ring_rim_height_m
    return cfg.ring_rim_height_m


def editable_floor(grid, cfg):
    """Keep wall, reserved channel, spillways and sediment fans in their rim."""
    height = rim_height(cfg)
    wall = wall_width_share(cfg.ring_air_holder)*grid.height_km if height else 0.
    inset = (grid.height_km-grid.cell_km)/2 - np.abs(grid.y2d_km) - wall
    sea = max(grid.cell_km, grid.height_km*cfg.ring_rim_sea_percent/100) if cfg.ring_rim_sea_percent else 0.
    protected = sea
    if cfg.ring_edge_treatment != 'natural':
        protected += math.ceil(wall/grid.cell_km)*grid.cell_km-wall + max(3*grid.cell_km, .08*grid.height_km)
    if cfg.ring_spill_mountains and height:
        protected = max(protected, 2*max(2*grid.cell_km, .05*grid.height_km))
    return inset > protected


def finish_rims(grid, cfg, elevation, coast_noise):
    """Shape the two physical ends while keeping the longitudinal seam open."""
    wall = wall_profile(grid, cfg.ring_air_holder)
    height = rim_height(cfg)
    spill = (spill_mountains(grid, cfg, coast_noise, elevation)
             if getattr(cfg, "ring_spill_mountains", False) and height > 0 else None)
    wall_width = wall_width_share(cfg.ring_air_holder) * grid.height_km if height > 0 else 0
    inset = (grid.height_km - grid.cell_km) / 2 - np.abs(grid.y2d_km) - wall_width
    if cfg.ring_edge_treatment != "natural":
        # Start the shore at the inland edge of the reserved sea. Keep at
        # least one open row there even on a coarse candidate grid.
        sea = max(grid.cell_km, grid.height_km * cfg.ring_rim_sea_percent / 100) if cfg.ring_rim_sea_percent else 0
        reach = max(3 * grid.cell_km, 0.08 * grid.height_km)
        # Put the start on an actual floor row, including when the wall
        # occupies a fraction of the last cell before the shoreline.
        first_floor = math.ceil(wall_width / grid.cell_km) * grid.cell_km - wall_width
        inland = np.clip((inset - first_floor - sea) / reach, 0, 1)
        if cfg.ring_edge_treatment == "shelves":
            shore = -60.0
        else:
            # Whole repeats round the belt keep the chutes open at the seam.
            # Opposite shores have their own headlands.
            phase = math.tau * ((cfg.seed % 997) / 997 + cfg.ring_sectors * grid.x2d_km / grid.width_km)
            wave = np.cos(phase + np.where(grid.y2d_km < 0, math.pi / 2, 0))
            shore = 400 * wave
        elevation = np.where(inland < 1, shore * (1 - inland) + elevation * inland, elevation)
        if sea:
            elevation = np.where(inset <= sea, np.minimum(elevation, -60), elevation)
    elif cfg.ring_rim_sea_percent > 0:
        sea = max(grid.cell_km, grid.height_km * cfg.ring_rim_sea_percent / 100)
        # Keep the requested minimum channel, then taper the coast at a
        # varying distance from the wall using the belt's own periodic noise.
        shore = sea * (1 + np.clip(0.5 + 2 * coast_noise, 0, 1))
        blend = np.clip((inset - shore) / (2 * sea), 0, 1)
        blend = blend**2 * (3 - 2 * blend)
        elevation = np.minimum(elevation, -450) * (1 - blend) + elevation * blend
    if spill is not None:
        elevation = np.where(spill > 0, np.maximum(elevation, spill), elevation)
    if height > 0 and cfg.ring_air_holder == "terraces":
        elevation = np.where(wall > 0, height * wall, elevation)
    elif height > 0:
        elevation = np.where(wall > 0, (1 - wall) * np.maximum(elevation, 0)
                             + height * wall, elevation)
    return elevation


def globe_belt(grid, cfg, destination=None):
    """Sample the band around an oriented great circle. A built ring keeps
    its own elevation source so renaming or removing the globe cannot change a rebuild."""
    return globe_floor(grid, cfg, destination)[0]


@dataclass
class GlobeSource:
    elevation: np.ndarray
    biomes: np.ndarray | None
    lakes: np.ndarray | None
    custom_biomes: tuple
    #: The finer heights a built ring reads along its belt, on a globe grid
    #: whole times finer than ``elevation`` (world/ring_globe_detail.py), and
    #: how they were made ("observed" or "resimulated"); None reads ``elevation``.
    fine: np.ndarray | None = None
    fine_kind: str = ""


def read_globe_source(cfg, destination=None):
    """Keep the opt-in biome ids and their vocabulary beside the exact height source."""
    from pathlib import Path
    from zipfile import BadZipFile
    from .manifest import read_json
    from .custom_biomes import normalise
    from .paths import worlds_root
    from .windows_safe import open_shared, replacing

    source_id = cfg.ring_globe
    if not source_id or source_id in (".", "..") or any(c in source_id for c in "/\\:") or Path(source_id).name != source_id:
        raise ValueError(Text("Choose a saved globe with terrain."))
    snapshot = Path(destination) / "ring-globe-source.npz" if destination else None
    inherit = cfg.ring_globe_land_mode.endswith("_biomes")
    elevation = biomes = lakes = None
    custom = ()
    reused = False
    if snapshot is not None and snapshot.is_file():
        with np.load(snapshot, allow_pickle=False) as kept:
            if str(kept["source_id"]) == source_id:
                reused = True
                elevation = kept["elevation"]
                if inherit:
                    if "biome_id" not in kept:
                        raise ValueError(Text("This ring’s saved globe snapshot contains only heights. Choose ring climate for its land biomes."))
                    biomes = kept["biome_id"]
                    if "lake" in kept:
                        lakes = kept["lake"]
                    if "custom_biomes" in kept:
                        custom = tuple(normalise(str(kept["custom_biomes"])))
    if elevation is None:
        root = worlds_root().resolve()
        folder = (root / source_id).resolve()
        data = (folder / "world_data.npz").resolve()
        config = (folder / "world_config.json").resolve()
        if (folder.parent != root or data.parent != folder or config.parent != folder
                or not data.is_file()):
            raise ValueError(Text("Choose a saved globe with terrain."))
        source_config = read_json(str(config), {}) or {}
        if source_config.get("world_shape", "globe") != "globe":
            raise ValueError(Text("Choose a saved globe with terrain."))
        try:
            with open_shared(data, "rb") as handle, np.load(handle, allow_pickle=False) as archive:
                elevation = np.asarray(archive["elevation"], dtype=np.float32)
                if elevation.ndim != 2 or not elevation.size or not np.isfinite(elevation).all():
                    raise ValueError
                if "land" in archive:
                    land = archive["land"]
                    if land.shape != elevation.shape:
                        raise ValueError
                    elevation = np.where(land, np.maximum(elevation, 0.5), np.minimum(elevation, -0.5))
                if inherit and "biome_id" in archive:
                    biomes = archive["biome_id"]
                    if "lake" in archive:
                        lakes = np.asarray(archive["lake"], dtype=bool)
                    custom = tuple(normalise(source_config.get("custom_biomes")))
        except (OSError, KeyError, BadZipFile, ValueError) as error:
            raise ValueError(Text("Choose a saved globe with terrain.")) from error
    if inherit and (biomes is None or biomes.shape != elevation.shape or biomes.dtype.kind not in "iu"
                    or (lakes is not None and lakes.shape != elevation.shape)):
        raise ValueError(Text("This globe has no usable biome map. Choose ring climate for its land biomes."))
    if snapshot is not None and not reused:
        extra = {"biome_id": biomes} if inherit else {}
        if lakes is not None:
            extra["lake"] = lakes
        if custom:
            extra["custom_biomes"] = json.dumps(custom, ensure_ascii=False)
        with replacing(snapshot, suffix=".npz") as temporary:
            np.savez_compressed(temporary, source_id=source_id, elevation=elevation, **extra)

    return GlobeSource(elevation, biomes, lakes, custom)


def globe_floor(grid, cfg, destination=None, *, source=None):
    """Sample heights and discrete land classes on the same globe pixel centres.

    A built ring (``destination`` given) reads the globe at its own detail
    along its belt, as its build kept it (world/ring_globe_detail.py
    ``detailed``; the build makes it): heights and land from the finer
    source, the biomes the saved globe's nearest cell's. The candidate
    preview, with no destination, reads the saved cells."""
    from .map_tiles import _sample_points
    if source is None:
        source = read_globe_source(cfg, destination)
    if destination is not None and source.fine is None:
        from .ring_globe_detail import detailed
        source = detailed(source, grid, cfg, destination, make=False)
    lon, lat = globe_coordinates(grid, cfg)
    rows, columns = source.elevation.shape
    sx = (lon / math.tau + 0.5) * columns - 0.5
    sy = (0.5 - lat / math.pi) * rows - 0.5
    heights = source.elevation if source.fine is None else source.fine
    scale = heights.shape[1] // columns
    fx = (lon / math.tau + 0.5) * heights.shape[1] - 0.5
    fy = (0.5 - lat / math.pi) * heights.shape[0] - 0.5
    sampled = _sample_points(heights, fx, fy) if scale > 1 else _sample_points(source.elevation, sx, sy)
    ground = sampled
    if cfg.ring_globe_land_mode in ("adjusted", "adjusted_biomes"):
        # Re-level the copied sea (as a globe with more or less water would
        # stand) so the open floor, the rim walls left out, holds the land
        # share asked for; the rim seas then take their own small share.
        floor = grid.inside & (wall_profile(grid, cfg.ring_air_holder) == 0) if rim_height(cfg) > 0 else grid.inside
        share = float(np.clip(cfg.target_land_fraction, 0.05, 0.9))
        sampled = sampled - float(np.quantile(sampled[floor], 1.0 - share))
    biomes = None
    if source.biomes is not None:
        ids = _sample_points(source.biomes, sx, sy, nearest=True)
        # Read finer, the ring's own land is the globe's dry ground.
        dry = (_sample_points(source.elevation, sx, sy, nearest=True) > 0 if scale == 1
               else ground > 0)
        if source.lakes is not None:
            dry &= ~_sample_points(source.lakes, sx, sy, nearest=True).astype(bool)
        from .biomes import BIOME_INDEX
        known = (ids >= BIOME_INDEX["salt_pan"]) & (ids < BIOME_INDEX["custom_1"])
        for row in source.custom_biomes:
            known |= ids == BIOME_INDEX[row["id"]]
        valid = dry & known
        biomes = np.full(ids.shape, -1, dtype=np.int16)
        biomes[valid] = ids[valid]
    return sampled, biomes


def globe_coordinates(grid, cfg):
    """Each cell's (longitude, latitude) on the source globe, radians.

    ``great_circle`` rotates an equatorial band about its ascending node:
    the two ends coincide, including for meridians through both poles, and
    the belt keeps the globe's own scale, so a belt as wide as the globe is
    round covers it. ``full_wrap`` lays the whole globe on the belt as an
    equirectangular map: longitude round the ring, the poles along the
    rims. Its two directions are scaled apart unless the belt is half as
    wide as it is round (:func:`globe_stretch`). ``ring_globe_phase_deg``
    slides the source past the seam in both."""
    along = grid.x2d_km * math.tau / grid.width_km + math.radians(cfg.ring_globe_phase_deg)
    if cfg.ring_globe_mode == "full_wrap":
        lat = (math.pi / 2) * grid.y2d_km / (grid.height_km / 2)
        return along + math.radians(cfg.ring_node_deg), lat
    across = grid.y2d_km * math.tau / grid.width_km
    tilt = math.radians(cfg.ring_inclination_deg)
    if any(getattr(cfg, "ring_path_offsets", ())):
        from .ring_path import BeltPath
        path = BeltPath(cfg.ring_path_offsets, math.pi * grid.height_km / grid.width_km)
        columns = grid.x_km if hasattr(grid, "x_km") else grid.x2d_km
        centre, normal = path.frame(columns / grid.width_km + 0.5, math.radians(cfg.ring_globe_phase_deg))
        c, s = np.cos(across), np.sin(across)
        x, y, z = (c * axis + s * side for axis, side in zip(centre, normal))
    else:
        x = np.cos(across) * np.cos(along)
        y = np.cos(across) * np.sin(along)
        z = np.sin(across)
    lat = np.arcsin(np.clip(y * math.sin(tilt) + z * math.cos(tilt), -1, 1))
    lon = np.arctan2(y * math.cos(tilt) - z * math.sin(tilt), x) + math.radians(cfg.ring_node_deg)
    return lon, lat


def globe_stretch(circumference_km, width_km):
    """How many times more a whole globe wrapped onto a belt is squeezed
    north to south than east to west: its equator is twice as long as a
    meridian from pole to pole, the belt ``circumference / width`` times."""
    return circumference_km / (2 * width_km)


def vary_land(settings, seed):
    """Four reproducible choices around the validated brief for a generated belt."""
    rng = np.random.default_rng(seed + 7919)
    # Consecutive seeds visit distinct layouts regardless of the starting seed.
    landform = LANDFORMS[seed % len(LANDFORMS)]
    return {
        "ring_landform": landform,
        "ring_sectors": int(np.clip(settings["ring_sectors"] + rng.integers(-2, 4), 1, 24)),
        "ring_pattern_strength": round(float(np.clip(
            settings.get("ring_pattern_strength", 0.75) + rng.uniform(-0.25, 0.25), 0, 1)), 2),
        "target_land_fraction": round(float(np.clip(
            settings["target_land_fraction"] + rng.uniform(-0.12, 0.12), 0.05, 0.9)), 3),
    }


def land_summary(grid, land, cfg):
    """Use the same physical continent threshold and rim exclusion as the Library."""
    from .analysis import landmass_counts
    from .config import SETTING_CHOICES
    from .contact import label_landmasses
    labels = label_landmasses(continent_floor(grid, cfg, land))
    areas = np.bincount(labels[labels >= 0]) * grid.cell_km ** 2
    continents, _ = landmass_counts(areas.round(1))
    return {"label": dict(SETTING_CHOICES["ring_landform"])[cfg.ring_landform],
            "continents": continents}


def candidate(request):
    """Draw a Ringworld candidate from its normalized workshop request."""
    from .flat_workshop import candidate as draw_candidate
    return draw_candidate(request)


def properties(cfg):
    radius = cfg.ring_radius_km or cfg.flat_width_km / math.tau
    hours = cfg.ring_spin_hours or math.tau * math.sqrt(radius * 1000 / cfg.gravity) / 3600
    speed = math.tau * radius * 1000 / (hours * 3600)
    return {"landform": cfg.ring_landform, "sectors": cfg.ring_sectors,
            "pattern_strength": cfg.ring_pattern_strength, "radius_km": radius, "circumference_km": cfg.flat_width_km,
            "width_km": cfg.flat_height_km, "gravity_ms2": cfg.gravity,
            "speed_kms": speed / 1000, "rotation_hours": hours, "rpm": 1 / (hours * 60),
            "spin_gravity_ms2": speed ** 2 / (radius * 1000), "physics_note": cfg.ring_physics_note,
            "light_source": cfg.ring_light_source,
            "rim_height_m": rim_height(cfg), "air_holder": cfg.ring_air_holder,
            "daylight_fraction": 0.5 if cfg.ring_light_source == "orbital" else cfg.ring_daylight,
            "screens": 0 if cfg.ring_light_source == "orbital" else cfg.ring_screens,
            "rotation_direction": cfg.rotation_direction,
            "cycle_hours": hours if cfg.ring_light_source == "orbital" else cfg.day_length_hours, "lamp_wm2": cfg.stellar_irradiance_wm2,
            **({"keel_thickness_km": cfg.ring_keel_thickness_km} if cfg.ring_keel_thickness_km > 0 else {}),
            **({"field_inset_km": field_inset_km(cfg)} if field_inset_km(cfg) > 0 else {})}


#: The rim transit a new ring's Journey Lab offers, km/h (a maglev's pace),
#: and the spacing of its spokes across the belt, km.
DEFAULT_TRANSIT_KMH = 600
TRANSIT_SPOKE_KM = 200

#: Air: molar mass (kg/mol) and the gas constant (J/(mol K)).
AIR_MOLAR_KG = 0.0289644
GAS_CONSTANT = 8.314462618
#: Below this share of its air held by the rims, a ring's readout warns.
AIR_HELD_WARNING = 0.99
#: The surface temperature Create assumes before a ring is built (15 °C).
NOMINAL_SURFACE_K = 288.15

#: Specific strength (tensile strength over density, J/kg) of the materials a
#: ring's floor could be spun from, weakest first: high-strength steel
#: (~2 GPa at 7.9 g/cm3), aramid fibre such as Kevlar 49 (~3.6 GPa at 1.44),
#: carbon fibre (~6.4 GPa at 1.8) and carbon nanotubes as measured in single
#: tubes (~63 GPa at 1.34). Anything stronger is beyond known materials.
MATERIALS = (("steel", 2.5e5), ("kevlar", 2.5e6), ("carbon_fibre", 3.5e6),
             ("nanotubes", 4.7e7))

#: The ring's load-bearing floor is taken as this many km of its own material.
#: A foundation keel beneath the floor is dead mass the floor's hoop tension
#: also carries, so it raises the specific strength the floor needs.
FLOOR_STRUCTURE_KM = 1.0


def hoop_specific_strength(speed_kms, keel_km=0.0):
    """The specific strength a ring's floor needs, J/kg.

    A thin ring carrying only itself needs ``v**2`` (the classic hoop
    tension of a rotating ring). A keel beneath the floor adds mass to every
    metre of the floor's hoop tension without adding tensile area: with the
    floor a :data:`FLOOR_STRUCTURE_KM`-thick slab of the chosen material, a
    ``keel_km`` foundation raises the need to
    ``v**2 * (1 + keel_km / FLOOR_STRUCTURE_KM)``.
    """
    return (speed_kms * 1000) ** 2 * (1 + max(0.0, float(keel_km)) / FLOOR_STRUCTURE_KM)


def scale_height_km(gravity, temperature_k):
    """The isothermal atmosphere's scale height H = R T / (M g), km."""
    return GAS_CONSTANT * temperature_k / (AIR_MOLAR_KG * gravity) / 1000


def air_retained(rim_m, gravity, radius_km, temperature_k):
    """The share of an isothermal atmosphere's mass below the rim walls' tops.

    On a spinning floor of radius R with gravity g, the air at height h feels
    the centrifugal potential Phi(h) = g (h - h**2 / 2R) (gravity falls
    linearly to nothing on the axis). The isothermal barometric law gives a
    density proportional to exp(-Phi / (R_s T)) with R_s = R / M, and the
    column narrows with the cylinder as (R - h), so the mass below h is
    exactly proportional to 1 - exp(-Phi(h) / (R_s T)). Over the whole
    column to the axis, Phi(R) = g R / 2:

        retained = (1 - exp(-Phi(h_wall) / R_s T)) / (1 - exp(-g R / 2 R_s T))

    For walls far lower than the radius this is the familiar
    1 - exp(-h / H) with H = R_s T / g; walls as tall as the radius close
    the cylinder's ends and hold all of it. The air above the walls' tops is
    the air that spills off the rims into space.
    """
    radius_m = radius_km * 1000
    if rim_m >= radius_m:
        return 1.0
    if rim_m <= 0:
        return 0.0
    rst = GAS_CONSTANT * temperature_k / AIR_MOLAR_KG
    potential = gravity * (rim_m - rim_m * rim_m / (2 * radius_m))
    return -math.expm1(-potential / rst) / -math.expm1(-gravity * radius_m / (2 * rst))


def gravity_at(height_m, gravity, radius_km):
    """Spin gravity at a height above the floor: it falls in proportion to
    the distance from the axis, g (R - h) / R."""
    return gravity * max(0.0, 1 - height_m / (radius_km * 1000))


def weight_change(ground_kmh, speed_kms, radius_km, gravity):
    """A traveller's weight on the floor at a ground speed along the spin, as
    shares of their weight at rest: (spinward, antispinward). Moving with the
    spin adds to their speed round the axis, (V + u)**2 / R; against it
    takes from it."""
    u = ground_kmh / 3.6
    v = speed_kms * 1000
    radius_m = radius_km * 1000
    return (((v + u) ** 2 - v * v) / radius_m / gravity,
            ((v - u) ** 2 - v * v) / radius_m / gravity)


def engineering(spec, rim_m, temperature_k=NOMINAL_SURFACE_K, peak_m=None, transit_kmh=DEFAULT_TRANSIT_KMH):
    """What holding the habitat together asks: its air, its floor's material,
    its stability, its gravity with height and a traveller's weight.

    ``spec`` is :func:`properties`. The floor's hoop stress: a thin ring
    spinning at rim speed v carries a tension whose specific strength
    (strength over density) must be at least v**2 (J/kg), before the weight
    of the soil, seas and air it holds up. A keel beneath the floor adds its
    mass to that tension (:func:`hoop_specific_strength`). An author's
    override (another source of gravity) is reported, never refused."""
    radius = spec["radius_km"]
    gravity = spec["gravity_ms2"]
    held = 1.0 if spec.get("air_holder") in ("field", "dome") else air_retained(rim_m, gravity, radius, temperature_k)
    need = hoop_specific_strength(spec["speed_kms"], spec.get("keel_thickness_km", 0.0))
    material = next((name for name, strength in MATERIALS if strength >= need), "beyond")
    belt = spec["width_km"]
    out = {
        "air_retained": held, "air_warning": held < AIR_HELD_WARNING,
        "closed_ends": spec.get("air_holder") == "dome" or rim_m >= radius * 1000,
        "scale_height_km": scale_height_km(gravity, temperature_k),
        "air_temperature_c": temperature_k - 273.15, "rim_height_m": rim_m,
        "hoop_specific_strength_jkg": need, "material": material,
        "materials": [{"material": name, "specific_strength_jkg": strength, "enough": strength >= need}
                      for name, strength in MATERIALS],
        # A ring round its own sun drifts off-centre unless thrusters hold it
        # (Niven's ring is unstable in the ring's plane); a free-flying one
        # orbits as one body.
        "encircles_star": spec.get("light_source", "central") == "central",
        # A thin cylinder spins steadily about its axis only while that axis
        # has the largest moment of inertia: R**2 > R**2 / 2 + L**2 / 12.
        "spin_axis_stable": belt < math.sqrt(6) * radius,
        "author_override": bool(spec.get("physics_note")) or abs(spec.get("spin_gravity_ms2", gravity) - gravity) > 1e-6 * gravity,
        "transit_kmh": transit_kmh,
        "sediment_trapped": True,
    }
    spinward, antispinward = weight_change(transit_kmh, spec["speed_kms"], radius, gravity)
    out["transit_weight_change"] = {"spinward": spinward, "antispinward": antispinward}
    if transit_kmh > 0:
        out["transit_hours_round"] = spec["circumference_km"] / transit_kmh
    if peak_m is not None:
        out["peak_m"] = peak_m
        out["peak_gravity_ms2"] = gravity_at(peak_m, gravity, radius)
    return out


def rim_transit_zones(config, shape):
    """Where a saved ring's rim transit runs, and the rim seas a traveller
    crosses by boat to reach it, as (h, w) masks for ``config`` (its saved
    settings), with its pace (km/h): the line runs along each rim wall's
    band, with spokes straight across the belt every
    :data:`TRANSIT_SPOKE_KM` (bridged over the seas) so no town is more than
    half that from a station; the boats cross the seas inside the walls.
    None off a ring or without a transit."""
    if config.get("world_shape") != "flat" or config.get("flat_edge") != "ring":
        return None
    speed = config.get("ring_transit_kmh", DEFAULT_TRANSIT_KMH)
    if not isinstance(speed, (int, float)) or speed <= 0:
        return None
    rows, columns = shape
    height_km = float(config.get("flat_height_km") or DEFAULTS["flat_height_km"])
    cell_km = height_km / rows
    y_km = height_km / 2 - (np.arange(rows) + 0.5) * cell_km
    inset = (height_km - cell_km) / 2 - np.abs(y_km)
    wall = 0.0 if config.get("ring_air_holder") == "field" else wall_width_share(config.get("ring_air_holder")) * height_km
    if config.get("ring_air_holder") == "terraces" and config.get("ring_rim_height_m") == 0:
        wall = 0.0
    sea = height_km * float(config.get("ring_rim_sea_percent") or 0.0) / 100
    width_km = float(config.get("flat_width_km") or DEFAULTS["flat_width_km"])
    spacing = max(1, round(min(TRANSIT_SPOKE_KM, width_km / 8) / (width_km / columns)))
    spokes = np.arange(columns) % spacing == 0
    line = (inset < max(wall, cell_km / 2))[:, None] | spokes[None, :]
    ferry = inset < wall + max(3 * sea, 2 * cell_km)
    return line, np.broadcast_to(ferry[:, None], shape).copy(), float(speed)


def spill_mountains(grid, cfg, coast_noise, elevation):
    """Seeded sediment fans against the rims, with open sea between ranges."""
    wall_width = wall_width_share(cfg.ring_air_holder) * grid.height_km
    y = grid.y2d_km[:, 0]
    inset = (grid.height_km - grid.cell_km) / 2 - np.abs(y) - wall_width
    reach = max(2 * grid.cell_km, 0.05 * grid.height_km)
    count = max(3, round(grid.width_km / (4 * reach)))
    spacing = grid.width_km / count
    cap = min(rim_height(cfg) / 3, cfg.max_orogeny_m)
    rng = np.random.default_rng(cfg.seed)
    field = np.zeros_like(elevation, dtype=np.float64)
    for sign in (-1, 1):
        # Look inland of the wall before the artificial rim channel is cut.
        # A fan can join nearby land, but a wide sea stays clear.
        rim = y * sign > 0
        inland = rim & (inset >= reach) & (inset < 2 * reach)
        if not inland.any():
            continue
        land = (elevation[inland] > 0).mean(axis=0)
        weights = (1, 4, 6, 4, 1)
        shore = sum(weight * np.roll(land, shift)
                    for shift, weight in zip(range(-2, 3), weights)) / sum(weights)
        rows = rim & (inset < 2 * reach)
        down = np.clip(inset[rows, None] / (2 * reach), 0, 1)
        x = (grid.x2d_km[:1] + rng.uniform(0, spacing)) % grid.width_km
        band = (x / spacing).astype(int)
        # Shifting each centre by up to 15% gives neighbouring gaps from
        # 70% to 130% of the nominal spacing, including across the seam.
        centres = (np.arange(count) + 0.5 + rng.uniform(-0.15, 0.15, count)) * spacing
        heights = rng.uniform(0.45, 1.0, count) * cap
        lean = rng.uniform(-0.23, 0.23, count) * spacing
        fan = np.zeros_like(field[rows])
        for neighbour in (-1, 0, 1):
            peak = (band + neighbour) % count
            centre = centres[peak] + lean[peak] * down
            gap = (x - centre + grid.width_km / 2) % grid.width_km - grid.width_km / 2
            breadth = spacing * (0.19 + 0.19 * down)
            shoulder = np.maximum(1 - (gap / breadth) ** 2, 0)
            fan = np.maximum(fan, heights[peak] * shoulder**2)
        slope = (1 - down) ** 2
        texture = np.clip(0.9 + 0.1 * coast_noise[rows], 0.8, 1.0)
        field[rows] = fan * slope * texture * shore[None, :]
    return field


def sunlight(grid, cfg, *, eclipse=None, orbital_season=None):
    from .flat_sun import FlatSunlight, MONTHS
    habitat = properties(cfg)
    radius = habitat["radius_km"]
    if eclipse is None and orbital_season is None:
        if cfg.ring_light_source == "orbital":
            gain = ORBITAL_GAIN
        elif cfg.ring_light_source == "distributed":
            gain = cfg.ring_daylight
        elif lamp_moves(cfg):
            # The lamp off the ring's plane, by month: the same law with the
            # floor measured from the point beneath it.
            north_km = np.array([lamp_north_km(cfg, radius, math.tau * (month + 0.5) / MONTHS)
                                 for month in range(MONTHS)])
            gain = (radius / np.hypot(radius, grid.y2d_km[None] - north_km[:, None, None])) ** 3 * cfg.ring_daylight
        else:
            gain = (radius / np.hypot(radius, grid.y2d_km)) ** 3 * cfg.ring_daylight
        flux = cfg.stellar_irradiance_wm2 * gain
        shape = (MONTHS, grid.h, grid.w)
        return FlatSunlight(np.broadcast_to(flux, shape), np.full(shape, habitat["daylight_fraction"]),
                            cfg.ring_light_source, (0.0,) * MONTHS)

    shape = (MONTHS, grid.h, grid.w)
    if orbital_season is not None and cfg.ring_light_source in ("central", "orbital"):
        from .ring_system import orbital_season_declination_deg
        phases = [math.tau * (month + 0.5) / MONTHS for month in range(MONTHS)]
        if cfg.ring_light_source == "central":
            base_dec = [lamp_declination_deg(cfg, ph) if lamp_moves(cfg) else 0.0 for ph in phases]
            north_km = np.array([
                radius * math.tan(math.radians(base_dec[m] + orbital_season_declination_deg(orbital_season, phases[m])))
                for m in range(MONTHS)
            ], dtype=np.float64)
            gain = (radius / np.hypot(radius, grid.y2d_km[None] - north_km[:, None, None])) ** 3 * cfg.ring_daylight
        else:
            north_km = np.array([
                radius * math.tan(math.radians(orbital_season_declination_deg(orbital_season, ph)))
                for ph in phases
            ], dtype=np.float64)
            base_y = (radius / np.hypot(radius, grid.y2d_km[None])) ** 3
            tilted_y = (radius / np.hypot(radius, grid.y2d_km[None] - north_km[:, None, None])) ** 3
            gain = ORBITAL_GAIN * (tilted_y / np.maximum(base_y, 1e-12))
    elif cfg.ring_light_source == "orbital":
        gain = np.full(shape, ORBITAL_GAIN, dtype=np.float64)
    elif cfg.ring_light_source == "distributed":
        gain = np.full(shape, cfg.ring_daylight, dtype=np.float64)
    elif lamp_moves(cfg):
        north_km = np.array([lamp_north_km(cfg, radius, math.tau * (month + 0.5) / MONTHS)
                             for month in range(MONTHS)])
        gain = (radius / np.hypot(radius, grid.y2d_km[None] - north_km[:, None, None])) ** 3 * cfg.ring_daylight
    else:
        gain = np.broadcast_to((radius / np.hypot(radius, grid.y2d_km)) ** 3 * cfg.ring_daylight, shape).copy()

    flux = cfg.stellar_irradiance_wm2 * np.asarray(gain, dtype=np.float64)
    daylight = np.full(shape, habitat["daylight_fraction"], dtype=np.float64)
    if eclipse is not None:
        from .ring_system import eclipse_monthly_transmission
        year_days = float(getattr(cfg, "year_length_days", 365.25) or 365.25)
        trans = eclipse_monthly_transmission(grid, eclipse, months=MONTHS, year_days=year_days)
        flux = flux * trans
        daylight = daylight * np.clip(0.35 + 0.65 * trans, 0.0, 1.0)
    return FlatSunlight(flux, daylight, cfg.ring_light_source, (0.0,) * MONTHS)


def lamp_moves(cfg):
    """Whether a central lamp sits off the ring's plane at some time of year.
    A distant sun or lamps along the floor have no place on the axis."""
    return cfg.ring_light_source == "central" and bool(cfg.ring_lamp_offset_deg or cfg.ring_lamp_swing_deg)


def lamp_declination_deg(cfg, phase):
    """The lamp's height above the ring's plane, seen from the floor's
    midline, at a phase of the year (radians from its start): its steady
    offset plus a sinusoidal bob along the axis, one swing a year."""
    return cfg.ring_lamp_offset_deg + cfg.ring_lamp_swing_deg * math.sin(phase)


def lamp_north_km(cfg, radius_km, phase):
    """How far north of the ring's plane the central lamp stands, km.

    A lamp on the spin axis lights a floor at radius R and distance y from
    the point beneath it with flux S (R / sqrt(R**2 + y**2))**3: the inverse
    square of the slant distance times the cosine of its incidence on a floor
    facing the axis. Moving the lamp along the axis moves that point, so the
    brightest strip shifts toward one rim and, with a yearly bob, swings
    from rim to rim as seasons. The rim walls' own shadows are left out."""
    return radius_km * math.tan(math.radians(lamp_declination_deg(cfg, phase)))


def floor_sunlight_wm2(cfg):
    """The light the belt's floor gets averaged over day, night, the year
    and rim to rim, W/m2: :func:`sunlight` in closed form. Under a central
    lamp the falloff ``(R / sqrt(R**2 + y**2))**3`` integrates across the
    belt to ``R / W [s / sqrt(1 + s**2)]`` between its rims at ``s = y / R``."""
    from .flat_sun import MONTHS
    if cfg.ring_light_source == "orbital":
        return cfg.stellar_irradiance_wm2 * ORBITAL_GAIN
    if cfg.ring_light_source == "distributed":
        return cfg.stellar_irradiance_wm2 * cfg.ring_daylight
    radius = cfg.ring_radius_km or cfg.flat_width_km / math.tau
    half = cfg.flat_height_km / 2

    def across(north):
        low, high = (-half - north) / radius, (half - north) / radius
        return radius / cfg.flat_height_km * (high / math.hypot(1, high) - low / math.hypot(1, low))
    norths = ([lamp_north_km(cfg, radius, math.tau * (month + 0.5) / MONTHS) for month in range(MONTHS)]
              if lamp_moves(cfg) else [0.0])
    return cfg.stellar_irradiance_wm2 * cfg.ring_daylight * sum(map(across, norths)) / len(norths)


def snowball_floor_wm2(cfg):
    """The floor light below which a belt has no warm state, W/m2.

    A belt is narrower than the air's heat reach and seasonless, so it is
    nearly one temperature rim to rim and its ice is all or nothing
    (world/flat_climate.py RING_ALBEDO_PASSES): the warm state is lost when
    the belt's ice-free balance ``S (1 - ALBEDO) = A + B T`` reaches the top
    of the freezing ramp, 0 °C. Measured cliffs sit 0-2 % above this line
    (a lamp's dimmer rims freeze a little sooner)."""
    from .flat_climate import ALBEDO, FREEZE_RAMP_C, OLR_A, OLR_B
    greenhouse = float(getattr(cfg, "atmospheric_greenhouse_c", 0.0) or 0.0)
    return (OLR_A - OLR_B * greenhouse + OLR_B * FREEZE_RAMP_C[0]) / (1 - ALBEDO)


def clock_offset(cfg, x_fraction):
    direction = -1 if cfg.rotation_direction == "retrograde" else 1
    screens = 1 if cfg.ring_light_source == "orbital" else cfg.ring_screens
    return direction * screens * x_fraction


def lit_at(x_fraction, clock_fraction, daylight):
    phase = (clock_fraction + x_fraction) % 1.0
    return np.abs(phase - 0.5) <= daylight / 2


def portrait(relief, cfg):
    """Orthographic view of the actual mapped belt, textured on its inside."""
    from PIL import Image
    texture = np.asarray(relief.convert("RGB"))
    width, height = 600, 340
    radius = cfg.ring_radius_km or cfg.flat_width_km / math.tau
    half_belt = cfg.flat_height_km / (2 * radius)
    # Keep a clear sightline through the opening even on the widest belts.
    tilt = math.atan(half_belt + 0.65)
    cs, sn = math.cos(tilt), math.sin(tilt)
    scale = min((width - 16) / 2, (height - 16) / (2 * (sn + cs * half_belt)))
    py, px = np.indices((height, width))
    x = (px + .5 - width / 2) / scale
    y = (height / 2 - py - .5) / scale
    z = np.sqrt(np.maximum(0, 1 - x * x))
    rgba = np.zeros((height, width, 4), dtype=np.uint8)
    for side in (-1, 1):
        depth = side * z
        across = (y + depth * sn) / cs
        on = (np.abs(x) <= 1) & (np.abs(across) <= half_belt)
        col = ((np.arctan2(x, depth) / math.tau + .5) * texture.shape[1]).astype(int) % texture.shape[1]
        row = np.clip(((1 - across / half_belt) * .5 * texture.shape[0]).astype(int), 0, texture.shape[0] - 1)
        ink = texture[row, col] if side < 0 else np.array([64, 79, 92]) * (.62 + .38 * z[..., None])
        rgba[on, :3] = ink[on]
        lip = on & ((half_belt - np.abs(across)) * scale < 1.8)
        if rim_height(cfg) > 0:
            rgba[lip, :3] = (177, 181, 165)
        rgba[on, 3] = 255
    return Image.fromarray(rgba)
