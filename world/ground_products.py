"""The chains of products read off the settled ground, each whole.

Sand first and then the natural regions that read it; wild realms first and
then the crops that spread through them; the water under the ground. They
read finished arrays and write nothing, so a build runs each chain on a thread, or a local rebuild in
a process of its own (world/publication_readers.py), with the same answer.
"""
from __future__ import annotations

from typing import Any, Dict, Mapping, Optional, Tuple


def packed_grid(grid) -> Any:
    """What another process makes its grid from (world/map_worker.py)."""
    from .map_worker import _portable
    return _portable(grid)


def unpacked_grid(grid) -> Any:
    if not isinstance(grid, tuple):
        return grid
    from .sphere import Grid
    _kind, width, height, radius_km, backend = grid
    grid = Grid(width, height, radius_km)
    grid.gpu_backend = backend
    return grid


def sand_and_regions(grid, dune_args: Mapping[str, Any], region_args: Mapping[str, Any],
                     winds: Optional[Mapping[str, Any]] = None, table=None) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """The dune fields, and the natural regions that tell them apart.

    ``winds`` is the last build's sand (``dunes["_wander"]``) and ``table``
    the drift table, for a process that has neither."""
    from .dune_fields import adopt_table, build_dune_fields, remember_winds
    from .physiography import build_physiography
    grid = unpacked_grid(grid)
    adopt_table(table)
    if winds:
        remember_winds({"_wander": winds})
    dunes = build_dune_fields(grid, **dune_args)
    regions = build_physiography(
        grid, dune_args["elevation"], dune_args["land"],
        dune_type=dunes["dune_type_id"], dune_drift=dunes["dune_drift_deg"],
        dune_height=dunes["dune_height_m"], **region_args)
    return dunes, regions


def wild_life(grid, land, elevation, realm_args: Mapping[str, Any],
              crop_args: Mapping[str, Any]) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """The realms of wild life, and the crops and hearths among them."""
    from .biogeography import build_realms
    from .domestication import build_domestication
    grid = unpacked_grid(grid)
    realms = build_realms(land, elevation, radius_km=grid.radius_km, **realm_args)
    return realms, build_domestication(grid, land, elevation=elevation,
                                       biogeography=realms, **crop_args)


def ground_water(grid, elevation, land, args: Mapping[str, Any]) -> Dict[str, Any]:
    """The water-bearing bodies (world/aquifers.py)."""
    from .aquifers import build_aquifers
    return build_aquifers(unpacked_grid(grid), elevation, land, **args)
