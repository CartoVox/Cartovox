"""A realm's dashboard (world/realm_dashboard.py), read from a saved world.

``GET /api/worlds/<id>/realm-dashboard?realm=C3`` answers its figures as
JSON for the panel; ``/realm-dashboard/file`` draws it, or one part of it
(``part``), as SVG, PNG or PDF, or writes it as Markdown, in the reader's
language (``lang``). A part asked for with ``paper``, ``ink`` and ``muted``
(``#rrggbb``) is drawn in the reader's theme, for the dialog; the downloads
keep the paper look. Nothing is written.
"""
from __future__ import annotations

from collections.abc import Mapping

from studio_routes.parsers import BinaryResponse, JsonResponse, RouteResponse, query_value
from studio_routes.world_read_common import Query
from world.ui_text import Text, error_body


def _realm(query: Query) -> str:
    realm = (query_value(query, "realm", "") or "").strip()
    if not realm:
        raise ValueError(Text("Choose a realm of this world."))
    return realm


def _error(exc: BaseException) -> JsonResponse:
    if isinstance(exc, KeyError):
        return JsonResponse(error_body(exc.args[0] if exc.args else exc), 404)
    if isinstance(exc, FileNotFoundError):
        return JsonResponse(error_body(exc), 404)
    return JsonResponse(error_body(exc), 400)


def get_realm_dashboard(_world_id: str, world_dir: str, query: Query,
                        _params: Mapping[str, str]) -> JsonResponse:
    """A realm's people, ages, classes, grain and army, trade and dialects."""
    from world import realm_dashboard
    from world.ui_text import sidecars
    try:
        value = realm_dashboard.dashboard(world_dir, _realm(query))
        from world.closer_sheets import saved
        return JsonResponse(sidecars({**realm_dashboard.public(value), "sheets": saved(world_dir)}))
    except (OSError, KeyError, ValueError) as exc:
        return _error(exc)


def get_realm_dashboard_file(_world_id: str, world_dir: str, query: Query,
                             _params: Mapping[str, str]) -> RouteResponse:
    """The dashboard as SVG, PNG or PDF (or one ``part`` of it), or Markdown."""
    from world import realm_dashboard
    from world.ui_text import language
    try:
        realm = _realm(query)
        fmt = (query_value(query, "format", "pdf") or "pdf").lower()
        if fmt not in realm_dashboard.FORMATS:
            raise ValueError(Text("The realm dashboard downloads as SVG, PNG, PDF or Markdown."))
        lang = language(query_value(query, "lang", "en"))
        part = (query_value(query, "part", "") or "").strip() or None
        look = None
        if part and query_value(query, "paper", ""):
            look = realm_dashboard.screen_look(query_value(query, "paper", ""), query_value(query, "ink", ""),
                                               query_value(query, "muted", ""))
        value = realm_dashboard.dashboard(world_dir, realm)
        scope = query_value(query, "scope", "")
        if scope and fmt != "md" and part in (None, "speech"):
            from world.closer_sheets import open_sheet
            value = {**value, "_speech_sheet": open_sheet(world_dir, scope)}
        if fmt == "md":
            body = realm_dashboard.markdown(value, lang).encode("utf-8")
        else:
            body = realm_dashboard.draw(value, fmt, part=part, lang=lang, look=look)
        return BinaryResponse(body, realm_dashboard.FORMATS[fmt], cache_control="no-store")
    except (OSError, KeyError, ValueError) as exc:
        return _error(exc)
