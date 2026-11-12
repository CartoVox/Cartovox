"""Coinage per realm and a price list per market: an authoring scale, not an economy.

The markets model prices every good as a relative index (grain at the gate
where it grew is 1) carried along recorded routes (world/markets.py). A game
master wants coins. This module gives each realm three or four coins struck
from the metals its own markets work (gold where it works gold, silver where
silver, copper or bronze, iron or tin for the smallest), and from bought-in
silver and copper where it works none; each coin is named in the realm's
tongue (world/name_forge.py) with its meaning, and the ratios between them
are the realm's own, the same every time.

A market's price list turns the index into those coins: a cartload of each
good it sells, against a cartload of grain where it grew, with the word the
model gives it (cheap to rare) and where it comes from. Common costs a
traveller meets -- a meal, ale, a bed, stabling, a horse, a day's hire,
passage by ship from a port -- are rules of thumb tied to the price of grain
at that market. Both are labelled as an authoring scale. Nothing is saved;
an author's written currency (the markets editor's) is shown beside it.
"""
from __future__ import annotations

import os
import random
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from .ui_text import Text

#: Metals a realm can strike, best first, with the coin's place in the purse.
COIN_METALS: Tuple[Tuple[str, Tuple[str, ...], str], ...] = (
    ("gold", ("gold", "bullion"), "high"),
    ("silver", ("silver", "bullion"), "middle"),
    ("copper", ("copper",), "low"),
    ("bronze", ("bronze",), "low"),
    ("iron", ("iron", "steel"), "low"),
    ("tin", ("tin",), "low"),
)
#: How many of the coin below one coin is worth, chosen per realm.
RATIOS = {"gold": (10, 12, 20, 24), "silver": (10, 12, 16, 20), "low": (2, 4)}
#: A cartload of grain where it grew, in the smallest coin, chosen per realm.
GRAIN_CART = (160, 200, 240)
#: Retail costs as a share of a grain cartload at this market (index x cart),
#: and the good whose own price stands in where the market sells it.
COSTS: Tuple[Tuple[str, str, float, Optional[str]], ...] = (
    ("meal", "a hot meal at an inn", 1 / 120, None),
    ("ale", "a jug of ale", 1 / 300, "beer"),
    ("wine", "a jug of wine", 1 / 200, "wine"),
    ("bed", "a bed in the common room", 1 / 60, None),
    ("room", "a private room for the night", 1 / 20, None),
    ("stabling", "stabling and feed for a horse", 1 / 60, None),
    ("wage", "a labourer's day wage", 1 / 40, None),
    ("horse", "a riding horse", 0.4, "horses"),
)
#: Passage by ship, per hundred road-equivalent kilometres, as a share of a cartload of grain.
PASSAGE_PER_100KM = 1 / 30

# Said in the reader's language in the price list (world/ui_text.py).
CAVEAT = Text("An authoring scale: coins struck from the realm's own metals and prices read from the markets "
              "model's relative index, not a modelled money supply or economy.")


def _read(world_dir: str, name: str) -> Dict[str, Any]:
    from .manifest import read_json
    return read_json(os.path.join(world_dir, name), {}) or {}


def _markets_of(lore: Mapping[str, Any], realm_id: str) -> List[Mapping[str, Any]]:
    return [row for row in lore.get("markets") or [] if isinstance(row, Mapping)
            and str(row.get("realm_id")) == str(realm_id)]


def _worked(markets: Sequence[Mapping[str, Any]]) -> set:
    goods = set()
    for market in markets:
        goods.update(good for good, amount in (market.get("supply") or {}).items() if amount)
    return goods


def _cheap_here(markets: Sequence[Mapping[str, Any]], good: str) -> bool:
    return any(((market.get("prices") or {}).get(good) or {}).get("word") in ("cheap", "fair") for market in markets)


