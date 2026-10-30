"""Reads behind an open continent map (world/continent_views.py).

* ``GET …/continent-map?number=N``: the frame, tile pyramid and views.
* ``GET …/continent-tile?number=N&view=V&level=L&x=X&y=Y[&season=S]``: one
  512-pixel tile as PNG; ``kind=geography`` gives the tile's coast as SVG
  path data instead.
* ``GET …/continent-cell?number=N&fx=F&fy=F``: one fine cell's reading.
* ``GET …/continent-overlays?number=N``: the world's rivers near the
  continent, in latitude and longitude, and the continent's own realm,
  state and county borders, roads, railways and sea lanes (``settled``).

A continent that has not been generated answers 409, as does a world made
before continent maps (with ``needs_update``).
"""

from __future__ import annotations

from collections.abc import Mapping
import zipfile

from studio_routes.parsers import BinaryResponse, JsonResponse, RouteResponse, query_value
from studio_routes.world_read_common import Query, _finite_query, _integer_query


def _number(query: Query) -> int:
    raw = str(query_value(query, "number", "") or "")
    if not (raw.isdigit() and len(raw) <= 6):
        raise LookupError("A continent is named by its number")
    return int(raw)


def _guarded(read):
    """Answer the errors every continent read shares."""
    def answer(_world_id: str, world_dir: str, query: Query,
               params: Mapping[str, str]) -> RouteResponse:
        from world.continents import ContinentsUnavailable
        try:
            return read(world_dir, query)
        except ContinentsUnavailable as exc:
            return JsonResponse({"error": str(exc), "needs_update": True}, 409)
        except FileNotFoundError as exc:
            return JsonResponse({"error": str(exc)}, 409)
        except (LookupError,) as exc:
            return JsonResponse({"error": str(exc.args[0] if exc.args else exc)}, 404)
        except (ValueError, TypeError, EOFError, zipfile.BadZipFile) as exc:
            return JsonResponse({"error": str(exc)}, 400)
        except OSError as exc:
            return JsonResponse({"error": str(exc)}, 503)
    answer.__name__ = read.__name__
    answer.__doc__ = read.__doc__
    return answer


@_guarded
def get_continent_map(world_dir: str, query: Query) -> RouteResponse:
    """What the browser needs to open a generated continent."""
    from world.continent_views import describe
    return JsonResponse(describe(world_dir, _number(query)))


@_guarded
def get_continent_tile(world_dir: str, query: Query) -> RouteResponse:
    """One tile of a continent view, or its coast."""
    from world.continent_views import render_geography, render_tile
    number = _number(query)
    level = _integer_query(query, "level", "0")
    x = _integer_query(query, "x", "0")
    y = _integer_query(query, "y", "0")
    rev = query_value(query, "rev")
    cache = "private, max-age=31536000, immutable" if rev else "private, no-cache"
    kind = query_value(query, "kind", "raster")
    if kind == "geography":
        body = render_geography(world_dir, number, level, x, y, rev=rev)
        return BinaryResponse(body, "application/json", cache_control=cache)
    season = query_value(query, "season") or None
    view = query_value(query, "view", "relief") or "relief"
    if kind == "projection":
        from world.continent_projections import render
        from world.large_maps import ContinentSubject
        body = render(ContinentSubject(world_dir, number), view,
                      query_value(query, "projection", "") or "",
                      long_px=_integer_query(query, "px", "1600"), season=season)
        return BinaryResponse(body, "image/png", cache_control=cache)
    body = render_tile(world_dir, number, view, level, x, y, season=season, rev=rev,
                       variant=query_value(query, "variant") or None)
    return BinaryResponse(body, "image/png", cache_control=cache)


@_guarded
def get_continent_cell(world_dir: str, query: Query) -> RouteResponse:
    """The fine cell at fractions of the continent's frame."""
    from world.continent_views import read_cell
    return JsonResponse(read_cell(world_dir, _number(query), _finite_query(query, "fx", "0.5"),
                                  _finite_query(query, "fy", "0.5")))


@_guarded
def get_continent_overlays(world_dir: str, query: Query) -> RouteResponse:
    """The world's rivers near the continent, and its own borders and routes."""
    from world.continent_views import overlays
    return JsonResponse(overlays(world_dir, _number(query)))
