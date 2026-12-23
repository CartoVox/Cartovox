"""Reads behind region worlds and open region maps (world/region_worlds.py,
world/region_views.py).

* ``GET …/region-world``: the region a region world opens on, or 409 before
  it is chosen.
* ``GET …/region-world/picture``: the Library card's picture of it.
* ``GET …/disc-faces?view=both|rim[&size=S]``: a two-sided disc's two faces
  in one picture, side by side or with the Edge unrolled between them
  (world/disc_worlds.py ``faces_picture``).
* ``GET …/disc-sheet?face=front|back[&view=V&size=S]``: one face of a disc
  as a square picture of its whole ground (world/disc_sheet.py).
* ``GET …/title-picture?size=S``: a disc, region or flat world's own map
  for the title screen, sharper than its card, or a globe's relief texture
  (world/title_picture.py). A temporary saved fallback is never cached.
* ``GET …/region-world/sheet?view=V&size=S[&marks=0]``: the whole region as
  one picture with its roads and places, and ``…/sheet-info`` its size on
  the ground (world/region_sheet.py), for Travel and the tabletop.
* ``GET …/region-heightmap?region=R&level=L[&bits=8]``: the region's ground
  as a 16-bit (or 8-bit) greyscale PNG on its own plane
  (world/region_views.py ``region_heightmap``).
* ``GET …/region-terrain3d?region=R&level=L[&nodes=K]``: the region's
  ground as Explore in 3D flies over it (world/flythrough.py).
* ``GET …/region-engine-pack?region=R&level=L&engine=E&size=S[&tiles=T]``:
  the region's ground as a game-engine terrain pack, a zip
  (world/engine_pack.py).
* ``GET …/region-view?region=R&level=L``: a built region map's frame, tile
  pyramid, steps and views.
* ``GET …/region-tile?region=R&level=L&view=V&z=Z&x=X&y=Y[&season=S]``: one
  512-pixel tile as PNG; ``kind=geography`` gives its coast as SVG path data,
  ``kind=key`` the view's key as its tiles draw it.
* ``GET …/region-cell?region=R&level=L&fx=F&fy=F``: one fine cell's reading.
* ``GET …/region-overlays?region=R&level=L``: the world's rivers and realm
  borders near the region, in latitude and longitude.
* ``GET …/region-weather?region=R&level=L&kind=K``: the weather year's
  radar, the Satellite look's clouds and night side over the region's frame,
  and the weather at a point (world/frame_weather.py).
* ``GET …/region-atlas[?region=R&level=L&lang=de]``: the region's atlas
  plates (a region world's own region by default), and
  ``…/region-atlas/plate`` one plate's picture, lettered in the interface
  language ``lang`` (English by default).

A region map not built at the level asked answers 409.
"""

from __future__ import annotations

from collections.abc import Mapping
import zipfile

from studio_routes.parsers import BinaryResponse, FileResponse, JsonResponse, RouteResponse, query_value
from studio_routes.world_read_common import Query, _finite_query, _integer_query
from studio_routes.continent_reads import _choices, sheet_fractions
from world.ui_text import error_body, language as interface_language, Text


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
            return JsonResponse({**error_body(exc), "needs_update": True}, 409)
        except FileNotFoundError as exc:
            return JsonResponse(error_body(exc), 409)
        except (KeyError, LookupError) as exc:
            return JsonResponse({"error": str(exc.args[0] if exc.args else exc)}, 404)
        except (RegionError, ValueError, TypeError, EOFError, zipfile.BadZipFile) as exc:
            return JsonResponse(error_body(exc), 400)
        except OSError as exc:
            return JsonResponse(error_body(exc), 503)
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
    """The region whole in natural colour, for the Library card: the card its last
    build kept (so a copy whose region is not built yet still shows it),
    else drawn from its tiles."""
    from world.region_views import render_tile
    from world.region_worlds import CARD_VIEW, card_paths, home
    record = home(world_dir)
    picture, _facts = card_paths(world_dir, str(record["region"]))
    try:
        with open(picture, "rb") as handle:
            body = handle.read()
    except FileNotFoundError:
        body = render_tile(world_dir, str(record["region"]), str(record["level"]),
                           CARD_VIEW, 0, 0, 0)
    return BinaryResponse(body, "image/png", cache_control="private, no-cache")


