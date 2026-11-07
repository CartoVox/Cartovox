"""A disc world's ground on its hidden globe (docs/design/disc-worlds.md).

A disc world is one flat, round world with an Edge. CartoVox builds it on the
region-world engine: a hidden globe is simulated, and the disc is the cap of
that globe round its north pole, laid flat on the equal-area plane centred on
the pole (world/region_maps.py frames a cap round a pole that way). On that
plane the globe's parallels are rings round the hub and its meridians are
spokes, so everything the globe does in bands -- sunlight, the wind belts,
the rain belts, the seasons -- becomes rings round the hub.

The globe itself only has to carry the disc's ground. With ``world_shape =
"disc"`` the tectonics (world/tectonics.py) asks this module:

* where a continental nucleus may stand: drawn evenly over the sphere as on
  any world, then squeezed, area for area, into the inner part of the cap,
  so the disc's land is spread over it as a globe's is over the globe;
* how much of the globe is the disc (:func:`cap_share`), so the continental
  crust and the land fraction are the disc's own;
* which cells are the disc (:func:`disc_cells`): the sea level is solved
  over them alone, and past :data:`RIM_SEA_SHARE` of the rim the ground is
  pushed under the sea, so a ring of sea always runs along the Edge.

``globe`` (the default) builds every world exactly as before: nothing here is
called.
"""

from __future__ import annotations

import math

import numpy as np

SHAPES = ("globe", "disc")
#: The disc's rim, in degrees of arc from the hidden globe's pole: how much
#: of the globe's climate the disc spans from hub to rim. Region frames reach
#: at most 75 degrees (world/region_maps.py MAX_ARC_DEG) and a disc's frame
#: reaches a little past its rim, so 70 is the widest.
RIM_DEG_RANGE = (20.0, 70.0)
DEFAULT_RIM_DEG = 60.0
#: Continental nuclei stand inside this share of the rim's arc, so a
#: continent grown round one stays clear of the Edge.
NUCLEUS_SHARE = 0.78
#: Past this share of the rim's arc the ground is under the sea: the rim sea
#: that falls over the Edge.
RIM_SEA_SHARE = 0.965
#: How far under the waterline the rim sea is held, metres.
RIM_SEA_DEPTH_M = 400.0
#: From this share of the rim's arc the ground sinks toward the rim sea, by
#: up to :data:`RIM_SLOPE_M` at it, so a coast near the Edge is drawn by the
#: ground's own relief rather than ruled round the rim.
RIM_SLOPE_FROM = 0.8
RIM_SLOPE_M = 3000.0


def is_disc(cfg) -> bool:
    return str(getattr(cfg, "world_shape", "globe") or "globe") == "disc"


def rim_deg(cfg) -> float:
    """The rim's arc from the pole, degrees, kept within :data:`RIM_DEG_RANGE`."""
    value = float(getattr(cfg, "disc_rim_deg", DEFAULT_RIM_DEG) or DEFAULT_RIM_DEG)
    return float(np.clip(value, *RIM_DEG_RANGE))


def cap_share(cfg) -> float:
    """The share of the globe's surface inside the rim."""
    return (1.0 - math.cos(math.radians(rim_deg(cfg)))) / 2.0


def squeeze(v, cfg):
    """A point on the unit sphere moved into the cap, area for area.

    Height above the equator plane is spread evenly over the sphere, so
    mapping it linearly onto the inner cap's range keeps an even spread even
    there; the longitude is kept. ``v`` is one vector or a stack of them.
    """
    v = np.asarray(v, dtype=float)
    inner = math.radians(rim_deg(cfg) * NUCLEUS_SHARE)
    low = math.cos(inner)
    z = low + (np.clip(v[..., 2], -1.0, 1.0) + 1.0) / 2.0 * (1.0 - low)
    lon = np.arctan2(v[..., 1], v[..., 0])
    across = np.sqrt(np.clip(1.0 - z * z, 0.0, 1.0))
    return np.stack([across * np.cos(lon), across * np.sin(lon), z], axis=-1)


#: Where a disc's warm and cold rings fall (``disc_warm_ring_deg``,
#: ``disc_climate_scale``): its warmest ring, with the climate of the
#: equator, lies this far in degrees of arc from the hub, and each degree of
#: arc crosses this many degrees of climate. These two are the globe's own
#: belts: its equator 90 degrees from the pole.
WARM_RING_DEG = 90.0
CLIMATE_SCALE = 1.0


