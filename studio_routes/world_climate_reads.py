"""Climate, seasonal weather and atmospheric report reads."""

from __future__ import annotations

from collections.abc import Mapping
import os

from studio_routes.parsers import (
    BinaryResponse,
    FileResponse,
    JsonResponse,
    RouteResponse,
    query_value,
)
from studio_routes.world_map_reads import (
    _projected,
    _keyed,
)
from studio_routes.world_read_common import (
    Query,
    _finite_query,
)
from world.ui_text import error_body


def get_rainfall_bands(_world_id: str, world_dir: str, query: Query,
                       _params: Mapping[str, str]) -> RouteResponse:
    from world.render import PRECIPITATION_BANDS_FILENAME

    try:
        rainfall_path = os.path.join(world_dir, PRECIPITATION_BANDS_FILENAME)
        if not os.path.isfile(rainfall_path):
            from world.projection import render_saved_precipitation
            rainfall_path = render_saved_precipitation(world_dir)
        return _keyed(_projected(FileResponse(rainfall_path), world_dir, query),
                      world_dir, "precipitation", {}, {}, query)
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, KeyError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def get_climate_why(_world_id: str, world_dir: str, query: Query,
                    _params: Mapping[str, str]) -> JsonResponse:
    from world.climate_explain import explain
    from world.ui_text import sidecars

    try:
        latitude = _finite_query(query, "lat", "0")
        longitude = _finite_query(query, "lon", "0")
        # Its labels, causes and notes carry their messages (world/ui_text.py).
        return JsonResponse(sidecars(explain(world_dir, latitude, longitude)))
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def _climate_coordinates(query: Query) -> tuple[float, float]:
    return (
        _finite_query(query, "lat", "0"),
        _finite_query(query, "lon", "0"),
    )


def get_climate_profiles(_world_id: str, world_dir: str, query: Query,
                         _params: Mapping[str, str]) -> JsonResponse:
    try:
        from world.climate_lab import profiles
        from world.ui_text import sidecars
        latitude, longitude = _climate_coordinates(query)
        return JsonResponse(sidecars(profiles(world_dir, latitude, longitude)))
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def get_climate_moisture_path(
        _world_id: str, world_dir: str, query: Query,
        _params: Mapping[str, str]) -> JsonResponse:
    try:
        from world.climate_lab import moisture_path
        latitude, longitude = _climate_coordinates(query)
        return JsonResponse(moisture_path(world_dir, latitude, longitude))
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def get_planet_whatif(_world_id: str, world_dir: str, query: Query,
                      _params: Mapping[str, str]) -> JsonResponse:
    """The planet what-if's starting point: this world's tilt, day, year,
    star and orbit, the bounds each may move within (world/config.py
    LIMITS) and the kinds of star (world/planet_whatif.py). ``warm=1``
    also starts solving the world's own coarse look in memory, so the
    first preview is quicker; nothing is written."""
    try:
        from world.planet_whatif import describe, warm
        answer = describe(world_dir)
        if query_value(query, "warm", "") == "1" and answer.get("available"):
            answer["warming"] = warm(world_dir)
        return JsonResponse(answer)
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def _earth_home(world_dir: str) -> dict | None:
    from world import region_maps
    from world.manifest import read_json
    from world.region_worlds import home
    config = read_json(os.path.join(world_dir, "world_config.json"), {}) or {}
    if config.get("real_earth") != "observed":
        return None
    try:
        frame = region_maps.read_spec(world_dir, str(home(world_dir)["region"]))["frame"]
        return {"lat": round(float(frame["lat0"]), 4), "lon": round(float(frame["lon0"]), 4)}
    except (FileNotFoundError, KeyError, TypeError, ValueError):
        return None


def get_climate_seasons(_world_id: str, world_dir: str, query: Query,
                        _params: Mapping[str, str]) -> JsonResponse:
    at = None
    if query.get("lat") and query.get("lon"):
        try:
            at = {
                "lat": _finite_query(query, "lat", "0"),
                "lon": _finite_query(query, "lon", "0"),
            }
        except ValueError as exc:
            return JsonResponse(error_body(exc), 400)
    try:
        from world.climate_lab import current_settings, seasonal_frames
        from world.ui_text import sidecars
        payload = seasonal_frames(
            world_dir, query_value(query, "layer", "temperature"), at=at)
        # What the Climate Lab's "change one thing" field starts from.
        payload["settings"] = current_settings(world_dir)
        # A Real Earth region world's middle: the Climate panel reads there
        # what other seasons would make of it (/api/real-earth/seasons).
        home = _earth_home(world_dir)
        if home:
            payload["home"] = home
        return JsonResponse(sidecars(payload))
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def get_weather_year(_world_id: str, world_dir: str, query: Query,
                     _params: Mapping[str, str]) -> JsonResponse:
    """The index of a world's year: steps, dates, layers and overlays."""
    try:
        from world.weather_year import DEFAULT_STEPS, year_index
        return JsonResponse(year_index(
            world_dir, query_value(query, "steps", str(DEFAULT_STEPS))))
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def _weather_revision(query):
    revision = query_value(query, "revision", "")
    return {"revision": revision} if revision else {}