@_guarded
def get_disc_faces(_world_id: str, world_dir: str, query: Query) -> RouteResponse:
    """A two-sided disc's faces together: side by side, or the rim strip."""
    from world.disc_worlds import faces_picture
    body = faces_picture(world_dir, str(query_value(query, "view", "both") or "both"),
                         _integer_query(query, "size", "640"))
    return BinaryResponse(body, "image/png", cache_control="private, no-cache")


@_guarded
def get_disc_sheet(_world_id: str, world_dir: str, query: Query) -> RouteResponse:
    """One face of a disc as a square picture of its whole ground."""
    from world.disc_sheet import picture
    body = picture(world_dir, query_value(query, "face", "front") or "front",
                   str(query_value(query, "view", "relief") or "relief"),
                   _integer_query(query, "size", "1024"))
    return BinaryResponse(body, "image/png", cache_control="private, no-cache", body_etag=True)


@_guarded
def get_title_picture(_world_id: str, world_dir: str, query: Query) -> RouteResponse:
    """The world's own map for the title screen, at the size it asks for."""
    from world.title_picture import CONTENT_TYPE, picture_with_quality
    body, exact = picture_with_quality(world_dir, _integer_query(query, "size", "2048"))
    policy = "private, no-cache" if exact else "private, no-store"
    return BinaryResponse(body, CONTENT_TYPE, cache_control=policy, body_etag=exact)


@_guarded
def get_region_heightmap(_world_id: str, world_dir: str, query: Query) -> RouteResponse:
    """The region's ground as a greyscale PNG, its scale in the PNG's text."""
    from world.region_views import region_heightmap
    rid, level = _region(query)
    bits = str(query_value(query, "bits", "16") or "16")
    if bits not in ("16", "8"):
        raise ValueError("A heightmap is 16-bit or 8-bit.")
    body, _scale = region_heightmap(world_dir, rid, level, int(bits))
    return BinaryResponse(body, "image/png", cache_control="private, no-cache")


@_guarded
def get_region_terrain3d(_world_id: str, world_dir: str, query: Query) -> RouteResponse:
    """The region's ground for Explore in 3D (world/flythrough.py)."""
    from world.flythrough import region_payload
    rid, level = _region(query)
    body = region_payload(world_dir, rid, level, query_value(query, "nodes"))
    return BinaryResponse(body, "application/octet-stream", cache_control="private, no-cache")


@_guarded
def get_region_engine_pack(_world_id: str, world_dir: str, query: Query) -> RouteResponse:
    """The region's ground for Unity, Unreal Engine or Godot, as a zip; both
    sides of a two-sided disc, whichever of them is open."""
    import os
    from world.engine_pack import disc_grounds, region_ground, write_pack, write_sides
    rid, level = _region(query)
    sides = disc_grounds(world_dir, rid, level)
    write = write_pack if sides is None else write_sides
    result = write(sides or region_ground(world_dir, rid, level), os.path.join(world_dir, "exports"),
                   query_value(query, "engine", "unity"), query_value(query, "size"),
                   query_value(query, "tiles", "1"))
    return FileResponse(result["path"], download_name=result["download_name"],
                        content_type="application/zip", remove_after=True)


@_guarded
def get_region_print_tiles(_world_id: str, world_dir: str, query: Query) -> RouteResponse:
    """The region's ground as numbered interlocking tiles to 3D-print."""
    from studio_routes.world_exports import print_tiles_response
    from world.engine_pack import region_ground
    rid, level = _region(query)
    return print_tiles_response(region_ground(world_dir, rid, level), world_dir,
                                lambda name: query_value(query, name))