def rings_moved(cfg) -> bool:
    """Whether a disc's warm and cold rings are placed other than where its
    globe's belts put them."""
    if not is_disc(cfg):
        return False
    ring = float(getattr(cfg, "disc_warm_ring_deg", WARM_RING_DEG))
    scale = float(getattr(cfg, "disc_climate_scale", CLIMATE_SCALE))
    return ring != WARM_RING_DEG or scale != CLIMATE_SCALE


def climate_lat_deg(lat_deg, cfg):
    """The latitude whose sunlight and belts a disc's ground at globe
    latitude ``lat_deg`` has: the scale times its arc short of the warmest
    ring, held to -90..90. The sun, the seasons, the pressure belts and the
    tree line read it; the turning of the winds (Coriolis) keeps the globe's
    own latitude.

    Below zero is the far side of the warm ring, with the seasons of the
    other hemisphere: the sun circles over the warm ring, nearer the hub in
    the hub's summer, so past it the year is turned round. ``lat_deg`` is
    returned itself, untouched, unless the rings are moved, so every disc
    whose rings are its globe's is built exactly as before."""
    if not rings_moved(cfg):
        return lat_deg
    ring = float(getattr(cfg, "disc_warm_ring_deg", WARM_RING_DEG))
    scale = float(getattr(cfg, "disc_climate_scale", CLIMATE_SCALE))
    arc = 90.0 - np.asarray(lat_deg, dtype=float)
    return np.clip(scale * (ring - arc), -90.0, 90.0)


def climate_lat_rad(lat_rad, cfg):
    """:func:`climate_lat_deg` in radians; ``lat_rad`` itself unless the
    rings are moved."""
    if not rings_moved(cfg):
        return lat_rad
    return np.deg2rad(climate_lat_deg(np.rad2deg(np.asarray(lat_rad, dtype=float)), cfg))


def treeline_lat_deg(lat_deg, cfg) -> np.ndarray:
    """The latitude a world's tree line falls with (``treeline_base_m`` at
    0, less ``treeline_fall_m_per_deg`` each degree): the globe's own, but
    on a disc whose sun stands over the hub, the arc from the hub, since
    there the warmth falls off from the hub as a turning globe's does from
    its equator. Read by latitude, such a disc's warm hub was held below the
    tree line and its mountains a ring of bare rock beyond it. A disc whose
    rings are moved reads its climate latitude (:func:`climate_lat_deg`)."""
    lat = np.asarray(climate_lat_deg(np.asarray(lat_deg, dtype=float), cfg), dtype=float)
    if is_disc(cfg) and str(getattr(cfg, "illumination_mode", "")) == "fixed":
        return 90.0 - lat
    return np.abs(lat)


def colatitude_deg(lat2d_rad) -> np.ndarray:
    return 90.0 - np.rad2deg(np.asarray(lat2d_rad, dtype=float))


def disc_cells(lat2d_rad, cfg) -> np.ndarray:
    """The globe's cells on the disc: inside the rim."""
    return colatitude_deg(lat2d_rad) <= rim_deg(cfg)


def hold_rim_sea(elev: np.ndarray, level: float, lat2d_rad, cfg) -> np.ndarray:
    """Ground near and past the rim put under the sea, so the Edge is always
    sea falling away and never a cut through land."""
    share = colatitude_deg(lat2d_rad) / rim_deg(cfg)
    t = np.clip((share - RIM_SLOPE_FROM) / (RIM_SEA_SHARE - RIM_SLOPE_FROM), 0.0, 1.0)
    sunk = elev - RIM_SLOPE_M * t * t * (3.0 - 2.0 * t)
    return np.where(share >= RIM_SEA_SHARE, np.minimum(sunk, level - RIM_SEA_DEPTH_M), sunk)


