"""A ring drawn from a saved globe, sampled at the ring's own detail.

The ring map (world/ringworld.py ``globe_floor``) reads each of its cells
off the source globe. Read off the globe's saved cells, a ring can never
be finer than the globe: a Real Earth globe built at Quick saves half a
degree (some 55 km) a cell, while a Full ring's belt asks for a seventh of
a degree. So the build reads a finer source, and only along the belt:

* **Real Earth** globes read the shipped ETOPO 2022 quarter-degree heights
  (world/real_earth.py ``BUNDLE``), the observed ground the globe was
  itself built from, levelled onto the globe's own coasts: wherever the
  globe and its neighbours are all land the ring keeps land, and the coast
  between is the finer survey's.
* **Simulated** globes are re-simulated along the belt at the scale the
  ring's cells ask for (2x, 4x or 8x), window by window, by the same
  machinery as the World map's real detail (world/downscale.py
  ``downscale_window``): the saved globe is the guide, every coarse cell
  keeps its mean height, and the rivers cut their valleys.

Everything off the belt keeps the globe's own (smoothly read) heights.
The result is kept beside the ring as ``ring-globe-detail.npz``, the
finer heights less the plain reading of the coarse snapshot (zero off the
belt), so a rebuild reads the same ground without the source globe, and a
ring whose belt moved re-derives only when its globe is still there.
The quick candidate preview on Create keeps reading the saved cells.
"""
from __future__ import annotations

import io
import math
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np

#: The kept file beside a built ring; ``SCHEMA`` changes with the method.
DETAIL_FILE = "ring-globe-detail.npz"
SCHEMA = 1
#: A ring cell must be this much finer than the source's before a finer
#: source is read: within it the saved cells are as fine as the ring.
WORTH = 1.4
#: The finest refinement read (the HD region's cap too, for one window).
MAX_SCALE = 8
#: The finer globe's whole grid at most, cells (float32: 96 MB).
MAX_FINE_CELLS = 24_000_000
#: Saved cells round the belt also refined, so the ring's bilinear reads at
#: its edge and a window's coast guard both see refined ground.
BAND_PAD = 2
#: Saved cells each window reaches past its tile, blended into the next.
OVERLAP = 2
#: Fine cells one window may hold (world/downscale.py MAX_FINE_CELLS).
WINDOW_FINE_CELLS = 700_000
#: A tile's side at most, saved cells: small enough that the belt's windows
#: share out across the cores, large enough that their margins stay cheap.
TILE_CELLS = 96
#: One window's working memory at most, for the worker count.
WINDOW_BYTES = 700 * 1024 ** 2


@dataclass
class Detail:
    """The finer source the ring reads: its heights on a ``scale`` times
    finer globe grid, how they were made, and the saved cells they cover."""
    elevation: np.ndarray
    scale: int
    kind: str
    band: np.ndarray
    #: The Real Earth height pack read (world/earth_heights.py
    #: ``identity``), or None when the shipped heights were.
    heights: str | None = None


def ring_cell_deg(grid, cfg) -> float:
    """The finest step, in source degrees, between the ring's cells."""
    along = 360.0 / grid.w
    if cfg.ring_globe_mode == "full_wrap":
        return min(along, 180.0 / grid.h)
    return along


def wanted_scale(grid, cfg, shape) -> int:
    """How many times finer than the saved globe the ring's cells read it:
    1 when the saved cells are already about as fine, else 2, 4 or 8."""
    rows, columns = shape
    ratio = (360.0 / columns) / ring_cell_deg(grid, cfg)
    if ratio < WORTH:
        return 1
    scale = 2
    while scale < MAX_SCALE and scale * math.sqrt(2.0) < ratio:
        scale *= 2
    while scale > 1 and rows * columns * scale * scale > MAX_FINE_CELLS:
        scale //= 2
    return scale


