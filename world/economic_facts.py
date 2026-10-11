"""Shared market-derived resource views and bounded author prompts.

Potential is a model output, not observed production. The market is the single
source for its goods; writing views never invent another resource bundle.
"""
from __future__ import annotations

from .freshness import digest
from .lore_status import field_status, set_field_status

VERSION = 1


#: What a resource row lists: a market's goods, collected from its seat and
#: the towns that bring their goods to it, and the crafts made from them.
CATEGORY = "Market goods"


def resource_views(markets, lore=None):
    """One row per market: the goods it collects, and whose they are.

    A row carries the seat's name, but its goods are the whole collection
    area's: the seat named a median 42% of what it listed. Each row says
    which goods the seat itself makes (``seat_goods``), which are crafts of
    the market (``crafts``), how many of its towns lie outside the realm and
    which coastal towns of inland markets land their sea catch here
    (``scope``), so no reader takes the seat for the maker. An inland
    market's row holds no sea goods: it collects none (world/markets.py),
    and says where its coastal towns' catch goes instead -- landed at a
    coastal market, at the town itself and carried inland, or at none and
    not traded.
    """
    from .markets import made_by_seat, market_crafts, realm_members
    resources = []
    landing_towns = {key for market in markets for key in market.get("landing_paths") or {}}
    for market in markets:
        own, crafts = made_by_seat(market), market_crafts(market)
        made = lambda good: "seat" if good in own else "craft" if good in crafts else "towns"  # noqa: E731
        goods = [{"id": good, "label": _label(good), "supply_index": value,
                  "status": "author" if good in market.get("added", []) else "modelled", "made_by": made(good)}
                 for good, value in sorted((market.get("supply") or {}).items())]
        source = {"market_id": market["id"], "supply": market.get("supply") or {},
                  "inputs": (market.get("provenance") or {}).get("source_fingerprint"),
                  "added": market.get("added") or [], "removed": market.get("removed") or []}
        name = market["name"]
        towns = list(market.get("towns") or [])
        members = realm_members(lore, market.get("realm_id")) if lore is not None else None
        beyond = [key for key in towns if members is not None and key not in members]
        one = len(towns) == 1
        area = (f"from {name} itself and the {len(towns)} {'town that brings its' if one else 'towns that bring their'} "
                f"goods to it" + (f", {len(beyond)} of them outside its realm" if beyond and not one
                                  else ", which lies outside its realm" if beyond else "")
                if towns else f"from {name} alone")
        # Coastal towns of inland markets land their sea catch here
        # (world/markets.py ``landing_paths``).
        landed = sorted(market.get("landing_paths") or {})
        if landed:
            area += (", and the sea catch of " + ("1 coastal town whose own market is inland" if len(landed) == 1
                                                  else f"{len(landed)} coastal towns whose own markets are inland"))
        seat_line = (f"{name} itself makes {_listed(own)}" if own else f"{name} itself makes none of them")
        craft_line = f"; made at the market from what is brought: {_listed(crafts)}" if crafts else ""
        # An inland market's coastal towns: their catch is landed at a
        # coastal market, at the town and carried inland
        # (``carried_inland``), or at none and not traded
        # (``unlanded_catch``).
        elsewhere = sorted(key for key in towns if key in landing_towns)
        carried = sorted(market.get("carried_inland") or {})
        unlanded = sorted(market.get("unlanded_catch") or {})
        total = len(elsewhere) + len(carried) + len(unlanded)
        catch_line = _catch_line(len(elsewhere), len(carried), len(unlanded)) if total else ""
        resources.append({
            "id": f"resource_{market['id']}", "market_id": market["id"],
            "realm_id": market.get("realm_id"), "settlement_id": market.get("settlement"),
            "name": ", ".join(row["label"] for row in goods) or "No qualifying goods recorded",
            "category": CATEGORY, "location": name, "goods": goods,
            "seat_goods": own, "crafts": crafts,
            "scope": {"seat": market.get("settlement"), "towns": len(towns), "outside_realm": beyond,
                      **({"landed_from": landed} if landed else {}),
                      **({"catch_landed_elsewhere": elsewhere} if elsewhere else {}),
                      **({"catch_carried_inland": carried} if carried else {}),
                      **({"catch_unlanded": unlanded} if unlanded else {})},
            "use": (f"Goods collected at the market of {name}, {area}. {seat_line}{craft_line}.{catch_line} "
                    "Output quantities and demand are not measured."),
            "evidence": {"version": VERSION, "method": "market_supply_view", "scope": market.get("provenance", {}).get("scope"),
                         "source_fingerprint": digest(source), "supply_units": "relative goods availability index"},
            "field_status": {"name": "mixed" if market.get("added") else "modelled", "location": "measured", "goods": "mixed" if market.get("added") else "modelled"},
        })
    return resources


