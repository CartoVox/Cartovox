"""Travel sheets for a saved world: the reach map, the news table and the
contagion map.

The reach map (world/travel_reach.py) answers JSON for the Journey Lab's
panel, a clear PNG layer for its map, a PNG picture and a CSV. Every route
here reads the world and writes nothing.
"""
from __future__ import annotations

from collections.abc import Mapping

from studio_routes.parsers import BinaryResponse, JsonResponse, RouteResponse, query_value
from studio_routes.world_read_common import Query
from world.ui_text import Text, error_body, language, sidecars


def _error(exc: BaseException) -> JsonResponse:
    # Raised with a Text, the error carries its message for the reader's
    # language beside the English (world/ui_text.py error_body).
    if isinstance(exc, FileNotFoundError):
        return JsonResponse(error_body(exc), 404)
    if isinstance(exc, LookupError):
        return JsonResponse(error_body(exc), 409)
    return JsonResponse(error_body(exc), 400)


def _language(query: Query) -> str:
    """The interface language a drawn sheet's own words are said in."""
    return language(query_value(query, "lang", "en"))


def _int(query: Query, name: str, default: int) -> int:
    value = query_value(query, name, "")
    if value in (None, ""):
        return default
    try:
        return int(value)
    except ValueError as exc:
        raise ValueError(Text("{name} must be a whole number", name=name)) from exc


def _reach_args(query: Query):
    origin = (query_value(query, "origin", "") or "").strip()
    if not origin:
        raise ValueError(Text("Choose a town to set out from"))
    return (origin, (query_value(query, "mode", "foot") or "foot"),
            (query_value(query, "season", "annual") or "annual"), _int(query, "days", 30))


def get_travel_reach(_world_id: str, world_dir: str, query: Query,
                     _params: Mapping[str, str]) -> JsonResponse:
    """How far one town's travellers get in so many days, and the towns within."""
    from world.travel_reach import reach
    try:
        origin, mode, season, days = _reach_args(query)
        return JsonResponse(reach(world_dir, origin, mode, season, days))
    except (OSError, LookupError, ValueError, KeyError) as exc:
        return _error(exc)


def get_travel_reach_file(_world_id: str, world_dir: str, query: Query,
                          _params: Mapping[str, str]) -> RouteResponse:
    """The reach as the map's clear layer, a PNG picture or a CSV of towns."""
    from world import travel_reach
    try:
        origin, mode, season, days = _reach_args(query)
        fmt = (query_value(query, "format", "png") or "png").lower()
        if fmt == "layer":
            # In the projection the Journey Lab's map is drawn in, so the
            # bands land on the ground beneath them.
            from studio_routes.world_map_reads import _projected
            body = travel_reach.overlay_png(world_dir, origin, mode, season, days)
            return _projected(BinaryResponse(body, "image/png", cache_control="no-store"), world_dir, query)
        if fmt == "png":
            body = travel_reach.draw_png(world_dir, origin, mode, season, days, language=_language(query))
            return BinaryResponse(body, "image/png", cache_control="no-store")
        if fmt == "csv":
            body = travel_reach.reach_csv(travel_reach.reach(world_dir, origin, mode, season, days))
            return BinaryResponse(body.encode("utf-8"), "text/csv; charset=utf-8", cache_control="no-store")
        raise ValueError(Text("The reach downloads as a PNG map or a CSV of towns"))
    except (OSError, LookupError, ValueError, KeyError) as exc:
        return _error(exc)


def _list(query: Query, name: str) -> list:
    return [value for value in (query_value(query, name, "") or "").split(",") if value.strip()]


def _chart(world_dir: str, query: Query):
    from world.distance_chart import DEFAULT_TOWNS, chart
    return chart(world_dir, ids=_list(query, "ids"), realm=(query_value(query, "realm", "") or "").strip(),
                 count=_int(query, "count", DEFAULT_TOWNS), modes=_list(query, "modes") or None,
                 season=(query_value(query, "season", "annual") or "annual"))


def get_travel_distances(_world_id: str, world_dir: str, query: Query,
                         _params: Mapping[str, str]) -> JsonResponse:
    """Km and days between every pair of a realm's towns (or the named ones)."""
    try:
        return JsonResponse(_chart(world_dir, query))
    except (OSError, LookupError, ValueError, KeyError) as exc:
        return _error(exc)