def belt_cells(grid, cfg, shape) -> np.ndarray:
    """The saved cells the ring reads, with ``BAND_PAD`` round them."""
    from .ringworld import globe_coordinates
    rows, columns = shape
    lon, lat = globe_coordinates(grid, cfg)
    x = np.floor((np.asarray(lon) / math.tau + 0.5) * columns).astype(int) % columns
    y = np.clip(np.floor((0.5 - np.asarray(lat) / math.pi) * rows).astype(int), 0, rows - 1)
    band = np.zeros(shape, dtype=bool)
    band[y.ravel(), x.ravel()] = True
    for _ in range(BAND_PAD):
        grown = band.copy()
        grown[1:] |= band[:-1]
        grown[:-1] |= band[1:]
        grown |= np.roll(band, 1, axis=1) | np.roll(band, -1, axis=1)
        band = grown
    return band


def upsample(field: np.ndarray, scale: int) -> np.ndarray:
    """A globe field read bilinearly at ``scale`` times its cells, round the
    longitude seam and clamped at the poles: the reading the ring makes of
    the saved cells, at the finer cells' centres."""
    field = np.asarray(field, dtype=np.float32)
    if scale == 1:
        return field.copy()
    height, width = field.shape
    ys = (np.arange(height * scale) + 0.5) / scale - 0.5
    xs = (np.arange(width * scale) + 0.5) / scale - 0.5
    y0 = np.floor(ys).astype(int)
    x0 = np.floor(xs).astype(int)
    fy = (ys - y0).astype(np.float32)[:, None]
    fx = (xs - x0).astype(np.float32)[None, :]
    across = field[:, x0 % width] * (1 - fx) + field[:, (x0 + 1) % width] * fx
    return (across[np.clip(y0, 0, height - 1)] * (1 - fy)
            + across[np.clip(y0 + 1, 0, height - 1)] * fy).astype(np.float32)


def _expand(mask: np.ndarray, scale: int) -> np.ndarray:
    return np.repeat(np.repeat(mask, scale, axis=0), scale, axis=1)


# ---------------------------------------------------------------------------
# Real Earth: the observed quarter degree
# ---------------------------------------------------------------------------

def etopo() -> np.ndarray:
    """The shipped ETOPO 2022 heights, metres, north row first."""
    from .real_earth import BUNDLE, _asset
    with np.load(io.BytesIO(_asset(BUNDLE)), allow_pickle=False) as archive:
        return np.asarray(archive["elevation"], dtype=np.float32)


#: Coast-bitmap samples read across each finer cell, each way.
COAST_SAMPLES = 4


def coast_share(shape, cells: np.ndarray):
    """The shipped Natural Earth coast bitmap's land share (world/earth_coast.py,
    1/128 degree) of the finer cells ``cells`` (flat indices) of a global grid
    ``shape``, or None when the app does not carry it."""
    from .earth_coast import SAMPLES_PER_DEGREE, bitmap
    coast = bitmap()
    if coast is None:
        return None
    rows, columns = shape
    offsets = (np.arange(COAST_SAMPLES) + 0.5) / COAST_SAMPLES
    share = np.empty(cells.size, dtype=np.float32)
    for start in range(0, cells.size, 200_000):
        chunk = cells[start:start + 200_000]
        row, col = np.divmod(chunk, columns)
        lat = 90.0 - (row[:, None, None] + offsets[None, :, None]) * 180.0 / rows
        lon = -180.0 + (col[:, None, None] + offsets[None, None, :]) * 360.0 / columns
        v = np.floor((90.0 - lat) * SAMPLES_PER_DEGREE).astype(np.int64)
        u = np.floor((lon + 180.0) * SAMPLES_PER_DEGREE).astype(np.int64)
        v, u = np.broadcast_arrays(v, u)
        share[start:start + chunk.size] = coast.bits(v.ravel(), u.ravel()).reshape(
            chunk.size, -1).mean(axis=1)
    return share


def coast_trust(folder, config, coarse: np.ndarray):
    """The saved cells whose coast the Natural Earth bitmap may draw, as a
    Real Earth world's map tiles let it (world/earth_coast.py
    ``trusted_cells``: the globe must still have Earth's coast; not the
    Antarctic ice front, not ground the author sculpted), or None."""
    from types import SimpleNamespace
    from .earth_coast import trusted_cells
    cfg = SimpleNamespace(real_earth="ring", radius_km=float(config.get("radius_km") or 6371.0))
    return trusted_cells(str(folder) if folder is not None else "", cfg, coarse > 0)


