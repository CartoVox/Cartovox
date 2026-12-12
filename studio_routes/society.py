"""Society, trade and story reads for a saved world.

The name forge (world/name_forge.py) answers JSON and a CSV download. Every
route here reads the world and writes nothing.
"""
from __future__ import annotations

from collections.abc import Mapping

from studio_routes.parsers import BinaryResponse, JsonResponse, RouteResponse, query_flag, query_value
from studio_routes.world_read_common import Query
from world.ui_text import error_body, sidecars


def _error(exc: BaseException) -> JsonResponse:
    if isinstance(exc, FileNotFoundError):
        return JsonResponse(error_body(exc), 404)
    if isinstance(exc, LookupError):
        return JsonResponse(error_body(exc), 409)
    return JsonResponse(error_body(exc), 400)


def _int(query: Query, name: str, default: int = 0) -> int:
    value = query_value(query, name, "")
    if value in (None, ""):
        return default
    try:
        return int(value)
    except ValueError as exc:
        raise ValueError(f"{name} must be a whole number") from exc


def _world(world_dir: str):
    """The world's summary and lore, read once for a request."""
    import os
    from world.manifest import read_json
    return (read_json(os.path.join(world_dir, "world_summary.json"), {}) or {},
            read_json(os.path.join(world_dir, "world_lore.json"), {}) or {})


def _forge(world_dir: str, query: Query, summary=None, lore=None):
    from world.name_forge import forge
    exclude = [name for name in (query.get("exclude") or ()) if name][:200]
    return forge(world_dir, tongue=(query_value(query, "tongue", "") or "").strip(),
                 realm=(query_value(query, "realm", "") or "").strip(),
                 kind=(query_value(query, "kind", "person") or "person").strip(),
                 count=_int(query, "count", 20), batch=_int(query, "batch", 0),
                 starts=(query_value(query, "starts", "") or "")[:12],
                 contains=(query_value(query, "contains", "") or "")[:12],
                 max_letters=_int(query, "max_letters", 0),
                 meaning=(query_value(query, "meaning", "") or "")[:40], exclude=exclude,
                 summary=summary, lore=lore, language=query_value(query, "language", "en"),
                 gender=(query_value(query, "gender", "") or "").strip())


def get_name_forge(_world_id: str, world_dir: str, query: Query,
                   _params: Mapping[str, str]) -> JsonResponse:
    """A batch of names in one of the world's tongues, with the forge's choices."""
    from world.name_forge import catalog
    try:
        summary, lore = _world(world_dir)
        body = _forge(world_dir, query, summary, lore)
        body["catalog"] = catalog(world_dir, summary, lore)
        return JsonResponse(body)
    except (OSError, LookupError, ValueError, KeyError) as exc:
        return _error(exc)


def get_name_forge_file(_world_id: str, world_dir: str, query: Query,
                        _params: Mapping[str, str]) -> RouteResponse:
    """The same batch as a CSV table."""
    from world.name_forge import names_csv
    try:
        return BinaryResponse(names_csv(_forge(world_dir, query)).encode("utf-8"),
                              "text/csv; charset=utf-8", cache_control="no-store")
    except (OSError, LookupError, ValueError, KeyError) as exc:
        return _error(exc)


def _place(query: Query) -> str:
    place = (query_value(query, "place", "") or "").strip()
    if not place:
        raise ValueError("Choose a settlement")
    return place.removeprefix("cities:")


def get_town_services(_world_id: str, world_dir: str, query: Query,
                      _params: Mapping[str, str]) -> JsonResponse:
    """A settlement's services, named inns and smithies, notables and a roll of townsfolk."""
    from world.town_services import sheet
    try:
        from world.ui_text import sidecars
        # Each line carries its message, so the sheet is said in the reader's language.
        return JsonResponse(sidecars(sheet(world_dir, _place(query), roll=_int(query, "roll") if query_value(query, "roll", "") else None)))
    except (OSError, LookupError, ValueError, KeyError) as exc:
        return _error(exc)


