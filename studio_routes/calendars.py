"""The cultures' calendars of a saved world (world/calendar_designer.py).

``GET /api/worlds/<id>/calendars`` lists every culture's calendar, saved or
generated; ``PATCH`` saves one whole or forgets it. ``/calendars/sheet``
answers a year of one calendar as SVG, PDF or PNG, ``/calendars/calendarium`` as
a fantasy-calendar.com file for Obsidian's Calendarium and ``/calendars/foundry``
as a Simple Calendar import file, and ``/calendars/dates`` writes days of the
solar year in one calendar (the Weather year's dates). The reads write nothing.
"""
from __future__ import annotations

import json
import math
import os
from collections.abc import Mapping
from typing import Any

from studio_routes.parsers import BinaryResponse, JsonResponse, RouteResponse, query_value
from studio_routes.world_read_common import Query
from world.ui_text import Text, error_body

SHEET_TYPES = {"svg": "image/svg+xml", "pdf": "application/pdf", "png": "image/png"}


def _error(exc: BaseException) -> JsonResponse:
    if isinstance(exc, LookupError):
        return JsonResponse(error_body(exc), 404 if isinstance(exc, KeyError) else 409)
    return JsonResponse(error_body(exc), 400)


def _calendar(world_dir: str, query: Query):
    from world.calendar_designer import find, world_calendar
    world_cal = world_calendar(world_dir)
    if not world_cal:
        raise LookupError("This world has no saved orbit to keep a calendar by")
    design = find(world_dir, query_value(query, "calendar", ""), world_cal)
    if design is None:
        raise KeyError("No calendar with that name in this world")
    return design, world_cal


def get_calendars(_world_id: str, world_dir: str, _query: Query,
                  _params: Mapping[str, str]) -> JsonResponse:
    """Every culture's calendar, with the world's year beneath them."""
    from world.calendar_designer import list_calendars
    from world.kept_answers import kept
    try:
        # Kept by the saved files it is drawn from (world/kept_answers.py):
        # each culture's calendar is designed from the summary and lore.
        return JsonResponse(kept(world_dir, "calendars", lambda: list_calendars(world_dir),
                                 parts=os.path.basename(world_dir)))
    except (OSError, LookupError, ValueError) as exc:
        return _error(exc)


def get_calendar_dates(_world_id: str, world_dir: str, query: Query,
                       _params: Mapping[str, str]) -> JsonResponse:
    """Days of the solar year (``days``, comma-separated, counted from the
    northern spring equinox) as one calendar writes them in its ``year``:
    the Weather year's dates in a culture's calendar."""
    from world.calendar_designer import solar_year_dates
    try:
        design, world_cal = _calendar(world_dir, query)
        try:
            year = int(query_value(query, "year", "") or (design.get("era") or {}).get("start_year", 1))
            days = [float(part) for part in str(query_value(query, "days", "") or "").split(",") if part.strip()]
        except (TypeError, ValueError):
            raise ValueError(Text("The year must be a whole number and the days numbers")) from None
        if not all(math.isfinite(day) for day in days):
            raise ValueError(Text("The year must be a whole number and the days numbers"))
        return JsonResponse(solar_year_dates(design, world_cal, year, days))
    except (OSError, LookupError, ValueError) as exc:
        return _error(exc)


def get_calendar_sheet(_world_id: str, world_dir: str, query: Query,
                       _params: Mapping[str, str]) -> RouteResponse:
    """A year of one calendar to print."""
    from world.calendar_export import year_sheet
    from world.ui_text import language
    try:
        design, world_cal = _calendar(world_dir, query)
        fmt = (query_value(query, "format", "svg") or "svg").lower()
        if fmt not in SHEET_TYPES:
            raise ValueError("A year sheet downloads as SVG, PDF or PNG")
        try:
            year = int(query_value(query, "year", "") or (design.get("era") or {}).get("start_year", 1))
        except (TypeError, ValueError):
            raise ValueError("The year must be a whole number") from None
        index = year - int((design.get("era") or {}).get("start_year", 1))
        if abs(index) > 100_000:
            raise ValueError("Choose a year within 100,000 years of the era's first")
        body = year_sheet(world_dir, design, world_cal, year_index=index, fmt=fmt,
                          language=language(query_value(query, "lang", "en")))
        return BinaryResponse(body, SHEET_TYPES[fmt], cache_control="no-store")
    except (OSError, LookupError, ValueError) as exc:
        return _error(exc)


def get_calendar_foundry(_world_id: str, world_dir: str, query: Query,
                         _params: Mapping[str, str]) -> RouteResponse:
    """One calendar as Foundry's Simple Calendar imports it."""
    from world.calendar_export import simple_calendar
    from world.manifest import load_manifest
    try:
        design, world_cal = _calendar(world_dir, query)
        name = str((load_manifest(world_dir) or {}).get("name") or "")
        body = json.dumps(simple_calendar(design, world_cal, name), ensure_ascii=False, indent=2)
        return BinaryResponse(body.encode("utf-8"), "application/json", cache_control="no-store")
    except (OSError, LookupError, ValueError) as exc:
        return _error(exc)


