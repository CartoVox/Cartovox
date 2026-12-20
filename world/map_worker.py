"""Draw independent publication products in memory-admitted worker processes."""
from __future__ import annotations

from collections import deque
from contextlib import ExitStack
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
import multiprocessing
import pickle

from . import generation_performance

#: Interpreter, numpy, plotting fonts and one active figure. Field arrays and
#: the immutable queued copy grow with the grid. The city drawing, if enabled,
#: is reserved separately; it includes two high-resolution sheet writers.
WORKER_BYTES = 160 * 1024**2
WORKER_BYTES_PER_CELL = 600
_GRID = None


def _portable(grid):
    """What a worker makes its grid from. A sphere's grid is its size alone:
    pickled whole (its coordinate planes are 20 MB at Quick), each worker's
    start held the build until that worker's interpreter had read it."""
    from .sphere import Grid
    if type(grid) is Grid and not getattr(grid, "_drawing", False):
        return ("sphere", int(grid.w), int(grid.h), grid.radius_km,
                getattr(grid, "gpu_backend", None))
    return grid


def _start(grid, biome_specs):
    global _GRID
    if multiprocessing.parent_process() is not None:
        generation_performance.install_budget(1)
    from .power_throttling import keep_full_speed
    keep_full_speed()
    from .custom_biomes import install
    install(biome_specs)
    if isinstance(grid, tuple) and grid[:1] == ("sphere",):
        from .sphere import Grid
        _kind, width, height, radius_km, backend = grid
        grid = Grid(width, height, radius_km)
        # The build's own processor choice, as the pickled grid carried it.
        grid.gpu_backend = backend
    _GRID = grid


def _drawing(name):
    """A render function by name: world/render.py's, or ``module.function``
    of world/ (the sheets drawn with their copies, below)."""
    import importlib
    module, _dot, function = name.rpartition(".")
    return getattr(importlib.import_module(f"world.{module or 'render'}"), function)


def _draw(grid, payload):
    from . import render
    from .allocator import release_freed_blocks
    name, density, args, kwargs = pickle.loads(payload)
    with render.figure_density(density):
        _drawing(name)(grid, *args, **kwargs)
    release_freed_blocks()


class NotShipped(Exception):
    """A drawing read a field of a stage object that was not sent with it
    (:func:`ship`). Not an AttributeError: ``getattr(obj, name, default)``
    must not read it as a field the object lacks."""


class Shipped:
    """The fields of a stage object (the water, the peoples, their roads) a
    sheet reads, sent to a worker without the rest of it. Reading a field
    the object had and was not sent raises :class:`NotShipped`, and the
    sheet is drawn again in the build's own process from the whole object."""

    def __init__(self, values, had):
        self.__dict__.update(values)
        self.__dict__["_had"] = frozenset(had)

    def __getattr__(self, name):
        if name.startswith("__") or name not in self.__dict__.get("_had", ()):
            raise AttributeError(name)
        raise NotShipped(name)


def ship(source, names):
    """``source``'s ``names``, as :class:`Shipped`; None stays None."""
    if source is None:
        return None
    from .stage_checkpoint import CheckpointMiss
    values = {}
    for name in names:
        try:
            values[name] = getattr(source, name)
        except (AttributeError, CheckpointMiss):
            continue
    return Shipped(values, dir(source))


#: What the Settlement, Landmarks, relief, biome, soil and resource sheets
#: read of the water, the peoples and their roads, the places of power, the
#: soils and the resources (world/render.py), measured by recording every
#: field they read. Anything else they read sends the sheet back to the
#: build's process (:class:`Shipped`).
SHEET_FIELDS = {
    "hydro": ("channel_downstream", "channel_exclusion_mask", "delta_detail_scale", "delta_plain", "delta_sites",
              "deltas", "displayed_delta_fan", "displayed_lakes", "drainage_basin_id",
              "drainage_km2", "drawing_scale", "finite_hydrology_schema",
              "finite_river_display", "lake", "lake_depth", "lake_id", "lake_nodes",
              "lake_outlet", "lake_regime_id", "land", "names", "river_courses",
              "river_reaches", "rivers", "salt_pan"),
    "civ": ("cradles", "secondary", "suitability", "towns"),
    "settlement": ("forts", "railway_class", "railways", "river_service_class",
                   "river_service_direction", "river_service_reaches", "river_services",
                   "road_class", "road_kind", "roads",
                   "sea_lanes", "wall_class", "wall_names", "wall_points",
                   # The author's canals and dams (world/canals.py, world/dams.py).
                   "canal_points", "dam_points", "reservoir_masks"),
    "fantasy": ("regions",),
    "surface": ("rockiness", "soil_depth_m", "soil_id"),
    "resources": ("primary_id", "prospectivity"),
}