#: How a disc's region reads its hub from its globe (:func:`smooth_round_pole`,
#: :func:`smooth_ground_round_pole`); part of its tiles' rules
#: (world/region_generation.py ``tile_algorithm``).
#: disc-hub-2: the heat keeps its own variation round each ring; the ground
#: is smoothed round the rings at the pole; a sun over the hub sets the tree
#: line by the arc from the hub (:func:`treeline_lat_deg`).
HUB_READING = "disc-hub-2"
#: The climate fields a disc's region reads from its globe that are smoothed
#: round the pole (:func:`smooth_round_pole`); winds are left, since their
#: east and north turn with longitude there.
POLE_SMOOTHED = ("temp_", "precip", "_season_", "runoff_", "aridity", "snow", "ice_fraction")
#: Of those, the water's: smoothed over an arc near the hub as well
#: (:data:`HUB_ARC_DEG`). The heat is not: its rings near the pole are
#: already whole, and held to one value round each ring the hub's climate
#: thresholds were drawn as circles (a ring of rainforest round the hub,
#: ruled against the tundra beyond, docs/scientific-evidence/
#: disc-worlds-2026-11-05).
HUB_SMOOTHED = ("precip", "_season_midwinter_precip", "_season_spring_precip",
                "_season_midsummer_precip", "_season_autumn_precip", "runoff_", "aridity",
                "snow")
#: How far round a ring the smoothing reaches: this many of the globe's row
#: spacings times (1 - cos latitude), so 0.4 rows at 30 degrees, 1.5 at 60
#: and 3 at the pole, where that is the whole ring. The globe's rain near
#: its pole runs in sectors bounded by meridians, which on a disc are
#: straight spokes; half this left a dry sector 270 km out from the hub with
#: ruled edges.
POLE_SIGMA_ROWS = 3.0
#: Within this arc of the pole the water's smoothing also reaches round
#: each ring as far as :data:`HUB_REACH_DEG` of arc at the pole, less
#: linearly out to here: near the hub the globe's rain ran in a dry sector
#: sixty columns wide, which the row-based smoothing only blurred at its
#: edges, two ruled spokes out of the hub.
HUB_ARC_DEG = 25.0
HUB_REACH_DEG = 15.0
#: The ground's smoothing round each ring: as far as the ring's cells are
#: narrower than its rows, in row spacings, so near the pole a cell of the
#: globe is about as wide as it is tall. A ring's cells at the pole are
#: slivers a few km wide whose heights the globe's grid leaves differing by
#: hundreds of metres; each keeps its own mean on the region's fine ground,
#: so the sea floor round the hub was drawn as a star of streaks.
GROUND_SIGMA_ROWS = 1.0


def _ring_sigma(height: int, width: int, rows: float) -> np.ndarray:
    """Each row's smoothing round its ring, in columns: ``rows`` row
    spacings times (1 / cos latitude - 1), none where a ring's cells are as
    wide as its rows (the equator) and the whole ring at the pole."""
    lat = 90.0 - (np.arange(height) + 0.5) * 180.0 / height
    cos_lat = np.maximum(np.cos(np.deg2rad(lat)), 1e-9)
    return rows * (1.0 / cos_lat - 1.0) * (180.0 / height) / (360.0 / width)


