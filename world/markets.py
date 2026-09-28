"""Goods and markets: what each place makes, where it is sold, and what it costs.

A world does not simulate an economy, so this is a reckoning from what it
does know. Each settlement makes the goods of its ground -- its biome, the way
its people live (a river valley grows grain and flax, a steppe margin breeds
horses), the rock beneath it where the prospect is good, and fish where it
has a harbour. Capitals and regional centres are markets, and every town
brings its goods to the nearest market of its own realm. A market sells what
its towns make; everything else it must bring in, and the further away the
nearest market that sells a good, the dearer it is (half as far by sea when
both are ports). A market buys the dearest goods it can reach.

An author's changes are lore overrides (``markets``: by market id, goods
``added`` to or ``removed`` from what it sells, what it is ``famous_for``,
and ``notes``). Because prices are reckoned from every market's goods when
the lore is applied, a good an author adds to one market is cheaper at its
neighbours too.
"""
from __future__ import annotations

import math
from typing import Any, Dict, Iterable, List, Mapping, Optional

#: id -> (label, category, value: a relative price where it is made)
GOODS: Dict[str, tuple] = {
    "grain": ("grain", "staples", 1.0),
    "rice": ("rice", "staples", 1.1),
    "fish": ("salt fish", "staples", 1.2),
    "fruit": ("orchard fruit", "staples", 1.5),
    "dates": ("dates", "staples", 1.8),
    "livestock": ("livestock", "pastoral", 2.0),
    "wool": ("wool", "pastoral", 2.0),
    "hides": ("hides and leather", "pastoral", 2.2),
    "dairy": ("cheese and preserved dairy", "pastoral", 1.6),
    "horses": ("horses", "pastoral", 4.5),
    "timber": ("timber", "materials", 1.5),
    "hardwoods": ("hardwoods", "materials", 3.5),
    "charcoal": ("charcoal", "materials", 1.4),
    "resin": ("resin and pitch pine", "materials", 2.0),
    "reeds": ("reeds and thatch", "materials", 0.8),
    "peat": ("cut peat for fuel", "materials", 0.9),
    "stone": ("building stone", "materials", 1.6),
    "flax": ("flax and linen", "crafts", 2.6),
    "iron": ("iron and worked tools", "metals", 3.5),
    "copper": ("copper and bronze", "metals", 3.8),
    "bullion": ("silver and gold", "metals", 9.0),
    "salt": ("salt", "minerals", 2.2),
    "coal": ("coal and coke", "minerals", 2.0),
    "pitch": ("pitch and lamp oil", "minerals", 2.6),
    "sulphur": ("sulphur", "minerals", 3.0),
    "rare_minerals": ("rare minerals and glass flux", "minerals", 6.0),
    "wine": ("wine", "luxuries", 4.0),
    "oil": ("olive oil", "luxuries", 3.2),
    "spices": ("spices", "luxuries", 7.0),
    "dyes": ("dyestuffs", "luxuries", 5.0),
    "furs": ("furs", "luxuries", 5.5),
    "herbs": ("herbs and simples", "luxuries", 3.0),
    "incense": ("incense and gums", "luxuries", 6.5),
    "shells": ("shell goods and pearls", "luxuries", 5.0),
}