def coinage(world_dir: str, realm_id: str, *, summary: Optional[Mapping[str, Any]] = None,
            lore: Optional[Mapping[str, Any]] = None, seed: Optional[int] = None) -> Dict[str, Any]:
    """A realm's coins, highest first, each worth so many of the smallest."""
    from .name_forge import forge, realm_tongues
    summary = summary if summary is not None else _read(world_dir, "world_summary.json")
    lore = lore if lore is not None else _read(world_dir, "world_lore.json")
    realm = next((row for row in lore.get("realms") or [] if isinstance(row, Mapping)
                  and str(row.get("id")) == str(realm_id)), None)
    if realm is None:
        raise LookupError(f"This world has no realm {realm_id!r}")
    if seed is None:
        seed = int(_read(world_dir, "world_config.json").get("seed") or summary.get("seed") or 0)
    rng = random.Random(f"{seed}:{realm_id}:coinage")
    markets = _markets_of(lore, realm_id)
    worked = _worked(markets)
    chosen: List[Dict[str, Any]] = []
    for metal, goods, rank in COIN_METALS:
        if worked & set(goods) and not any(row["rank"] == rank for row in chosen):
            chosen.append({"metal": metal, "rank": rank, "bought": False})
    # A realm that works no silver or copper buys them in to strike its purse.
    for metal, rank in (("silver", "middle"), ("copper", "low")):
        if not any(row["rank"] == rank for row in chosen):
            chosen.append({"metal": metal, "rank": rank, "bought": True,
                           "dear": not _cheap_here(markets, metal)})
    order = {"high": 0, "middle": 1, "low": 2}
    chosen.sort(key=lambda row: order[row["rank"]])
    # A large purse splits its smallest coin, for the change a market needs.
    people = float(((summary.get("population_reference") or {}).get("realms") or {}).get(str(realm_id)) or 0.0)
    if people >= 5_000_000 or len(chosen) < 3:
        low = chosen[-1]
        chosen.append({"metal": low["metal"], "rank": "fraction", "bought": low["bought"]})
    tongue = next((row["tongue"] for row in realm_tongues(world_dir, summary, lore) if row["id"] == str(realm_id)), "")
    names = []
    if tongue:
        # A coin's name is said across a counter many times a day: short.
        names = forge(world_dir, tongue=tongue, kind="coin", count=len(chosen), salt=f"coins:{realm_id}",
                      max_letters=8, summary=summary, lore=lore)["names"]
    worth = 1
    for row in reversed(chosen):
        row["worth"] = worth
        ratios = (RATIOS["low"] if row["rank"] == "fraction" else RATIOS["silver"] if row["rank"] == "low"
                  else RATIOS["gold"] if row["rank"] == "middle" else (1,))
        worth *= rng.choice(ratios)
    for index, row in enumerate(chosen):
        name = names[index] if index < len(names) else None
        row["name"] = name["name"] if name else f"{row['metal']} piece"
        row["say"] = (name or {}).get("say") or ""
        row["meaning"] = (name or {}).get("meaning") or ""
        row["describe"] = _describe(row)
    small = chosen[-1]
    for row in chosen:
        row["in_smallest"] = row["worth"]
        below = next((other for other in chosen[chosen.index(row) + 1:]), None)
        row["of_next"] = row["worth"] // below["worth"] if below else None
    return {"schema_version": 1, "realm": {"id": str(realm_id), "name": realm.get("name") or realm_id},
            "tongue": tongue, "coins": chosen, "smallest": small["name"],
            "grain_cart": rng.choice(GRAIN_CART), "author_currency": _author_currency(world_dir, lore),
            "caveat": CAVEAT}


def _describe(row: Mapping[str, Any]) -> str:
    metal = Text(row["metal"])
    if row["rank"] == "fraction":
        return Text("a clipped half or quarter of the {metal} coin, for change", metal=metal)
    if row.get("bought"):
        return (Text("{metal} bought in from other realms, and dear", metal=metal) if row.get("dear")
                else Text("{metal} bought in from other realms", metal=metal))
    return Text("{metal} from the realm's own workings", metal=metal)


def _author_currency(world_dir: str, lore: Mapping[str, Any]) -> Dict[str, Any]:
    """What the author has written about money: the trade record's currency
    and the markets editor's world currency, when either is set."""
    from .lore_status import lore_value
    out: Dict[str, Any] = {}
    written = lore_value(lore.get("trade") or {}, "currency_system")
    if written:
        out["currency_system"] = written
    try:
        from .lore_override import get_lore_overrides
        currency = ((get_lore_overrides(world_dir) or {}).get("markets") or {}).get("currency") or {}
    except (OSError, ValueError):
        currency = {}
    if currency.get("name"):
        out["world_currency"] = {"name": currency["name"], "per_index": currency.get("per_index")}
    return out


def in_coins(amount: float, coins: Sequence[Mapping[str, Any]], parts: int = 2) -> str:
    """An amount in the smallest coin, said in the largest coins that make
    it up (at most ``parts`` of them; what is left below them is dropped)."""
    total = max(0, int(round(float(amount))))
    if total <= 0:
        return f"less than one {coins[-1]['name']}"
    said: List[str] = []
    for coin in coins:
        if len(said) >= parts:
            break
        count = total // int(coin["worth"])
        if count:
            said.append(f"{count} {coin['name']}")
            total -= count * int(coin["worth"])
    return ", ".join(said)


def _scale(coins: Sequence[Mapping[str, Any]]) -> int:
    """How many of the smallest coin the list's whole coins count in."""
    low = next((coin for coin in coins if coin["rank"] == "low"), coins[-1])
    return int(low["worth"])


