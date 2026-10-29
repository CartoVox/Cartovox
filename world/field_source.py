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
from typing import Any, Callable, Dict, Iterable, Iterator, Optional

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

    def _archive_files(self) -> tuple:
        if self._files is None:
            try:
                with np.load(self.data_path, allow_pickle=False) as data:
                    self._files = tuple(data.files)
            except FileNotFoundError:
                # A world with no saved arrays still has its side rasters.
                self._files = ()
        return self._files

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


class ContinentFieldSource(FieldSource):
    """A continent map's fields: continent ``number`` of ``world``.

    * ``frame`` is the continent's Standard LAEA frame (``frames.LAEAFrame``,
      world/continents.py).
    * ``fields(names, window)`` gives the continent's own fine fields, read
      from its generated tiles (world/continent_generation.py): each tile's
      stored cells, and the world's value resampled into the frame wherever
      no tile stores one, as the open sea far from land. A field the tiles
      do not keep is not on offer yet; later phases add them. The continent
      map's views read it (world/continent_views.py).
    * ``world`` is the world the continent belongs to: side documents
      (``path``/``json``) are the world's, so names, lore and the summary are
      one set for both maps.
    """

    #: Fields global by nature, read from the world and resampled.
    world_detail_fields: frozenset = frozenset()

    def __init__(self, world: WorldFieldSource, number: int):
        self.world = world
        self.world_dir = world.world_dir
        self.number = int(number)

    def __repr__(self) -> str:
        return f"ContinentFieldSource({self.world_dir!r}, {self.number})"

    @property
    def frame(self) -> Frame:
        from .continents import frame_continent
        return frame_continent(self.world_dir, self.number).frame

    def available(self) -> frozenset:
        from .continent_generation import stored_fields
        from .continents import continent_record
        record = continent_record(self.world_dir, self.number)
        if record.get("status") not in ("generated", "partial"):
            return frozenset()
        return frozenset(stored_fields())

    def _load(self, names: Iterable[str]) -> Dict[str, np.ndarray]:
        from .continent_generation import generated_fields
        return generated_fields(self.world_dir, self.number, names)


class RegionFieldSource(FieldSource):
    """A region map's fields: region ``rid`` of ``world`` at a detail level.

    * ``frame`` is the frame of one of its nested steps (the finest by
      default, world/region_maps.py).
    * ``fields(names, window)`` reads the step's tiles (world/region_generation.py
      ``level_fields``), only those under ``window``. A procedural step's
      climate and geology are read from the finest simulated step above it.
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
        return frozenset(available_fields(self._step_frame().kind))

    def _load(self, names: Iterable[str], bounds=None) -> Dict[str, np.ndarray]:
        from .region_generation import level_fields
        sf = self._step_frame()
        return level_fields(self.world_dir, self.rid, self.level, names, step=sf.step,
                            window=bounds, plan=self._plan)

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


def source_for(world_dir_or_source) -> FieldSource:
    """A source for a saved world folder, or the source itself."""
    if isinstance(world_dir_or_source, FieldSource):
        return world_dir_or_source
    return WorldFieldSource(world_dir_or_source)