def relief_sheets(grid, cfg, elev, land, hydro, world_dir, **kwargs):
    """The relief sheet, its projection source and the globes drawn from it."""
    import os
    from . import render
    relief = render.render_relief(grid, cfg, elev, land, hydro,
                                  os.path.join(world_dir, "01_relief.png"), reuse_blocks=True, **kwargs)
    from .publication_reuse import PublicationReuse, file_hash

    source = os.path.join(world_dir, "projection_sources", "01_relief.png")
    # A captioned sheet already wrote its clean polar pixels alongside it.
    if not (cfg.draw_titles and kwargs.get("title")):
        relief.save(source)
    globe = "03_globes.png"
    reuse = PublicationReuse(world_dir, name="relief-globes")
    source_hash = file_hash(source)
    # render_globes projects only these pixels with its fixed default views,
    # layout and limb lighting. PublicationReuse qualifies the renderer.
    key = reuse.key(source_hash) if source_hash is not None else None
    if key is not None and reuse.can_keep(globe, key, [globe]):
        return
    render.render_globes(grid, relief, os.path.join(world_dir, globe))
    if key is not None:
        reuse.record(globe, key, [globe])
        reuse.save()


def biome_sheets(grid, cfg, elev, land, hydro, biome_id, canopy, world_dir, **kwargs):
    """The biome sheet and its projection source."""
    import os
    from . import render
    sheet = render.render_biomes(grid, cfg, elev, land, hydro, biome_id, canopy,
                                 os.path.join(world_dir, "02_biomes.png"), **kwargs)
    if not (cfg.draw_titles and kwargs.get("title")):
        sheet.save(os.path.join(world_dir, "projection_sources", "02_biomes.png"))


def _draw_map(payload):
    _draw(_GRID, payload)


def _draw_cities(world_dir, kwargs):
    from .city_plans import build_city_plans
    lines = []
    result = build_city_plans(world_dir, **kwargs, log=lines.append)
    return result, lines


class MapWorker:
    """Dispatch maps and the city sheets. Join before recording their files.

    The parent keeps at most two pending map snapshots per worker, so a
    slow figure cannot leave copies of every field in the publication queued.
    A process failure replays the affected product using its original inputs.
    """

    def __init__(self, grid, *, log=lambda _line: None, city_room=0, biome_specs=None):
        self.grid = grid
        self.log = log
        self.pool = None
        self.jobs = deque()
        self.error = None
        from .render import _FIGURE_DENSITY
        density = max(1, _FIGURE_DENSITY.get())
        # Extra figure pixels, including the Agg buffer and encoder copies.
        room = (WORKER_BYTES + 32 * 1024**2 * (density*density - 1)
                + WORKER_BYTES_PER_CELL * int(grid.w) * int(grid.h))
        self._reservations = ExitStack()
        self.workers = generation_performance.publication_workers(
            room, city_room, reservations=self._reservations)
        if self.workers > 1:
            from .custom_biomes import active
            specs = active() if biome_specs is None else biome_specs
            try:
                self.pool = ProcessPoolExecutor(
                    max_workers=self.workers, mp_context=multiprocessing.get_context("spawn"),
                    initializer=_start, initargs=(_portable(grid), specs))
            except (OSError, RuntimeError, ValueError) as exc:
                self._reservations.close()
                self.log(f"  publication runs in place: no workers could start ({exc})")

    def cities(self, world_dir, **kwargs):
        if self.pool is not None:
            try:
                future = self.pool.submit(_draw_cities, world_dir, kwargs)
            except (OSError, RuntimeError) as exc:
                self.log(f"  drawing city plans in place ({exc})")
            else:
                def wait():
                    try:
                        result, lines = future.result()
                    except BrokenProcessPool:
                        result, lines = _draw_cities(world_dir, kwargs)
                    for line in lines:
                        self.log(line)
                    return result
                return wait
        result, lines = _draw_cities(world_dir, kwargs)
        for line in lines:
            self.log(line)
        return lambda: result

    def draw(self, name, *args, here=None, **kwargs):
        """``name`` (:func:`_drawing`) drawn on a worker. ``here``, given, is
        the same drawing from the build's own objects: it is drawn instead
        when there is no worker, or when the worker's drawing fails (a field
        that was not shipped, :class:`Shipped`)."""
        from . import render
        density = render._FIGURE_DENSITY.get()
        if self.pool is None:
            if here is not None:
                here()
                return
            with render.figure_density(density):
                _drawing(name)(self.grid, *args, **kwargs)
            from .allocator import release_freed_blocks
            release_freed_blocks()
            return
        payload = pickle.dumps((name, density, args, kwargs), protocol=pickle.HIGHEST_PROTOCOL)
        if len(self.jobs) >= 2*self.workers:
            self._finish_one()
        try:
            self.jobs.append((payload, self.pool.submit(_draw_map, payload), here))
        except (OSError, RuntimeError) as exc:
            self.log(f"  drawing data maps in place ({exc})")
            self.wait()
            if here is not None:
                here()
            else:
                _draw(self.grid, payload)

    def _finish_one(self):
        payload, future, here = self.jobs.popleft()
        try:
            try:
                future.result()
            except BrokenProcessPool:
                if here is None:
                    _draw(self.grid, payload)
                else:
                    here()
            except Exception:
                if here is None:
                    raise
                here()
        except Exception as exc:
            if self.error is None:
                self.error = exc

    def wait(self):
        try:
            while self.jobs:
                self._finish_one()
        finally:
            with self._reservations:
                if self.pool is not None:
                    self.pool.shutdown(wait=True)
                    self.pool = None
        error, self.error = self.error, None
        if error is not None:
            raise error
