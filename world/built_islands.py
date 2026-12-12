"""Built islands: manmade stone ground the author draws in one record.

A tester asked how to "sculpt a manmade stone island instead of land". It
could be approximated by chaining five tools -- an island, a levelled top, a
cliff round it, a described region saying "all stone, paved, treeless" and a
kept area so the waves left it alone -- and every map still painted it as
grass. A built island is that chain as one record in the edit list
(``mode: "built_island"`` in ``elevation_nudges``), compiled here to the
pieces the pipeline already has rather than to a pipeline of its own:

- **Ground.** A filled polygon stroke (``world.sculpt_stroke``) with a hard
  edge that sets every cell inside to the platform's height. Its edge is a
  sheer wall: the cells inside stand at the height, the cells outside keep
  the sea floor they had, so the drop is one cell wide -- the narrowest
  scarp the Cliff tool draws (``cliff_face_km``) -- and there is no beach.
  The Cliff tool itself raises ground *by* an amount, which over a 3 km
  abyss leaves water; a platform has to stand *at* a height.
- **Held.** The platform joins the terrain protection
  (``world.terrain_protection.TerrainProtection``) at its own height, so
  every edit after it, glaciation, the erosion passes, the drainage repair
  and the coast's erosion and deposits restore it rather than wear it, in a
  full rebuild, a local one and the Sculptor's live engine alike.
- **Built ground.** Its cells are sealed for the hydrology, as a described
  "manmade city" is (``world.built_ground``: no river rises, no lake fills,
  rivers take the natural ground around it), its shore has no tidal flat, and
  the biome classifier gives it its own class, ``built_ground``, with no
  canopy: no trees, no wetland, nothing grown from soil. It has no soil
  either (:func:`seal_soil`), so no farmland for a founding hearth.
- **Named.** An author's name is kept; otherwise the name forge draws one in
  the tongue spoken nearest it, keyed by the record's id so it holds from
  rebuild to rebuild. The summary lists it (``built_islands``) for the
  gazetteer, search and the map's labels.
- **Straight edges.** ``crisp: true`` (the tool's Straight edges box) makes
  the drawn outline itself the wall on every map finer than the world's
  cells -- the continent, region and disc maps, the HD region -- instead of
  the stair of whole world cells: it joins the crisp edges
  (world/crisp_coasts.py ``edge_shapes``), with its platform's height on its
  side of the line. A tester asked for a built island "perfectly straight".
- **On a disc.** ``plane: "disc"`` is a platform drawn on a disc world's own
  map: its edges are straight on the disc's plane (crisp_coasts.disc_xy),
  not in its hidden globe's latitude and longitude, where they curve round
  the hub.

A world with no built island runs none of this: every helper answers None
or an empty list and nothing it saves changes.

Nothing here reads or writes a world directory.
"""

from __future__ import annotations

import math
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple

import numpy as np

from .edit_schema import enabled_operations

MODE = "built_island"
#: A platform's height above the sea, in metres. Four metres is a harbour
#: quay's freeboard above high water on most coasts: dry land in every map
#: (land is ground above 0 m), above the spring tides of all but the
#: macrotidal coasts, and low enough to read as built rather than as hills.
DEFAULT_HEIGHT_M = 4.0
#: Lower than a metre is awash at high water; higher than this is a tower,
#: not an island, and the Plateau or Mesa tools say it better.
MIN_HEIGHT_M = 1.0
MAX_HEIGHT_M = 120.0
#: The longest name an author may give it.
MAX_NAME_CHARS = 80
#: The name forge's kind for a built island: a place people made, named
#: from land, craft and trade as a town is.
NAME_KIND = "city"


def is_built_island(operation: Any) -> bool:
    return isinstance(operation, Mapping) and str(operation.get("mode") or "") == MODE


def height_m(operation: Mapping[str, Any]) -> float:
    """The platform's height above the sea, or ``ValueError``."""
    raw = operation.get("height_m")
    try:
        value = float(DEFAULT_HEIGHT_M if raw is None else raw)
    except (TypeError, ValueError) as exc:
        raise ValueError("A built island needs a height in metres") from exc
    if not (math.isfinite(value) and MIN_HEIGHT_M <= value <= MAX_HEIGHT_M):
        raise ValueError(f"A built island stands {MIN_HEIGHT_M:g} to "
                         f"{MAX_HEIGHT_M:g} m above the sea")
    return value


