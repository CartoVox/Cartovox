"""A place's climate chart and almanac, read from a saved world.

``GET /api/worlds/<id>/climograph`` and ``/almanac`` answer JSON for the
place card; their ``/file`` routes answer the chart as SVG, PNG or PDF, or the
table as CSV, for download. Nothing is written.
"""
from __future__ import annotations

from collections.abc import Mapping

from studio_routes.parsers import BinaryResponse, JsonResponse, RouteResponse, query_value
from studio_routes.world_read_common import Query
from world.ui_text import error_body


def _place(query: Query):
    lat = query_value(query, "lat", "")
    lon = query_value(query, "lon", "")
    if lat in (None, "") or lon in (None, ""):
        raise ValueError("Choose a place: a latitude and a longitude")
    name = (query_value(query, "name", "") or "").strip()[:80] or None
    return float(lat), float(lon), name


def _error(exc: BaseException) -> JsonResponse:
    if isinstance(exc, FileNotFoundError):
        return JsonResponse(error_body(exc), 404)
    if isinstance(exc, LookupError):
        return JsonResponse(error_body(exc), 409)
    return JsonResponse(error_body(exc), 400)


def get_climograph(_world_id: str, world_dir: str, query: Query,
                   _params: Mapping[str, str]) -> JsonResponse:
    """A place's months: temperature, rain, dry season and climate class."""
    from world.climograph import climograph
    from world.ui_text import sidecars
    try:
        lat, lon, name = _place(query)
        return JsonResponse(sidecars(climograph(world_dir, lat, lon, name)))
    except (OSError, LookupError, ValueError, KeyError) as exc:
        return _error(exc)


def get_climograph_file(_world_id: str, world_dir: str, query: Query,
                        _params: Mapping[str, str]) -> RouteResponse:
    """The climate chart as SVG, PNG or PDF, or the climate box as CSV."""
    from world import climograph as module
    from world.ui_text import language
    try:
        lat, lon, name = _place(query)
        fmt = (query_value(query, "format", "svg") or "svg").lower()
        if fmt not in module.FORMATS:
            raise ValueError("A climate chart downloads as SVG, PNG, PDF or CSV")
        chart = module.climograph(world_dir, lat, lon, name)
        units = query_value(query, "units", "metric")
        if fmt == "csv":
            body = module.table_csv(chart, units=units)
        else:
            body = module.draw(chart, fmt, units=units,
                               language=language(query_value(query, "lang", "en")))
        return BinaryResponse(body, module.FORMATS[fmt], cache_control="no-store")
    except (OSError, LookupError, ValueError, KeyError) as exc:
        return _error(exc)


def get_almanac(_world_id: str, world_dir: str, query: Query,
                _params: Mapping[str, str]) -> JsonResponse:
    """A place's year of sunrise and sunset, moon, eclipses and tides."""
    from world.place_almanac import almanac
    from world.ui_text import sidecars
    try:
        lat, lon, name = _place(query)
        return JsonResponse(sidecars(almanac(world_dir, lat, lon, name=name,
                                             step=query_value(query, "step", "month") or "month")))
    except (OSError, LookupError, ValueError, KeyError) as exc:
        return _error(exc)


def get_almanac_file(_world_id: str, world_dir: str, query: Query,
                     _params: Mapping[str, str]) -> RouteResponse:
    """The almanac as a CSV table or a printable daylight chart."""
    from world import place_almanac as module
    from world.ui_text import language
    try:
        lat, lon, name = _place(query)
        fmt = (query_value(query, "format", "csv") or "csv").lower()
        if fmt not in module.FORMATS:
            raise ValueError("An almanac downloads as CSV, SVG, PNG or PDF")
        book = module.almanac(world_dir, lat, lon, name=name,
                              step=query_value(query, "step", "month") or "month")
        code = language(query_value(query, "lang", "en"))
        body = (module.table_csv(book, code) if fmt == "csv"
                else module.draw(book, fmt, language=code))
        return BinaryResponse(body, module.FORMATS[fmt], cache_control="no-store")
    except (OSError, LookupError, ValueError, KeyError) as exc:
        return _error(exc)
