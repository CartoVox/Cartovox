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
  the child map's own window;
* one per region of the author's own (world/own_regions.py) they marked
  for a plate, framed on its ground and outlined. A region marked for a
  plate has its sheet whichever way the regional plates are chosen.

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
    from .nation_brief import load_roster
    from .regional_projects import load_regional_projects

    regions: List[Dict[str, Any]] = []
    seen = set()
    # The brief holds every drawn border once generation has seen it (canvas,
    # GeoJSON and Azgaar realms all become brief realms); the drawing beside
    # the world is read too, for a realm the brief does not carry.
    try:
        briefed = [(realm["name"], realm["border"])
                   for realm in load_roster(world_dir).get("realms") or []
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
    return (regions + own_plate_regions(world_dir))[:MAX_AUTHOR_PLATES]


def own_plate_regions(world_dir: str) -> List[Dict[str, Any]]:
    """The author's own regions marked for an atlas plate."""
    from .own_regions import load
    try:
        rows = load(world_dir)["regions"]
    except (OSError, ValueError):
        return []
    return [{"kind": "own", "id": row["id"], "title": row["name"], "region": row}
            for row in rows if row.get("plate")][:MAX_AUTHOR_PLATES]


def region_plates(grid, cfg, land, regions: Sequence[Mapping[str, Any]],
                  outline: bool = True) -> List[Dict[str, Any]]:
    """One regional plate per author region, framed on the region itself.

    With ``outline`` a realm's plate names its border as the plate's
    ``subject``, so the renderer draws it and quiets the land outside it. A
    child map's plate is its own window and has no outline to draw.
    """
    from .drawn_rivers import polygon_mask
    from .plates import _bbox_window, _slugify, _window_from_km

    plates: List[Dict[str, Any]] = []
    from .own_regions import region_mask
    for region in regions:
        if region["kind"] == "own":
            mask = region_mask(region["region"], grid.w, grid.h)
            cells = np.argwhere(mask)
            if not len(cells):
                continue
            window = _bbox_window(grid, cells, margin=0.12,
                                  min_height_km=float(cfg.plate_region_km) * 0.6,
                                  aspect=1.35)
            why = f"your region {region['title']}, framed on the ground you drew"
        elif region["kind"] == "realm":
            mask = polygon_mask(region["points"], grid.w, grid.h)
            # Framed on the ground the border holds, so a border drawn a little
            # out to sea does not pad the sheet with open water; a border with
            # no land at all is still framed where it was drawn.
            cells = np.argwhere(mask & np.asarray(land, dtype=bool))
            if not len(cells):
                cells = np.argwhere(mask)
            if not len(cells):
                continue
            # A realm across the date line is framed across it, whole.
            window = _bbox_window(grid, cells, margin=0.12,
                                  min_height_km=float(cfg.plate_region_km) * 0.6,
                                  aspect=1.35)
            why = f"your realm {region['title']}, framed on the border you drew"
        else:
            centre = region["centre"]
            # The child map's own window, over the date line if it runs over it.
            window = _window_from_km(grid, float(centre["lat"]), float(centre["lon"]),
                                     2.0 * float(region["radius_km"]), wrap=True)
            why = f"your working map {region['title']}, framed on its own window"
        index = len(plates) + 1
        plate = {
            "kind": "region",
            "file": f"{10 + index:02d}-{_slugify(region['title'], f'region-{index}')}",
            "title": region["title"],
            "mode": "region",
            "region": window,
            "width_px": int(cfg.plate_width_region),
            "why": why,
            "author_region": region["kind"],
        }
        if outline and region["kind"] == "realm":
            plate["subject"] = {"border": region["title"]}
        if outline and region["kind"] == "own":
            plate["subject"] = {"own_region": region["id"]}
        if region["kind"] == "own":
            plate["title_ref"] = f"own_regions:{region['id']}"
        plates.append(plate)
    return plates


def plan(plates: Sequence[Mapping[str, Any]], grid, cfg, land, world_dir: str,
         choice: Any, outline: bool = True, realm_names: Mapping[str, str] | None = None,
         ) -> tuple[List[Dict[str, Any]], Optional[str]]:
    """The plate list with its regional sheets following the author's choice.

    Returns the plates and a line for the build log when the choice changed
    something or could not be met.
    """
    plates = [dict(plate) for plate in plates]
    if normalise_choice(choice) != FOLLOW:
        # A region of the author's own marked for a plate has one anyway.
        marked = region_plates(grid, cfg, land, own_plate_regions(world_dir), outline=outline)
        if not marked:
            return plates, None
        count = sum(1 for plate in plates if plate.get("kind") == "region")
        for offset, plate in enumerate(marked, 1):
            plate["file"] = f"{10 + count + offset:02d}-" + plate["file"].split("-", 1)[1]
        return plates + marked, (f"{len(marked)} regional plate{'' if len(marked) == 1 else 's'} "
                                 "for your own regions marked for the atlas")
    regions = author_regions(world_dir)
    mine = region_plates(grid, cfg, land, regions, outline=outline)
    if not mine:
        return plates, ("plates follow your regions, but this world has no drawn "
                        "borders or working maps yet, so the regional plates follow "
                        "its hearths")
    # A drawn border reads its roster title. Link it to the canonical realm
    # where that current title resolves to one realm ID.
    for plate in mine:
        if plate["author_region"] == "realm":
            realms_with_title = [key for key, name in (realm_names or {}).items()
                                 if name == plate["title"]]
            if len(realms_with_title) == 1:
                plate["title_ref"] = f"realms:{realms_with_title[0]}"
    kept = [plate for plate in plates if plate.get("kind") != "region"]
    realms = sum(1 for plate in mine if plate["author_region"] == "realm")
    owned = sum(1 for plate in mine if plate["author_region"] == "own")
    maps = len(mine) - realms - owned
    parts = [f"{realms} realm{'' if realms == 1 else 's'}" if realms else "",
             f"{owned} region{'' if owned == 1 else 's'} of your own" if owned else "",
             f"{maps} working map{'' if maps == 1 else 's'}" if maps else ""]
    return kept + mine, ("regional plates follow your regions: "
                         + " and ".join(part for part in parts if part))