def author_name(operation: Mapping[str, Any]) -> str:
    return " ".join(str(operation.get("name") or "").split())[:MAX_NAME_CHARS]


def validate(operation: Mapping[str, Any]) -> Dict[str, Any]:
    """Its corners, height, name, Straight edges and plane, or ``ValueError``.
    Corners are unwrapped from the first, or on a disc taken as they are
    (an outline there may go round the hub)."""
    from .crisp_coasts import DISC, _disc_corners, plane_of
    from .terrain_protection import protection_polygon
    if not is_built_island(operation):
        raise ValueError("Not a built island")
    if operation.get("crisp") not in (None, True, False):
        raise ValueError("A built island's straight edges are on or off")
    plane = plane_of(operation)
    corners = (_disc_corners(operation) if plane == DISC
               else protection_polygon(operation, what="A built island"))
    return {"corners": corners, "height_m": height_m(operation),
            "name": author_name(operation), "crisp": operation.get("crisp") is True,
            "plane": plane}


def is_straight(operation: Any) -> bool:
    """True when the drawn outline is the wall on every finer map
    (Straight edges)."""
    return is_built_island(operation) and operation.get("crisp") is True


def ground_stroke(operation: Mapping[str, Any]) -> Dict[str, Any]:
    """The filled-polygon stroke that raises (or sinks) the platform.

    Flatten at full strength over a hard-edged polygon sets every cell
    inside to the height exactly; cells outside are not touched.
    """
    params = validate(operation)
    return {
        "mode": "stroke", "tool": "flatten", "fill": "polygon",
        "polygon_falloff": "hard", "affect": "all",
        "path": [dict(point) for point in operation["polygon"]],
        "target_m": params["height_m"], "strength": 1.0, "hardness": 1.0,
        "radius_km": 5.0,
    }


def island_mask(grid, operation: Mapping[str, Any]) -> np.ndarray:
    """The cells the platform covers: the drawn polygon's cell centres, its
    edges straight in latitude and longitude or on a disc's plane."""
    from .crisp_coasts import shape_mask
    params = validate(operation)
    return shape_mask(grid, params["corners"], params["plane"])


def raise_platform(grid, out: np.ndarray, operation: Mapping[str, Any]) -> None:
    """Set the platform's cells to its height, in place: the filled polygon
    stroke (:func:`ground_stroke`), or on a disc the cells its outline holds
    there, which a stroke's latitude-and-longitude polygon would not be."""
    params = validate(operation)
    if params["plane"] is None:
        from .sculpt_stroke import apply_stroke
        apply_stroke(grid, out, ground_stroke(operation))
        return
    out[island_mask(grid, operation)] = params["height_m"]


