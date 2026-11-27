"""
Ultra-fast sub-second world preview & thumbnail generator.

Runs a lightweight simulation grid (e.g. 360x180 or 480x240) to produce
quick geographic stats and visual preview images in ~0.3-0.6s.
"""

import base64
import dataclasses
import io
import logging
import threading
import time
from typing import Dict, List, Optional, Any

import numpy as np
from PIL import Image

from .config import CONFIG, PlanetConfig, apply_dict_overrides
from .map_appearance import ramp_stops
from .sphere import Grid, best_seam_shift, recenter_fields
from .tectonics import (ARC, COLLIDE, NONE, RIDGE, SUBDUCT, Tectonics,
                        count_four_way_junctions)
from .analysis import (CONTINENT_MIN_AREA_KM2, ISLAND_MIN_AREA_KM2,
                       label_components)
from .presets import get_preset_config
from .metrics import reads_plate_boundaries, structural_metrics


# ---------------------------------------------------------------------------
# Fast Hypsometric Color Ramps
# ---------------------------------------------------------------------------

LAND_STOPS, SEA_STOPS = ramp_stops("natural")


#: Land below the datum (a dry hollow the ocean does not reach), in the band
#: every saved map draws it in (world/map_appearance.land_ramp).
def _below_sea_land() -> np.ndarray:
    from .map_appearance import below_sea_land_colour
    return below_sea_land_colour(LAND_STOPS).astype(np.float32)


BELOW_SEA_LAND = _below_sea_land()


def _fast_ramp(elev: np.ndarray, stops: List) -> np.ndarray:
    vals = np.array([s[0] for s in stops], dtype=np.float32)
    cols = np.array([s[1] for s in stops], dtype=np.float32)
    out = np.empty(elev.shape + (3,), dtype=np.float32)
    for c in range(3):
        out[..., c] = np.interp(elev, vals, cols[:, c])
    return out


def _fast_hillshade(grid: Grid, elev: np.ndarray, vert_exag: float = 4.5) -> np.ndarray:
    dzdx = (np.roll(elev, -1, 1) - np.roll(elev, 1, 1)) / (2 * grid.dlon_km * 1000.0)
    dzdy = (grid.roll_y(elev, -1) - grid.roll_y(elev, 1)) / (2 * grid.dlat_km * 1000.0)
    dzdx *= vert_exag
    dzdy *= vert_exag
    slope = np.arctan(np.hypot(dzdx, dzdy))
    aspect = np.arctan2(dzdy, -dzdx)
    az = np.deg2rad(360.0 - 315.0 + 90.0)
    alt = np.deg2rad(42.0)
    sh = np.sin(alt) * np.cos(slope) + np.cos(alt) * np.sin(slope) * np.cos(az - aspect)
    return np.clip(sh, 0.0, 1.0)


def render_fast_relief(grid: Grid, elev: np.ndarray, land: np.ndarray) -> Image.Image:
    """Render an RGB relief PIL Image from elevation and landmask."""
    land_rgb = np.where((np.asarray(elev) < 0.0)[..., None], BELOW_SEA_LAND,
                        _fast_ramp(elev, LAND_STOPS))
    sea_rgb = _fast_ramp(elev, SEA_STOPS)
    
    # Mix land and sea
    base = np.where(land[..., None], land_rgb, sea_rgb)
    
    # Compute hillshade
    hs = _fast_hillshade(grid, elev)
    
    # Apply shading
    # Land gets full hillshade modulation, sea gets subtle relief
    land_shade = np.clip((hs - 0.5) * 0.75 + 1.0, 0.4, 1.4)[..., None]
    sea_shade = np.clip((hs - 0.5) * 0.35 + 1.0, 0.7, 1.2)[..., None]
    shaded = np.where(land[..., None], base * land_shade, base * sea_shade)
    
    # Coastline highlight
    is_coast = land & ~np.all(grid.neighbors8(land), axis=0)
    shaded[is_coast] = shaded[is_coast] * 0.65 + np.array([40, 30, 20]) * 0.35
    
    img_arr = np.clip(shaded, 0, 255).astype(np.uint8)
    return Image.fromarray(img_arr, mode="RGB")


# ---------------------------------------------------------------------------
# Lit relief for the candidate cards
# ---------------------------------------------------------------------------
#
# The cards were drawn with the hypsometric ramp above under a single strong
# hillshade: at 240 x 120 cells that read as a heat map (tan and orange
# speckle on saturated blue), not as a place. The cards now share the
# illustrated atlas's palette -- sage lowlands, parchment uplands, grey rock,
# a calm sea with a soft shelf step -- under the light a relief map uses:
# several suns blended (multi-directional hillshade), a little ambient
# occlusion in hollows, warm lit slopes and cool shadowed ones, and a coast
# drawn once, as an ink line with a pale glow on the water side.
# ``render_fast_relief`` stays as it is: Sculpt's live preview draws the same
# ramp in the browser (web/sculpt-live.js) and must match it pixel for pixel.

