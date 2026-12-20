"""Reads behind an open continent map (world/continent_views.py).

* ``GET …/continent-map?number=N``: the frame, tile pyramid and views.
* ``GET …/continent-tile?number=N&view=V&level=L&x=X&y=Y[&season=S]``: one
  512-pixel tile as PNG; ``kind=geography`` gives the tile's coast as SVG
  path data instead, ``kind=projection`` a whole sheet in another
  projection, ``kind=key`` the view's key as its tiles draw it (JSON). The
  World map key's choices ride along: ``variant``,
  ``include``, ``p_<parameter>`` and ``o_<switch>``.
* ``GET …/continent-heightmap?number=N[&bits=8]``: the continent's ground
  as a 16-bit (or 8-bit) greyscale PNG on its own plane
  (world/continent_views.py ``continent_heightmap``).
* ``GET …/continent-terrain3d?number=N[&nodes=K]``: the continent's ground
  as Explore in 3D flies over it, heights and water on a node grid
  (world/flythrough.py).
* ``GET …/continent-engine-pack?number=N&engine=E&size=S[&tiles=T]``: the
  continent's ground as a game-engine terrain pack, a zip
  (world/engine_pack.py).
* ``GET …/continent-print-tiles?number=N&…[&plan=1]``: the continent cut
  into interlocking tiles for a 3D printer, a zip, or with ``plan=1`` what
  the set would be (world/print_tiles.py).
* ``GET …/continent-cell?number=N&fx=F&fy=F``: one fine cell's reading
  (``projection=P&sx=&sy=``: the cell under a point of a sheet).
* ``GET …/continent-atlas?number=N`` and ``…/continent-atlas/plate``: the
  continent's atlas plates and one plate's picture.
* ``GET …/continent-overlays?number=N``: the world's rivers near the
  continent, in latitude and longitude, and the continent's own realm,
  state and county borders, roads, railways and sea lanes (``settled``).
* ``GET …/continent-blocky-shores?number=N[&level=fine]``: Standard shore
  that still steps from cell to cell, and the finer tiles that would
  cover it (world/continent_detail.py ``blocky_shores``).
* ``GET …/continent-weather?number=N&kind=K``: the weather year's radar,
  the Satellite look's clouds and night side over the continent's frame,
  and the weather at a point (``weather_read``).

A continent that has not been generated answers 409, as does a world made
before continent maps (with ``needs_update``).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING, Any, Tuple
import zipfile

from studio_routes.parsers import BinaryResponse, FileResponse, JsonResponse, RouteResponse, query_value
from studio_routes.world_read_common import Query, _finite_query, _integer_query
from world.ui_text import error_body, language as interface_language

if TYPE_CHECKING:
    from world.frame_weather import FrameMap


def _number(query: Query) -> int:
    raw = str(query_value(query, "number", "") or "")
    if not (raw.isdigit() and len(raw) <= 6):
        raise LookupError("A continent is named by its number")
    return int(raw)


def _choices(query: Query):
    """The World map key's choices a tile request carries
    (world/continent_catalog.py ``choices_from_query``)."""
    from world.continent_catalog import choices_from_query
    return choices_from_query(lambda name: query_value(query, name), list(query))


def _guarded(read):
    """Answer the errors every continent read shares."""
    def answer(_world_id: str, world_dir: str, query: Query,
               params: Mapping[str, str]) -> RouteResponse:
        from world.continents import ContinentsUnavailable
        try:
            return read(world_dir, query)
        except ContinentsUnavailable as exc:
            return JsonResponse({**error_body(exc), "needs_update": True}, 409)
        except FileNotFoundError as exc:
            return JsonResponse(error_body(exc), 409)
        except (LookupError,) as exc:
            return JsonResponse({"error": str(exc.args[0] if exc.args else exc)}, 404)
        except (ValueError, TypeError, EOFError, zipfile.BadZipFile) as exc:
            return JsonResponse(error_body(exc), 400)
        except OSError as exc:
            return JsonResponse(error_body(exc), 503)
    answer.__name__ = read.__name__
    answer.__doc__ = read.__doc__
    return answer


@_guarded
def get_continent_map(world_dir: str, query: Query) -> RouteResponse:
    """What the browser needs to open a generated continent."""
    from world.continent_views import describe
    return JsonResponse(describe(world_dir, _number(query)))


@_guarded
def get_continent_heightmap(world_dir: str, query: Query) -> RouteResponse:
    """The continent's ground as a greyscale PNG, its scale in the PNG's text."""
    from world.continent_views import continent_heightmap
    number = _number(query)
    bits = str(query_value(query, "bits", "16") or "16")
    if bits not in ("16", "8"):
        raise ValueError("A heightmap is 16-bit or 8-bit.")
    body, _scale = continent_heightmap(world_dir, number, int(bits))
    return BinaryResponse(body, "image/png", cache_control="private, no-cache")


@_guarded
def get_continent_terrain3d(world_dir: str, query: Query) -> RouteResponse:
    """The continent's ground for Explore in 3D (world/flythrough.py)."""
    from world.flythrough import continent_payload
    body = continent_payload(world_dir, _number(query), query_value(query, "nodes"))
    return BinaryResponse(body, "application/octet-stream", cache_control="private, no-cache")


