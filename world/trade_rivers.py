"""Landing-to-landing services, never straight lines between river parcels."""
from pathlib import Path
from types import SimpleNamespace

from .manifest import read_json
from .river_service import build_river_network, find_river_service_path


def services(g, native, sites, recorded):
    geo = native.geo
    if geo.kind in ("region", "continent"):
        # Local place ids are not parent settlement roles.
        return {}
    places = {s.id: (int(s.row), int(s.col)) for s in sites if s.kind in ("seat", "port", "town")}
    if len(places) < 2:
        return {}
    graph = read_json(str(Path(geo.world_dir)/"hydrology_graph.json"), None)
    if not graph and hasattr(geo, "dx"):
        atlas = read_json(str(Path(geo.world_dir)/"atlas_source.json"), {}) or {}
        graph = atlas.get("hydrology")
    if graph:
        grid = SimpleNamespace(h=geo.h, w=geo.w, radius_km=geo.frame.radius_km,
                               plane=hasattr(geo, "dx"), cell_km=getattr(geo, "dx", None),
                               wraps=geo.wraps_x, wraps_y=geo.wraps_y)
        network = build_river_network(graph, grid, places=places)
    elif geo.h*geo.w <= 512*256 and (Path(geo.world_dir)/"world_data.npz").is_file():
        # Older sheets have receiver fields only. Bound the legacy raster adapter.
        from .river_service import load_river_network
        network = load_river_network(str(geo.world_dir))
    else:
        return {}
    if not network.navigable_ids:
        return {}
    parcels = {g.settlements[i]["id"]: p for p, towns in enumerate(g.towns) for i in towns}
    landings = sorted((p, role) for role, p in parcels.items() if p >= 0 and role in places
                      and network.snap_to_reaches(places[role]))
    routes = {}
    for index, (a, first) in enumerate(landings):
        for b, second in landings[index+1:]:
            if a == b or (a, b) in recorded or (a, b) in routes:
                continue
            path = find_river_service_path(network, first, second)
            if not path.ok or not path.reaches or len(path.cells) < 2 or path.length_km <= 0:
                continue
            if not native.verified(path.cells, "any"):
                continue
            points = [[(c+.5)*360/geo.w-180, 90-(r+.5)*180/geo.h] for r, c in path.cells]
            routes[a, b] = dict(points=points, ends=[first, second], reaches=list(path.reaches),
                                direction=path.direction, length_km=path.length_km)
    return routes