ATLAS_LAND_STOPS = [
    (0.0,    (136, 160, 112)),
    (200.0,  (150, 168, 118)),
    (600.0,  (170, 174, 128)),
    (1200.0, (184, 174, 138)),
    (2000.0, (172, 158, 134)),
    (2900.0, (152, 144, 136)),
    (3800.0, (180, 178, 174)),
    (4600.0, (197, 204, 204)),
    (9000.0, (219, 227, 229)),
]

ATLAS_SEA_STOPS = [
    (-11000.0, (34, 58, 84)),
    (-5000.0,  (44, 72, 100)),
    (-3000.0,  (56, 88, 116)),
    (-900.0,   (74, 110, 136)),
    (-260.0,   (98, 136, 156)),
    (-140.0,   (112, 148, 162)),
    (0.0,      (132, 166, 178)),
]

#: The suns of the multi-directional hillshade: azimuth in degrees and weight.
#: The north-west light leads, as on a printed relief map.
_LIT_SUNS = ((315.0, 0.46), (270.0, 0.20), (0.0, 0.20), (225.0, 0.14))
_LIT_WARM = np.array([255.0, 238.0, 206.0], dtype=np.float32)
_LIT_COOL = np.array([92.0, 104.0, 140.0], dtype=np.float32)
_LIT_INK = np.array([70.0, 62.0, 52.0], dtype=np.float32)
_LIT_GLOW = np.array([214.0, 228.0, 222.0], dtype=np.float32)


def _box3(grid: Grid, field: np.ndarray) -> np.ndarray:
    """A 3 x 3 mean on the sphere (longitude wraps, poles reflect)."""
    rows = field + grid.roll_y(field, 1) + grid.roll_y(field, -1)
    return (rows + np.roll(rows, 1, 1) + np.roll(rows, -1, 1)) / 9.0


def _multi_hillshade(grid: Grid, elev: np.ndarray, vert_exag: float = 3.2) -> np.ndarray:
    dzdx = (np.roll(elev, -1, 1) - np.roll(elev, 1, 1)) / (2 * grid.dlon_km * 1000.0)
    dzdy = (grid.roll_y(elev, -1) - grid.roll_y(elev, 1)) / (2 * grid.dlat_km * 1000.0)
    dzdx = dzdx * vert_exag
    dzdy = dzdy * vert_exag
    slope = np.arctan(np.hypot(dzdx, dzdy))
    aspect = np.arctan2(dzdy, -dzdx)
    alt = np.deg2rad(45.0)
    shade = np.zeros_like(elev, dtype=np.float32)
    for azimuth, weight in _LIT_SUNS:
        az = np.deg2rad(360.0 - azimuth + 90.0)
        one = np.sin(alt) * np.cos(slope) + np.cos(alt) * np.sin(slope) * np.cos(az - aspect)
        shade += weight * np.clip(one, 0.0, 1.0).astype(np.float32)
    return shade


def _upsample(field: np.ndarray, scale: int, cubic: bool = False) -> np.ndarray:
    """Bilinear (or bicubic) upsampling of a 2-D float field by an integer
    factor."""
    height, width = field.shape
    image = Image.fromarray(np.ascontiguousarray(field, dtype=np.float32), mode="F")
    return np.asarray(image.resize((width * scale, height * scale),
                                   Image.BICUBIC if cubic else Image.BILINEAR),
                      dtype=np.float32)


#: Card pictures are drawn at twice the grid's size, so the coast can follow
#: the land between cells instead of stepping with them.
LIT_RELIEF_SCALE = 2

#: The widest picture a preview asked for its screen's pixels is drawn at.
MAX_PICTURE_WIDTH = 3200