@_guarded
def get_continent_engine_pack(world_dir: str, query: Query) -> RouteResponse:
    """The continent's ground for Unity, Unreal Engine or Godot, as a zip."""
    import os
    from world.engine_pack import continent_ground, write_pack
    ground = continent_ground(world_dir, _number(query))
    result = write_pack(ground, os.path.join(world_dir, "exports"),
                        query_value(query, "engine", "unity"), query_value(query, "size"),
                        query_value(query, "tiles", "1"))
    return FileResponse(result["path"], download_name=result["download_name"],
                        content_type="application/zip", remove_after=True)


@_guarded
def get_continent_print_tiles(world_dir: str, query: Query) -> RouteResponse:
    """The continent's ground as numbered interlocking tiles to 3D-print."""
    from studio_routes.world_exports import print_tiles_response
    from world.engine_pack import continent_ground
    return print_tiles_response(continent_ground(world_dir, _number(query)), world_dir,
                                lambda name: query_value(query, name))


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
    variant = query_value(query, "variant") or None
    choices = _choices(query)
    if kind == "key":
        from world.continent_views import continent_key
        return JsonResponse(continent_key(world_dir, number, view, season=season,
                                          variant=variant, choices=choices),
                            cache_control=cache)
    if kind == "projection-geometry":
        # How a projection sheet carries points to and from the globe.
        from world.continent_projections import sheet_geometry
        from world.large_maps import ContinentSubject
        return JsonResponse(sheet_geometry(ContinentSubject(world_dir, number),
                                           query_value(query, "projection", "") or "",
                                           include_places=query_value(query, "symbols") == "1"),
                            cache_control=cache)
    if kind == "projection":
        from world.continent_projections import render
        from world.large_maps import ContinentSubject
        subject = ContinentSubject(world_dir, number)
        subject.choose(variant, choices)
        body = render(subject, view, query_value(query, "projection", "") or "",
                      long_px=_integer_query(query, "px", "1600"), season=season,
                      labels=query_value(query, "labels", "1") not in ("0", "false"),
                      code=interface_language(query_value(query, "lang")),
                      grid=query_value(query, "grid") or None)
        return BinaryResponse(body, "image/png", cache_control=cache)
    from world.biome_tints import parse as biome_tint
    body = render_tile(world_dir, number, view, level, x, y, season=season, rev=rev,
                       fields_only=kind == "fields",
                       variant=variant, choices=choices,
                       biome_tint=biome_tint(query_value(query, "bt")),
                       canopy_opacity=query_value(query, "co"))
    if kind == "fields":
        if body is None:
            return BinaryResponse(b"", "application/octet-stream", status=204, cache_control="no-store")
        return BinaryResponse(body, "application/octet-stream", cache_control=cache)
    return BinaryResponse(body, "image/png", cache_control=cache)


def sheet_fractions(subject_of: Callable[[], Any], query: Query) -> Tuple[float, float]:
    """The map-frame fractions a reading is taken at: ``fx``/``fy``, or on a
    projection sheet (``projection``, ``sx``/``sy`` across and down it) the
    point of the map's own frame shown there
    (world/continent_projections.py ``sheet_point``)."""
    projection = query_value(query, "projection")
    if not projection or projection == "laea":
        return _finite_query(query, "fx", "0.5"), _finite_query(query, "fy", "0.5")
    from world.continent_projections import sheet_point
    point = sheet_point(subject_of(), projection, _finite_query(query, "sx", "0.5"),
                        _finite_query(query, "sy", "0.5"))
    if point is None:
        raise LookupError("That point is beyond this map; readings are taken on the map itself")
    return point


@_guarded
def get_continent_cell(world_dir: str, query: Query) -> RouteResponse:
    """The fine cell at fractions of the continent's frame, or under a
    point of one of its projection sheets."""
    from world.continent_views import read_cell
    from world.large_maps import ContinentSubject
    from world.own_region_maps import with_regions_here
    number = _number(query)
    fx, fy = sheet_fractions(lambda: ContinentSubject(world_dir, number), query)
    return JsonResponse(with_regions_here(world_dir, {"kind": "continent", "number": number},
                                          read_cell(world_dir, number, fx, fy)))


@_guarded
def get_continent_overlays(world_dir: str, query: Query) -> RouteResponse:
    """The world's rivers near the continent, and its own borders and routes."""
    from world.continent_views import overlays
    return JsonResponse(overlays(world_dir, _number(query)))