def get_town_services_file(_world_id: str, world_dir: str, query: Query,
                           _params: Mapping[str, str]) -> RouteResponse:
    """The same sheet as Markdown, for notes and session plans."""
    from world.town_services import sheet, sheet_markdown
    try:
        body = sheet_markdown(sheet(world_dir, _place(query), roll=_int(query, "roll") if query_value(query, "roll", "") else None))
        return BinaryResponse(body.encode("utf-8"), "text/markdown; charset=utf-8", cache_control="no-store")
    except (OSError, LookupError, ValueError, KeyError) as exc:
        return _error(exc)


def get_town_inn(_world_id: str, world_dir: str, query: Query,
                 _params: Mapping[str, str]) -> JsonResponse:
    """One inn's card (world/town_services.py inn_card): its bill of fare,
    prices and rooms in the realm's coins, its people, a house rule and rumours."""
    from world.town_services import inn_card
    try:
        from world.ui_text import sidecars
        return JsonResponse(sidecars(inn_card(world_dir, _place(query), inn=_int(query, "inn", 0))))
    except (OSError, LookupError, ValueError, KeyError) as exc:
        return _error(exc)


def get_town_inn_file(_world_id: str, world_dir: str, query: Query,
                      _params: Mapping[str, str]) -> RouteResponse:
    """The inn's card as Markdown, for the game master's notes."""
    from world.town_services import inn_card, inn_markdown
    try:
        body = inn_markdown(inn_card(world_dir, _place(query), inn=_int(query, "inn", 0)))
        return BinaryResponse(body.encode("utf-8"), "text/markdown; charset=utf-8", cache_control="no-store")
    except (OSError, LookupError, ValueError, KeyError) as exc:
        return _error(exc)


def _market(query: Query) -> str:
    market = (query_value(query, "market", "") or "").strip()
    if not market:
        raise ValueError("Choose a market")
    return market


def get_price_list(_world_id: str, world_dir: str, query: Query,
                   _params: Mapping[str, str]) -> JsonResponse:
    """A market's goods and a traveller's costs in its realm's own coins."""
    from world.coinage import price_list
    try:
        from world.ui_text import sidecars
        return JsonResponse(sidecars(price_list(world_dir, _market(query))))
    except (OSError, LookupError, ValueError, KeyError) as exc:
        return _error(exc)


def get_price_list_file(_world_id: str, world_dir: str, query: Query,
                        _params: Mapping[str, str]) -> RouteResponse:
    """The price list as Markdown to print, or a CSV table."""
    from world.coinage import price_list, price_list_csv, price_list_markdown
    try:
        market = _market(query)
        fmt = (query_value(query, "format", "md") or "md").lower()
        if fmt not in ("md", "csv"):
            raise ValueError("A price list downloads as Markdown or CSV")
        sheet = price_list(world_dir, market)
        if fmt == "csv":
            return BinaryResponse(price_list_csv(sheet).encode("utf-8"), "text/csv; charset=utf-8",
                                  cache_control="no-store")
        return BinaryResponse(price_list_markdown(sheet).encode("utf-8"), "text/markdown; charset=utf-8",
                              cache_control="no-store")
    except (OSError, LookupError, ValueError, KeyError) as exc:
        return _error(exc)


def get_coinage(_world_id: str, world_dir: str, query: Query,
                _params: Mapping[str, str]) -> JsonResponse:
    """A realm's coins, or every realm's when none is named."""
    from world.coinage import coinage
    try:
        summary, lore = _world(world_dir)
        realm = (query_value(query, "realm", "") or "").strip()
        ids = [realm] if realm else [str(row.get("id")) for row in lore.get("realms") or [] if row.get("id")]
        # The Compendium's Trade page asks for the first realms only, as the vault's lists them.
        limit = str(query_value(query, "limit", "") or "")
        if limit.isdigit() and int(limit) > 0:
            ids = ids[:int(limit)]
        from world.ui_text import sidecars
        return JsonResponse(sidecars({"realms": [coinage(world_dir, rid, summary=summary, lore=lore) for rid in ids]}))
    except (OSError, LookupError, ValueError, KeyError) as exc:
        return _error(exc)