def _catch_line(elsewhere, carried, unlanded):
    """Where the sea catch of an inland market's coastal towns goes, since it
    is not collected there: ``elsewhere`` towns land it at a coastal market,
    ``carried`` at the town itself, whence it is carried inland, and no
    market reaches the ``unlanded`` ones by recorded route to trade it."""
    total = elsewhere + carried + unlanded
    lead = f" The sea catch of {total} of its coastal towns is not collected here"
    if total == elsewhere:
        return lead + " but landed at a coastal market."
    if total == carried:
        return lead + " but landed at the town itself and carried inland."
    if total == unlanded:
        return (lead + f", and no market is within reach of {'that town' if unlanded == 1 else 'those towns'} by "
                "recorded route, so it is not traded.")
    parts = ([f"{elsewhere} land{'s' if elsewhere == 1 else ''} it at a coastal market"] if elsewhere else []) + (
        [f"{carried} land{'s' if carried == 1 else ''} it at home, whence it is carried inland"] if carried else []) + (
        [f"no market is within reach of the other {unlanded} by recorded route, so "
         f"{'its' if unlanded == 1 else 'their'} catch is not traded"] if unlanded else [])
    return f"{lead}: {'; '.join(parts)}."


def _listed(goods):
    labels = [_label(good) for good in goods]
    return f"{', '.join(labels[:-1])} and {labels[-1]}" if len(labels) > 1 else labels[0]


def sync(lore):
    markets = lore.get("markets") or []
    if not markets:
        return
    trade = lore.setdefault("trade", {})
    if field_status(trade, "resources") != "author":
        trade["resources"] = resource_views(markets, lore)
        trade["resource_evidence_version"] = VERSION
        set_field_status(trade, "resources", "modelled")
    lore["economic_evidence_version"] = VERSION
    # Update only generated prompts. Author answers and replacements remain
    # in their own override fields and are never regenerated here.
    if lore.get("generated_lore") == "none":
        return
    by_realm = {row.get("id"): row for row in lore.get("realms") or []}
    for question in lore.get("author_questions") or []:
        realm = by_realm.get(question.get("realm_id"))
        if not realm or question.get("id") != f"decision_{realm['id']}_exchange":
            continue
        if field_status(question, "question") == "author":
            continue
        resource = _at_capital(trade, realm)
        if resource is None:
            continue
        authored = field_status(trade, "resources") == "author"
        name = resource["name"]
        if authored:
            why = f"The author's resource choices list {name}."
        else:
            # Collected at the capital's market from its towns too; say which
            # the capital itself makes, so it is not read as the maker of all.
            scope = resource.get("scope") or {}
            own = [_label(good) for good in resource.get("seat_goods") or []]
            landed = len(scope.get("landed_from") or [])
            catch = (f" and the sea catch of {landed} coastal town{'' if landed == 1 else 's'} whose own "
                     f"market{' is' if landed == 1 else 's are'} inland" if landed else "")
            why = (f"The market model indicates potential for {name}, collected at {resource.get('location')}'s "
                   f"market from it and {scope.get('towns', 0)} town{'' if scope.get('towns') == 1 else 's'}{catch}; "
                   + (f"{resource.get('location')} itself makes {', '.join(own)}." if own
                      else f"{resource.get('location')} itself makes none of them."))
        question.update(
            question=f"What rules does {realm['name']} choose for the goods collected at {realm['capital']}?",
            why_now=f"{why} Production quantities, demand and actual shipments are not established by this list.",
            measured_evidence=[{"label": "Recorded capital", "value": realm["capital"], "source": "realm.capital"}],
            modelled_context=[{"label": "Authored goods" if authored else "Goods collected at its market", "value": name,
                               "source": f"trade.resources:{resource.get('id', '')}", "status": "author" if authored else "modelled"}],
        )
        set_field_status(question, "measured_evidence", "measured")
    from .lore import LoreForge
    refresh = [realm for realm in by_realm.values() if field_status(realm, "government_alternatives") != "author"]
    LoreForge._enrich_government_alternatives(refresh, trade)
    # The interpretation alternatives quote the same options; they were a
    # copy taken before the market goods were known, so they quoted stale
    # goods. Keep each one in step with its realm's refreshed options.
    for item in lore.get("interpretation_alternatives") or []:
        realm = by_realm.get(str(item.get("id") or "").removeprefix("interpret_"))
        if realm is not None and realm in refresh and field_status(item, "alternatives") != "author":
            item["alternatives"] = list(realm.get("government_alternatives") or [])


def _label(good):
    from .markets import label
    return label(good)


def _at_capital(trade, realm):
    candidates = [row for row in trade.get("resources") or [] if row.get("realm_id") == realm.get("id")]
    return next((row for row in candidates if row.get("location") == realm.get("capital")),
                candidates[0] if candidates else None)