def picture_scale(grid_width: int, picture_width: Any = None) -> int:
    """How many times the grid's size a card picture is drawn.

    Without ``picture_width`` it is :data:`LIT_RELIEF_SCALE`. With it (the
    width the picture shows at, in device pixels), the smallest whole
    factor that covers it, so a 2560 screen gets a picture at its own
    pixels rather than a soft enlargement; never above
    :data:`MAX_PICTURE_WIDTH` and never below one. Only the picture
    changes: the grid, and every number measured on it, is the same.
    """
    try:
        wanted = float(picture_width)
    except (TypeError, ValueError):
        return LIT_RELIEF_SCALE
    if not np.isfinite(wanted) or wanted <= 0:
        return LIT_RELIEF_SCALE
    width = max(1, int(grid_width))
    ceiling = max(1, MAX_PICTURE_WIDTH // width)
    return int(max(1, min(ceiling, int(np.ceil(wanted / width)))))


def _carry_up(picture: Image.Image, base: Image.Image, painted: Image.Image) -> Image.Image:
    """``picture`` (drawn finer than the grid) with what painting changed of
    ``base`` (drawn on the grid) carried up to its size."""
    change = (np.asarray(painted.convert("RGB"), dtype=np.float32)
              - np.asarray(base.convert("RGB"), dtype=np.float32))
    scale = picture.width // max(1, base.width)
    if scale > 1:
        change = np.stack([_upsample(change[..., c], scale) for c in range(3)], axis=-1)
    pixels = np.asarray(picture.convert("RGB"), dtype=np.float32) + change
    return Image.fromarray(np.clip(pixels, 0, 255).astype(np.uint8), mode="RGB")


def render_lit_relief(grid: Grid, elev: np.ndarray, land: np.ndarray,
                      scale: int = LIT_RELIEF_SCALE) -> Image.Image:
    """The candidate card picture: lit relief in the atlas palette.

    Drawn ``scale`` times the grid's size. The coast is where the land's
    share, interpolated between cells, crosses one half, so it never moves
    more than half a cell from the simulation's own coast.
    """
    elev = np.asarray(elev, dtype=np.float32)
    land = np.asarray(land, dtype=bool)
    # Drawn larger than a card (Create's Build step at a screen's own
    # pixels), each cell is several pixels, and the plates' cell-to-cell
    # roughness -- snow on one cell, rock on the next, a hollow between --
    # read as a honeycomb over every range. There the land is coloured and
    # lit from heights smoothed over a cell, and the hollows from a wider
    # mean. The heights, and every number measured on them, are unchanged.
    large = int(scale) > LIT_RELIEF_SCALE
    tinted = _box3(grid, elev) if large else elev
    land_rgb = np.where((tinted < 0.0)[..., None], BELOW_SEA_LAND,
                        _fast_ramp(np.maximum(tinted, 0.0), ATLAS_LAND_STOPS))
    # The sea is coloured from slightly smoothed depths, so the shelf reads
    # as one soft step rather than cell-sized blotches.
    sea_rgb = _fast_ramp(np.minimum(_box3(grid, np.minimum(elev, 0.0)), 0.0), ATLAS_SEA_STOPS)

    # Light from slightly smoothed heights: the cells' own steps are noise
    # at card size.
    soft = _box3(grid, elev)
    shaded = _box3(grid, soft) if large else soft
    light = _multi_hillshade(grid, np.where(land, shaded, shaded * 0.25))
    flat = float(np.sin(np.deg2rad(45.0)))
    lit = np.clip((light - flat) * 2.2, -1.0, 1.0)[..., None]
    # Hollows a little darker than the ground around them.
    around = _box3(grid, _box3(grid, shaded)) if large else _box3(grid, soft)
    occlusion = np.clip((shaded - around) / 500.0, -1.0, 0.0)[..., None]

    warm = np.clip(lit, 0.0, 1.0)
    cool = np.clip(-lit, 0.0, 1.0)
    ground = land_rgb * (1.0 - 0.26 * warm) + _LIT_WARM * 0.26 * warm
    ground = ground * (1.0 - 0.45 * cool) + _LIT_COOL * 0.20 * cool
    ground = ground * (1.0 + 0.25 * occlusion)
    # The sea floor's relief is a whisper, not a texture.
    water = sea_rgb * (1.0 + 0.08 * lit)

    scale = max(1, int(scale))
    if scale > 1:
        # Read up bicubic, through the cells' own colours: read bilinear,
        # each cell's light was a facet, a honeycomb of shading over the
        # mountains of a large preview.
        ground = np.stack([_upsample(ground[..., c], scale, cubic=True) for c in range(3)], axis=-1)
        water = np.stack([_upsample(water[..., c], scale, cubic=True) for c in range(3)], axis=-1)
        # One coast, a pixel wide whatever the size: land blended in across
        # the line, an ink line on it, a pale glow on the water off it.
        reach = _coast_reach(land, scale)
        alpha = np.clip(0.5 + reach, 0.0, 1.0)[..., None]
        ink = np.clip(1.0 - np.abs(reach) / 1.2, 0.0, 1.0)[..., None] * 0.42
        off = 0.42 * scale
        glow = (np.clip(1.0 + reach / off, 0.0, 1.0) * (reach < 0))[..., None] * 0.30
    else:
        share = _box3(grid, land.astype(np.float32)) * 0.5 + land * 0.5
        alpha = np.clip((share - 0.38) / 0.24, 0.0, 1.0)[..., None]
        ink = np.clip(1.0 - np.abs(share - 0.5) / 0.14, 0.0, 1.0)[..., None] * 0.42
        glow = (np.clip(share / 0.42, 0.0, 1.0) * (share < 0.42))[..., None] * 0.30
    rgb = ground * alpha + water * (1.0 - alpha)
    rgb = rgb * (1.0 - glow) + _LIT_GLOW * glow
    rgb = rgb * (1.0 - ink) + _LIT_INK * ink
    return Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8), mode="RGB")


