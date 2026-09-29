"""Regional atlas plates that follow the author's own regions.

The atlas frames its regional plates on the settlement model's hearths: one
sheet per founding city, pulled toward the coast and range beside it. That is
a good guess at what is worth drawing in a world nobody has described. It is
a poor one in a world the author has divided up themselves, where the regions
that matter are the ones they drew, and a sheet framed on a hearth cuts
across two of their realms and misses the third.

With "Plates follow my regions" chosen, the regional plates are the author's:

* one per realm whose border was drawn -- on the Create canvas, traced on an
  imported map, or read from a GeoJSON or Azgaar file -- framed on the ground
  inside that border;
* one per regional child map (a regional lens kept as a project), framed on
  the child map's own window.

The world and continent plates are unchanged, and a world with no regions of
its own keeps its hearth plates and says why. The choice is recorded in the
atlas selection only when it is made, so the default plan -- and every world
that never asks -- is exactly what it was.
"""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Sequence

import numpy as np

#: The recorded selection value; absent means the hearth plates.
FOLLOW = "mine"
HEARTHS = "hearths"
#: One sheet per drawn realm, up to the number of realms a drawing may hold.
MAX_AUTHOR_PLATES = 24


def normalise_choice(value: Any) -> str:
    return FOLLOW if str(value or "").strip().lower() == FOLLOW else HEARTHS


def author_regions(world_dir: str) -> List[Dict[str, Any]]:
    """The regions the author drew or kept, in the order they made them."""
    from .drawn_rivers import drawn_realms_from_recipe
    from .nation_brief import load_brief
    from .regional_projects import load_regional_projects

    regions: List[Dict[str, Any]] = []
    seen = set()
    # The brief holds every drawn border once generation has seen it (canvas,
    # GeoJSON and Azgaar realms all become brief realms); the drawing beside
    # the world is read too, for a realm the brief does not carry.
    try:
        briefed = [(realm["name"], realm["border"])
                   for realm in load_brief(world_dir).get("realms") or []
                   if realm.get("border")]
    except (OSError, ValueError):
        briefed = []
    drawn = [(row["name"], row["points"]) for row in drawn_realms_from_recipe(world_dir)]
    for name, points in briefed + drawn:
        key = str(name).strip().lower()
        if key in seen or len(points or []) < 3:
            continue
        seen.add(key)
        regions.append({"kind": "realm", "title": str(name), "points": points})
    try:
        projects = load_regional_projects(world_dir, decorate=False).get("projects") or []
    except (OSError, ValueError):
        projects = []
    for project in projects:
        regions.append({"kind": "child_map", "title": project["title"],
                        "centre": project["center"],
                        "radius_km": float(project["radius_km"])})
    return regions[:MAX_AUTHOR_PLATES]


def _one_side_of_the_seam(grid, cells: np.ndarray) -> tuple[np.ndarray, bool]:
    """The cells a realm's sheet can frame, and whether the date line cut it.

    A sheet is a run of columns inside -180..180 (the renderer never wraps),
    so a realm whose smallest covering arc crosses the date line would be
    framed from its westmost to its eastmost cell: the whole width of the
    world. Such a realm is framed on the side of the line holding most of
    it. A realm whose smallest arc stays inside the map is returned as it
    came, so its sheet is exactly what it always was.
    """
    lon = np.asarray(grid.lon2d_deg[cells[:, 0], cells[:, 1]], dtype=float)
    ordered = np.unique(lon)
    if len(ordered) < 2:
        return cells, False
    gaps = np.diff(ordered)
    # The gap across the seam, from the eastmost cell round to the westmost.
    seam_gap = ordered[0] + 360.0 - ordered[-1]
    widest = int(np.argmax(gaps))
    if seam_gap >= gaps[widest]:
        return cells, False
    # The smallest arc runs east from the widest gap, over the date line.
    east = lon > ordered[widest]
    keep = east if int(east.sum()) >= int((~east).sum()) else ~east
    return cells[keep], True


def region_plates(grid, cfg, land, regions: Sequence[Mapping[str, Any]]
                  ) -> List[Dict[str, Any]]:
    """One regional plate per author region, framed on the region itself."""
    from .drawn_rivers import polygon_mask
    from .plates import _bbox_window, _slugify, _window_from_km

    plates: List[Dict[str, Any]] = []
    for region in regions:
        if region["kind"] == "realm":
            mask = polygon_mask(region["points"], grid.w, grid.h)
            # Framed on the ground the border holds, so a border drawn a little
            # out to sea does not pad the sheet with open water; a border with
            # no land at all is still framed where it was drawn.
            cells = np.argwhere(mask & np.asarray(land, dtype=bool))
            if not len(cells):
                cells = np.argwhere(mask)
            if not len(cells):
                continue
            cells, cut = _one_side_of_the_seam(grid, cells)
            window = _bbox_window(grid, cells, margin=0.12,
                                  min_height_km=float(cfg.plate_region_km) * 0.6,
                                  aspect=1.35)
            why = f"your realm {region['title']}, framed on the border you drew"
            if cut:
                why += ", on the side of the date line that holds most of it"
        else:
            centre = region["centre"]
            window = _window_from_km(grid, float(centre["lat"]), float(centre["lon"]),
                                     2.0 * float(region["radius_km"]))
            why = f"your child map {region['title']}, framed on its own window"
        index = len(plates) + 1
        plates.append({
            "kind": "region",
            "file": f"{10 + index:02d}-{_slugify(region['title'], f'region-{index}')}",
            "title": region["title"],
            "mode": "region",
            "region": window,
            "width_px": int(cfg.plate_width_region),
            "why": why,
            "author_region": region["kind"],
        })
    return plates


def plan(plates: Sequence[Mapping[str, Any]], grid, cfg, land, world_dir: str,
         choice: Any) -> tuple[List[Dict[str, Any]], Optional[str]]:
    """The plate list with its regional sheets following the author's choice.

    Returns the plates and a line for the build log when the choice changed
    something or could not be met.
    """
    plates = [dict(plate) for plate in plates]
    if normalise_choice(choice) != FOLLOW:
        return plates, None
    regions = author_regions(world_dir)
    mine = region_plates(grid, cfg, land, regions)
    if not mine:
        return plates, ("plates follow your regions, but this world has no drawn "
                        "borders or child maps yet, so the regional plates follow "
                        "its hearths")
    kept = [plate for plate in plates if plate.get("kind") != "region"]
    realms = sum(1 for plate in mine if plate["author_region"] == "realm")
    maps = len(mine) - realms
    parts = [f"{realms} realm{'' if realms == 1 else 's'}" if realms else "",
             f"{maps} child map{'' if maps == 1 else 's'}" if maps else ""]
    return kept + mine, ("regional plates follow your regions: "
                         + " and ".join(part for part in parts if part))