def price_list(world_dir: str, market_id: str) -> Dict[str, Any]:
    """Everything a market sells, in its realm's coins, and what a traveller pays."""
    from .markets import CATEGORY_LABELS, GOODS, good_word, label, unit_of
    summary = _read(world_dir, "world_summary.json")
    lore = _read(world_dir, "world_lore.json")
    market = next((row for row in lore.get("markets") or [] if isinstance(row, Mapping)
                   and str(row.get("id")) == str(market_id)), None)
    if market is None:
        raise LookupError(f"This world has no market {market_id!r}")
    purse = coinage(world_dir, str(market.get("realm_id")), summary=summary, lore=lore)
    coins = purse["coins"]
    # A cartload of grain where it grew, in whole low coins (the smallest
    # whole coin; a fraction is change below it).
    cart = purse["grain_cart"] * _scale(coins)
    prices = market.get("prices") or {}
    goods = []
    for good, price in sorted(prices.items(), key=lambda item: (
            list(CATEGORY_LABELS).index(GOODS.get(item[0], ("", "luxuries"))[1])
            if GOODS.get(item[0], ("", ""))[1] in CATEGORY_LABELS else 99, label(item[0]))):
        if not isinstance(price, Mapping) or price.get("price") is None:
            continue
        amount = float(price["price"]) * cart
        goods.append({"id": good, "label": good_word(good), "category": GOODS.get(good, ("", ""))[1],
                      "index": price["price"], "word": price.get("word") or "", "amount": round(amount),
                      "price": in_coins(amount, coins), "from": price.get("from_name") or "",
                      "distance_km": price.get("distance_km"),
                      # A good of the author's own is sold by its own unit.
                      **({"unit": unit_of(good)} if unit_of(good) else {})})
    grain = float((prices.get("grain") or {}).get("price") or 1.0)
    costs = []
    for key, what, share, good in COSTS:
        own = (prices.get(good) or {}).get("price") if good else None
        if good and own is None:
            continue
        index = float(own) if own is not None else grain
        amount = index * cart * share
        costs.append({"id": key, "what": Text(what), "amount": round(amount), "price": in_coins(amount, coins)})
    if market.get("port"):
        ports = {str(row.get("settlement")): row for row in lore.get("markets") or []
                 if isinstance(row, Mapping) and row.get("port")}
        for seat, way in sorted((market.get("market_connections") or {}).items(),
                                key=lambda item: float((item[1] or {}).get("cost_km") or 0.0)):
            other = ports.get(str(seat))
            if not other or other is market or not isinstance(way, Mapping) or not way.get("cost_km"):
                continue
            amount = grain * cart * PASSAGE_PER_100KM * float(way["cost_km"]) / 100.0
            costs.append({"id": f"passage:{seat}", "what": Text("passage by ship to {place}", place=other.get("name")),
                          "amount": round(amount), "price": in_coins(amount, coins),
                          "distance_km": way.get("distance_km")})
    return {"schema_version": 1, "market": {"id": market.get("id"), "name": market.get("name"),
                                            "tier": market.get("tier"), "port": bool(market.get("port"))},
            "coinage": purse, "goods": goods, "costs": costs,
            "basis": Text("A cartload of grain where it grew is {price}; every good is priced by the cartload "
                          "at this market, carried along its recorded routes.", price=in_coins(cart, coins)),
            "caveat": CAVEAT}


def price_list_markdown(sheet: Mapping[str, Any]) -> str:
    """The price list as Markdown, ready to print or paste into notes."""
    purse = sheet["coinage"]
    lines = [f"# {sheet['market']['name']} — prices", "",
             f"*Coins of {purse['realm']['name']}*", ""]
    for coin in purse["coins"]:
        worth = f"{coin['of_next']} to the next" if coin.get("of_next") else "the smallest"
        meaning = f", “{coin['meaning']}”" if coin.get("meaning") else ""
        lines.append(f"- **{coin['name']}** ({coin['describe']}{meaning}) — {worth}")
    lines += ["", sheet["basis"], "", "## Goods, by the cartload", "", "| Good | Price | Here | From |",
              "|---|---|---|---|"]
    for row in sheet["goods"]:
        good = f"{row['label']} (per {row['unit']})" if row.get("unit") else row["label"]
        lines.append(f"| {good} | {row['price']} | {row['word']} | {row['from']} |")
    lines += ["", "## A traveller pays", ""]
    lines += [f"- {row['what']}: {row['price']}" for row in sheet["costs"]]
    lines += ["", f"_{sheet['caveat']}_", ""]
    return "\n".join(lines)


def price_list_csv(sheet: Mapping[str, Any]) -> str:
    import csv
    import io
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["kind", "item", "price", f"in {sheet['coinage']['smallest']}", "word", "from"])
    for row in sheet["goods"]:
        writer.writerow(["good", row["label"], row["price"], row["amount"], row["word"], row["from"]])
    for row in sheet["costs"]:
        writer.writerow(["cost", row["what"], row["price"], row["amount"], "", ""])
    return out.getvalue()