#: The distance chart's downloads, by format.
CHART_FORMATS = {
    "csv": "text/csv; charset=utf-8",
    "md": "text/markdown; charset=utf-8",
    "svg": "image/svg+xml",
    "pdf": "application/pdf",
}


def get_travel_distances_file(_world_id: str, world_dir: str, query: Query,
                              _params: Mapping[str, str]) -> RouteResponse:
    """The distance chart as CSV, Markdown, an SVG drawing or a PDF to print."""
    from world import distance_chart
    try:
        fmt = (query_value(query, "format", "pdf") or "pdf").lower()
        if fmt not in CHART_FORMATS:
            raise ValueError(Text("The distance chart downloads as CSV, Markdown, SVG or PDF"))
        result = _chart(world_dir, query)
        if fmt == "csv":
            body = distance_chart.chart_csv(result).encode("utf-8")
        elif fmt == "md":
            body = distance_chart.chart_markdown(result).encode("utf-8")
        else:
            body = distance_chart.draw(result, fmt, language=_language(query))
        return BinaryResponse(body, CHART_FORMATS[fmt], cache_control="no-store")
    except (OSError, LookupError, ValueError, KeyError) as exc:
        return _error(exc)


def _pointcrawl(world_dir: str, query: Query):
    from world import pointcrawl
    result = pointcrawl.pointcrawl(world_dir, realm=(query_value(query, "realm", "") or "").strip(),
                                   mode=(query_value(query, "mode", "foot") or "foot"),
                                   season=(query_value(query, "season", "annual") or "annual"))
    return pointcrawl.players_or_gm(world_dir, result, (query_value(query, "audience", "gm") or "gm"),
                                    (query_value(query, "campaign", "") or "").strip())


def get_travel_pointcrawl(_world_id: str, world_dir: str, query: Query,
                          _params: Mapping[str, str]) -> JsonResponse:
    """A realm's towns and sites as points, its roads and lanes as numbered links."""
    try:
        # A pass's or a place of power's name is the sheet's own words, said
        # in the reader's language from its sidecar.
        return JsonResponse(sidecars(_pointcrawl(world_dir, query)))
    except (OSError, LookupError, ValueError, KeyError) as exc:
        return _error(exc)


#: The pointcrawl's downloads, by format.
POINTCRAWL_FORMATS = {
    "svg": "image/svg+xml",
    "pdf": "application/pdf",
    "png": "image/png",
    "md": "text/markdown; charset=utf-8",
    "json": "application/json",
    "foundry": "application/zip",
}


def get_travel_pointcrawl_file(_world_id: str, world_dir: str, query: Query,
                               _params: Mapping[str, str]) -> RouteResponse:
    """The pointcrawl as a sheet (SVG, PDF, PNG), its key, JSON or a Foundry scene."""
    import json
    from world import pointcrawl
    try:
        fmt = (query_value(query, "format", "pdf") or "pdf").lower()
        if fmt not in POINTCRAWL_FORMATS:
            raise ValueError(Text("The pointcrawl downloads as SVG, PDF, PNG, Markdown, JSON or a Foundry "
                                  "scene"))
        result = _pointcrawl(world_dir, query)
        if fmt == "md":
            body = pointcrawl.key_markdown(result, _language(query)).encode("utf-8")
        elif fmt == "json":
            body = json.dumps(result, ensure_ascii=False, indent=2).encode("utf-8")
        elif fmt == "foundry":
            body = pointcrawl.foundry_zip(result, language=_language(query))
        else:
            body = pointcrawl.draw(result, fmt, language=_language(query))
        return BinaryResponse(body, POINTCRAWL_FORMATS[fmt], cache_control="no-store")
    except (OSError, LookupError, ValueError, KeyError) as exc:
        return _error(exc)


def _news_args(query: Query):
    origin = (query_value(query, "origin", "") or "").strip()
    if not origin:
        raise ValueError(Text("Choose the town the news starts from"))
    return origin, _int(query, "start_day", 0), (query_value(query, "season", "annual") or "annual")


