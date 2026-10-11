"""Shared market-derived resource views and bounded author prompts.

Potential is a model output, not observed production. The market is the single
source for its goods; writing views never invent another resource bundle.
"""
from __future__ import annotations

from .freshness import digest
from .lore_status import field_status, set_field_status

VERSION = 1


def resource_views(markets):
    resources = []
    for market in markets:
        goods = [{"id": good, "label": _label(good), "supply_index": value,
                  "status": "author" if good in market.get("added", []) else "modelled"}
                 for good, value in sorted((market.get("supply") or {}).items())]
        source = {"market_id": market["id"], "supply": market.get("supply") or {},
                  "inputs": (market.get("provenance") or {}).get("source_fingerprint"),
                  "added": market.get("added") or [], "removed": market.get("removed") or []}
        # The row carries the seat's name, but its goods are the whole
        # collection area's; say whose, so the seat is not read as the maker.
        towns = len(market.get("towns") or [])
        area = (f"{market['name']} and the {towns} {'town' if towns == 1 else 'towns'} that bring goods to its market"
                if towns else f"{market['name']} alone")
        resources.append({
            "id": f"resource_{market['id']}", "market_id": market["id"],
            "realm_id": market.get("realm_id"), "settlement_id": market.get("settlement"),
            "name": ", ".join(row["label"] for row in goods) or "No qualifying goods recorded",
            "category": "Local potential", "location": market["name"], "goods": goods,
            "use": f"Potential goods of {area}; output quantities and demand are not measured.",
            "evidence": {"version": VERSION, "method": "market_supply_view", "scope": market.get("provenance", {}).get("scope"),
                         "source_fingerprint": digest(source), "supply_units": "relative goods availability index"},
            "field_status": {"name": "mixed" if market.get("added") else "modelled", "location": "measured", "goods": "mixed" if market.get("added") else "modelled"},
        })
    return resources


def sync(lore):
    markets = lore.get("markets") or []
    if not markets:
        return
    trade = lore.setdefault("trade", {})
    if field_status(trade, "resources") != "author":
        trade["resources"] = resource_views(markets)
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
        basis = "The author's resource choices list" if authored else "The local market model indicates potential for"
        question.update(
            question=f"What rules does {realm['name']} choose for the goods collected at {realm['capital']}?",
            why_now=f"{basis} {name}. Production quantities, demand and actual shipments are not established by this list.",
            measured_evidence=[{"label": "Recorded capital", "value": realm["capital"], "source": "realm.capital"}],
            modelled_context=[{"label": "Authored goods" if authored else "Local goods potential", "value": name,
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
