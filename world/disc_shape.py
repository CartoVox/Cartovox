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


#: The climate fields a disc's region reads from its globe that are smoothed
#: round the pole (:func:`smooth_round_pole`); winds are left, since their
#: east and north turn with longitude there.
POLE_SMOOTHED = ("temp_", "precip", "_season_", "runoff_", "aridity", "snow", "ice_fraction")
#: How far round a ring the smoothing reaches: this many of the globe's row
#: spacings times (1 - cos latitude), so 0.4 rows at 30 degrees, 1.5 at 60
#: and 3 at the pole, where that is the whole ring. The globe's rain near
#: its pole runs in sectors bounded by meridians, which on a disc are
#: straight spokes; half this left a dry sector 270 km out from the hub with
#: ruled edges.
POLE_SIGMA_ROWS = 3.0
#: Within this arc of the pole the smoothing also reaches round each ring
#: as far as :data:`HUB_REACH_DEG` of arc at the pole, less linearly out to
#: here: near the hub the globe's rain ran in a dry sector sixty columns
#: wide, which the row-based smoothing only blurred at its edges, two ruled
#: spokes out of the hub.
HUB_ARC_DEG = 25.0
HUB_REACH_DEG = 15.0


def smooth_round_pole(fields, cfg) -> None:
    """A disc's hub is its globe's pole, where a latitude-longitude grid's
    cells are slivers: its moisture transport leaves the rings nearest the
    pole streaked from one sliver to the next (a Sketch globe's top row ran
    from 92 to 11,268 mm of rain), which on the disc are spokes out of the
    hub. Each ring of cells is smoothed along itself as far as its cells are
    narrower than its rows (:data:`POLE_SIGMA_ROWS`), and within
    :data:`HUB_ARC_DEG` of the pole over an arc of the globe as well, so
    the smoothing reaches round the whole ring at the pole and fades out
    toward the equator: near the hub the disc's climate runs in rings. In
    place, on the climate fields only, for a disc's region as it reads its
    globe (world/region_generation.py)."""
    if not is_disc(cfg):
        return
    shape = np.asarray(fields["land"]).shape
    height, width = shape
    lat = 90.0 - (np.arange(height) + 0.5) * 180.0 / height
    # Cells of a ring the smoothing spans: as many more as the ring's cells
    # are narrower than its rows, so none where they are as wide (the
    # equator) and the whole ring at the pole.
    cos_lat = np.maximum(np.cos(np.deg2rad(lat)), 1e-9)
    narrow = 1.0 / cos_lat - 1.0
    sigma = POLE_SIGMA_ROWS * narrow * (180.0 / height) / (360.0 / width)
    # And near the hub, an arc of the globe round each ring (a cell of a
    # ring spans its longitude step times cos latitude of arc).
    reach = HUB_REACH_DEG * np.clip(1.0 - (90.0 - lat) / HUB_ARC_DEG, 0.0, 1.0)
    sigma = np.maximum(sigma, reach / ((360.0 / width) * cos_lat))
    rows = np.array([r for r in range(height // 2) if sigma[r] >= 0.5], dtype=np.int64)
    if not rows.size:
        return
    # A Gaussian round each ring, wrapping, as its Fourier transform.
    wave = np.fft.rfftfreq(width) * 2.0 * np.pi
    gain = np.exp(-0.5 * (sigma[rows, None] * wave[None, :]) ** 2)
    for name, value in list(fields.items()):
        if not name.startswith(POLE_SMOOTHED):
            continue
        array = np.asarray(value)
        if array.shape != shape or array.dtype.kind != "f":
            continue
        out = array.astype(np.float64, copy=True)
        out[rows] = np.fft.irfft(np.fft.rfft(out[rows], axis=1) * gain, n=width, axis=1)
        fields[name] = out.astype(array.dtype)