def _coast_reach(land: np.ndarray, scale: int) -> np.ndarray:
    """How far each pixel of a picture ``scale`` times the grid lies from
    the coast, in pixels (land positive): the World map's coast
    (world/coastline.py), where the land's smoothed sign crosses zero along
    its seeded fractal edge. Read up from the cells as they were, the coast
    was a staircase of 45-degree steps at every size."""
    from .coastline import fractal_warp, sample_cubic, sign_field
    rows, columns = land.shape
    sign = sign_field(land)
    gx = (np.arange(columns * scale) + 0.5) / scale - 0.5
    gy = (np.arange(rows * scale) + 0.5) / scale - 0.5
    gx, gy = np.meshgrid(gx, gy)
    plain = sample_cubic(sign, gx, gy)
    near = np.abs(plain) < 0.98
    if near.any():
        warp = fractal_warp(gx[near], gy[near], columns, float(scale))
        if warp is not None:
            plain[near] = sample_cubic(sign, *warp)
    # The sign rises about one a cell across the coast.
    return plain * (scale / 1.4)


# ---------------------------------------------------------------------------
# A card's name
# ---------------------------------------------------------------------------

#: How many names a card draws before it settles for the shortest.
_NAME_TRIES = 8


def candidate_name(cfg: PlanetConfig, seed: int) -> str:
    """A name for a candidate card, in the brief's naming style.

    "World A" to "World L" said nothing about the world. The card is named
    by one of the language families the brief allows (the forbidden ones
    left out), chosen by the seed, kept within the brief's syllable limit
    and without apostrophes when the brief forbids them. It is the card's
    name, not a promise about the finished world's own place names: the
    Build step offers it as the world's name, and the author can change it.
    """
    import re
    from .names import Language, family_order

    families = list(family_order())
    allowed = [family for family in (getattr(cfg, "name_allowed_families", ()) or ())
               if family in families]
    forbidden = set(getattr(cfg, "name_forbidden_families", ()) or ())
    pool = [family for family in (allowed or families) if family not in forbidden] or families
    rng = np.random.default_rng([int(seed) & 0x7FFFFFFF, 0x6E616D65])
    family = pool[int(rng.integers(len(pool)))]
    language = Language(family, int(seed) & 0x7FFFFFFF)
    limit = max(2, int(getattr(cfg, "name_max_syllables", 4) or 4))
    forbid = str(getattr(cfg, "name_apostrophe_policy", "rare")).lower() in ("forbid", "never", "none")
    best = ""
    for _ in range(_NAME_TRIES):
        word = str(language.stem(rng, "continent")[0] or "")
        if forbid:
            word = word.replace("'", "").replace("\u2019", "")
        if not word:
            continue
        if len(language.syllables(word)) <= limit:
            return word
        if not best or len(word) < len(best):
            best = word
    if not best:
        return ""
    parts = language.syllables(best)[:limit]
    return re.sub(r"^.", lambda match: match.group(0).upper(), "".join(parts).lower())


def image_to_base64(img: Image.Image, format: str = "JPEG", quality: int = 85) -> str:
    """Encode a PIL image to a data URL string."""
    buf = io.BytesIO()
    img.save(buf, format=format, quality=quality)
    encoded = base64.b64encode(buf.getvalue()).decode("utf-8")
    mime = "image/jpeg" if format.upper() == "JPEG" else "image/png"
    return f"data:{mime};base64,{encoded}"


# ---------------------------------------------------------------------------
# Core Preview Generator
# ---------------------------------------------------------------------------