def weather_read(world_dir: str, fm: FrameMap, query: Query) -> RouteResponse:
    """The living world over a continent's or region's frame
    (world/frame_weather.py), by ``kind``:

    * ``radar`` (``layer``, ``step``, ``steps``, ``ice``, ``revision``): a
      frame of the weather year, PNG;
    * ``clouds`` (``season``, ``frame``): the Satellite look's clouds, WebP;
    * ``night`` (``season``, ``hour`` of local time at the frame's centre,
      or ``day`` and ``prime_hour`` for a moment of the Day & night view's
      own): the night side and the map's own lights, PNG;
    * ``sky`` (``season``): what the clouds and night are drawn from;
    * ``at`` (``fx``, ``fy``, ``step``, ``steps``): the weather year's day
      at a point.
    """
    from world import frame_weather as fw
    kind = query_value(query, "kind", "radar")
    rev = query_value(query, "rev")
    cache = "private, max-age=31536000, immutable" if rev else "private, no-cache"
    season = query_value(query, "season", "midsummer") or "midsummer"
    if kind == "radar":
        body = fw.radar_png(world_dir, fm, str(query_value(query, "layer", "rain") or "rain"),
                            query_value(query, "step", "0"), query_value(query, "steps", "12"),
                            ice=query_value(query, "ice", "1") not in ("0", "false"),
                            revision=query_value(query, "revision") or None)
        return BinaryResponse(body, "image/png", cache_control=cache)
    if kind == "clouds":
        body = fw.clouds_webp(world_dir, fm, season, query_value(query, "frame", "0"))
        return BinaryResponse(body, "image/webp", cache_control=cache)
    if kind == "night":
        moment = {name: _finite_query(query, name, "0") for name in ("day", "prime_hour")
                  if query_value(query, name) not in (None, "")}
        body = fw.night_png(world_dir, fm, season, query_value(query, "hour", "0"),
                            day=moment.get("day"), prime_hour=moment.get("prime_hour"))
        return BinaryResponse(body, "image/png", cache_control=cache)
    if kind == "sky":
        return JsonResponse(fw.sky_info(world_dir, fm, season))
    if kind == "at":
        return JsonResponse(fw.weather_at(world_dir, fm, _finite_query(query, "fx", "0.5"),
                                          _finite_query(query, "fy", "0.5"),
                                          query_value(query, "step", "0"),
                                          query_value(query, "steps", "12")))
    raise ValueError("kind is radar, clouds, night, sky or at")


@_guarded
def get_blocky_shores(world_dir: str, query: Query) -> RouteResponse:
    """Standard shore that still steps, and the finer tiles that cover it."""
    from world.continent_detail import FINER, blocky_shores
    from world.ui_text import Text
    level = str(query_value(query, "level", "fine") or "fine")
    if level not in FINER:
        raise ValueError(Text("Finer detail is fine or finest"))
    return JsonResponse(blocky_shores(world_dir, _number(query), level))


@_guarded
def get_continent_slope_curve(world_dir: str, query: Query) -> RouteResponse:
    """Hardware profile, slope histogram, shoreline stats and saved curve for a
    Ringworld / flat-sheet continent."""
    from world.continent_slope_detail import continent_profile
    return JsonResponse(continent_profile(world_dir, _number(query)))


@_guarded
def get_world_slope_curve(world_dir: str, _query: Query) -> RouteResponse:
    """Hardware profile, slope histogram, shoreline/river stats and saved curve
    for a Ringworld / flat-sheet World Map rebuild."""
    from world.world_slope_detail import world_profile
    return JsonResponse(world_profile(world_dir))


@_guarded
def get_continent_weather(world_dir: str, query: Query) -> RouteResponse:
    """The weather year, clouds and night over a continent map."""
    from world.frame_weather import frame_map
    return weather_read(world_dir, frame_map(world_dir, number=_number(query)), query)


@_guarded
def get_continent_atlas(world_dir: str, query: Query) -> RouteResponse:
    """A continent's atlas plates in order (the whole continent, then its
    realms; world/continent_atlas.py), each with its revision; the reader's
    interface language (``lang``) letters their own words."""
    from world.continent_atlas import plates
    return JsonResponse(plates(world_dir, _number(query),
                               interface_language(query_value(query, "lang"))))


@_guarded
def get_continent_atlas_plate(world_dir: str, query: Query) -> RouteResponse:
    """One plate of a continent's atlas as PNG (``thumb=1``: its
    thumbnail), drawn first when it is not kept."""
    from world.continent_atlas import plate_png
    path = plate_png(world_dir, _number(query), str(query_value(query, "id", "") or ""),
                     thumb=query_value(query, "thumb") in ("1", "true"),
                     code=interface_language(query_value(query, "lang")))
    with open(path, "rb") as handle:
        body = handle.read()
    cache = "private, max-age=31536000, immutable" if query_value(query, "rev") else "private, no-cache"
    return BinaryResponse(body, "image/png", cache_control=cache)