_BIOME = {
    "Temperate broadleaf forest": ("timber", "charcoal", "herbs"),
    "Temperate rainforest": ("timber", "resin"),
    "Temperate grassland": ("grain", "wool", "livestock"),
    "Mediterranean woodland": ("wine", "oil", "fruit"),
    "Tropical savanna": ("hides", "livestock", "grain"),
    "Tropical rainforest": ("hardwoods", "dyes", "spices"),
    "Monsoon forest": ("rice", "hardwoods", "spices"),
    "Boreal forest": ("furs", "resin", "timber"),
    "Cold steppe": ("horses", "wool", "hides"),
    "Subtropical desert": ("dates", "incense"),
    "Semi-arid scrub": ("livestock", "hides"),
    "Cold desert": ("wool",),
    "Tundra": ("furs",),
    "Polar desert": ("furs",),
    "Alpine zone": ("stone", "wool", "herbs"),
    "Marsh": ("reeds", "fish", "rice"),
    "Mangrove coast": ("fish", "dyes", "timber"),
    # Bog iron is the limonite that settles out of bog water, the iron
    # Scandinavia and Russia smelted for a thousand years.
    "Bog and fen": ("peat", "iron", "furs"),
    "Swamp forest": ("timber", "fish", "hides"),
    "Salt marsh": ("salt", "livestock", "fish"),
}
_WAY_OF_LIFE = {
    "river-valley irrigation": ("grain", "flax"),
    "rain-fed agrarian heartland": ("grain", "fruit", "livestock"),
    "maritime / archipelagic": ("fish", "salt", "shells"),
    "steppe margin / pastoral": ("horses", "wool", "hides", "dairy"),
    "highland basin": ("iron", "stone", "wool"),
    "monsoon delta": ("rice", "reeds", "dyes", "fish"),
}
_ROCK = {
    "Hydrocarbon basin": ("pitch",), "Coal-bearing basin": ("coal",), "Iron province": ("iron",),
    "Banded iron formation": ("iron",), "Copper and base-metal belt": ("copper",),
    "Precious-metal province": ("bullion",), "Salt and evaporite basin": ("salt",),
    "Strategic-mineral province": ("rare_minerals",), "Geothermal province": ("sulphur",),
}
PROSPECT = 0.3             # the prospectivity at which a rock is worked
TIER_WEIGHT = (3, 2, 1)    # a capital, a regional centre and a town bring this much
SEA = 0.5                  # a sea passage between two ports counts half its length
REACH_KM = 5000.0          # beyond this a good is not known here at all
PRICE_WORDS = ((0.0, "cheap"), (600.0, "fair"), (1800.0, "dear"), (3200.0, "rare"))
MAX_LIST = 8
NOTES_LIMIT = 2000
FAMOUS_LIMIT = 200


def label(good: str) -> str:
    return GOODS[good][0] if good in GOODS else str(good)


def made_at(place: Mapping[str, Any]) -> List[str]:
    """The goods one settlement's ground and people make."""
    goods: List[str] = []
    for good in (_BIOME.get(str(place.get("biome") or ""), ())
                 + _WAY_OF_LIFE.get(str(place.get("kind") or ""), ())
                 + (("fish",) if place.get("port") else ())):
        if good not in goods:
            goods.append(good)
    try:
        prospect = float(place.get("resource_prospectivity") or 0.0)
        rock = int(place.get("primary_resource_id") or 0)
    except (TypeError, ValueError):
        prospect, rock = 0.0, 0
    if prospect >= PROSPECT:
        from .resources import RESOURCE_NAMES
        for good in _ROCK.get(RESOURCE_NAMES[rock] if 0 <= rock < len(RESOURCE_NAMES) else "", ()):
            if good not in goods:
                goods.append(good)
    return goods


def _km(a: Mapping[str, float], b: Mapping[str, float], radius_km: float = 6100.0) -> float:
    la1, la2 = math.radians(a["lat"]), math.radians(b["lat"])
    cos = (math.sin(la1) * math.sin(la2)
           + math.cos(la1) * math.cos(la2) * math.cos(math.radians(b["lon"] - a["lon"])))
    return radius_km * math.acos(max(-1.0, min(1.0, cos)))


# ---------------------------------------------------------------------------
# Markets and what they hold
# ---------------------------------------------------------------------------