#: The shipped ETOPO heights' cell, degrees: a finer ring reads a pack.
ETOPO_DEG = 0.25
#: Pack samples read across each finer cell, each way, at most.
PACK_SAMPLES = 4
#: Finer cells read from a pack at a time (memory).
PACK_CHUNK = 500_000


def pack_wanted(fine_shape, pack) -> bool:
    """Whether ``pack`` (world/earth_heights.py ``Pack``) is worth reading
    for a finer globe of ``fine_shape``: its cells finer than the shipped
    quarter degree, and the pack finer than they are."""
    if pack is None:
        return False
    cell = 360.0 / fine_shape[1]
    return cell < ETOPO_DEG and pack.samples * cell > 1.0


def _read_pack(heights: np.ndarray, on_belt: np.ndarray, pack) -> None:
    """Belt cells of ``heights`` (a global latitude/longitude grid) that
    the pack covers whole take its mean height there, in place."""
    fine_rows, fine_columns = heights.shape
    cell_rows, cell_columns = 180.0 / fine_rows, 360.0 / fine_columns
    k = int(min(PACK_SAMPLES, max(1, round(cell_columns * pack.samples))))
    offsets = (np.arange(k, dtype=np.float64) + 0.5) / k
    flat = heights.reshape(-1)
    cells = np.flatnonzero(on_belt.reshape(-1))
    for start in range(0, cells.size, PACK_CHUNK):
        chunk = cells[start:start + PACK_CHUNK]
        row, column = np.divmod(chunk, fine_columns)
        v = (row[:, None, None] + offsets[None, :, None]) * cell_rows * pack.samples
        u = (column[:, None, None] + offsets[None, None, :]) * cell_columns * pack.samples
        v, u = np.broadcast_arrays(v, u)
        values, covered = pack.values(np.floor(v).astype(np.int64), np.floor(u).astype(np.int64))
        whole = covered.reshape(chunk.size, -1).all(axis=1)
        if whole.any():
            flat[chunk[whole]] = values.reshape(chunk.size, -1)[whole].mean(axis=1)


def observed(coarse: np.ndarray, band: np.ndarray, scale: int, trusted=None,
             pack=None) -> np.ndarray:
    """Real Earth's finer heights on the belt, ``scale`` times the globe's
    cells: ETOPO at that size (averaged down or read between its quarter
    degrees), cut at the sea level the globe was cut at (0 m; ``coarse``
    holds its land at +0.5 m or more and its sea at -0.5 m or less). In
    the ``trusted`` saved cells the coast is Natural Earth's 1:10m one
    (:func:`coast_share`), as the World map draws it; ground the survey put
    on the other side stands at :data:`LOW_M` or :data:`SHALLOW_M`. Water
    is sea where it joins the globe's own sea -- a strait or a fjord
    narrower than the globe's cells opens -- and land where it does not: a
    basin below sea level inland (the Caspian's, the Dead Sea's) stays the
    land the globe made it. Off the belt, the plain reading of ``coarse``.
    With a Real Earth height ``pack`` finer than both the shipped heights
    and the ring's cells (:func:`pack_wanted`), the belt's land blocks read
    the pack instead, under the same coast."""
    from .coast_metrics import components
    from .earth_coast import LOW_M, SHALLOW_M
    rows, columns = coarse.shape
    source = etopo()
    fine_rows, fine_columns = rows * scale, columns * scale
    if source.shape[1] % fine_columns == 0 and source.shape[0] % fine_rows == 0:
        step = source.shape[1] // fine_columns
        heights = source.reshape(fine_rows, step, fine_columns, step).mean(axis=(1, 3))
    else:
        factor = fine_columns / source.shape[1]
        if factor != int(factor) or fine_rows / source.shape[0] != factor:
            raise ValueError("the saved globe is not on the Real Earth grid")
        heights = upsample(source, int(factor))
    heights = heights.astype(np.float32)
    on_belt = _expand(band, scale)
    if pack_wanted(heights.shape, pack):
        _read_pack(heights, on_belt, pack)
    water = heights <= 0
    if trusted is not None:
        cells = np.flatnonzero(on_belt & _expand(trusted, scale))
        share = coast_share(heights.shape, cells) if cells.size else None
        if share is not None:
            flat_heights, flat_water = heights.reshape(-1), water.reshape(-1)
            measured_land = share >= 0.5
            flat_heights[cells] = np.where(measured_land, np.maximum(flat_heights[cells], LOW_M),
                                           np.minimum(flat_heights[cells], SHALLOW_M))
            flat_water[cells] = ~measured_land
    labels = components(water)
    open_sea = np.unique(labels[water & _expand(coarse <= 0, scale)])
    landlocked = water & ~np.isin(labels, open_sea)
    land = ~water | landlocked
    heights = np.where(land, np.maximum(heights, 0.5), np.minimum(heights, -0.5))
    return np.where(on_belt, heights, upsample(coarse, scale)).astype(np.float32)


