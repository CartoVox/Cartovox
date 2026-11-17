"""One grid per world: the globe's ``Grid`` or a flat world's ``PlanarGrid``.

Many readers do not take the build's grid but make their own from saved
data, ``Grid(width, height, radius_km)``. On a flat world that grid is the
wrong one: its cells shrink toward poles the world does not have and its
distances run round a sphere (docs/design/flat-worlds.md, section 3.7).
:func:`grid_for` is the one place that makes "the grid of this world":

* for a globe or a disc it returns ``Grid(width, height, radius_km, **kw)``,
  exactly the call it replaces, so a globe reader is unchanged;
* for a flat world (``world_shape = "flat"``) it returns the world's
  :class:`world.planar_grid.PlanarGrid`, sampled ``width`` x ``height``.

``source`` says which world: its folder (its ``world_config.json`` is read
once per change of the file), its saved config as a mapping, a
``PlanetConfig``, or None for a globe.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from typing import Any

FLAT = "flat"


def world_config(source: Any) -> Mapping[str, Any] | None:
    """The saved settings ``source`` names, as a mapping, or None."""
    if source is None:
        return None
    if isinstance(source, Mapping):
        return source
    if isinstance(source, (str, os.PathLike)):
        from .manifest import read_shared_json
        config = read_shared_json(os.path.join(os.fspath(source), "world_config.json"), {})
        return config if isinstance(config, Mapping) else None
    if hasattr(source, "world_shape"):
        import dataclasses
        if dataclasses.is_dataclass(source):
            return dataclasses.asdict(source)
        return {"world_shape": getattr(source, "world_shape")}
    return None


def is_flat(source: Any) -> bool:
    """Whether ``source`` is a flat world (experimental)."""
    if source is not None and not isinstance(source, (Mapping, str, os.PathLike)) \
            and hasattr(source, "world_shape"):
        # A config object answers without being copied.
        return str(getattr(source, "world_shape") or "globe") == FLAT
    config = world_config(source)
    return bool(config) and str(config.get("world_shape") or "globe") == FLAT


def grid_for(source: Any, width: int, height: int, radius_km: float, **kwargs: Any):
    """The grid of the world ``source`` names, ``width`` x ``height`` cells.

    A globe's (and a disc's) is ``Grid(width, height, radius_km, **kwargs)``;
    a flat world's is its planar sheet at that sampling, and ``radius_km``
    and the globe grid's options are not read.
    """
    if is_flat(source):
        from .planar_grid import saved_planar_grid
        return saved_planar_grid(world_config(source), int(width), int(height))
    from .sphere import Grid
    return Grid(width, height, radius_km, **kwargs)
