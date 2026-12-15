"""Field sources: where a map reads its saved fields from, and on which frame.

Every computed map view used to open ``world_data.npz`` itself. A continent
map has no such file: its fields come from tiles on its own equal-area frame
(docs/continent-maps.md). A field source is the one question both answer:

    source.fields(names, window=None)  ->  Fields (arrays by name + .frame)

``Fields`` reads like the open archive the readers were written against
(``fields.files``, ``fields[name]``, ``name in fields.files``), so a reader
moved onto a source keeps its own code. Arrays load when first asked for and
are kept for the life of the ``Fields``.

A source also names the folder whose side documents apply (``path``): the
world's summary, lore, config and the rest. A continent is the world's, so
its source answers with the world's documents; only its arrays are its own.

* ``WorldFieldSource`` reads a saved world folder: ``world_data.npz`` and the
  side rasters the views read (province and county divisions).
* ``MemoryFieldSource`` holds arrays in memory on any frame, for synthetic
  tests and for builders that already hold their fields.
* ``ContinentFieldSource`` reads a generated continent map's tiles.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from functools import cached_property
from typing import Any, Callable, Dict, Iterable, Iterator, Optional, Sequence

import numpy as np

from .frames import Frame, GlobalFrame


class Fields(Mapping):
    """Arrays by name, the frame they are on, and every name on offer.

    ``files`` is every name the source can give (as ``NpzFile.files``);
    reading one loads it once. With a ``window`` each array on the frame's
    grid comes cut to the window and ``frame`` is the window's frame; arrays
    on another grid (scalars, half-resolution seasonal frames) come whole.
    """

    def __init__(self, load: Callable[[Iterable[str]], Dict[str, np.ndarray]],
                 files: Iterable[str], frame, *, window=None):
        self._load = load
        self.files = tuple(files)
        self._names = frozenset(self.files)
        self._window = window
        # A frame, or a callable that makes it: a world's frame needs its grid
        # size, and most readers never ask for it.
        self._frame = frame
        self._held: Dict[str, np.ndarray] = {}
        if window is not None:
            parent = self._resolved_frame()
            self._parent_shape = parent.shape
            self._frame = parent.window(*window)

    def _resolved_frame(self) -> Frame:
        if not isinstance(self._frame, Frame):
            self._frame = self._frame()
        return self._frame

    @property
    def frame(self) -> Frame:
        return self._resolved_frame()

    def _cut(self, value):
        if self._window is None:
            return value
        value = np.asarray(value)
        if value.ndim >= 2 and value.shape[:2] == self._parent_shape:
            return value[self._window[0], self._window[1]]
        return value

    def preload(self, names: Iterable[str]) -> "Fields":
        """Read these names now, in one pass over the source."""
        wanted = [name for name in names if name in self._names and name not in self._held]
        if wanted:
            for name, value in self._load(wanted).items():
                self._held[name] = self._cut(value)
        return self

    def __getitem__(self, name: str) -> np.ndarray:
        if name not in self._held:
            if name not in self._names:
                raise KeyError(name)
            self.preload((name,))
            if name not in self._held:
                # Offered, but its file held nothing readable (a side raster).
                raise KeyError(name)
        return self._held[name]

    def __contains__(self, name) -> bool:
        return name in self._names

    def __iter__(self) -> Iterator[str]:
        return iter(self.files)

    def __len__(self) -> int:
        return len(self.files)


class FieldSource:
    """Saved fields on a frame, and the folder of their side documents."""

    #: The folder whose side documents (config, summary, lore) apply, or
    #: None for a source with no saved world behind it.
    world_dir: Optional[str] = None

    @property
    def frame(self) -> Frame:
        raise NotImplementedError

    @property
    def radius_km(self) -> float:
        return self.frame.radius_km

    def available(self) -> frozenset:
        """Every field name this source can give."""
        raise NotImplementedError

    def _load(self, names: Iterable[str]) -> Dict[str, np.ndarray]:
        raise NotImplementedError

    def fields(self, names: Optional[Iterable[str]] = None, window=None) -> Fields:
        """The fields ``names`` (all on offer when None) and their frame.

        Names are read now, in one pass; ``Fields`` still answers for every
        other name on offer, reading it when asked. A name the source does
        not have is simply absent: test ``name in fields.files``.
        ``window`` is ``(rows, cols)`` slices of the frame.
        """
        out = Fields(self._load, sorted(self.available()), lambda: self.frame,
                     window=window)
        if names is not None:
            out.preload(names)
        return out

    def path(self, name: str) -> Optional[str]:
        """The path of one side document, or None without a world folder."""
        return os.path.join(self.world_dir, name) if self.world_dir else None

    def json(self, name: str, default: Any = None) -> Any:
        """One side document read as JSON, or ``default`` (missing, unreadable)."""
        path = self.path(name)
        if not path:
            return default
        from .manifest import read_json
        try:
            return read_json(path, default)
        except (OSError, ValueError):
            return default


class WorldFieldSource(FieldSource):
    """The fields of a saved world folder, on its global frame.

    Fields are ``world_data.npz``'s arrays plus the side rasters the political
    views read: ``province`` (the first level of division, ``provinces.npz``
    or held) and ``county`` (the second, ``divisions.npz`` level 2).
    """

    SIDE_FIELDS = ("province", "county")

    def __init__(self, world_dir: str):
        self.world_dir = os.fspath(world_dir)
        self.data_path = os.path.join(self.world_dir, "world_data.npz")
        self._files: Optional[tuple] = None
        self._frame: Optional[Frame] = None
        self._side: Dict[str, Optional[np.ndarray]] = {}

    def __repr__(self) -> str:
        return f"WorldFieldSource({self.world_dir!r})"

    def block_reader(self, **kwargs):
        """A bounded reader of this world's archive (world/field_blocks.py):
        row blocks, windows and reductions without inflating a whole field."""
        from .field_blocks import open_world
        return open_world(self.world_dir, **kwargs)

    def _archive_files(self) -> tuple:
        if self._files is None:
            try:
                with np.load(self.data_path, allow_pickle=False) as data:
                    self._files = tuple(data.files)
            except FileNotFoundError:
                # A world with no saved arrays still has its side rasters.
                self._files = ()
        return self._files

    def shapes(self) -> Dict[str, tuple]:
        """Each saved array's shape, read from the archive's headers only."""
        if getattr(self, "_shapes", None) is None:
            import zipfile
            shapes: Dict[str, tuple] = {}
            try:
                with zipfile.ZipFile(self.data_path) as archive:
                    for info in archive.infolist():
                        if not info.filename.endswith(".npy"):
                            continue
                        with archive.open(info) as member:
                            major, _minor = np.lib.format.read_magic(member)
                            read = (np.lib.format.read_array_header_1_0 if major == 1
                                    else np.lib.format.read_array_header_2_0)
                            shape, _order, _dtype = read(member)
                        shapes[info.filename[:-4]] = tuple(shape)
            except (FileNotFoundError, zipfile.BadZipFile):
                pass
            self._shapes = shapes
        return self._shapes

    def grid_fields(self) -> frozenset:
        """The saved arrays that cover the globe: the world's own grid (the
        shape of its heights) and its coarser seasonal frames, those twice
        as wide as tall. A finer map can read them at world detail."""
        shapes = self.shapes()
        grid = shapes.get("elevation")
        return frozenset(name for name, shape in shapes.items()
                         if grid and (shape == grid or (len(shape) == 2 and shape[0] > 1
                                                       and shape[1] == 2 * shape[0])))

    def _side_field(self, name: str) -> Optional[np.ndarray]:
        if name not in self._side:
            if name == "province":
                from .provinces import read_raster
                self._side[name] = read_raster(self.world_dir)
            else:
                from .divisions import read_rasters
                self._side[name] = read_rasters(self.world_dir).get("level2")
        return self._side[name]

    def available(self) -> frozenset:
        names = set(self._archive_files())
        # Offered when their file is saved (or held); read only when asked.
        from . import divisions, provinces
        if provinces.raster_saved(self.world_dir):
            names.add("province")
        if divisions._rasters_saved(self.world_dir):
            names.add("county")
        return frozenset(names)

    def _load(self, names: Iterable[str]) -> Dict[str, np.ndarray]:
        names = list(names)
        archived = set(self._archive_files())
        out: Dict[str, np.ndarray] = {}
        wanted = [name for name in names if name in archived]
        if wanted:
            with np.load(self.data_path, allow_pickle=False) as data:
                for name in wanted:
                    out[name] = data[name]
        for name in names:
            if name not in archived and name in self.SIDE_FIELDS:
                value = self._side_field(name)
                if value is not None:
                    out[name] = value
        return out

    @property
    def frame(self) -> Frame:
        if self._frame is None:
            from .species_ranges import saved_radius_km
            with np.load(self.data_path, allow_pickle=False) as data:
                height, width = np.asarray(data["elevation"]).shape
            from .grid_for import is_flat
            if is_flat(self.world_dir):
                # A flat world's sheet (docs/design/flat-worlds.md section
                # 14): its own grid, whose radius is the sheet's equivalent.
                from .grid_for import grid_for
                self._frame = GlobalFrame.of(grid_for(self.world_dir, width, height, 0.0))
                return self._frame
            self._frame = GlobalFrame(width, height, saved_radius_km(self.world_dir))
        return self._frame


class MemoryFieldSource(FieldSource):
    """Arrays held in memory on a frame, with optional side documents.

    ``documents`` maps a side document's name to its parsed JSON; with
    ``world_dir`` the documents not in it are read from that folder.
    """

    def __init__(self, arrays: Mapping[str, Any], frame: Frame, *,
                 documents: Optional[Mapping[str, Any]] = None,
                 world_dir: Optional[str] = None):
        self._arrays = dict(arrays)
        self._frame = frame
        self._documents = dict(documents or {})
        self.world_dir = world_dir

    @property
    def frame(self) -> Frame:
        return self._frame

    def available(self) -> frozenset:
        return frozenset(self._arrays)

    def _load(self, names: Iterable[str]) -> Dict[str, np.ndarray]:
        return {name: self._arrays[name] for name in names if name in self._arrays}

    def json(self, name: str, default: Any = None) -> Any:
        if name in self._documents:
            return self._documents[name]
        return super().json(name, default)


def world_detail(world: WorldFieldSource, frame: Frame, names: Iterable[str]
                 ) -> Dict[str, np.ndarray]:
    """The world's saved arrays ``names`` resampled onto ``frame``
    (``resample_global``)."""
    names = [name for name in names if name in world.shapes()]
    return resample_global(world._load(names), frame) if names else {}


def resample_global(arrays: Mapping[str, Any], frame: Frame) -> Dict[str, np.ndarray]:
    """Arrays on a global equirectangular grid resampled onto ``frame``:
    classes (integers) from the cell holding each cell's centre, yes-or-no
    fields where the share is half or more, measures smoothly between cell
    centres over the finite values only (a sea-only field stays clean at
    the coast). Any global grid works, a half-size seasonal one too;
    longitude wraps. Arrays that are not 2-D are left out."""
    from .continent_tiles import WorldCrop
    lat = np.nan_to_num(np.asarray(frame.lat_deg, dtype=float))
    lon = np.nan_to_num(np.asarray(frame.lon_deg, dtype=float))
    out: Dict[str, np.ndarray] = {}
    places: Dict[tuple, tuple] = {}
    for name, value in arrays.items():
        value = np.asarray(value)
        if value.ndim != 2:
            continue
        if value.shape not in places:
            crop = WorldCrop(value.shape[0], value.shape[1], frame.radius_km,
                             0, value.shape[0], 0, value.shape[1], {})
            places[value.shape] = (crop, crop.cell_of(lat, lon), crop.local(lat, lon))
        crop, (row, col), (fy, fx) = places[value.shape]
        if value.dtype == np.bool_:
            out[name] = crop.bilinear(value.astype(np.float32), fy, fx) >= 0.5
        elif np.issubdtype(value.dtype, np.floating):
            finite = np.isfinite(value)
            weight = crop.bilinear(finite.astype(np.float32), fy, fx)
            total = crop.bilinear(np.where(finite, value, 0.0), fy, fx)
            out[name] = np.where(weight > 0.25, total / np.maximum(weight, 1e-9),
                                 np.nan).astype(value.dtype)
        else:
            out[name] = value[row, col]
    return out


class ContinentFieldSource(FieldSource):
    """A continent map's fields: continent ``number`` of ``world``.

    * ``frame`` is the continent's Standard LAEA frame (``frames.LAEAFrame``,
      world/continents.py).
    * ``fields(names, window)`` gives the continent's own fine fields, read
      from its generated tiles (world/continent_generation.py): each tile's
      stored cells, and the world's value resampled into the frame wherever
      no tile stores one, as the open sea far from land. The continent map's
      views read it (world/continent_views.py, world/continent_catalog.py).
    * A field the tiles do not keep but the world saves on its own grid is
      on offer at world detail (``world_detail_fields``): the world's value
      resampled into the frame at every cell (``world_detail``).
    * ``realm``, ``province`` and ``county`` are the continent's own, settled
      on its fine crests and rivers (world/continent_peoples.py), once laid.
    * ``world`` is the world the continent belongs to: side documents
      (``path``/``json``) are the world's, so names, lore and the summary are
      one set for both maps.
    """

    #: The settled divisions, by the name a world gives the field.
    DIVISIONS = {"realm": "realm", "province": "state", "county": "county"}

    def __init__(self, world: WorldFieldSource, number: int):
        self.world = world
        self.world_dir = world.world_dir
        self.number = int(number)
        self._divisions: Optional[Dict[str, np.ndarray]] = None

    def __repr__(self) -> str:
        return f"ContinentFieldSource({self.world_dir!r}, {self.number})"

    @property
    def frame(self) -> Frame:
        from .continents import map_frame
        return map_frame(self.world_dir, self.number).frame

    @property
    def world_detail_fields(self) -> frozenset:
        """Fields global by nature or not kept by the tiles: read from the
        world and resampled."""
        from .continent_generation import stored_fields
        return frozenset(self.world.grid_fields() - set(stored_fields())
                         - set(self.DIVISIONS))

    def _settled(self) -> Dict[str, np.ndarray]:
        if self._divisions is None:
            from .continent_peoples import labels
            from .continents import continent_record
            held = labels(self.world_dir, self.number,
                          continent_record(self.world_dir, self.number)) or {}
            self._divisions = {name: held[level] for name, level in self.DIVISIONS.items()
                               if level in held}
        return self._divisions

    def available(self) -> frozenset:
        from .continent_generation import stored_fields
        from .continents import continent_record
        record = continent_record(self.world_dir, self.number)
        # A rebuilt world can be ahead of its open continent. Its saved tiles
        # remain readable while the update replaces them one by one.
        if record.get("status") not in ("generated", "partial", "out_of_date"):
            return frozenset()
        return frozenset(stored_fields()) | self.world_detail_fields | frozenset(self._settled())

    def _load(self, names: Iterable[str]) -> Dict[str, np.ndarray]:
        from .continent_generation import generated_fields, stored_fields
        names = list(names)
        settled = self._settled()
        kept = stored_fields()
        out = generated_fields(self.world_dir, self.number,
                               [name for name in names if name in kept])
        out.update(world_detail(self.world, self.frame,
                                [name for name in names if name not in kept
                                 and name not in settled]))
        out.update({name: settled[name] for name in names if name in settled})
        return out


class ContinentDetailFieldSource(ContinentFieldSource):
    """A window of a continent's built finer level (world/continent_detail.py):
    ``row`` a level as ``continent_detail.state`` lists it, ``bounds`` the
    window's rows and columns of that level's frame ``[r0, r1, c0, c1]``.

    * ``frame`` is the window as an LAEA frame of its own, at the level's
      cell.
    * Stored fields are read from the level's tiles; a cell no finer tile
      stores reads Standard's (between its cells for measures, the nearest
      for classes), as the viewer draws it (continent_views
      ``_finer_window``). The settled divisions are Standard's, nearest.
    * What the tiles do not keep comes from the world, as a continent's.
    """

    def __init__(self, world: WorldFieldSource, number: int, row: Mapping[str, Any],
                 bounds: Sequence[int]):
        super().__init__(world, number)
        self.row = row
        self.bounds = tuple(int(v) for v in bounds)

    def __repr__(self) -> str:
        return (f"ContinentDetailFieldSource({self.world_dir!r}, {self.number}, "
                f"{self.row['level']!r}, {self.bounds})")

    @cached_property
    def frame(self) -> Frame:
        from .frames import LAEAFrame
        level = self.row["step"].frame
        r0, r1, c0, c1 = self.bounds
        return LAEAFrame(level.lat0, level.lon0, level.cell_km, c1 - c0, r1 - r0,
                         level.radius_km, x_min_km=level.x_min_km + c0 * level.cell_km,
                         y_max_km=level.y_max_km - r0 * level.cell_km)

    def _load(self, names: Iterable[str]) -> Dict[str, np.ndarray]:
        from . import continent_views as cv
        from .continent_detail import read
        from .continent_generation import stored_fields
        names = list(names)
        kept = set(stored_fields())
        settled = self._settled()
        stored = [name for name in names if name in kept]
        per = int(self.row["per"])
        r0, r1, c0, c1 = self.bounds
        # The window's cell centres on the Standard frame.
        srows = (np.arange(r0, r1) + 0.5) / per - 0.5
        scols = (np.arange(c0, c1) + 0.5) / per - 0.5
        out: Dict[str, np.ndarray] = {}
        if stored:
            fine, known = read(self.row, self.bounds, stored)
            standard = cv.arrays(self.world_dir, self.number, stored)
            for name in stored:
                if name not in standard:
                    continue
                coarse = standard[name]
                classed = name in cv._CLASS_FIELDS or not np.issubdtype(coarse.dtype,
                                                                        np.floating)
                filler = cv.sample(coarse, srows, scols, nearest=classed)
                value = np.where(known, fine[name], filler) if name in fine else filler
                out[name] = value.astype(coarse.dtype)
        for name in names:
            if name in settled:
                out[name] = cv.sample(settled[name], srows, scols, nearest=True)
        out.update(world_detail(self.world, self.frame,
                                [name for name in names if name not in kept
                                 and name not in settled]))
        return out


class RegionFieldSource(FieldSource):
    """A region map's fields: region ``rid`` of ``world`` at a detail level.

    * ``frame`` is the frame of one of its nested steps (the finest by
      default, world/region_maps.py).
    * ``fields(names, window)`` reads the step's tiles (world/region_generation.py
      ``level_fields``), only those under ``window``. A procedural step's
      climate and geology are read from the finest simulated step above it.
    * A field its steps do not keep but the world saves on its own grid is
      on offer at world detail (``world_detail_fields``), as a continent's.
    * ``world`` is the world the region belongs to: its side documents.
    """

    def __init__(self, world: WorldFieldSource, rid: str, level: str,
                 step: Optional[int] = None):
        self.world = world
        self.world_dir = world.world_dir
        self.rid = str(rid)
        self.level = str(level)
        self._step = step
        self._plan = None

    def __repr__(self) -> str:
        return f"RegionFieldSource({self.world_dir!r}, {self.rid!r}, {self.level!r})"

    def _step_frame(self):
        if self._plan is None:
            from .region_maps import plan_level, read_spec
            self._plan = plan_level(self.world_dir, read_spec(self.world_dir, self.rid),
                                    self.level)
        steps = self._plan["steps"]
        return steps[-1 if self._step is None else int(self._step)]

    @property
    def frame(self) -> Frame:
        return self._step_frame().frame

    def available(self) -> frozenset:
        from .region_generation import available_fields, level_status
        from .region_maps import read_spec
        status = level_status(self.world_dir, read_spec(self.world_dir, self.rid), self.level,
                              self._plan)
        if status.get("status") not in ("generated", "partial"):
            return frozenset()
        return frozenset(available_fields(self._step_frame().kind)) | self.world_detail_fields

    @property
    def world_detail_fields(self) -> frozenset:
        """The world's saved arrays a step does not keep, and its political
        divisions (``province``, ``county``): a region settles none of its
        own, so its States and Counties are the world's, as its realms are."""
        from .region_generation import available_fields
        divisions = self.world.available() & set(WorldFieldSource.SIDE_FIELDS)
        return frozenset((self.world.grid_fields() | divisions)
                         - set(available_fields(self._step_frame().kind)))

    def _load(self, names: Iterable[str], bounds=None) -> Dict[str, np.ndarray]:
        from .region_generation import available_fields, level_fields
        sf = self._step_frame()
        names = list(names)
        own = set(available_fields(sf.kind))
        out = level_fields(self.world_dir, self.rid, self.level,
                           [name for name in names if name in own], step=sf.step,
                           window=bounds, plan=self._plan)
        rest = [name for name in names if name not in own]
        if rest:
            frame = sf.frame
            if bounds is not None:
                frame = frame.window(slice(bounds[0], bounds[1]), slice(bounds[2], bounds[3]))
            out.update(world_detail(self.world, frame, rest))
            # The divisions are side rasters on the world's grid, not in its
            # archive: each cell takes the division of the world cell it is in.
            side = [name for name in rest if name in WorldFieldSource.SIDE_FIELDS]
            if side:
                out.update(resample_global(self.world._load(side), frame))
        return out

    def fields(self, names: Optional[Iterable[str]] = None, window=None) -> Fields:
        if window is None:
            return super().fields(names)
        rows, cols = window
        frame = self.frame
        bounds = (rows.start or 0, frame.h if rows.stop is None else rows.stop,
                  cols.start or 0, frame.w if cols.stop is None else cols.stop)
        out = Fields(lambda wanted: self._load(wanted, bounds), sorted(self.available()),
                     frame.window(slice(bounds[0], bounds[1]), slice(bounds[2], bounds[3])))
        if names is not None:
            out.preload(names)
        return out