def get_relations_graph_file(_world_id: str, world_dir: str, query: Query,
                             _params: Mapping[str, str]) -> RouteResponse:
    """The web of relations as an Obsidian canvas, GraphML or SVG."""
    from world.relations_graph import export
    try:
        body, content_type = export(world_dir, (query_value(query, "format", "canvas") or "canvas").lower())
        return BinaryResponse(body, content_type, cache_control="no-store")
    except (OSError, LookupError, ValueError, KeyError) as exc:
        return _error(exc)


def get_family_chart(_world_id: str, world_dir: str, query: Query,
                     _params: Mapping[str, str]) -> RouteResponse:
    from world.family_chart import export, read
    try:
        chart = read(world_dir, query_value(query, "person", ""), _int(query, "up", 2),
                     _int(query, "down", 2), player=query_flag(query, "player", False))
        fmt = query_value(query, "format", "json")
        if fmt in {"png", "pdf"}:
            return BinaryResponse(export(world_dir, chart, fmt), {"png": "image/png", "pdf": "application/pdf"}[fmt],
                                  cache_control="no-store")
        return JsonResponse(chart)
    except (OSError, LookupError, ValueError) as exc:
        return _error(exc)


def get_family_gedcom(_world_id: str, world_dir: str, _query: Query,
                      _params: Mapping[str, str]) -> RouteResponse:
    """Every family the character pages name, as a GEDCOM 5.5.1 file."""
    from world.gedcom import export
    from world.manifest import read_json
    import os
    try:
        name = (read_json(os.path.join(world_dir, "world.json"), {}) or {}).get("name") or ""
        return BinaryResponse(export(world_dir, name).encode("utf-8"), "text/vnd.familysearch.gedcom; charset=utf-8",
                              cache_control="no-store")
    except (OSError, LookupError, ValueError, KeyError) as exc:
        return _error(exc)


def patch_family_chart(_world_id: str, world_dir: str, body: Mapping,
                       _params: Mapping[str, str]) -> JsonResponse:
    import os
    from world.family_edits import edit
    from world.manager import invalidate_search_index
    from world.manuscript.base import ManuscriptConflict
    try:
        result = edit(world_dir, body)
    except ManuscriptConflict as exc:
        return JsonResponse({**error_body(exc), "conflict": exc.current}, 409)
    except (OSError, ValueError, LookupError) as exc:
        return _error(exc)
    invalidate_search_index(os.path.dirname(os.path.abspath(world_dir)))
    return JsonResponse(result)


def patch_family_gedcom(_world_id: str, world_dir: str, body: Mapping,
                        _params: Mapping[str, str]) -> JsonResponse:
    """Read a GEDCOM file's families: what it would do, or (``apply``) do it."""
    from world import gedcom
    from world.manuscript.base import ManuscriptError
    try:
        text = body.get("text")
        if not isinstance(text, str) or not text.strip():
            raise ValueError("Choose a GEDCOM file to read")
        result = gedcom.apply(world_dir, text) if body.get("apply") is True else gedcom.plan(world_dir, text)
        return JsonResponse(result)
    except (OSError, LookupError, ValueError, KeyError, ManuscriptError) as exc:
        return _error(exc)


def patch_given_names(_world_id: str, world_dir: str, body: Mapping,
                      _params: Mapping[str, str]) -> JsonResponse:
    """Turn on or off a feminine, masculine or neutral given name for the
    people the world generates (world/given_forms.py ``set_cast``)."""
    from world.given_forms import set_cast
    try:
        return JsonResponse(set_cast(world_dir, (body or {}).get("on")))
    except (OSError, ValueError) as exc:
        return _error(exc)


def _good(query: Query) -> str:
    good = (query_value(query, "good", "") or "").strip()
    if not good:
        raise ValueError("Choose a good")
    return good


def get_trade_flows(_world_id: str, world_dir: str, query: Query,
                    _params: Mapping[str, str]) -> JsonResponse:
    """One good's makers, buyers and routes, or the commodity sheet when no good is named."""
    from world.trade_flows import commodity_sheet, flows
    try:
        good = (query_value(query, "good", "") or "").strip()
        return JsonResponse(flows(world_dir, good) if good else commodity_sheet(world_dir))
    except (OSError, LookupError, ValueError, KeyError) as exc:
        return _error(exc)


