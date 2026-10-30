"""Reads behind region worlds and open region maps (world/region_worlds.py,
world/region_views.py).

* ``GET …/region-world``: the region a region world opens on, or 409 before
  it is chosen.
* ``GET …/region-world/picture``: the Library card's picture of it.
* ``GET …/region-view?region=R&level=L``: a built region map's frame, tile
  pyramid, steps and views.
* ``GET …/region-tile?region=R&level=L&view=V&z=Z&x=X&y=Y[&season=S]``: one
  512-pixel tile as PNG; ``kind=geography`` gives its coast as SVG path data.
* ``GET …/region-cell?region=R&level=L&fx=F&fy=F``: one fine cell's reading.
* ``GET …/region-overlays?region=R&level=L``: the world's rivers and realm
  borders near the region, in latitude and longitude.

A region map not built at the level asked answers 409.
"""

from __future__ import annotations

from collections.abc import Mapping
import zipfile

from studio_routes.parsers import BinaryResponse, JsonResponse, RouteResponse, query_value
from studio_routes.world_read_common import Query, _finite_query, _integer_query


def _region(query: Query) -> tuple:
    rid = str(query_value(query, "region", "") or "")
    level = str(query_value(query, "level", "standard") or "standard")
    if not (len(rid) == 11 and rid[0] == "r"):
        raise LookupError("A region map is named by its id")
    return rid, level


def _guarded(read):
    """Answer the errors every region read shares."""
    def answer(world_id: str, world_dir: str, query: Query,
               params: Mapping[str, str]) -> RouteResponse:
        from world.continents import ContinentsUnavailable
        from world.region_maps import RegionError
        try:
            return read(world_id, world_dir, query)
        except ContinentsUnavailable as exc:
            return JsonResponse({"error": str(exc), "needs_update": True}, 409)
        except FileNotFoundError as exc:
            return JsonResponse({"error": str(exc)}, 409)
        except (KeyError, LookupError) as exc:
            return JsonResponse({"error": str(exc.args[0] if exc.args else exc)}, 404)
        except (RegionError, ValueError, TypeError, EOFError, zipfile.BadZipFile) as exc:
            return JsonResponse({"error": str(exc)}, 400)
        except OSError as exc:
            return JsonResponse({"error": str(exc)}, 503)
    answer.__name__ = read.__name__
    answer.__doc__ = read.__doc__
    return answer


@_guarded
def get_region_world(world_id: str, world_dir: str, query: Query) -> RouteResponse:
    """The region a region world opens on, with its size."""
    from world.region_worlds import home, size_label
    record = home(world_dir)
    return JsonResponse({**record, "world_id": world_id,
                         "label": size_label(record["size"])})


@_guarded
def get_region_world_picture(_world_id: str, world_dir: str, query: Query) -> RouteResponse:
    """The region in natural colour, whole, for the Library card."""
    from world.region_views import render_tile
    from world.region_worlds import home
    record = home(world_dir)
    body = render_tile(world_dir, str(record["region"]), str(record["level"]), "natural_colour",
                       0, 0, 0)
    return BinaryResponse(body, "image/png", cache_control="private, no-cache")


@_guarded
def get_region_view(_world_id: str, world_dir: str, query: Query) -> RouteResponse:
    """What the browser needs to open a built region map."""
    from world.region_views import describe
    return JsonResponse(describe(world_dir, *_region(query)))


@_guarded
def get_region_tile(_world_id: str, world_dir: str, query: Query) -> RouteResponse:
    """One tile of a region view, or its coast."""
    from world.region_views import render_geography, render_tile
    rid, level = _region(query)
    z = _integer_query(query, "z", "0")
    x = _integer_query(query, "x", "0")
    y = _integer_query(query, "y", "0")
    rev = query_value(query, "rev")
    cache = "private, max-age=31536000, immutable" if rev else "private, no-cache"
    if query_value(query, "kind", "raster") == "geography":
        body = render_geography(world_dir, rid, level, z, x, y, rev=rev)
        return BinaryResponse(body, "application/json", cache_control=cache)
    season = query_value(query, "season") or None
    body = render_tile(world_dir, rid, level, query_value(query, "view", "relief") or "relief",
                       z, x, y, season=season, rev=rev)
    return BinaryResponse(body, "image/png", cache_control=cache)


@_guarded
def get_region_cell(_world_id: str, world_dir: str, query: Query) -> RouteResponse:
    """The fine cell at fractions of the region's frame."""
    from world.region_views import read_cell
    rid, level = _region(query)
    return JsonResponse(read_cell(world_dir, rid, level, _finite_query(query, "fx", "0.5"),
                                  _finite_query(query, "fy", "0.5")))


@_guarded
def get_region_overlays(_world_id: str, world_dir: str, query: Query) -> RouteResponse:
    """The world's rivers and realm borders near the region."""
    from world.region_views import overlays
    return JsonResponse(overlays(world_dir, *_region(query)))