class RegionWindowFieldSource(RegionFieldSource):
    """A window of one of a region's simulated steps, ``bounds`` its rows and
    columns of the step's frame ``[r0, r1, c0, c1]``: what a region map's
    views are computed on tile by tile once zoomed in past its first step
    (world/region_views.py ``step_parts``), as a continent's are on its
    finer tiles (:class:`ContinentDetailFieldSource`).

    * ``frame`` is the window as an LAEA frame of its own, at the step's
      cell, so the views that measure on a plane measure on it.
    * ``fields()`` reads the step's tiles under the window only.
    """

    def __init__(self, world: WorldFieldSource, rid: str, level: str, step: int,
                 bounds: Sequence[int], plan: Optional[Mapping[str, Any]] = None):
        super().__init__(world, rid, level, step=step)
        self.bounds = tuple(int(v) for v in bounds)
        if plan is not None:
            self._plan = plan

    def __repr__(self) -> str:
        return (f"RegionWindowFieldSource({self.world_dir!r}, {self.rid!r}, {self.level!r}, "
                f"{self._step}, {self.bounds})")

    @cached_property
    def frame(self) -> Frame:
        from .frames import LAEAFrame
        step = self._step_frame().frame
        r0, r1, c0, c1 = self.bounds
        return LAEAFrame(step.lat0, step.lon0, step.cell_km, c1 - c0, r1 - r0,
                         step.radius_km, x_min_km=step.x_min_km + c0 * step.cell_km,
                         y_max_km=step.y_max_km - r0 * step.cell_km)

    def fields(self, names: Optional[Iterable[str]] = None, window=None) -> Fields:
        if window is not None:
            raise ValueError("a region window's fields are read whole")
        out = Fields(lambda wanted: self._load(wanted, self.bounds), sorted(self.available()),
                     self.frame)
        if names is not None:
            out.preload(names)
        return out


def source_for(world_dir_or_source) -> FieldSource:
    """A source for a saved world folder, or the source itself."""
    if isinstance(world_dir_or_source, FieldSource):
        return world_dir_or_source
    return WorldFieldSource(world_dir_or_source)