def built_islands(operations: Iterable[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """The enabled built-island records, in edit order."""
    return [op for op in enabled_operations(operations or ()) if is_built_island(op)]


def held_heights(grid, operations: Iterable[Mapping[str, Any]]
                 ) -> Optional[Tuple[np.ndarray, np.ndarray]]:
    """(mask, height field) for every platform, or None when there are none.

    Where two overlap, the later record's height stands, as a later brush's
    would.
    """
    islands = built_islands(operations)
    if not islands:
        return None
    mask = np.zeros((grid.h, grid.w), dtype=bool)
    heights = np.zeros((grid.h, grid.w), dtype=np.float64)
    for operation in islands:
        cells = island_mask(grid, operation)
        heights[cells] = height_m(operation)
        mask |= cells
    return mask, heights


def built_mask(grid, operations: Iterable[Mapping[str, Any]]) -> Optional[np.ndarray]:
    """Every cell a built island covers, or None when there is none."""
    held = held_heights(grid, operations)
    return None if held is None else held[0]


def sealed_ground(grid, region_briefs, operations) -> Optional[np.ndarray]:
    """Built-over ground for the hydrology: described built regions and
    built islands together, or None when there is neither."""
    from .region_briefs import sealed_mask
    sealed = sealed_mask(grid, region_briefs)
    islands = built_mask(grid, operations)
    if islands is None:
        return sealed
    return islands if sealed is None else (np.asarray(sealed, dtype=bool) | islands)


def apply_biome(biome_id: np.ndarray, canopy: np.ndarray, land: np.ndarray,
                built: Optional[np.ndarray]) -> Tuple[np.ndarray, np.ndarray]:
    """Built ground's own class and no canopy wherever a platform is land."""
    if built is None:
        return biome_id, canopy
    from .biomes import BIOME_INDEX
    cells = np.asarray(built, dtype=bool) & np.asarray(land, dtype=bool)
    if not cells.any():
        return biome_id, canopy
    biome_id = np.asarray(biome_id).copy()
    biome_id[cells] = BIOME_INDEX["built_ground"]
    canopy = np.where(cells, 0.0, canopy)
    return biome_id, canopy


def seal_soil(surface, built: Optional[np.ndarray], land: np.ndarray) -> None:
    """Paving has no soil: no depth, no fertility, no organic matter, the
    stone itself at the surface.

    The pedology reads a platform as what its height and climate suggest: a
    flat, well-drained coastal lowland, some of the best farmland there is
    (fertility 0.77 on an 8-degree platform, the world's highest
    settlement score). Every reader of the soil then took it for that -- the
    wild crops, the resources and the settlements -- and the founding hearth
    of the first realm was placed on it: a farming people born on paving,
    and every capital after it renumbered, so realms, peoples and towns were
    renamed across the world. Sealed, it is still a harbour on flat ground a
    town may stand on, but nobody's first field.
    """
    if built is None or surface is None:
        return
    cells = np.asarray(built, dtype=bool) & np.asarray(land, dtype=bool)
    if not cells.any():
        return
    from .surface import SOIL_INDEX
    for name, value in (("fertility", 0.0), ("soil_depth_m", 0.0), ("organic_carbon", 0.0),
                        ("rockiness", 1.0)):
        field = getattr(surface, name, None)
        if field is not None:
            setattr(surface, name, np.where(cells, value, field).astype(field.dtype))
    surface.soil_id = np.where(cells, SOIL_INDEX["rocky"], surface.soil_id).astype(
        surface.soil_id.dtype)
    # The soil shares and medians the summary reports, of the sealed ground.
    if hasattr(surface, "_summary"):
        surface._summary()


def clear_tidal_shore(tides, built: Optional[np.ndarray]) -> None:
    """A sea wall has no shore that dries at low water: no intertidal band
    on a platform's cells."""
    if built is None or tides is None or getattr(tides, "intertidal_fraction", None) is None:
        return
    cells = np.asarray(built, dtype=bool)
    if not cells.any():
        return
    tides.intertidal_fraction = np.where(
        cells, 0.0, tides.intertidal_fraction).astype(np.float32)
    tides.intertidal = tides.intertidal_fraction > 0.001


def saved_platform(biome_id: Optional[np.ndarray],
                   land: Optional[np.ndarray] = None) -> Optional[np.ndarray]:
    """The cells of a saved grid (or a window of one) a built island covers,
    read off its biomes, or None when there is none.

    The HD region and a child map's refinement read the saved world, not the
    edit list, and Built ground is the one class only a platform is given.
    """
    if biome_id is None:
        return None
    from .biomes import BIOME_INDEX
    cells = np.rint(np.asarray(biome_id, dtype=float)) == BIOME_INDEX["built_ground"]
    if land is not None:
        cells &= np.asarray(land, dtype=bool)
    return cells if cells.any() else None


def _filled(classes: np.ndarray, cells: np.ndarray) -> np.ndarray:
    """``classes`` with each of ``cells`` given a class beside it, filled in
    from the cells round them, longitude wrapped."""
    classes = np.asarray(classes).copy()
    todo = np.asarray(cells, dtype=bool).copy()
    while todo.any():
        reached = np.zeros(todo.shape, dtype=bool)
        for neighbour, known in zip(_around(classes, True, "edge"),
                                    _around(~todo, True, "edge")):
            take = todo & ~reached & known
            classes = np.where(take, neighbour, classes)
            reached |= take
        if not reached.any():
            break
        todo &= ~reached
    return classes


def unpaved_cover(biome_id: np.ndarray, land: np.ndarray,
                  authored: Optional[np.ndarray]) -> np.ndarray:
    """An Observed Earth world's biomes as its maps draw them: Built ground
    only on ``authored``, the cells the author's built islands cover
    (:func:`built_mask`). The measured cover's urban class was saved as
    Built ground, and the maps stood every city cell as a walled platform,
    a flat square with ruler-straight sides and shading at mid zoom (ZM1b);
    those cells take the cover beside them."""
    paved = saved_platform(biome_id, land)
    if paved is None:
        return biome_id
    measured = paved if authored is None else paved & ~np.asarray(authored, dtype=bool)
    if not measured.any():
        return biome_id
    return _filled(biome_id, measured).astype(np.asarray(biome_id).dtype)


def ground_without(elevation: np.ndarray, built: np.ndarray,
                   wrap: bool = False) -> np.ndarray:
    """The ground with each platform cell given the mean height of the
    unbuilt cells beside it, filled in from the wall: the sea floor the
    platform stands on.

    A finer simulation generates its relief from the range of heights round
    each cell, and a platform 4 m up beside a 3 km sea reads as 3 km of
    relief: its sub-cell detail was hills and gorges a kilometre high, land
    with rivers on the paving. Simulated on this ground instead, the window
    is the sea it would be without the platform, which is then stood on it
    at its own height (:func:`stand_platform`). A map drawn smooth between
    cells reads it too (:class:`Walls`). ``wrap`` joins the grid's east and
    west edges, as a whole world's are.
    """
    ground = np.asarray(elevation, dtype=float).copy()
    todo = np.asarray(built, dtype=bool).copy()
    while todo.any():
        heights = _around(np.where(todo, 0.0, ground), wrap, "edge")
        known = _around(~todo, wrap, "edge")
        total = sum(heights)
        count = sum(cells.astype(float) for cells in known)
        reached = todo & (count > 0)
        if not reached.any():
            break
        ground[reached] = total[reached] / count[reached]
        todo &= ~reached
    return ground


def _around(field: np.ndarray, wrap: bool, mode: str) -> List[np.ndarray]:
    """Every cell's eight neighbours, as eight arrays. The rows are padded by
    ``mode``; the columns too, or wrapped round the world when ``wrap``."""
    field = np.asarray(field)
    padded = np.pad(field, ((1, 1), (0, 0)), mode=mode)
    if wrap:
        padded = np.concatenate([padded[:, -1:], padded, padded[:, :1]], axis=1)
    else:
        padded = np.pad(padded, ((0, 0), (1, 1)), mode=mode)
    height, width = field.shape
    return [padded[1 + dy:1 + dy + height, 1 + dx:1 + dx + width]
            for dy in (-1, 0, 1) for dx in (-1, 0, 1) if dy or dx]


def wall_zone(built: np.ndarray, wrap: bool = False) -> np.ndarray:
    """A platform's cells and every cell touching them, corners included:
    where no coast form, deposit or reef of the natural shore is drawn.
    ``wrap`` joins the grid's east and west edges, as a whole world's are."""
    cells = np.asarray(built, dtype=bool)
    zone = cells.copy()
    for neighbour in _around(cells, wrap, "constant"):
        zone |= neighbour
    return zone


def stand_platform(fine_z: np.ndarray, coarse_z: np.ndarray, built: np.ndarray,
                   factor: int) -> Tuple[np.ndarray, np.ndarray]:
    """The finer ground with each platform cell's block set to its height:
    flat, behind a wall one fine cell wide. Returns the ground and the fine
    platform mask; every block's mean is its parent cell's, as before."""
    fine_built = np.repeat(np.repeat(np.asarray(built, dtype=bool), factor, axis=0),
                           factor, axis=1)
    heights = np.repeat(np.repeat(np.asarray(coarse_z, dtype=float), factor, axis=0),
                        factor, axis=1)
    return np.where(fine_built, heights, fine_z), fine_built


# ---------------------------------------------------------------------------
# Drawn finer than the grid
# ---------------------------------------------------------------------------

#: The coast field's value either side of a platform's wall (:func:`walled_coast`).
#: Only its sign is read; it is large so that the generated swings of a smooth
#: resampling (a bicubic's overshoot is about a tenth of a step) never cross it.
WALL_COAST_M = 1000.0


def walled_coast(field: np.ndarray, built: np.ndarray) -> np.ndarray:
    """A coast field (heights signed by the saved land) with each platform's
    wall where its cells meet the sea: its cells at :data:`WALL_COAST_M`
    above the datum and the sea within two cells of them as far below.

    A map drawn finer than the grid draws the coast where its field,
    interpolated between cell centres, crosses the datum. Between a platform
    4 m up and a sea 3 km down that is a few metres from the platform's
    cells' centres, so the outer half of every edge cell was drawn as very
    shallow sea, pale along the wall, and a bicubic's overshoot left loops of
    coast at its corners. Equal and opposite, the crossing is the cells'
    shared edge: the wall is a straight line along it, cut across at each
    corner of the stair, and a fill or an outline traced at any scale agrees.
    The sign at every cell is the field's own.
    """
    cells = np.asarray(built, dtype=bool)
    out = np.asarray(field).copy()
    near = wall_zone(wall_zone(cells, wrap=True), wrap=True) & ~cells & (out <= 0.0)
    out[cells] = WALL_COAST_M
    out[near] = -WALL_COAST_M
    return out


class Walls:
    """A saved world's built islands, ready to be drawn smooth between cells.

    A map drawn finer than the grid resamples the heights smoothly, and a
    platform 4 m up beside a 3 km sea came out as a ramp: the paving's outer
    half sloped into the sea and was shaded as a bevel, and the sea beside
    the wall shallowed to a pale halo. Drawn from this instead, the sea is
    the sea floor the platform stands in, right up to the wall
    (:func:`ground_without`), and every drawn pixel of the platform stands
    at its height (:meth:`stand`). The coast itself is :func:`walled_coast`.
    """

    def __init__(self, elevation: np.ndarray, land: np.ndarray, biome_id: np.ndarray,
                 built: np.ndarray):
        elevation = np.asarray(elevation, dtype=float)
        land = np.asarray(land, dtype=bool)
        self.built = built
        self.natural = land & ~built
        #: The ground without the platforms: what the sea is drawn from.
        self.sea_floor = ground_without(elevation, built, wrap=True).astype(np.float32)
        # Each platform's height on its cells and on the sea cells beside
        # them, where the drawn wall's cut corners reach; nowhere else.
        height = np.where(built, elevation, np.nan)
        spread = np.full(elevation.shape, -np.inf)
        for neighbour in _around(np.where(built, elevation, -np.inf), True, "constant"):
            spread = np.maximum(spread, neighbour)
        beside = ~land & np.isfinite(spread)
        self.height = np.where(beside, spread, height).astype(np.float32)
        #: The sea's class under each platform, from the sea beside it, for a
        #: drawn pixel of a platform cell that the wall leaves in the sea.
        self.sea_class = _filled(biome_id, built)

    def stand(self, z: np.ndarray, land: np.ndarray, categorical
              ) -> Tuple[np.ndarray, np.ndarray]:
        """Drawn heights ``z`` (sampled from :attr:`sea_floor`) with every
        drawn land pixel of a platform at its height, and those pixels.
        ``categorical`` samples a cell field at the drawing's pixels, nearest
        cell, as its class maps are."""
        height = categorical(self.height)
        built = np.asarray(land, dtype=bool) & np.isfinite(height) & ~categorical(self.natural)
        return np.where(built, height, z), built

    def classes(self, classes: np.ndarray, land: np.ndarray, built: np.ndarray,
                categorical) -> np.ndarray:
        """A drawing's class pixels with the platform's own pixels Built
        ground, and the pixels of its cells the wall leaves in the sea given
        the sea's class beside it."""
        from .biomes import BIOME_INDEX
        paved = BIOME_INDEX["built_ground"]
        out = np.where(built, paved, classes)
        stray = ~np.asarray(land, dtype=bool) & (out == paved)
        if stray.any():
            out = np.where(stray, categorical(self.sea_class), out)
        return out.astype(np.asarray(classes).dtype)


def walls(elevation: np.ndarray, land: Optional[np.ndarray],
          biome_id: Optional[np.ndarray]) -> Optional[Walls]:
    """The :class:`Walls` of a saved world's grid, or None without a built
    island (and then nothing a map draws changes)."""
    if land is None:
        return None
    built = saved_platform(biome_id, land)
    return None if built is None else Walls(elevation, land, biome_id, built)


def centre(operation: Mapping[str, Any]) -> Tuple[float, float]:
    """The middle of the drawn shape's bounding box, longitude wrapped; on a
    disc, of its box on the disc's plane."""
    params = validate(operation)
    corners = params["corners"]
    if params["plane"] is not None:
        from .crisp_coasts import disc_latlon, disc_xy
        points = np.asarray(corners, dtype=np.float64)
        x, y = disc_xy(points[:, 0], points[:, 1])
        middle = disc_latlon([(x.min() + x.max()) / 2.0], [(y.min() + y.max()) / 2.0], 1.0)[0]
        return float(middle[0]), float(middle[1])
    lats = [lat for lat, _ in corners]
    lons = [lon for _, lon in corners]
    lat = (min(lats) + max(lats)) / 2.0
    lon = ((min(lons) + max(lons)) / 2.0 + 180.0) % 360.0 - 180.0
    return lat, lon


def places(grid, operations: Iterable[Mapping[str, Any]],
           land: Optional[np.ndarray] = None) -> List[Dict[str, Any]]:
    """Every built island as a place: id, author's name, middle, area, height.

    ``row``/``col`` are the platform cell nearest its middle, which the name
    forge reads the local tongue at. A platform that covers no cell on this
    grid (drawn smaller than one) is not a place.
    """
    out: List[Dict[str, Any]] = []
    for operation in built_islands(operations):
        cells = island_mask(grid, operation)
        if land is not None:
            cells = cells & np.asarray(land, dtype=bool)
        if not cells.any():
            continue
        lat, lon = centre(operation)
        rows, cols = np.nonzero(cells)
        target = np.array([math.cos(math.radians(lat)) * math.cos(math.radians(lon)),
                           math.cos(math.radians(lat)) * math.sin(math.radians(lon)),
                           math.sin(math.radians(lat))])
        nearest = int(np.argmax(grid.xyz[rows, cols] @ target))
        out.append({
            "id": str(operation.get("id") or ""),
            "name": author_name(operation),
            "lat": round(lat, 4), "lon": round(lon, 4),
            "row": int(rows[nearest]), "col": int(cols[nearest]),
            "area_km2": round(float(grid.cell_area_km2[cells].sum()), 1),
            "cells": int(cells.sum()),
            "height_m": height_m(operation),
        })
    return out


def summary_rows(places_list: Iterable[Mapping[str, Any]],
                 names: Mapping[str, str]) -> List[Dict[str, Any]]:
    """What the world summary lists for each built island."""
    rows = []
    for place in places_list:
        name = names.get(place["id"]) or place["name"] or "Built island"
        rows.append({
            "id": place["id"], "name": name, "kind": "Built island",
            "author_named": bool(place["name"]),
            "lat": place["lat"], "lon": place["lon"],
            "area_km2": place["area_km2"], "height_m": place["height_m"],
            "why": (f"manmade stone ground {place['height_m']:g} m above the sea, "
                    "walled against it, paved and treeless"),
        })
    return rows


def describe(operation: Mapping[str, Any]) -> str:
    """A plain-language line for lists and reviews."""
    params = validate(operation)
    name = params["name"]
    return (f"built island{' ' + name if name else ''} · "
            f"{len(params['corners'])} corners · {params['height_m']:g} m")