def get_trade_flows_file(_world_id: str, world_dir: str, query: Query,
                         _params: Mapping[str, str]) -> RouteResponse:
    """One good's flows as a PNG map, or the commodity sheet as CSV."""
    from world import trade_flows
    try:
        fmt = (query_value(query, "format", "png") or "png").lower()
        if fmt == "csv":
            body = trade_flows.sheet_csv(trade_flows.commodity_sheet(world_dir)).encode("utf-8")
            return BinaryResponse(body, "text/csv; charset=utf-8", cache_control="no-store")
        if fmt != "png":
            raise ValueError("Trade flows download as a PNG map or a CSV commodity sheet")
        return BinaryResponse(trade_flows.draw_png(world_dir, _good(query)), "image/png", cache_control="no-store")
    except (OSError, LookupError, ValueError, KeyError) as exc:
        return _error(exc)


def get_more_arms(_world_id: str, world_dir: str, _query: Query,
                  _params: Mapping[str, str]) -> JsonResponse:
    """Arms for the houses on the character pages, the realm seats and
    regional centres, and the provinces; drawn into arms/houses and arms/places."""
    from world import arms_images, heraldry
    try:
        heraldry.ensure(world_dir)
        body = heraldry.more_arms(world_dir)
        for row in body["houses"] + body["places"]:
            if row.get("image"):
                art = arms_images.artwork(world_dir, "arms", row["image"], title=row["name"])
                if art is not None:
                    row["svg"] = art[0].decode("utf-8")
                    continue
            row["svg"] = heraldry.svg(row["spec"], size=72, title=row["name"])
        return JsonResponse(body)
    except (OSError, LookupError, ValueError, KeyError) as exc:
        return _error(exc)


def get_more_arms_file(_world_id: str, world_dir: str, query: Query,
                       _params: Mapping[str, str]) -> RouteResponse:
    """One house's or place's arms as SVG or PNG."""
    from world import arms_images, heraldry
    from world.heraldry_png import png
    try:
        wanted = (query_value(query, "id", "") or "").strip()
        fmt = (query_value(query, "format", "svg") or "svg").lower()
        if fmt not in ("svg", "png"):
            raise ValueError("Arms download as SVG or PNG")
        body = heraldry.more_arms(world_dir, write_files=False)
        row = next((item for item in body["houses"] + body["places"] if item["id"] == wanted), None)
        if row is None:
            raise LookupError("No such arms in this world")
        if row.get("image"):
            art = arms_images.artwork(world_dir, "arms", row["image"], title=f"Arms of {row['name']}")
            if art is not None:
                drawing = art[1] if fmt == "png" else art[0]
                kind = "image/png" if fmt == "png" else "image/svg+xml; charset=utf-8"
                return BinaryResponse(drawing, kind, cache_control="no-store")
        if fmt == "png":
            return BinaryResponse(png(row["spec"], heraldry.PNG_WIDTH), "image/png", cache_control="no-store")
        text = heraldry.svg(row["spec"], title=f"Arms of {row['name']}: {row['blazon']}")
        return BinaryResponse(text.encode("utf-8"), "image/svg+xml; charset=utf-8", cache_control="no-store")
    except (OSError, LookupError, ValueError, KeyError) as exc:
        return _error(exc)


def get_dynasty(_world_id: str, world_dir: str, _query: Query,
                _params: Mapping[str, str]) -> JsonResponse:
    """Dynasty members, family links, house arms, thrones and calculated succession."""
    from world import dynasty
    try:
        return JsonResponse(sidecars(dynasty.read(world_dir)))
    except (OSError, LookupError, ValueError, KeyError) as exc:
        return _error(exc)


def patch_dynasty(_world_id: str, world_dir: str, payload: Mapping[str, Any],
                  _params: Mapping[str, str]) -> JsonResponse:
    """Save dynasty member overlays (branches, regnal numbers, reigns) and thrones."""
    from world import dynasty
    try:
        return JsonResponse(sidecars(dynasty.update(world_dir, payload)))
    except (OSError, LookupError, ValueError, KeyError) as exc:
        return _error(exc)