def structure_for_config(cfg: PlanetConfig, seed: int,
                         tectonic_intent: Optional[Dict[str, Any]] = None,
                         mountain_guide: Optional[Dict[str, Any]] = None,
                         hold_frame: bool = False):
    """The tectonic stage alone, as a build leaves it before the climate.

    In the build's order (``override._simulate_terrain``): the plates, with
    the author's tectonic drawing if there is one (the build reads it from
    the file it writes; ``generation_inputs.intent_as_built`` is that same
    reading); land levelled to a plain when Mountains is "None: flat"; and
    the seam moved into open ocean unless a drawing holds the frame.

    ``mountain_guide`` is the brief's marked mountains
    (``mountain_guide.brief_guide``): the plates build them, as the build's
    do, and the marks hold the frame (``hold_frame`` says the same for
    described regions that ask for mountains). The marks on the card's grid
    are left on the tectonics as ``mountain_guide_level``.
    """
    from .flat_land import apply_land_relief
    from .frame import frame_is_held
    grid = Grid(cfg.width, cfg.height, cfg.radius_km)
    rng = np.random.default_rng(seed)
    guide = None
    if mountain_guide:
        from .mountain_guide import brief_level, card_guide
        guide = card_guide(brief_level(grid, mountain_guide), mountain_guide)
    tec = Tectonics(grid, cfg, rng, **({"mountain_guide": guide} if guide is not None else {}))
    if tectonic_intent is not None:
        tec.intent = tectonic_intent
    elev = tec.run()
    land = tec.land
    # Enclosed sea floor filled to its sediment floor, as the build does
    # (world/override.py).
    from .tectonics import fill_relict_pockets, is_dry_world
    if not is_dry_world(cfg):
        elev, pockets = fill_relict_pockets(grid, elev, land, tec.continental_mask,
                                            keep=tec.pull_apart < 0.0)
        if pockets.any():
            tec.elevation = elev
    elev, levelled = apply_land_relief(cfg, grid, elev)
    if levelled:
        tec.elevation = elev
    shift = 0
    if cfg.center_continents and not frame_is_held(tec.intent) \
            and not (hold_frame or guide is not None):
        shift = best_seam_shift(grid, land, cfg.seam_window_km)
        if shift:
            recenter_fields(tec, shift, grid.h, grid.w)
            elev, land = tec.elevation, tec.land
    # How far the seam moved, so what was resolved in the plates' own frame
    # can be turned into this one (climate_zones.rotate_anchors).
    tec.seam_shift_cells = int(shift or 0)
    return grid, tec, elev, land


def shade_fixed_illumination(image, grid, cfg):
    """Gold/blue day-night geometry over relief; never a climate map.

    Positive projected beam comes from the forcing geometry itself. The
    opposite-facing point supplies night depth. Neither changes terrain,
    temperature, rainfall, or the card's scientific metrics.
    """
    if cfg.illumination_mode != "fixed":
        return image
    from .orbit import fixed_stellar_insolation
    lat, lon = np.deg2rad(grid.lat2d_deg), np.deg2rad(grid.lon2d_deg)
    day = fixed_stellar_insolation(lat, lon, cfg.substellar_lat_deg,
                                  cfg.substellar_lon_deg, 1.0)
    night = fixed_stellar_insolation(lat, lon, -cfg.substellar_lat_deg,
                                    cfg.substellar_lon_deg + 180.0, 1.0)
    pixels = np.asarray(image.convert("RGB"), dtype=np.float64)
    day_alpha, night_alpha = 0.28 * day[..., None], 0.5 * night[..., None]
    pixels = (pixels * (1.0 - day_alpha - night_alpha)
              + np.array([244., 193., 92.]) * day_alpha
              + np.array([30., 48., 89.]) * night_alpha)
    return Image.fromarray(np.clip(pixels, 0, 255).astype(np.uint8), mode="RGB")


#: The share of the world's width a size's close-up shows (Create's Build
#: step); the window it is chosen with is as wide, and half as tall.
DETAIL_SHARE = 1.0 / 12.0


def detail_focus(grid: Grid, land: np.ndarray, elev: np.ndarray) -> List[float]:
    """The middle of the busiest stretch of coast and high ground, as
    fractions of the sheet (x across, y down): where a close-up shows best
    what a finer grid keeps. Away from the poles, which the sheet
    stretches."""
    land = np.asarray(land, dtype=bool)
    rows, columns = land.shape
    coast = land & ~np.all(grid.neighbors8(land), axis=0)
    # Uplands below the snow: a range of white reads alike at every size.
    high = land & (np.asarray(elev) > 1000.0) & (np.asarray(elev) < 3500.0)
    snow = land & (np.asarray(elev) >= 3500.0)
    score = coast.astype(np.float64) + 0.15 * high - 2.0 * snow
    score[np.abs(grid.lat2d_deg) > 60.0] = 0.0
    wide = max(1, int(round(columns * DETAIL_SHARE)))
    tall = max(1, int(round(rows * DETAIL_SHARE)))
    # Window sums: across with the longitude wrapped, then down.
    padded = np.concatenate([score, score[:, :wide]], axis=1)
    across = np.cumsum(np.pad(padded, ((0, 0), (1, 0))), axis=1)
    across = across[:, wide:wide + columns] - across[:, :columns]
    down = np.cumsum(np.pad(across, ((1, 0), (0, 0))), axis=0)
    windows = down[tall:] - down[:-tall]
    if not np.any(windows > 0):
        return [0.5, 0.5]
    top, left = np.unravel_index(int(np.argmax(windows)), windows.shape)
    return [round(float((left + wide / 2.0) % columns) / columns, 4),
            round(float(top + tall / 2.0) / rows, 4)]