@_guarded
def get_region_world_sheet(_world_id: str, world_dir: str, query: Query) -> RouteResponse:
    """The whole region as one picture (``view``, ``size``), with its roads,
    places and names unless ``marks=0``: Travel's map and the tabletop's.
    ``face=back`` is a two-sided disc's other side."""
    from world.region_sheet import render
    body = render(world_dir, str(query_value(query, "view", "natural_colour") or "natural_colour"),
                  _integer_query(query, "size", "2048"),
                  marks=query_value(query, "marks", "1") != "0",
                  face=str(query_value(query, "face", "front") or "front"))
    return BinaryResponse(body, "image/png", cache_control="private, no-cache")


@_guarded
def get_region_world_sheet_info(_world_id: str, world_dir: str, query: Query) -> RouteResponse:
    """The region's size on the ground, the views its sheet is drawn in
    and the campaign table's grid sizes it allows."""
    from world.region_sheet import describe
    from world.region_table import offered
    info = describe(world_dir)
    return JsonResponse({**info, "grids": offered(info)})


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
    kind = query_value(query, "kind", "raster")
    if kind == "geography":
        body = render_geography(world_dir, rid, level, z, x, y, rev=rev)
        return BinaryResponse(body, "application/json", cache_control=cache)
    season = query_value(query, "season") or None
    view = query_value(query, "view", "relief") or "relief"
    variant = query_value(query, "variant") or None
    choices = _choices(query)
    if kind == "key":
        from world.region_views import region_key
        return JsonResponse(region_key(world_dir, rid, level, view, season=season,
                                       variant=variant, choices=choices),
                            cache_control=cache)
    if kind == "projection-geometry":
        # How a projection sheet carries points to and from the globe.
        from world.continent_projections import sheet_geometry
        from world.large_maps import RegionSubject
        return JsonResponse(sheet_geometry(RegionSubject(world_dir, rid, level),
                                           query_value(query, "projection", "") or "",
                                           include_places=query_value(query, "symbols") == "1"),
                            cache_control=cache)
    if kind == "projection":
        from world.continent_projections import render
        from world.large_maps import RegionSubject
        subject = RegionSubject(world_dir, rid, level)
        subject.choose(variant, choices)
        body = render(subject, view, query_value(query, "projection", "") or "",
                      long_px=_integer_query(query, "px", "1600"), season=season,
                      labels=query_value(query, "labels", "1") not in ("0", "false"),
                      code=interface_language(query_value(query, "lang")),
                      grid=query_value(query, "grid") or None)
        return BinaryResponse(body, "image/png", cache_control=cache)
    from world.biome_tints import parse as biome_tint
    body = render_tile(world_dir, rid, level, view, z, x, y, season=season, rev=rev,
                       fields_only=kind == "fields",
                       variant=variant, choices=choices,
                       biome_tint=biome_tint(query_value(query, "bt")),
                       canopy_opacity=query_value(query, "co"))
    if kind == "fields":
        if body is None:
            return BinaryResponse(b"", "application/octet-stream", status=204, cache_control="no-store")
        return BinaryResponse(body, "application/octet-stream", cache_control=cache)
    return BinaryResponse(body, "image/png", cache_control=cache)


@_guarded
def get_region_cell(_world_id: str, world_dir: str, query: Query) -> RouteResponse:
    """The fine cell at fractions of the region's frame, or under a point
    of one of its projection sheets."""
    from world.large_maps import RegionSubject
    from world.region_views import read_cell
    from world.own_region_maps import with_regions_here
    rid, level = _region(query)
    fx, fy = sheet_fractions(lambda: RegionSubject(world_dir, rid, level), query)
    return JsonResponse(with_regions_here(world_dir, {"kind": "region", "region": rid, "level": level},
                                          read_cell(world_dir, rid, level, fx, fy)))