# ---------------------------------------------------------------------------
# Simulated globes: the belt re-simulated window by window
# ---------------------------------------------------------------------------

def _tiles(band: np.ndarray, scale: int, margin: int):
    """Saved-cell rectangles (row0, row1, col0, col1) over the belt, each
    small enough for one window with its margin and overlap, and no wider
    than ``TILE_CELLS`` so the windows share out across the cores."""
    rows, columns = band.shape
    side = int(math.sqrt(WINDOW_FINE_CELLS) / scale) - 2 * (margin + OVERLAP)
    side = max(16, min(TILE_CELLS, side))
    tall = math.ceil(rows / side)
    wide = math.ceil(columns / side)
    for i in range(tall):
        r0, r1 = round(i * rows / tall), round((i + 1) * rows / tall)
        for j in range(wide):
            c0, c1 = round(j * columns / wide), round((j + 1) * columns / wide)
            if band[r0:r1, c0:c1].any():
                yield r0, r1, c0, c1


def _feather(shape, pad_rows, pad_cols) -> np.ndarray:
    """A window's weight: 1 on its tile, falling to 0 across the overlap it
    reports past the tile (none past a pole)."""
    def ramp(count, before, after):
        index = np.arange(count, dtype=np.float32) + 0.5
        weight = np.ones(count, dtype=np.float32)
        if before:
            weight = np.minimum(weight, index / before)
        if after:
            weight = np.minimum(weight, (count - index) / after)
        return weight
    return ramp(shape[0], *pad_rows)[:, None] * ramp(shape[1], *pad_cols)[None, :]


#: The globe's saved fields in this process while one ring reads them.
_FIELDS = {}


def _globe_fields(world_dir: str):
    """The saved globe's fields, read once a process."""
    from . import downscale
    from .crisp_coasts import world_edges
    if world_dir not in _FIELDS:
        _FIELDS.clear()
        fields, cfg, _stamp = downscale._saved_fields(world_dir)
        _FIELDS[world_dir] = (fields, cfg, world_edges(world_dir)[0])
    return _FIELDS[world_dir]


def window(task) -> dict:
    """One tile of the belt re-simulated (a module-level function, so a
    worker process can run it): its heights about the globe's sea, its land
    at +0.5 m or more, where they go on the finer grid and their weight."""
    from . import downscale
    world_dir, (r0, r1, c0, c1), scale = task
    fields, cfg, edges = _globe_fields(world_dir)
    height, width = fields["elevation"].shape
    lat_step, lon_step = 180.0 / height, 360.0 / width
    radius_km = float(getattr(cfg, "radius_km", 6100.0))
    sea = float(getattr(cfg, "sea_level_m", 0.0))
    top = min(OVERLAP, r0)
    bottom = min(OVERLAP, height - r1)
    bounds = (90.0 - (r0 - top) * lat_step, 90.0 - (r1 + bottom) * lat_step,
              (c0 - OVERLAP) * lon_step - 180.0, (c1 + OVERLAP) * lon_step - 180.0)
    result = downscale.downscale_window(
        fields, bounds=bounds, scale=scale, seed=int(getattr(cfg, "seed", 0)),
        planet_radius_km=radius_km,
        lapse_c_per_km=float(getattr(cfg, "lapse_rate_c_per_km", 6.2)),
        sea_level_m=sea, cfg=cfg, edges=edges, biomes=False,
        courses=downscale.window_courses(world_dir, bounds, height, width, radius_km))
    north, _south, west, _east = result["extent"]
    ground = np.asarray(result["elevation"], dtype=np.float32) - sea
    land = np.asarray(result["land"], dtype=bool)
    ground = np.where(land, np.maximum(ground, 0.5), np.minimum(ground, -0.5))
    return {"row": int(round((90.0 - north) / lat_step)) * scale,
            "col": int(round((west + 180.0) / lon_step)) * scale,
            "ground": ground,
            "share": _feather(ground.shape, (top * scale, bottom * scale),
                              (OVERLAP * scale, OVERLAP * scale))}