def preview_config(seed, preset, width, height, overrides, tier):
    """Resolve the physical grid used by a search card or selected-tier preview."""
    cfg = get_preset_config(preset)
    cfg = dataclasses.replace(cfg, seed=seed)
    if tier is None:
        cfg = dataclasses.replace(cfg, width=width, height=height)
    # One coercion policy, not two. This used to hand-roll its own type
    # conversion with no bounds and no finiteness check, so a preview accepted
    # values the committed generator refuses — `target_land_fraction: NaN`
    # sailed through and returned a preview of an entirely-land planet.
    cfg = apply_dict_overrides(cfg, overrides)
    if tier is not None:
        from .generation_quality import enforce_studio_quality, normalise_tier
        tier = normalise_tier(tier)
        cfg, _ = enforce_studio_quality(cfg, tier=tier)

    return cfg, tier


def preview_structure(cfg, seed, tectonic_intent, guided, region_briefs):
    """Trace the same structural frame for the normal preview and mask views."""
    from .mountain_guide import holds_frame
    return structure_for_config(
        cfg, seed, tectonic_intent, **({"mountain_guide": guided} if guided else {}),
        **({"hold_frame": True} if holds_frame(None, region_briefs) else {}))


def generate_preview(
    seed: int,
    preset: str = "balanced",
    width: int = 360,
    height: int = 180,
    overrides: Optional[Dict[str, Any]] = None,
    include_image: bool = True,
    tectonic_intent: Optional[Dict[str, Any]] = None,
    climate_zones: Optional[List[Dict[str, Any]]] = None,
    measured_zones: Optional[List[Dict[str, Any]]] = None,
    region_briefs: Optional[List[Dict[str, Any]]] = None,
    tier: Optional[str] = None,
    mountain_guide: Optional[Dict[str, Any]] = None,
    picture_width: Optional[int] = None,
) -> Dict[str, Any]:
    """
    Generate a fast preview of a world in ~0.3-0.6 seconds.

    ``picture_width`` is the width the picture will show at in device
    pixels (:func:`picture_scale`); it changes the picture, never the grid
    or what is measured.

    ``tectonic_intent`` is the author's tectonic drawing as the build will
    read it (``generation_inputs.intent_as_built``), or None.

    ``climate_zones`` are the brief's placed climates and ``measured_zones``
    every zone a check asks about (``climate_zones.zone_plan``). With either,
    the card is given a climate of its own (:mod:`world.card_climate`), the
    placed climates are applied to it and drawn on the picture, and each
    measured zone's share joins the metrics; without them nothing changes.

    ``mountain_guide`` is the brief's marked mountains: the card's plates
    build them and the result says how much of the marked ground its land
    covers (``mountain_guide.card_coverage``); without it nothing changes.

    Returns:
        dict with metadata, geographical statistics, and base64 thumbnail image.
    """
    t0 = time.time()
    
    cfg, tier = preview_config(seed, preset, width, height, overrides, tier)
    guided = mountain_guide if mountain_guide and mountain_guide.get("strokes") else None
    grid, tec, elev, land = preview_structure(cfg, seed, tectonic_intent, guided, region_briefs)
    guide_coverage = None
    if guided:
        from .mountain_guide import card_coverage
        level = getattr(tec, "mountain_guide_level", None)
        if level is not None:
            guide_coverage = card_coverage(grid, level, land, elev)

    region_tint, region_report = None, []
    if region_briefs:
        from .thesis_places import preview_places
        elev, land, region_tint, region_report = preview_places(cfg, grid, elev, land, region_briefs)

    # Measure geography
    area = grid.cell_area_km2
    total_area = grid.total_area_km2
    land_area = float(area[land].sum())
    land_frac = land_area / total_area if total_area > 0 else 0
    
    _, comps = label_components(grid, land, min_area_km2=ISLAND_MIN_AREA_KM2)
    sizes = sorted([float(c["area_km2"]) for c in comps], reverse=True)

    continents = [s for s in sizes if s >= CONTINENT_MIN_AREA_KM2]
    islands_count = len(sizes) - len(continents)
    
    abs_lat = np.abs(grid.lat2d_deg)
    polar_land = float(area[land & (abs_lat > 66.0)].sum())
    polar_frac = polar_land / land_area if land_area > 0 else 0
    
    usable_land = float(area[land & (abs_lat >= 8.0) & (abs_lat <= 58.0)].sum())
    usable_frac = usable_land / land_area if land_area > 0 else 0
    
    nh_land = float(area[land & (grid.lat2d_deg > 0.0)].sum())
    nh_balance = nh_land / land_area if land_area > 0 else 0.5
    
    max_elev = float(elev[land].max()) if land.any() else 0.0
    min_elev = float(elev.min())
    
    elapsed_ms = (time.time() - t0) * 1000.0
    
    # The plate boundaries cost a distance field, so only a land shape
    # whose checks read them is given them (metrics.reads_plate_boundaries).
    metrics = structural_metrics(grid, land, elev,
                                 tec.btype if reads_plate_boundaries(preset) else None)
    active_boundary_cells = max(int((tec.btype != NONE).sum()), 1)
    metrics.update({
        "plate_count": len(tec.plates),
        "ridge_boundary_share": float((tec.btype == RIDGE).sum())
        / active_boundary_cells,
        "convergent_boundary_share": float(np.isin(
            tec.btype, (COLLIDE, SUBDUCT, ARC)).sum()) / active_boundary_cells,
        "four_way_plate_junctions": count_four_way_junctions(tec.plate_id),
        "plate_junction_cells_reassigned": int(
            getattr(tec, "plate_junction_cells_reassigned", 0)),
    })
    placed_climates = None
    if climate_zones or measured_zones:
        from .card_climate import card_zones
        placed_climates = card_zones(cfg, grid, elev, land, seed=seed,
                                     applied=list(climate_zones or ()),
                                     measured=list(measured_zones or climate_zones or ()),
                                     tectonic_intent=tectonic_intent,
                                     seam_shift_deg=tec.seam_shift_cells * 360.0 / grid.w)
        metrics.update(placed_climates["metrics"])
    result = {
        **({"mountain_guide": guide_coverage} if guide_coverage is not None else {}),
        "placed_regions": region_report,
        "seed": seed,
        "preset": preset,
        "elapsed_ms": round(elapsed_ms, 1),
        "stats": {
            "continent_count": len(continents),
            "island_count": islands_count,
            "largest_continent_mkm2": round(sizes[0] / 1e6, 2) if sizes else 0.0,
            "top_continents_mkm2": [round(s / 1e6, 2) for s in continents[:4]],
            "total_land_mkm2": round(land_area / 1e6, 2),
            "land_fraction_pct": round(land_frac * 100.0, 1),
            "polar_land_pct": round(polar_frac * 100.0, 1),
            "usable_land_pct": round(usable_frac * 100.0, 1),
            "northern_hemisphere_pct": round(nh_balance * 100.0, 1),
            "highest_peak_m": round(max_elev),
            "deepest_trench_m": round(min_elev),
        },
        # What the world promises is not the preview's to say: the search
        # and /api/preview judge it against the brief, the seed audit and
        # calibration against the preset (world/audit.py).
        "metrics": metrics,
        "preview": {
            "approximate": True,
            "tier": tier,
            "resolution": [int(cfg.width), int(cfg.height)],
            "note": (("Structural preview at the selected build grid. Erosion, "
                      "coastal processes and the finished climate are applied during "
                      "generation; saved-world checks measure the finished simulation.")
                     if tier is not None else
                     ("Low-resolution structural preview; the production grid "
                     "can join or split landmasses and change their shares, "
                     "small islands, coast detail, continent counts, and "
                     "latitude-band shares. Saved-world checks measure the "
                     "finished simulation; preview values are estimates.")),
        },
    }

    # Only the chosen build-detail preview pays for the stress check. It is
    # separate from metrics/contracts, so shortlist ranking and final facts
    # retain their original definitions. No additional terrain solve occurs.
    if tier is not None:
        try:
            from .topology_sensitivity import coastline_sensitivity
            sensitivity = coastline_sensitivity(grid, land)
        except Exception as error:
            from .jobs import GenerationCancelled
            if isinstance(error, GenerationCancelled):
                raise
            # This is auxiliary analysis. An unavailable native backend or
            # exhausted scratch memory must not discard a valid preview, nor
            # present missing analysis as a stable coastline.
            logging.getLogger(__name__).warning(
                'Coast stress diagnostic unavailable: %s', type(error).__name__,
                exc_info=True)
            sensitivity = {
                'schema_version': 1, 'available': False,
                'resolution': [int(grid.w), int(grid.h)], 'sensitive': None,
                'note': 'Coast stress check unavailable.',
            }
        result['preview']['coastline_sensitivity'] = sensitivity
        if sensitivity['note']:
            result['preview']['note'] += ' ' + sensitivity['note']
    
    if tier is not None:
        # Where Create's size pictures look close up: one stretch of this
        # world shown at each size's detail (web/candidate-view.js).
        result["preview"]["detail_focus"] = detail_focus(grid, land, elev)

    if cfg.illumination_mode == "fixed":
        result["preview"]["illumination"] = {
            "mode": "fixed",
            "substellar_lat_deg": float(cfg.substellar_lat_deg),
            "substellar_lon_deg": float(cfg.substellar_lon_deg),
            "shading": "projected-beam day/night geometry",
            "climate": "simulated during generation; shading is not temperature or rainfall",
        }
        result["preview"]["note"] += (
            " Gold/blue shading shows permanent day/night geometry only; "
            "climate is simulated during generation. Accepted feature areas "
            "are approximate and still require suitable land and climate.")

    if include_image:
        img = render_lit_relief(grid, elev, land,
                                scale=picture_scale(grid.w, picture_width))
        overlaid = (placed_climates is not None or region_tint is not None
                    or cfg.illumination_mode == "fixed")
        if overlaid:
            # Placed climates and a fixed star are painted on the grid, as
            # they always were; what they change is carried up to the
            # card's finer picture, so its coast stays smooth.
            base = render_lit_relief(grid, elev, land, scale=1)
            painted = base
            if placed_climates is not None:
                from .card_climate import paint
                painted = paint(painted, placed_climates["tint"])
            if region_tint is not None:
                from .card_climate import paint
                painted = paint(painted, region_tint)
            if cfg.illumination_mode == "fixed":
                painted = shade_fixed_illumination(painted, grid, cfg)
            img = _carry_up(img, base, painted)
        result["thumbnail"] = image_to_base64(img, format="JPEG", quality=82)
    try:
        result["name"] = candidate_name(cfg, seed)
    except Exception:  # a card's name is decoration; it never fails a search
        logging.getLogger(__name__).debug("candidate name failed", exc_info=True)
        
    return result