def generated(lore: Mapping[str, Any], summary: Mapping[str, Any], realm_settlements: Mapping[str, List[str]],
              names: Optional[Mapping[str, Any]] = None, radius_km: float = 6100.0) -> List[Dict[str, Any]]:
    """Every market: where it is, the towns that trade there, and what they make.

    Prices are left to ``apply``, which reckons them from every market's
    goods once the author's changes are in.
    """
    from .provinces import settlements as all_settlements
    rows = {f"{prefix}{index}": row for prefix, key in (("C", "cradles"), ("s", "secondary_centres"), ("t", "towns"))
            for index, row in enumerate(summary.get(key) or [], 1) if isinstance(row, Mapping)}
    places = {row["id"]: {**row, "port": bool((rows.get(row["id"]) or {}).get("port"))}
              for row in all_settlements(summary, names)}
    realm_of = {key: str(realm_id) for realm_id, ids in (realm_settlements or {}).items() for key in ids}
    markets = [place for place in places.values() if place["tier"] < 2]
    if not markets:
        return []
    catchment: Dict[str, List[str]] = {place["id"]: [place["id"]] for place in markets}
    for place in places.values():
        if place["tier"] < 2:
            continue
        own = [market for market in markets if realm_of.get(market["id"]) == realm_of.get(place["id"])
               and realm_of.get(place["id"])]
        nearest = min(own or markets, key=lambda market: (_km(place, market, radius_km), market["id"]))
        catchment[nearest["id"]].append(place["id"])
    out = []
    for market in sorted(markets, key=lambda row: (row["tier"], row["id"])):
        supply: Dict[str, int] = {}
        for key in catchment[market["id"]]:
            for good in made_at(rows.get(key) or {}):
                supply[good] = supply.get(good, 0) + TIER_WEIGHT[places[key]["tier"]]
        out.append({"id": f"market_{market['id']}", "settlement": market["id"], "name": market["name"],
                    "radius_km": float(radius_km),
                    "realm_id": realm_of.get(market["id"], ""), "tier": "great market" if market["tier"] == 0 else "market",
                    "lat": round(market["lat"], 4), "lon": round(market["lon"], 4), "port": market["port"],
                    "towns": [key for key in catchment[market["id"]] if key != market["id"]],
                    "supply": dict(sorted(supply.items(), key=lambda item: (-item[1], item[0])))})
    return out


def _price_word(distance: Optional[float]) -> str:
    if distance is None:
        return "unknown"
    word = PRICE_WORDS[0][1]
    for limit, name in PRICE_WORDS:
        if distance >= limit:
            word = name
    return word


def reckon(rows: List[Dict[str, Any]], radius_km: float = 6100.0) -> None:
    """Every market's prices, and what it sells and buys, from all markets' goods."""
    makers: Dict[str, List[Dict[str, Any]]] = {}
    for row in rows:
        for good in row.get("supply") or {}:
            makers.setdefault(good, []).append(row)
    for row in rows:
        prices: Dict[str, Dict[str, Any]] = {}
        for good, sources in makers.items():
            best, source = None, None
            for other in sources:
                if other is row:
                    best, source = 0.0, other
                    break
                distance = _km(row, other, radius_km) * (SEA if row.get("port") and other.get("port") else 1.0)
                if distance <= REACH_KM and (best is None or distance < best):
                    best, source = distance, other
            if best is None:
                continue
            value = GOODS.get(good, ("", "", 3.0))[2]
            prices[good] = {"price": round(value * (0.7 if best == 0 else 1.0 + best / 1500.0), 2),
                            "word": _price_word(best), "from": source["id"], "from_name": source["name"],
                            "distance_km": int(round(best))}
        row["prices"] = dict(sorted(prices.items()))
        supply = row.get("supply") or {}
        row["sells"] = [{"good": good, "label": label(good), "supply": count}
                        for good, count in sorted(supply.items(), key=lambda item: (-item[1], -GOODS.get(item[0], ("", "", 0))[2], item[0]))][:MAX_LIST]
        wanted = sorted((good for good in prices if good not in supply and prices[good]["word"] in ("dear", "rare")),
                        key=lambda good: (-prices[good]["price"], good))
        row["buys"] = [{"good": good, "label": label(good), "word": prices[good]["word"],
                        "from": prices[good]["from"], "from_name": prices[good]["from_name"],
                        "distance_km": prices[good]["distance_km"]} for good in wanted[:MAX_LIST]]
        valued = sorted(supply, key=lambda good: (-GOODS.get(good, ("", "", 0))[2], -supply[good], good))
        row["generated_famous_for"] = label(valued[0]) if valued else ""


