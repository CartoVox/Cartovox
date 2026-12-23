"""A Real Earth region's own coast: the measured one, not the globe's cells.

A region map refines its host planet, and the host holds Earth in cells of a
half or a quarter of a degree. Refined from those alone, a region the size of
Denmark had no Øresund, no Great Belt, no Funen and no Bornholm: a plausible
coast, but not Earth's. The app ships Natural Earth's 1:10m land at 1/128
degree (world/earth_coast.py), under a kilometre, so a region framed on Real
Earth holds that coast at every step, the way a region made from an author's
own map holds the drawing's (world/region_drawing.py ``hold_tile``).

* Ground that changes side takes Earth's height there: an installed height
  pack's (world/earth_heights.py), or the bundled quarter-degree relief's,
  kept on its side of the sea and eased from the shore.
* With a height pack all the land it covers stands at its heights, with a
  little of the region's own detail finer than the pack's samples.
* A lake the globe holds as whole cells takes its surveyed shore
  (:func:`lake_ground`): held as cells, Observed Earth's half-degree lakes
  covered a quarter of Sweden and Norway in squares.
* The finest step's own ponds stand only where a lake was surveyed
  (:func:`pond_ground`).
* An island the globe holds as sea takes the climate of the nearest land,
  not the open sea's (:func:`shore_climate`): Bornholm, Oland and Lolland
  stood under ice in a Denmark whose coasts were 9 C.
* Ground the author sculpted keeps the author's coast, and a globe whose land
  no longer matches Earth's never reads the bitmap (``trusted_cells``).

A region framed before this module keeps the coast it was built with: only a
region whose record says ``earth_ground`` is held.
"""

from __future__ import annotations

import hashlib
import io
import os
from functools import lru_cache
from typing import Any, Dict, Mapping, Optional, Tuple

import numpy as np

ALGORITHM = "earth-region-ground-1"
#: How a region's tiles hold it; a change builds Real Earth's regions again.
#: earth-region-rules-2: the finest step's own ponds stand only on surveyed
#: lakes (:func:`pond_ground`).
#: earth-region-rules-3: islands of a few score km² take the shore's climate
#: too (:func:`_land_shares`); a pack's sea floor eases into the world's own
#: where the pack has no block (:func:`_sea_share`).
RULES = "earth-region-rules-3"
FILE_NAME = "earth-ground.npz"
#: Land stands at least this far above the sea, and sea this far below.
SHORE_M = 0.5
#: How fast ground that changed side climbs or sinks from its new shore, m a
#: km, and the height and depth it reaches where no sounding says more.
LAND_RISE, LAND_CAP_M = 1.5, 12.0
SEA_FALL, SEA_CAP_M = 4.0, 30.0
#: The region's own fine relief kept on ground that changed side, m, and on
#: ground read from a height pack, as a share.
DETAIL_M = 3.0
#: Ground this close to a held lake's shore stands above its water, km.
LAKE_SHORE_KM = 2.0
PACK_DETAIL_SHARE = 0.25
#: A stroke that moved the ground by more than this keeps its own coast, m.
STROKE_M = 0.5
#: A globe cell held as sea with this share of land on Earth has a shore.
SHORE_SHARE = 0.01
KM_PER_DEG = 111.19


def record(world_dir: str) -> Optional[Dict[str, Any]]:
    """What a new region of this world says of its ground: the measured
    coast's identity and the height pack read, or None off Real Earth."""
    from . import earth_coast, earth_heights
    from .config import load_saved_config
    from .manifest import read_json

    cfg, _migration = load_saved_config(
        read_json(os.path.join(world_dir, "world_config.json"), {}) or {})
    if not getattr(cfg, "real_earth", "") or earth_coast.bitmap() is None:
        return None
    if trusted(world_dir, cfg) is None:
        return None
    return {"algorithm": ALGORITHM, "coast": earth_coast.BUNDLE,
            "heights": earth_heights.identity()}


def trusted(world_dir: str, cfg: Any) -> Optional[np.ndarray]:
    """The host's cells whose coast is Earth's as measured, or None."""
    from .earth_coast import trusted_cells
    from .field_source import WorldFieldSource

    land = np.asarray(WorldFieldSource(world_dir).fields({"land"})["land"], dtype=bool)
    return trusted_cells(world_dir, cfg, land)