def get_travel_news(_world_id: str, world_dir: str, query: Query,
                    _params: Mapping[str, str]) -> RouteResponse:
    """The day word, an army and a plague reach every town; CSV with format=csv."""
    from world import travel_reach
    try:
        origin, start_day, season = _news_args(query)
        result = travel_reach.news_spread(world_dir, origin, start_day, season)
        if (query_value(query, "format", "") or "").lower() == "csv":
            return BinaryResponse(travel_reach.news_csv(result).encode("utf-8"), "text/csv; charset=utf-8",
                                  cache_control="no-store")
        return JsonResponse(result)
    except (OSError, LookupError, ValueError, KeyError) as exc:
        return _error(exc)


#: The contagion map's settings, as the panel sends them (world/contagion.py settings).
CONTAGION_FIELDS = ("kind", "origin", "season", "carrier", "closing", "quarantine", "year", "day", "spread",
                    "incubation", "contagious", "mortality", "maritime", "traffic", "horizon", "strictness",
                    "subject", "threshold", "way")


def _contagion(world_dir: str, query: Query):
    from world.contagion import simulate
    return simulate(world_dir, {name: query_value(query, name, "") for name in CONTAGION_FIELDS})


def get_travel_contagion_places(_world_id: str, world_dir: str, query: Query,
                                _params: Mapping[str, str]) -> JsonResponse:
    """Towns, villages and realms available to start a contagion on the whole
    planet or on a continent/region map."""
    from world.contagion import closer_places
    try:
        subject = query_value(query, "subject", "") or ""
        return JsonResponse(sidecars(closer_places(world_dir, subject)))
    except (OSError, LookupError, ValueError, KeyError) as exc:
        return _error(exc)


def get_travel_contagion(_world_id: str, world_dir: str, query: Query,
                         _params: Mapping[str, str]) -> JsonResponse:
    """A plague, heresy, press, gunpowder or rumour let loose in one town:
    every town's arrival, peak and toll, the frames the scrubber plays and
    the Chronicle era a log would write, in the reader's language."""
    from world.contagion import chronicle_record
    try:
        result = _contagion(world_dir, query)
        result["chronicle"] = chronicle_record(world_dir, result, _language(query))
        return JsonResponse(sidecars(result))
    except (OSError, LookupError, ValueError, KeyError) as exc:
        return _error(exc)


def get_travel_contagion_file(_world_id: str, world_dir: str, query: Query,
                              _params: Mapping[str, str]) -> RouteResponse:
    """The contagion's table of towns as a CSV."""
    from world.contagion import spread_csv
    try:
        fmt = (query_value(query, "format", "csv") or "csv").lower()
        if fmt != "csv":
            raise ValueError(Text("The contagion table downloads as a CSV"))
        body = spread_csv(_contagion(world_dir, query)).encode("utf-8")
        return BinaryResponse(body, "text/csv; charset=utf-8", cache_control="no-store")
    except (OSError, LookupError, ValueError, KeyError) as exc:
        return _error(exc)


def _book_paths_args(query: Query):
    book = (query_value(query, "book", "") or "").strip()
    if not book:
        raise ValueError("Choose a book")
    return book, _list(query, "characters")


def get_manuscript_book_paths(_world_id: str, world_dir: str, query: Query,
                              _params: Mapping[str, str]) -> JsonResponse:
    """Each character's places in a book's story order, and where the book happens."""
    from studio_routes.world_manuscript_reads import _manuscript_error
    from world.manuscript.book_paths import book_paths
    try:
        book, characters = _book_paths_args(query)
        return JsonResponse(book_paths(world_dir, book, characters))
    except (OSError, ValueError, KeyError) as exc:
        return _manuscript_error(exc)


def get_manuscript_book_paths_figure(_world_id: str, world_dir: str, query: Query,
                                     _params: Mapping[str, str]) -> JsonResponse:
    """The paths drawn on the relief, saved as an embeddable figure."""
    from studio_routes.world_manuscript_reads import _manuscript_error
    from world.manuscript.book_paths import draw_figure
    try:
        book, characters = _book_paths_args(query)
        return JsonResponse(draw_figure(world_dir, book, characters))
    except (OSError, ValueError, KeyError) as exc:
        return _manuscript_error(exc)