def scan_batch(
    seeds: List[int],
    preset: str = "balanced",
    width: int = 360,
    height: int = 180,
    overrides: Optional[Dict[str, Any]] = None
) -> List[Dict[str, Any]]:
    """Scan a batch of seeds and return their previews with stats."""
    return [
        generate_preview(
            seed=s,
            preset=preset,
            width=width,
            height=height,
            overrides=overrides,
            include_image=True
        )
        for s in seeds
    ]


# ---------------------------------------------------------------------------
# How long a search takes on this machine
# ---------------------------------------------------------------------------

#: The search depths Create offers (web/index.html #candidate-search-depth).
SEARCH_DEPTHS = (24, 36, 72, 120, 256, 512)
#: Starting the card workers before the first card, measured on an M5 Pro
#: (world/search_workers.py MIN_PARALLEL_CARDS): about half a second.
WORKER_STARTUP_SECONDS = 0.5
_PACE: Dict[str, float] = {}
_PACE_LOCK = threading.Lock()


def pace_measured() -> bool:
    """Whether :func:`search_pace` has timed its card in this process."""
    return "per_card" in _PACE


def search_pace(width: int = 240, height: int = 120) -> Dict[str, Any]:
    """What a candidate search costs here, for Create's search-depth labels.

    The search-depth menu said "Thorough · about 25 s" from a 2026-10 Mac
    with one card at a time; with the cards drawn side by side a Thorough
    search takes about a second on that Mac and longer on a small laptop.
    So the labels are worked out on this machine: one card is drawn and
    timed (once per process, the faster of two, as the first pays for its
    imports) and each depth gets the workers the search would be admitted
    now (:func:`world.search_workers.workers_for`). The browser turns these
    into seconds and replaces them with the pace of a real search once one
    has run.
    """
    with _PACE_LOCK:
        if "per_card" not in _PACE:
            times = []
            for seed in (60613, 60614):
                started = time.perf_counter()
                generate_preview(seed, preset="balanced", width=int(width), height=int(height))
                times.append(time.perf_counter() - started)
            _PACE["per_card"] = min(times)
        per_card = _PACE["per_card"]
    from .search_workers import workers_for
    workers = {str(depth): int(workers_for(depth, int(width), int(height)))
               for depth in SEARCH_DEPTHS}
    return {
        "per_card_seconds": round(float(per_card), 4),
        "workers": workers,
        "startup_seconds": WORKER_STARTUP_SECONDS,
    }