def get_weather_year_frame(_world_id: str, world_dir: str, query: Query,
                           _params: Mapping[str, str]) -> RouteResponse:
    """One painted frame of the year at the saved seasonal resolution; with
    ``overlay=1`` its colours alone for the World map, with ``values=1``
    its numbers for the reading at the pointer."""
    try:
        from world.weather_year import DEFAULT_STEPS, frame_png, overlay_webp
        ice = (query_value(query, "ice", "1") or "1") not in ("0", "no", "off")
        fmt = query_value(query, "format", "")
        if query_value(query, "layer", "") == 'wind_map' and fmt:
            from world.ui_text import language
            from world.wind_map import FORMATS, export
            body = export(world_dir, fmt, query_value(query, "step", "0"),
                          query_value(query, "steps", str(DEFAULT_STEPS)),
                          language(query_value(query, "lang", "en")), ice=ice,
                          **_weather_revision(query))
            return BinaryResponse(body, FORMATS[fmt], download_name=f"wind-map.{fmt}")
        if (query_value(query, "values", "") or "") in ("1", "yes", "on"):
            # The step's numbers, for the reading at the pointer.
            from world.weather_year import layer_values
            return JsonResponse(layer_values(
                world_dir, query_value(query, "layer", "rain") or "rain",
                query_value(query, "step", "0"),
                query_value(query, "steps", str(DEFAULT_STEPS)),
                hour=query_value(query, "hour", "0") or "0", **_weather_revision(query)))
        if (query_value(query, "overlay", "") or "") in ("1", "yes", "on"):
            # The colours alone, laid over the World map in its own lens.
            from studio_routes.world_map_reads import _viewing
            projection, _caption, centre_lon = _viewing(query, world_dir)
            body = overlay_webp(
                world_dir, query_value(query, "layer", "rain") or "rain",
                query_value(query, "step", "0"),
                query_value(query, "steps", str(DEFAULT_STEPS)), ice=ice,
                projection=projection, centre_lon=centre_lon,
                hour=query_value(query, "hour", "0") or "0",
                **_weather_revision(query))
            return BinaryResponse(body, "image/webp", body_etag=True)
        face = query_value(query, "disc", "")
        if face:
            # A disc's own face, as its map plays the year (world/disc_sheet.py).
            from world.disc_sheet import weather_png
            from world.disc_worlds import disc_of
            disc = disc_of(world_dir)
            if disc is None:
                from world.ui_text import Text
                raise LookupError(Text("This world is not a disc."))
            return BinaryResponse(weather_png(
                world_dir, disc, face, query_value(query, "layer", "rain") or "rain",
                query_value(query, "step", "0"), query_value(query, "steps", str(DEFAULT_STEPS)),
                ice=ice, **_weather_revision(query)), "image/png", body_etag=True)
        body = frame_png(
            world_dir, query_value(query, "layer", "rain") or "rain",
            query_value(query, "step", "0"),
            query_value(query, "steps", str(DEFAULT_STEPS)), ice=ice,
            hour=query_value(query, "hour", "0") or "0",
            **_weather_revision(query))
        return BinaryResponse(body, "image/png", body_etag=True)
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except LookupError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def get_weather_year_vectors(_world_id: str, world_dir: str, query: Query,
                             _params: Mapping[str, str]) -> JsonResponse:
    """A thinned wind or current field for one step, for particles."""
    try:
        from world.weather_year import (DEFAULT_STEPS, DEFAULT_VECTOR_COLUMNS,
                                        vectors)
        return JsonResponse(vectors(
            world_dir, query_value(query, "kind", "wind") or "wind",
            query_value(query, "step", "0"),
            query_value(query, "steps", str(DEFAULT_STEPS)),
            query_value(query, "columns", str(DEFAULT_VECTOR_COLUMNS)),
            **_weather_revision(query)))
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except LookupError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def get_weather_sheet(_world_id: str, world_dir: str, _query: Query,
                      _params: Mapping[str, str]) -> JsonResponse:
    """The world's saved weather sheet, or its defaults marked unsaved."""
    from world.weather_sheet import load_weather_sheet
    return JsonResponse(load_weather_sheet(world_dir))


def get_weather_year_events(_world_id: str, world_dir: str, query: Query,
                            _params: Mapping[str, str]) -> JsonResponse:
    """One seeded year of storms sampled from the saved climate."""
    try:
        from world.weather_events import weather_events
        from world.weather_year import DEFAULT_STEPS
        return JsonResponse(weather_events(
            world_dir, seed=query_value(query, "seed", ""),
            steps=query_value(query, "steps", str(DEFAULT_STEPS)),
            frequency=query_value(query, "frequency", ""),
            intensity=query_value(query, "intensity", ""),
            variability=query_value(query, "variability", ""),
            **_weather_revision(query)))
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def get_reality_check(
        _world_id: str, world_dir: str, _query: Query,
        _params: Mapping[str, str]) -> JsonResponse:
    """The saved seasons beside Earth's, by latitude and ground (TP-6).

    Read on demand and never kept: it writes nothing in the world."""
    try:
        from world.earth_seasons import reality_check
        return JsonResponse(reality_check(world_dir))
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, KeyError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)


def get_climate_plausibility(
        _world_id: str, world_dir: str, _query: Query,
        _params: Mapping[str, str]) -> JsonResponse:
    try:
        from world.climate_lab import plausibility
        from world.kept_answers import compute_settings, kept
        from world.ui_text import sidecars
        # Kept by the saved files it is drawn from (world/kept_answers.py),
        # and the compute settings that name the kernels it uses.
        return JsonResponse(kept(world_dir, "climate-plausibility",
                                 lambda: sidecars(plausibility(world_dir)),
                                 parts=os.path.basename(world_dir),
                                 roots=(compute_settings(),)))
    except FileNotFoundError as exc:
        return JsonResponse(error_body(exc), 404)
    except (OSError, ValueError) as exc:
        return JsonResponse(error_body(exc), 400)
