"""The living world of a campaign (world/living_world.py), for the game master.

``GET /api/worlds/<id>/campaigns/living`` answers the world as it stands on
the campaign's day: the news at the party's town, its market and rumours, and
the digest the latest session opened with. ``/campaigns/heard`` answers what
one town has heard (the place card asks), ``/campaigns/market`` a market's
prices on the day, and ``/campaigns/since`` the digest a session opened with.
Every read writes nothing; what the players are told is a campaign command
(``reveal_news``).
"""
from __future__ import annotations

from collections.abc import Mapping

from studio_routes.parsers import BinaryResponse, JsonResponse, RouteResponse, query_value
from studio_routes.world_read_common import Query
from world.ui_text import error_body


def _campaign(world_dir: str, query: Query):
    from world.campaign import _find, load_campaigns
    data = load_campaigns(world_dir)
    return _find(data, str(query_value(query, "campaign_id", "") or data.get("active_id") or ""))


def _answer(read) -> JsonResponse:
    from world.ui_text import sidecars
    try:
        return JsonResponse(sidecars(read()))
    except KeyError as exc:
        return JsonResponse({"error": str(exc.args[0] if exc.args else exc)}, 404)
    except (OSError, LookupError, ValueError) as exc:
        return JsonResponse(error_body(exc), 409 if isinstance(exc, LookupError) else 400)


def _day(query: Query):
    value = query_value(query, "day", "")
    if value in ("", None):
        return None
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        raise ValueError("The day must be a whole number") from None


def get_campaign_living(_world_id: str, world_dir: str, query: Query,
                        _params: Mapping[str, str]) -> JsonResponse:
    """The world on the campaign's day, where the party stands."""
    from world.living_world import today
    return _answer(lambda: today(world_dir, _campaign(world_dir, query)))


def get_campaign_heard(_world_id: str, world_dir: str, query: Query,
                       _params: Mapping[str, str]) -> JsonResponse:
    """What one town has heard by the campaign's day, and what is on the road to it."""
    from world.living_world import heard
    return _answer(lambda: heard(world_dir, _campaign(world_dir, query),
                                 query_value(query, "place", "") or None, _day(query)))


def get_campaign_market(_world_id: str, world_dir: str, query: Query,
                        _params: Mapping[str, str]) -> RouteResponse:
    """A market's prices on the campaign's day (the party's by default), as
    JSON or, with ``format=md``, the Markdown price list to print."""
    from world.living_world import market_markdown, market_today

    def read() -> dict[str, object]:
        return market_today(world_dir, _campaign(world_dir, query), query_value(query, "market", "") or None,
                            _day(query), query_value(query, "place", "") or None)

    if (query_value(query, "format", "json") or "json").lower() == "md":
        try:
            body = market_markdown(read()).encode("utf-8")
        except KeyError as exc:
            return JsonResponse({"error": str(exc.args[0] if exc.args else exc)}, 404)
        except (OSError, LookupError, ValueError) as exc:
            return JsonResponse(error_body(exc), 409 if isinstance(exc, LookupError) else 400)
        return BinaryResponse(body, "text/markdown; charset=utf-8", cache_control="no-store")
    return _answer(read)


def get_campaign_since(_world_id: str, world_dir: str, query: Query,
                       _params: Mapping[str, str]) -> JsonResponse:
    """What changed in the world before a session (the latest by default)."""
    from world.living_world import session_digest
    return _answer(lambda: session_digest(world_dir, _campaign(world_dir, query),
                                          query_value(query, "session_id", "") or None))


def get_campaign_session_log(_world_id: str, world_dir: str, query: Query,
                             _params: Mapping[str, str]) -> JsonResponse:
    """What the table recorded during a session (the one in play by
    default), as a draft of its "What happened" (world/campaign_session_log.py)."""
    from world.campaign_session_log import draft
    return _answer(lambda: draft(world_dir, _campaign(world_dir, query),
                                 query_value(query, "session_id", "") or None))