def _round_rings(values: np.ndarray, sigma: np.ndarray,
                 weight: np.ndarray = None) -> np.ndarray:
    """``values`` (rows, columns) smoothed round each northern ring whose
    ``sigma`` (columns) is at least half a column, by a Gaussian that wraps,
    as its Fourier transform; weighted by ``weight`` where it is given (a
    cell of no weight takes its neighbours' mean and gives none)."""
    height, width = values.shape
    out = np.asarray(values, dtype=np.float64).copy()
    rows = np.array([r for r in range(height // 2) if sigma[r] >= 0.5], dtype=np.int64)
    if not rows.size:
        return out
    wave = np.fft.rfftfreq(width) * 2.0 * np.pi
    gain = np.exp(-0.5 * (sigma[rows, None] * wave[None, :]) ** 2)

    def blur(array):
        return np.fft.irfft(np.fft.rfft(array, axis=1) * gain, n=width, axis=1)

    if weight is None:
        out[rows] = blur(out[rows])
        return out
    w = np.asarray(weight, dtype=np.float64)[rows]
    total = blur(out[rows] * w)
    share = blur(w)
    out[rows] = np.where(share > 1e-6, total / np.maximum(share, 1e-6), out[rows])
    return out


def smooth_round_pole(fields, cfg) -> None:
    """A disc's hub is its globe's pole, where a latitude-longitude grid's
    cells are slivers: its moisture transport leaves the rings nearest the
    pole streaked from one sliver to the next (a Sketch globe's top row ran
    from 92 to 11,268 mm of rain), which on the disc are spokes out of the
    hub. Each ring of cells is smoothed along itself as far as its cells are
    narrower than its rows (:data:`POLE_SIGMA_ROWS`), and the water's fields
    within :data:`HUB_ARC_DEG` of the pole over an arc of the globe as well,
    so their smoothing reaches round the whole ring at the pole and fades
    out toward the equator: near the hub the disc's rain runs in rings. The
    heat keeps its own variation round each ring (land against sea), so
    its thresholds are not drawn as circles. In place, on the climate
    fields only, for a disc's region as it reads its globe
    (world/region_generation.py)."""
    if not is_disc(cfg):
        return
    shape = np.asarray(fields["land"]).shape
    height, width = shape
    lat = 90.0 - (np.arange(height) + 0.5) * 180.0 / height
    cos_lat = np.maximum(np.cos(np.deg2rad(lat)), 1e-9)
    ring = _ring_sigma(height, width, POLE_SIGMA_ROWS)
    # And near the hub, an arc of the globe round each ring (a cell of a
    # ring spans its longitude step times cos latitude of arc).
    reach = HUB_REACH_DEG * np.clip(1.0 - (90.0 - lat) / HUB_ARC_DEG, 0.0, 1.0)
    hub = np.maximum(ring, reach / ((360.0 / width) * cos_lat))
    for name, value in list(fields.items()):
        if not name.startswith(POLE_SMOOTHED) or "wind" in name:
            continue
        array = np.asarray(value)
        if array.shape != shape or array.dtype.kind != "f":
            continue
        sigma = hub if name.startswith(HUB_SMOOTHED) else ring
        fields[name] = _round_rings(array, sigma).astype(array.dtype)


def smooth_ground_round_pole(fields, cfg) -> None:
    """The ground round a disc's hub as its region reads it: each ring of
    the globe's heights near the pole smoothed along itself as far as its
    cells are narrower than its rows (:data:`GROUND_SIGMA_ROWS`), the land
    among the land and the sea among the sea, so no coast moves (the land
    is the globe's land mask, and an average of heights above the sea is
    above it) and no lake's ground is touched. The sea floor's eased means
    and bound and the routing surface follow the heights. Without it the
    region held each sliver's own mean, and the sea floor round the hub was
    a star of streaks. In place, for a disc's region as it reads its globe
    (world/region_generation.py); a globe's are never changed."""
    if not is_disc(cfg):
        return
    from .continent_terrain import (SEA_FLOOR_BOUND_FIELD, SEA_FLOOR_EASE_FIELD,
                                    sea_floor_bound, sea_floor_ease)
    elevation = np.asarray(fields["elevation"])
    height, width = elevation.shape
    land = np.asarray(fields["land"], dtype=bool)
    lake = np.asarray(fields.get("lake", np.zeros(land.shape, dtype=bool)), dtype=bool)
    sigma = _ring_sigma(height, width, GROUND_SIGMA_ROWS)
    z = np.asarray(elevation, dtype=np.float64)
    dry = land & ~lake
    sea = ~land
    out = z.copy()
    out = np.where(dry, _round_rings(z, sigma, dry), out)
    out = np.where(sea, _round_rings(z, sigma, sea), out)
    sea_level = float(getattr(cfg, "sea_level_m", 0.0))
    # The land stays above the waterline and the sea below it, as they were.
    out = np.where(dry, np.maximum(out, np.minimum(z, sea_level)), out)
    out = np.where(sea, np.minimum(out, np.maximum(z, sea_level)), out)
    change = out - z
    fields["elevation"] = out.astype(elevation.dtype)
    routing = fields.get("hydrology_routing_elevation_m")
    if routing is not None:
        fields["hydrology_routing_elevation_m"] = (
            np.asarray(routing, dtype=np.float64) + np.where(land, change, 0.0)
        ).astype(np.asarray(routing).dtype)
    if SEA_FLOOR_EASE_FIELD in fields:
        fields[SEA_FLOOR_EASE_FIELD] = sea_floor_ease(fields["elevation"], land, sea_level)
    if SEA_FLOOR_BOUND_FIELD in fields:
        fields[SEA_FLOOR_BOUND_FIELD] = sea_floor_bound(fields["elevation"], sea_level)