# ---------------------------------------------------------------------------
# The author's part
# ---------------------------------------------------------------------------

def clean_overrides(value: Any) -> Dict[str, Any]:
    value = value if isinstance(value, Mapping) else {}
    edits: Dict[str, Dict[str, Any]] = {}
    for key, edit in list((value.get("edits") or {}).items())[:2000]:
        if not isinstance(edit, Mapping):
            continue
        row = {
            "added": sorted({str(good) for good in edit.get("added") or [] if str(good) in GOODS}),
            "removed": sorted({str(good) for good in edit.get("removed") or [] if str(good) in GOODS}),
            "famous_for": " ".join(str(edit.get("famous_for") or "").split())[:FAMOUS_LIMIT],
            "notes": str(edit.get("notes") or "").strip()[:NOTES_LIMIT],
        }
        row = {field: item for field, item in row.items() if item}
        if row:
            edits[str(key)] = row
    return {"edits": edits}


def apply(lore: Dict[str, Any], overrides: Any, names: Optional[Mapping[str, Any]] = None) -> List[Dict[str, Any]]:
    """The markets with the author's goods in, then every price reckoned again."""
    edits = clean_overrides(overrides)["edits"]
    cities = (names or {}).get("cities") or {}
    rows = [row for row in lore.get("markets") or [] if isinstance(row, dict) and row.get("id")]
    radius_km = float((rows[0].get("radius_km") if rows else None) or 6100.0)
    for row in rows:
        edit = edits.get(row["id"]) or {}
        supply = {good: count for good, count in (row.get("generated_supply") or row.get("supply") or {}).items()}
        row["generated_supply"] = dict(supply)
        for good in edit.get("removed") or []:
            supply.pop(good, None)
        for good in edit.get("added") or []:
            supply[good] = max(supply.get(good, 0), 1)
        row["supply"] = supply
        row["added"] = list(edit.get("added") or [])
        row["removed"] = list(edit.get("removed") or [])
        row["name"] = str(cities.get(row.get("settlement")) or row.get("name") or row.get("settlement"))
        row["notes"] = edit.get("notes") or ""
        row["authored"] = bool(edit)
        row["_famous"] = edit.get("famous_for") or ""
    reckon(rows, radius_km)
    for row in rows:
        row["famous_for"] = row.pop("_famous") or row.get("generated_famous_for") or ""
    lore["markets"] = rows
    return rows


def market_of(lore: Mapping[str, Any], settlement_id: str) -> Optional[Mapping[str, Any]]:
    """The market a settlement trades at (its own, if it is one)."""
    for row in lore.get("markets") or []:
        if isinstance(row, Mapping) and (row.get("settlement") == settlement_id
                                         or settlement_id in (row.get("towns") or [])):
            return row
    return None


def realm_trade(lore: Mapping[str, Any], realm_id: str) -> Dict[str, List[str]]:
    """What a realm's markets sell that is dear elsewhere, and what they all must buy."""
    mine = [row for row in lore.get("markets") or [] if isinstance(row, Mapping) and row.get("realm_id") == realm_id]
    others = [row for row in lore.get("markets") or [] if isinstance(row, Mapping) and row.get("realm_id") != realm_id]
    made = {good for row in mine for good in row.get("supply") or {}}
    exports = sorted((good for good in made
                      if any((row.get("prices") or {}).get(good, {}).get("word") in ("dear", "rare", None)
                             and good not in (row.get("supply") or {}) for row in others)),
                     key=lambda good: (-GOODS.get(good, ("", "", 0))[2], good))
    imports = sorted({item["good"] for row in mine for item in row.get("buys") or []} - made,
                     key=lambda good: (-GOODS.get(good, ("", "", 0))[2], good))
    return {"exports": [label(good) for good in exports[:MAX_LIST]],
            "imports": [label(good) for good in imports[:MAX_LIST]]}


def options() -> List[Dict[str, str]]:
    return [{"id": key, "label": value[0], "category": value[1]} for key, value in GOODS.items()]