def _run(tasks, progress=None) -> list:
    """Every window, in the order given, on worker processes when this
    machine has room for them; the same bytes either way. A pool that
    cannot run (a worker that could not start or was stopped) leaves the
    windows to be built here, one after another."""
    from .continent_generation import worker_count
    results = []

    def done(result):
        results.append(result)
        if progress is not None:
            progress(len(results) / len(tasks))

    workers = worker_count(len(tasks), worker_bytes=WINDOW_BYTES)
    if workers > 1:
        import multiprocessing
        from concurrent.futures import ProcessPoolExecutor
        from concurrent.futures.process import BrokenProcessPool
        from .generation_performance import start_subworker
        pool = ProcessPoolExecutor(max_workers=workers, mp_context=multiprocessing.get_context("spawn"),
                                   initializer=start_subworker)
        try:
            for result in pool.map(window, tasks):
                done(result)
        except BrokenProcessPool:
            results.clear()
        finally:
            # A build stopped part way (``progress`` raising) drops the queued windows.
            pool.shutdown(wait=True, cancel_futures=True)
        if len(results) == len(tasks):
            return results
    for task in tasks[len(results):]:
        done(window(task))
    return results


def resimulated(world_dir, coarse: np.ndarray, band: np.ndarray, scale: int,
                progress=None) -> np.ndarray:
    """A simulated globe's ground re-simulated along the belt at ``scale``
    (world/downscale.py ``downscale_window``, the World map's real detail),
    window by window, each reaching ``OVERLAP`` saved cells into the next
    and blended there; the windows draw their detail on the world's own
    lattice, so overlapping ones agree but for the rivers' cutting. Heights
    are re-datumed to the globe's sea, its land at +0.5 m or more, as the
    ring reads ``coarse``. Off the belt, the plain reading of ``coarse``."""
    from . import downscale
    world_dir = str(world_dir)
    _FIELDS.clear()
    try:
        fields = _globe_fields(world_dir)[0]
        height, width = fields["elevation"].shape
        if (height, width) != coarse.shape:
            raise ValueError("the saved globe changed size since its snapshot")
        # The ring's snapshot is its ground: a globe edited since is not
        # mixed into it (world/ringworld.py read_globe_source makes the same).
        saved = np.asarray(fields["elevation"], dtype=np.float32)
        if "land" in fields:
            saved = np.where(fields["land"] > 0.5, np.maximum(saved, 0.5), np.minimum(saved, -0.5))
        if not np.array_equal(saved, coarse):
            raise ValueError("the saved globe changed since the ring's snapshot")
        total = np.zeros((height * scale, width * scale), dtype=np.float32)
        weight = np.zeros_like(total)
        tasks = [(world_dir, tile, scale) for tile in _tiles(band, scale, downscale.MARGIN_CELLS)]
        for result in _run(tasks, progress):
            ground, share = result["ground"], result["share"]
            rows = slice(result["row"], result["row"] + ground.shape[0])
            columns = (result["col"] + np.arange(ground.shape[1])) % (width * scale)
            total[rows, columns] += ground * share
            weight[rows, columns] += share
    finally:
        # Read again next time: the globe may be rebuilt while the studio runs.
        _FIELDS.clear()
    plain = upsample(coarse, scale)
    blended = np.where(weight > 0, total / np.maximum(weight, 1e-6), plain)
    # The blend of a land and a sea reading is the coast's; keep it off the datum.
    blended = np.where(blended > 0, np.maximum(blended, 0.5),
                       np.where(blended < 0, np.minimum(blended, -0.5), -0.5))
    return np.where(_expand(band, scale), blended, plain).astype(np.float32)


# ---------------------------------------------------------------------------
# The source the ring reads, kept beside it
# ---------------------------------------------------------------------------