@_guarded
def get_region_weather(_world_id: str, world_dir: str, query: Query) -> RouteResponse:
    """The weather year, clouds and night over a region map, and the
    weather at a point (studio_routes/continent_reads.py ``weather_read``)."""
    from studio_routes.continent_reads import weather_read
    from world.frame_weather import frame_map
    rid, level = _region(query)
    return weather_read(world_dir, frame_map(world_dir, region=rid, level=level), query)


@_guarded
def get_region_overlays(_world_id: str, world_dir: str, query: Query) -> RouteResponse:
    """The world's rivers and realm borders near the region."""
    from world.region_views import overlays
    return JsonResponse(overlays(world_dir, *_region(query)))


# ---------------------------------------------------------------------------
# A region map's peoples (world/region_peoples.py, region_gazetteer.py)
# ---------------------------------------------------------------------------

def _peoples_read(read):
    """``GET …/region-maps/{id}/<read>?level=L``: a read of the region's
    peoples, settled first when they are not yet (or are out of date). A
    region map not built at the level answers 409."""
    def answer(world_id: str, world_dir: str, query: Query,
               params: Mapping[str, str]) -> RouteResponse:
        from world.continents import ContinentsUnavailable
        from world.region_gazetteer import FeatureNotFound
        from world.region_maps import RegionError
        from world.region_peoples import PeoplesNotBuilt
        rid = str(params.get("path") or "")
        level = str(query_value(query, "level", "standard") or "standard")
        if not (len(rid) == 11 and rid[0] == "r"):
            return JsonResponse(error_body(Text("A region map is named by its id")), 404)
        try:
            return JsonResponse(read(world_dir, rid, level, query), body_etag=True,
                                cache_control="private, no-cache, must-revalidate")
        except ContinentsUnavailable as exc:
            return JsonResponse({**error_body(exc), "needs_update": True}, 409)
        except PeoplesNotBuilt as exc:
            return JsonResponse({**error_body(exc), "needs_generate": True}, 409)
        except (KeyError, LookupError, FeatureNotFound) as exc:
            return JsonResponse({"error": str(exc.args[0] if exc.args else exc)}, 404)
        except (RegionError, ValueError, TypeError, EOFError, zipfile.BadZipFile) as exc:
            return JsonResponse(error_body(exc), 400)
        except FileNotFoundError as exc:
            return JsonResponse(error_body(exc), 409)
        except OSError as exc:
            return JsonResponse(error_body(exc), 503)
    answer.__name__ = read.__name__
    answer.__doc__ = read.__doc__
    return answer


@_peoples_read
def get_region_places(world_dir: str, rid: str, level: str, query: Query) -> dict:
    """Every town, village, hamlet and castle of a region map, with its
    people, lord, livelihood and lore, and its divisions (``class`` narrows)."""
    from world.region_gazetteer import places
    return places(world_dir, rid, level, kind=query_value(query, "class") or None)


@_peoples_read
def get_region_roads(world_dir: str, rid: str, level: str, query: Query) -> dict:
    """A region map's roads and tracks, their bridges, fords and ferries,
    and its harbours."""
    from world.region_gazetteer import roads
    return roads(world_dir, rid, level)


@_peoples_read
def get_region_labels(world_dir: str, rid: str, level: str, query: Query) -> dict:
    """The names one tile of a region map shows at one zoom (``z``, and
    ``x``/``y`` for the tile), for the viewer to draw as vectors."""
    from world.region_gazetteer import labels
    zoom = _integer_query(query, "z", "0")
    x, y = query_value(query, "x"), query_value(query, "y")
    if (x in (None, "")) != (y in (None, "")):
        raise ValueError("A tile needs both x and y")
    tile = ((None, None) if x in (None, "")
            else (_integer_query(query, "x", "0"), _integer_query(query, "y", "0")))
    return labels(world_dir, rid, zoom, *tile, level=level)