def task(world_dir: str, spec: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """What a region's tasks carry: where the trusted cells are kept."""
    held = spec.get("earth_ground")
    if not isinstance(held, Mapping):
        return None
    from .config import load_saved_config
    from .manifest import read_json
    from .region_maps import spec_path

    cfg, _migration = load_saved_config(
        read_json(os.path.join(world_dir, "world_config.json"), {}) or {})
    cells = trusted(world_dir, cfg)
    if cells is None:
        return None
    packed = np.packbits(cells)
    digest = hashlib.sha256(repr((RULES, held.get("algorithm"), held.get("coast"), held.get("heights"),
                                  cells.shape)).encode() + packed.tobytes()).hexdigest()[:32]
    path = os.path.join(os.path.dirname(spec_path(world_dir, spec["id"])), FILE_NAME)
    try:
        with np.load(path, allow_pickle=False) as found:
            kept = str(found["digest"]) == digest
    except (OSError, ValueError, KeyError):
        kept = False
    if not kept:
        out = io.BytesIO()
        np.savez(out, digest=digest, shape=np.array(cells.shape), cells=packed)
        part = path + ".part"
        with open(part, "wb") as handle:
            handle.write(out.getvalue())
        os.replace(part, path)
    return {"earth": True, "path": path, "digest": digest, "heights": held.get("heights")}


@lru_cache(maxsize=2)
def _cells(path: str, digest: str) -> np.ndarray:
    with np.load(path, allow_pickle=False) as found:
        if str(found["digest"]) != digest:
            raise ValueError("The region's record of Earth's coast changed while it was read")
        rows, cols = (int(n) for n in found["shape"])
        return np.unpackbits(found["cells"], count=rows * cols).reshape(rows, cols).astype(bool)


@lru_cache(maxsize=1)
def _relief() -> np.ndarray:
    from .real_earth import BUNDLE, _asset
    with np.load(io.BytesIO(_asset(BUNDLE)), allow_pickle=False) as data:
        return data["elevation"].astype(np.float32)


def _bundled(lat: np.ndarray, lon: np.ndarray) -> np.ndarray:
    relief = _relief()
    rows, cols = relief.shape
    v = np.clip((90.0 - lat) * rows / 180.0 - 0.5, 0, rows - 1)
    u = (lon + 180.0) * cols / 360.0 - 0.5
    r0, c0 = np.floor(v).astype(np.int64), np.floor(u).astype(np.int64)
    fv, fu = v - r0, u - c0
    r1 = np.minimum(r0 + 1, rows - 1)
    return ((relief[r0, c0 % cols] * (1 - fu) + relief[r0, (c0 + 1) % cols] * fu) * (1 - fv)
            + (relief[r1, c0 % cols] * (1 - fu) + relief[r1, (c0 + 1) % cols] * fu) * fv)


def measured_heights(lat: np.ndarray, lon: np.ndarray, heights: Optional[str]
                     ) -> Tuple[np.ndarray, np.ndarray]:
    """Earth's height at points, m, and where it is a height pack's."""
    ground = _bundled(lat, lon)
    covered = np.zeros(ground.shape, dtype=bool)
    if heights:
        from .earth_heights import finest, identity
        pack = finest() if identity() == heights else None
        if pack is not None:
            fine, covered = pack.sample(lon.ravel(), lat.ravel())
            covered = covered.reshape(ground.shape)
            ground = np.where(covered, fine.reshape(ground.shape), ground)
    return ground, covered


def _sea_share(lat: np.ndarray, lon: np.ndarray, heights: Optional[str]) -> np.ndarray:
    """How far (0-1) the sea floor at points is the height pack's. A pack has
    no block of open sea: read alone, the North Sea off Norway stepped from
    the world's 20 m to the pack's 150 m along the sixth meridian. It eases
    across, as the World map's own floor does (world/map_tiles.py)."""
    from .earth_heights import finest, identity
    from .map_tiles import PACK_SEA_FADE_DEG
    pack = finest() if heights and identity() == heights else None
    if pack is None:
        return np.zeros(np.shape(lat), dtype=np.float32)
    return pack.reach(lon, lat, PACK_SEA_FADE_DEG)


def measured_land(lat: np.ndarray, lon: np.ndarray, cell_km: float) -> np.ndarray:
    """Which cells ``cell_km`` across, centred at ``lat`` and ``lon``, are
    Earth's land: a cell finer than the bitmap by its curve, a coarser one
    by the larger share of the samples on it."""
    from . import earth_coast
    coast = earth_coast.bitmap()
    side = earth_coast.SAMPLES_PER_DEGREE
    sample_km = KM_PER_DEG / side
    if cell_km <= sample_km:
        return earth_coast.land_sign(coast, lon, lat, sample_km / cell_km) > 0.0
    count = int(min(max(np.ceil(cell_km / sample_km), 2), 8))
    offsets = (np.arange(count) + 0.5) / count - 0.5
    half = np.radians(lat)
    share = np.zeros(lat.shape, dtype=np.float32)
    # The plane's axes are north and east to well under a cell over a region
    # map's own cells.
    for dy in offsets:
        rows = np.floor((90.0 - lat - dy * cell_km / KM_PER_DEG) * side).astype(np.int64)
        for dx in offsets:
            east = dx * cell_km / (KM_PER_DEG * np.maximum(np.cos(half), 0.02))
            share += coast.bits(rows, np.floor((lon + east + 180.0) * side).astype(np.int64))
    return share / count ** 2 >= 0.5


def shore_climate(crop, earth: Optional[Mapping[str, Any]], cfg):
    """The globe's cells round a tile with those it holds as sea, and Earth
    partly as land, under the climate of the nearest land it holds, brought
    to the shore's height: temperatures and rain, by season. The crop itself
    where there are none (or off Real Earth)."""
    if not earth or not earth.get("earth") or not hasattr(crop, "rows"):
        return crop
    fields = crop.fields
    land = np.asarray(fields["land"], dtype=bool)
    if land.all() or not land.any():
        return crop
    cells = _cells(earth["path"], earth["digest"])[np.ix_(crop.rows, crop.cols)]
    lit = ~land & cells
    lit[lit] = _land_shares(crop.height, crop.width, np.asarray(crop.rows)[np.nonzero(lit)[0]],
                            np.asarray(crop.cols)[np.nonzero(lit)[1]]) >= SHORE_SHARE
    if not lit.any():
        return crop
    import cv2
    _far, label = cv2.distanceTransformWithLabels(
        (~land).astype(np.uint8), cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL)
    # Labels number the land cells in row order.
    source = np.flatnonzero(land)[label[lit] - 1]
    height = np.maximum(np.asarray(fields["elevation"], dtype=float).ravel()[source]
                        - float(getattr(cfg, "sea_level_m", 0.0)), 0.0)
    warmer = float(getattr(cfg, "lapse_rate_c_per_km", 6.2)) * height / 1000.0
    out = dict(fields)
    for name in fields:
        warm = name.startswith("temp_") or (name.startswith("_season_") and name.endswith("_temperature"))
        if not warm and name != "precip_annual" and not (
                name.startswith("_season_") and name.endswith("_precip")):
            continue
        values = np.array(fields[name], dtype=float)
        if values.shape != land.shape:
            continue
        values[lit] = values.ravel()[source] + (warmer if warm else 0.0)
        out[name] = values
    return crop.with_fields(out)


def _land_shares(rows: int, cols: int, row: np.ndarray, col: np.ndarray) -> np.ndarray:
    """Earth's land share of cells of a ``rows`` x ``cols`` globe, read every
    other sample of the coast: at sixteen points a cell a half-degree one
    held no Aero and no Laeso, and they stood under the open sea's ice."""
    from . import earth_coast
    coast, side = earth_coast.bitmap(), earth_coast.SAMPLES_PER_DEGREE
    count = max(4, int(np.ceil(180.0 / rows * side / 2)))
    offsets = (np.arange(count) + 0.5) / count
    out = np.zeros(row.size, dtype=np.float32)
    for at in range(0, row.size, 1024):
        r, c = row[at:at + 1024, None], col[at:at + 1024, None]
        v = np.floor((r + offsets) * 180.0 / rows * side).astype(np.int64)
        u = np.floor((c + offsets) * 360.0 / cols * side).astype(np.int64)
        shape = (v.shape[0], count, count)
        out[at:at + 1024] = coast.bits(np.broadcast_to(v[:, :, None], shape),
                                       np.broadcast_to(u[:, None, :], shape)).mean(axis=(1, 2))
    return out


@lru_cache(maxsize=1)
def _lake_bits() -> Optional[np.ndarray]:
    from .observed_earth import BUNDLE, _asset
    try:
        with np.load(io.BytesIO(_asset(BUNDLE)), allow_pickle=False) as data:
            return data["lake_subcells"]
    except (OSError, KeyError):
        return None


def measured_lakes(lat: np.ndarray, lon: np.ndarray, cell_km: float) -> Optional[np.ndarray]:
    """Which points are on a surveyed lake (HydroLAKES at 1/64 degree)."""
    bits = _lake_bits()
    if bits is None:
        return None
    from .map_tiles import _observed_lake_sign
    from .observed_earth import sample_shoreline
    _, rows, cols = bits.shape
    sx, sy = (lon + 180.0) * cols / 360.0 - 0.5, (90.0 - lat) * rows / 180.0 - 0.5
    sign = _observed_lake_sign(bits, sx, sy, 180.0 / rows * KM_PER_DEG / cell_km)
    return sample_shoreline(bits, sx, sy) if sign is None else np.asarray(sign) > 0.0


def _trusted_here(earth: Mapping[str, Any], lat: np.ndarray, lon: np.ndarray) -> np.ndarray:
    cells = _cells(earth["path"], earth["digest"])
    rows, cols = cells.shape
    return cells[np.clip(np.floor((90.0 - lat) * rows / 180.0).astype(np.int64), 0, rows - 1),
                 np.floor((lon + 180.0) * cols / 360.0).astype(np.int64) % cols]


def pond_ground(window, earth: Mapping[str, Any]) -> Optional[np.ndarray]:
    """Where a procedural tile's own streams may leave a pond: on Earth's
    surveyed lakes, and anywhere on ground that is not Earth's as measured.
    The fine ground's hollows are invented, and the ponds in them drowned
    3.8% of an Iceland whose lakes cover 0.6%. None (anywhere) off Real
    Earth or without the survey."""
    if not earth.get("earth"):
        return None
    lat = np.asarray(window.lat, float)
    lon = (np.asarray(window.lon, float) + 180.0) % 360.0 - 180.0
    lakes = measured_lakes(lat, lon, float(window.cell_km))
    return None if lakes is None else lakes | ~_trusted_here(earth, lat, lon)


def lake_ground(z: np.ndarray, land: np.ndarray, window, crop, earth: Optional[Mapping[str, Any]],
                sea_level: float) -> Tuple[np.ndarray, Optional[np.ndarray]]:
    """The ground a tile's water is routed on with the lakes of the step
    above held to their surveyed shores: their beds sunk below their level,
    and the rest of their cells raised to dry ground beside them. Returns
    the heights and where a held lake may stand (None: anywhere)."""
    if not earth or not earth.get("earth"):
        return z, None
    from .continent_hydrology import lake_levels
    fields = crop.fields
    levels = np.asarray(fields["_lake_level_m"] if "_lake_level_m" in fields
                        else lake_levels(fields), dtype=float)
    if not np.isfinite(levels).any():
        return z, None
    lat = np.asarray(window.lat, float)
    lon = (np.asarray(window.lon, float) + 180.0) % 360.0 - 180.0
    cell_km = float(window.cell_km)
    surveyed = measured_lakes(lat, lon, cell_km)
    if surveyed is None:
        return z, None
    row, col = crop.cell_of(window.lat, window.lon)
    here = levels[row, col]
    near = crop.neighbourhood(np.where(np.isfinite(levels), levels, -np.inf), np.max)[row, col]
    on = _trusted_here(earth, lat, lon) & np.asarray(window.reached, dtype=bool) & land
    level = np.where(np.isfinite(here), here, near)
    water = surveyed & on & np.isfinite(level)
    shore = _shore_km(water, cell_km)
    ground, _covered = measured_heights(lat, lon, earth.get("heights"))
    # The rest of a lake's cells, and the low ground of the cells round
    # them close to its shore: dry, and no lower than the water beside it.
    beside = on & ~water & (np.isfinite(here) | (np.isfinite(level) & (shore <= LAKE_SHORE_KM)))
    from . import downscale as ds
    factor = int(window.factor)
    smooth = (ds._bilinear(ds._block_mean(z, factor), factor)
              if factor > 1 and z.shape[0] % factor == 0 and z.shape[1] % factor == 0 else z)
    detail = np.clip(z - smooth, -DETAIL_M, DETAIL_M) * np.minimum(shore, 1.0)
    # NaN levels (no lake near) are never chosen.
    with np.errstate(invalid="ignore"):
        dry = np.maximum(np.maximum(z, np.where(np.isfinite(here), sea_level + ground, -np.inf)),
                         level + SHORE_M + np.minimum(LAND_RISE * shore, LAND_CAP_M) + detail)
        bed = np.minimum(z, level - np.minimum(SHORE_M + SEA_FALL * shore, SEA_CAP_M))
    out = np.where(beside, np.maximum(dry, level + 0.1), np.where(water, bed, z))
    return out, water | ~on


def _shore_km(land: np.ndarray, cell_km: float) -> np.ndarray:
    """Each cell's distance to the other side of the coast, km."""
    import cv2
    inside = cv2.distanceTransform(land.astype(np.uint8), cv2.DIST_L2, 5)
    outside = cv2.distanceTransform((~land).astype(np.uint8), cv2.DIST_L2, 5)
    return np.minimum(np.where(land, inside, outside), 1e4) * cell_km


def hold(z: np.ndarray, land: np.ndarray, window, earth: Mapping[str, Any], *,
         sea_level: float, strokes: Optional[np.ndarray] = None
         ) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """A tile's finished ground with Earth's measured coast held on it: the
    heights, the land, and which cells changed side."""
    lat, lon = np.asarray(window.lat, float), np.asarray(window.lon, float)
    lon = (lon + 180.0) % 360.0 - 180.0
    on = _trusted_here(earth, lat, lon) & np.asarray(window.reached, dtype=bool)
    if strokes is not None:
        on &= np.abs(strokes) <= STROKE_M
    was = np.asarray(land, dtype=bool)
    if not on.any():
        return z, was, np.zeros(was.shape, dtype=bool)
    z = np.asarray(z, dtype=np.float64)
    out = np.where(on, measured_land(lat, lon, float(window.cell_km)), was)
    moved = out != was
    ground, covered = measured_heights(lat, lon, earth.get("heights"))
    covered &= on
    shore = _shore_km(out, float(window.cell_km))
    from . import downscale as ds
    factor = int(window.factor)
    smooth = (ds._bilinear(ds._block_mean(z, factor), factor)
              if factor > 1 and z.shape[0] % factor == 0 and z.shape[1] % factor == 0 else z)
    detail = z - smooth
    low, high = sea_level + SHORE_M, sea_level - SHORE_M
    ramp = np.minimum(LAND_RISE * shore, LAND_CAP_M)
    raised = np.maximum(sea_level + np.maximum(ground, ramp)
                        + np.clip(detail, -DETAIL_M, DETAIL_M) * np.minimum(shore, 1.0), low)
    sunk = np.minimum(sea_level + np.minimum(ground, -np.minimum(SEA_FALL * shore, SEA_CAP_M)), high)
    held = np.where(moved, np.where(out, raised, sunk), z)
    if covered.any():
        share = _sea_share(lat, lon, earth.get("heights"))
        kept = np.where(out, np.maximum(sea_level + ground + PACK_DETAIL_SHARE * detail, low),
                        np.minimum(share * (sea_level + ground) + (1.0 - share) * held, high))
        held = np.where(covered, kept, held)
    return held, out, moved