def _source_folder(source_id):
    from .paths import worlds_root
    root = worlds_root().resolve()
    folder = (root / source_id).resolve()
    if folder.parent != root or not (folder / "world_data.npz").is_file():
        return None, {}
    from .manifest import read_json
    return folder, read_json(str(folder / "world_config.json"), {}) or {}


def _read_kept(path: Path, source_id: str, shape):
    try:
        with np.load(path, allow_pickle=False) as kept:
            if (int(kept["schema"]) != SCHEMA or str(kept["source_id"]) != source_id
                    or tuple(kept["band"].shape) != tuple(shape)):
                return None
            scale = int(kept["scale"])
            heights = str(kept["heights"]) if "heights" in kept.files else None
            return Detail(np.asarray(kept["detail"], dtype=np.float32), scale,
                          str(kept["kind"]), np.asarray(kept["band"], dtype=bool), heights)
    except (OSError, KeyError, ValueError):
        return None


def detailed(source, grid, cfg, destination, progress=None, *, make=True):
    """``source`` (world/ringworld.py ``GlobeSource``) with the finer heights
    the ring's cells ask for along its belt, or as it is when the saved
    cells are already as fine. Kept in ``destination``: a rebuild that asks
    for the same scale over a belt the kept one covers reads it back; one
    whose belt moved or whose cells grew finer derives it again when the
    source globe is still there, and otherwise keeps what it has (its old
    belt finer, the rest the saved cells). Without ``make`` only what is
    kept is read (a reader of a built ring, such as the Climate Lab)."""
    shape = source.elevation.shape
    scale = wanted_scale(grid, cfg, shape)
    path = Path(destination) / DETAIL_FILE
    if scale == 1:
        return source
    band = belt_cells(grid, cfg, shape)
    kept = _read_kept(path, cfg.ring_globe, shape) if path.is_file() else None
    if not make:
        return source if kept is None else _with(source, kept)
    pack = None
    if kept is None or kept.kind == "observed":
        from .earth_heights import finest
        pack = finest()
        if not pack_wanted((shape[0] * scale, shape[1] * scale), pack):
            pack = None
    newer = pack is not None and pack.identity != (kept.heights if kept is not None else None)
    if (kept is not None and kept.scale == scale and not (band & ~kept.band).any()
            and not (newer and kept.kind == "observed")):
        return _with(source, kept)
    folder, config = _source_folder(cfg.ring_globe)
    kind = "observed" if config.get("real_earth") else "resimulated"
    if kept is not None and kept.kind == "observed":
        kind = "observed"
    if kind != "observed":
        pack = None
    if kind == "resimulated" and folder is None:
        return source if kept is None else _with(source, kept)
    coarse = np.asarray(source.elevation, dtype=np.float32)
    try:
        if kind == "observed":
            fine = observed(coarse, band, scale, coast_trust(folder, config, coarse), pack)
        else:
            fine = resimulated(folder, coarse, band, scale, progress)
    except (OSError, KeyError, ValueError):
        return source if kept is None else _with(source, kept)
    made = Detail(fine - upsample(coarse, scale), scale, kind, band,
                  None if pack is None else pack.identity)
    fields = {} if pack is None else {"heights": pack.identity}
    from .windows_safe import replacing
    with replacing(path, suffix=".npz") as temporary:
        np.savez_compressed(temporary, schema=SCHEMA, source_id=cfg.ring_globe, kind=kind,
                            scale=scale, band=band, detail=made.elevation, **fields)
    return _with(source, made)


def _with(source, detail: Detail):
    fine = upsample(source.elevation, detail.scale) + detail.elevation
    return replace(source, fine=fine, fine_kind=detail.kind)


def report(source, grid, cfg) -> dict:
    """What the ring read, for the build's log and the measurements."""
    rows, columns = source.elevation.shape
    fine = getattr(source, "fine", None)
    scale = 1 if fine is None else fine.shape[1] // columns
    return {"source_cell_deg": round(360.0 / columns, 4),
            "read_cell_deg": round(360.0 / (columns * scale), 4),
            "ring_cell_deg": round(ring_cell_deg(grid, cfg), 4),
            "scale": scale, "kind": getattr(source, "fine_kind", "") or "saved"}