def get_calendar_calendarium(_world_id: str, world_dir: str, query: Query,
                             _params: Mapping[str, str]) -> RouteResponse:
    """One calendar as a fantasy-calendar.com file, which Obsidian's
    Calendarium imports."""
    from world.calendar_export import fantasy_calendar
    from world.manifest import load_manifest
    try:
        design, world_cal = _calendar(world_dir, query)
        name = str((load_manifest(world_dir) or {}).get("name") or "")
        body = json.dumps(fantasy_calendar(design, world_cal, name), ensure_ascii=False, indent=2)
        return BinaryResponse(body.encode("utf-8"), "application/json", cache_control="no-store")
    except (OSError, LookupError, ValueError) as exc:
        return _error(exc)


def patch_calendars(_world_id: str, world_dir: str, body: Mapping[str, Any] | None,
                    _params: Mapping[str, str]) -> JsonResponse:
    """Save a calendar whole (``{"calendar": {...}}``) or forget one
    (``{"action": "reset", "calendar_id": "C1"}``)."""
    from world.calendar_designer import CalendarConflict, update_calendars
    from world.document_lock import DocumentBusy
    try:
        return JsonResponse(update_calendars(world_dir, body or {}))
    except (DocumentBusy, CalendarConflict) as exc:
        return JsonResponse(error_body(exc), 409)
    except (OSError, LookupError, TypeError, ValueError) as exc:
        return _error(exc)


def get_campaign_today(_world_id: str, world_dir: str, query: Query,
                       _params: Mapping[str, str]) -> JsonResponse:
    """Today on a campaign's clock where the party stands (world/campaign_today.py)."""
    from world.campaign_today import DEFAULT_OUTLOOK_DAYS, today
    try:
        days = query_value(query, "days", "") or DEFAULT_OUTLOOK_DAYS
        return JsonResponse(today(world_dir, query_value(query, "campaign_id", ""), days))
    except KeyError as exc:
        return JsonResponse({"error": str(exc.args[0] if exc.args else exc)}, 404)
    except (OSError, LookupError, ValueError) as exc:
        return _error(exc)


def get_sky_dates(_world_id: str, world_dir: str, _query: Query,
                  _params: Mapping[str, str]) -> JsonResponse:
    """The calendars a date can be written in, with their months, for the
    date converter (world/sky_dates.py calendars)."""
    from world.sky_dates import calendars
    from world.ui_text import sidecars
    try:
        return JsonResponse(sidecars(calendars(world_dir)))
    except (OSError, LookupError, ValueError) as exc:
        return _error(exc)


def get_sky_dates_day(_world_id: str, world_dir: str, query: Query,
                      _params: Mapping[str, str]) -> JsonResponse:
    """One day in every calendar with its season, moons, eclipses and
    planets: written in ``calendar`` as ``year``, ``month`` and ``day``, or
    as a Manuscript scene's ``scene_year``, ``scene_day`` and ``scene_hour``."""
    from world.sky_dates import convert, scene_report
    from world.ui_text import sidecars
    try:
        if query_value(query, "scene_day", ""):
            return JsonResponse(sidecars(scene_report(world_dir, query_value(query, "scene_year", ""),
                                                      query_value(query, "scene_day", ""),
                                                      query_value(query, "scene_hour", ""))))
        return JsonResponse(sidecars(convert(
            world_dir, query_value(query, "calendar", "") or "world", query_value(query, "year", ""),
            query_value(query, "month", ""), query_value(query, "day", ""))))
    except (OSError, LookupError, ValueError) as exc:
        return _error(exc)


NATAL_TYPES = {"svg": "image/svg+xml; charset=utf-8", "pdf": "application/pdf"}


def get_natal_sky(_world_id: str, world_dir: str, query: Query,
                  _params: Mapping[str, str]) -> RouteResponse:
    """A character's natal sky (world/sky_dates.py natal): the reading as
    JSON, or with ``format`` svg or pdf the engraved wheel to keep. The
    birth day, hour and place are the character page's unless given."""
    from world.sky_dates import natal, wheel_pdf, wheel_svg
    from world.ui_text import language, sidecars
    try:
        reading = natal(world_dir, query_value(query, "character", ""),
                        calendar=query_value(query, "calendar", ""), year=query_value(query, "year", ""),
                        month=query_value(query, "month", ""), day=query_value(query, "day", ""),
                        hour=query_value(query, "hour", ""), place=query_value(query, "place", ""))
        fmt = (query_value(query, "format", "json") or "json").lower()
        code = language(query_value(query, "lang", "en"))
        if fmt == "svg":
            return BinaryResponse(wheel_svg(reading, code).encode("utf-8"), NATAL_TYPES["svg"],
                                  cache_control="no-store")
        if fmt == "pdf":
            return BinaryResponse(wheel_pdf(reading, code), NATAL_TYPES["pdf"], cache_control="no-store")
        return JsonResponse(sidecars(reading))
    except (OSError, LookupError, ValueError) as exc:
        return _error(exc)