@_peoples_read
def get_region_features(world_dir: str, rid: str, level: str, query: Query) -> dict:
    """Every named place and division of a region map (``kind`` and ``q``
    narrow it), for Find places."""
    from world.region_gazetteer import feature_list
    return feature_list(world_dir, rid, kind=query_value(query, "kind") or None,
                        query=query_value(query, "q") or None, level=level)


@_peoples_read
def get_region_feature(world_dir: str, rid: str, level: str, query: Query) -> dict:
    """One place's or division's card on a region map (``id``)."""
    from world.region_gazetteer import dossier
    feature = query_value(query, "id") or ""
    if not feature:
        raise ValueError("Say which place: id")
    return dossier(world_dir, rid, feature, level=level)


@_peoples_read
def get_region_focus(world_dir: str, rid: str, level: str, query: Query) -> dict:
    """A division's summary on a region map (``id``): its climate, water,
    ground, life, peoples and places, and its outline to frame."""
    from world.region_gazetteer import focus
    feature = query_value(query, "id") or ""
    if not feature:
        raise ValueError("Say which division: id")
    return focus(world_dir, rid, feature, level=level)


# ---------------------------------------------------------------------------
# A region's atlas (world/region_atlas.py)
# ---------------------------------------------------------------------------

def _atlas_region(world_dir: str, query: Query) -> tuple:
    """The region and level asked for, or a region world's own."""
    if query_value(query, "region"):
        return _region(query)
    from world.region_worlds import home
    record = home(world_dir)
    return str(record["region"]), str(record.get("level") or "standard")


@_guarded
def get_region_atlas(world_id: str, world_dir: str, query: Query) -> RouteResponse:
    """A region's atlas plates in order (the whole region, its divisions,
    its towns' surroundings), each with its picture's address; a region
    world's own region unless ``region``/``level`` say another."""
    from urllib.parse import urlencode
    from world.region_atlas import plates
    from world.region_generation import level_status
    from world.region_maps import read_spec
    from world.region_peoples import PeoplesNotBuilt
    rid, level = _atlas_region(world_dir, query)
    if level_status(world_dir, read_spec(world_dir, rid), level)["status"] in ("out_of_date", "partial"):
        # The world changed since the region was built (an edit, its update
        # under way): its plates follow once the region is up to date.
        return JsonResponse({"region": rid, "level": level, "plates": [], "updating": True})
    # The reader's interface language letters the plates' own words.
    code = interface_language(query_value(query, "lang"))
    try:
        body = plates(world_dir, rid, level, code)
    except PeoplesNotBuilt as exc:
        return JsonResponse({**error_body(exc), "needs_generate": True}, 409)
    base = f"/api/worlds/{world_id}/region-atlas/plate"
    for row in body["plates"]:
        query_text = urlencode({"region": rid, "level": level, "id": row["id"],
                                "rev": row["revision"],
                                **({"lang": code} if code != "en" else {})})
        row["url"] = f"{base}?{query_text}"
        row["thumb_url"] = f"{base}?{query_text}&thumb=1"
    return JsonResponse(body)


@_guarded
def get_region_atlas_plate(_world_id: str, world_dir: str, query: Query) -> RouteResponse:
    """One plate of a region's atlas as PNG (``thumb=1``: its thumbnail),
    drawn first when it is not kept."""
    from world.region_atlas import plate_png
    rid, level = _atlas_region(world_dir, query)
    path = plate_png(world_dir, rid, level, str(query_value(query, "id", "") or ""),
                     thumb=query_value(query, "thumb") in ("1", "true"),
                     code=interface_language(query_value(query, "lang")))
    with open(path, "rb") as handle:
        body = handle.read()
    cache = "private, max-age=31536000, immutable" if query_value(query, "rev") else "private, no-cache"
    return BinaryResponse(body, "image/png", cache_control=cache)
