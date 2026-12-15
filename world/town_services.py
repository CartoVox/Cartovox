"""A town's services and its notable townsfolk: an authoring sheet, not a census.

What a settlement has is read from what the world already says about it: its
reference residents (world/satellite_overlays.town_residents: a city plan's
people, the author's lore, or its tier's design figure scaled by how well it
was placed), whether it is a realm's seat or a market's, whether it is a
port, and the goods its ground and market credit to it (world/markets.py).
From those, plain rules of thumb give it inns, smiths, shrines and temples,
guilds for the goods it makes, a watch or a garrison and its market; each
count says the rule it came from, so an author can overrule it knowingly.

The inns and smithies are named in the town's own tongue by the name forge
(world/name_forge.py), and its notable people -- the innkeeper, the smith,
the priest, a guildmaster, the watch captain, a merchant -- are each given a
name, a family, a trade, the realm's faith and one trait. ``roll`` draws a
further six ordinary townsfolk; every roll is the same for the same world.
An author can keep the sheet on the settlement or make a person a character page.
"""
from __future__ import annotations

import math
import os
import random
from typing import Any, Dict, List, Mapping, Optional, Tuple

from .ui_text import Figure, Text

#: Size words by reference residents, smallest first.
SIZES = ((100, "hamlet"), (1000, "village"), (5000, "small town"), (15000, "town"),
         (50000, "city"), (math.inf, "great city"))

#: People per establishment, as rules of thumb for a pre-industrial town.
PEOPLE_PER_INN = 900
PEOPLE_PER_SMITH = 1500
PEOPLE_PER_SHRINE = 600
PEOPLE_PER_TEMPLE = 6000
PEOPLE_PER_HEALER = 2000
GUILD_FROM = 3000      # a town smaller than this has trades, not guilds
MAX_GUILDS = 8
TOWNSFOLK = 6

#: What the people who make each good are called, and their guild.
TRADES: Dict[str, Tuple[str, str]] = {
    "grain": ("miller", "Millers"), "rice": ("rice farmer", "Rice Growers"),
    "fruit": ("orchard keeper", "Orchardmen"), "dates": ("date grower", "Date Growers"),
    "dairy": ("cheesemaker", "Cheesemakers"), "livestock": ("drover", "Drovers"),
    "salt": ("salter", "Salters"), "honey": ("beekeeper", "Beekeepers"), "oil": ("oil presser", "Oil Pressers"),
    "beer": ("brewer", "Brewers"), "cider": ("cider presser", "Cider Pressers"),
    "rice_wine": ("rice-wine brewer", "Rice-wine Brewers"), "mead": ("mead maker", "Mead Makers"),
    "wine": ("vintner", "Vintners"), "spirits": ("distiller", "Distillers"), "tea": ("tea grower", "Tea Growers"),
    "coffee": ("coffee grower", "Coffee Growers"), "cacao": ("cacao grower", "Cacao Growers"),
    "wool": ("weaver", "Weavers"), "flax": ("flax dresser", "Flax Dressers"),
    "hemp_rope": ("ropemaker", "Ropemakers"), "cotton": ("spinner", "Spinners"),
    "linen": ("linen weaver", "Linen Weavers"), "textiles": ("clothier", "Clothiers"),
    "dyed_cloth": ("dyer", "Dyers"), "silk": ("silk weaver", "Silk Weavers"),
    "herbs": ("herbalist", "Herbalists"), "sugar": ("sugar boiler", "Sugar Boilers"),
    "reeds": ("thatcher", "Thatchers"), "peat": ("peat cutter", "Peat Cutters"),
    "charcoal": ("collier", "Colliers"), "timber": ("woodcutter", "Woodcutters"),
    "stone": ("mason", "Masons"), "resin": ("pitch boiler", "Pitch Boilers"), "coal": ("miner", "Miners"),
    "lumber": ("sawyer", "Sawyers"), "hides": ("tanner", "Tanners"), "pitch": ("pitch boiler", "Pitch Boilers"),
    "hardwoods": ("joiner", "Joiners"), "marble": ("marble cutter", "Marble Cutters"),
    "dressed_marble": ("sculptor", "Sculptors"), "paper": ("papermaker", "Papermakers"),
    "dyes": ("dyer", "Dyers"), "lime": ("lime burner", "Lime Burners"),
    "lead": ("miner", "Miners"), "zinc": ("miner", "Miners"), "iron": ("ironmonger", "Ironmongers"),
    "copper": ("coppersmith", "Coppersmiths"), "tin": ("tinsmith", "Tinsmiths"), "bronze": ("bronzesmith", "Bronzesmiths"),
    "steel": ("bladesmith", "Bladesmiths"), "mercury": ("quicksilver refiner", "Refiners"),
    "silver": ("silversmith", "Silversmiths"), "bullion": ("goldsmith", "Goldsmiths"), "gold": ("goldsmith", "Goldsmiths"),
    "fish": ("fisher", "Fishers"), "shells": ("shell carver", "Shell Carvers"), "whale_oil": ("whaler", "Whalers"),
    "coral": ("coral diver", "Coral Divers"), "purple_dye": ("purple dyer", "Purple Dyers"),
    "pearls": ("pearl diver", "Pearl Divers"), "horses": ("horse breeder", "Horse Breeders"),
    "tobacco": ("tobacco grower", "Tobacco Growers"), "furs": ("furrier", "Furriers"),
    "incense": ("incense maker", "Incense Makers"), "ivory": ("ivory carver", "Ivory Carvers"),
}
GEM_TRADE = ("gem cutter", "Gem Cutters")
METALWORK = frozenset({"iron", "copper", "tin", "bronze", "steel", "lead", "zinc"})

#: One trait each notable person is given, so a reader meets a person, not a job.
TRAITS = ("generous to a fault", "suspicious of strangers", "a gossip", "deeply devout", "quietly in debt",
          "ambitious for their children", "newly widowed", "proud of the family name", "a fine singer",
          "short-tempered", "owed a favour by the ruler's household", "secretly literate in a foreign tongue",
          "hoarding coin against a bad year", "always seen with a hound", "an old soldier", "new to the town",
          "feuding with a neighbour", "the best storyteller for miles", "afraid of the water", "a keen gambler",
          "courting someone above their station", "a collector of maps", "honest to the point of rudeness",
          "keeping a lodger no one has seen")

ROLES = (("innkeeper", "inns"), ("smith", "smiths"), ("priest", "temples"), ("guildmaster", "guilds"),
         ("captain of the watch", "watch"), ("merchant", "market"))


def size_word(people: float) -> str:
    # Said in the reader's language on the sheet (world/ui_text.py).
    return Text(next(word for limit, word in SIZES if people < limit))


def _count(people: float, per: float, least: int = 0) -> int:
    return max(least, int(round(people / per)))


def _read(world_dir: str, name: str) -> Dict[str, Any]:
    from .manifest import read_json
    return read_json(os.path.join(world_dir, name), {}) or {}


def _settlement(world_dir: str, place_id: str):
    """The settlement's row and its reference residents, with where the number came from."""
    from .provinces import capitals
    from .satellite_overlays import town_residents
    from .settlement_context import settlement_records
    summary, rows = settlement_records(world_dir)
    row = next((item for item in rows if str(item.get("id")) == place_id), None)
    if row is None:
        raise LookupError(f"This world has no settlement {place_id!r}")
    lore = _read(world_dir, "world_lore.json")
    try:
        seats = capitals(lore, summary)
    except (KeyError, TypeError, ValueError):
        seats = {}
    people, source = town_residents(world_dir, [row], set(seats))[0]
    return summary, lore, row, float(people), source, seats


def _realm_of(lore: Mapping[str, Any], place_id: str) -> Optional[Mapping[str, Any]]:
    for realm_id, members in (lore.get("realm_settlements") or {}).items():
        if any(str(member.get("id")) == place_id for member in members or [] if isinstance(member, Mapping)):
            return next((realm for realm in lore.get("realms") or []
                         if isinstance(realm, Mapping) and str(realm.get("id")) == str(realm_id)), None)
    return None


def faith_of(lore: Mapping[str, Any], realm: Optional[Mapping[str, Any]]) -> Dict[str, Any]:
    """The realm's faith: its name when the author has written one, and
    whether it is still only the world's question."""
    name = str((realm or {}).get("name") or "")
    religions = [row for row in lore.get("religions") or [] if isinstance(row, Mapping)]
    # A faith the realm is listed as following comes before the generated
    # question named after the realm, so a faith the author gave it wins.
    followed = [row for row in religions if name and name in (row.get("followers") or [])]
    named = [row for row in religions if name and name in str(row.get("name") or "")]
    for religion in followed + named:
        written = bool(religion.get("primary_doctrine") or religion.get("clergy_title")
                       or religion.get("canon_status") == "author_canon")
        return {"id": religion.get("id"), "name": religion.get("name") if written else "",
                "clergy": religion.get("clergy_title") or "", "written": written,
                "sacred_site": religion.get("sacred_site") or ""}
    return {"id": None, "name": "", "clergy": "", "written": False, "sacred_site": ""}


def market_of(lore: Mapping[str, Any], place_id: str) -> Tuple[Optional[Mapping[str, Any]], List[str]]:
    """The market the town trades at and the goods it is credited with there."""
    for market in lore.get("markets") or []:
        if not isinstance(market, Mapping):
            continue
        scope = ((market.get("provenance") or {}).get("scope") or {}).get("settlements") or []
        if place_id != market.get("settlement") and place_id not in scope:
            continue
        goods = sorted(good for good, rows in (market.get("goods_evidence") or {}).items()
                       if any(str(row.get("settlement")) == place_id for row in rows or [] if isinstance(row, Mapping)))
        return market, goods
    return None, []


def _trade(good: str) -> Tuple[str, str]:
    from .markets import GOODS
    if good in TRADES:
        return TRADES[good]
    if GOODS.get(good, ("", ""))[1] == "gems":
        return GEM_TRADE
    from .markets import label
    return (f"{label(good)} trader", f"{label(good).capitalize()} Traders")


def services(world_dir: str, place_id: str) -> Dict[str, Any]:
    """Everything the sheet shows for one settlement, unnamed: what it has and why."""
    return _services(world_dir, place_id)[0]


def _services(world_dir: str, place_id: str, plan_population: int | None = None):
    from .markets import label
    summary, lore, row, people, source, seats = _settlement(world_dir, place_id)
    # Planning the same site must not feed the previous plan's placed
    # population back into its next service quotas.
    if plan_population is not None:
        people = plan_population
    realm = _realm_of(lore, place_id)
    capital = place_id in seats
    market, goods = market_of(lore, place_id)
    seat = bool(market) and market.get("settlement") == place_id
    port = bool(row.get("port"))
    faith = faith_of(lore, realm)
    lines: List[Dict[str, Any]] = []

    def line(kind: str, count: int, what: str, why: str, one: str = "", **extra) -> None:
        if count > 0:
            lines.append({"kind": kind, "count": count, "what": one if count == 1 and one else what,
                          "why": why, **extra})

    travellers = (1 if seat else 0) + (1 if port else 0) + (1 if capital else 0)
    inns = _count(people, PEOPLE_PER_INN, 1 if people >= 150 else 0) + travellers
    # Each line is said in the reader's language on the sheet (world/ui_text.py);
    # its English is what the downloaded sheet and every test read.
    def per(count: int, more: str = "", **values) -> Text:
        key = "one to about {count} people" + more
        return Text(key, count=Figure(count, ","), **values)

    line("inns", inns, Text("inns and taverns"),
         per(PEOPLE_PER_INN, ", and more for the travellers a market, a harbour or a court brings"
             if travellers else ""), one=Text("an inn"))
    if people < 150:
        line("inns", 1, Text("an alehouse in someone's front room"), Text("too few people for an inn"))
    metal = sorted(METALWORK & set(goods))
    smiths = _count(people, PEOPLE_PER_SMITH, 1 if people >= 100 else 0) + (1 if metal else 0)
    line("smiths", smiths, Text("smithies"),
         per(PEOPLE_PER_SMITH, ", and one more for the {goods} worked here",
             goods=", ".join(label(good) for good in metal)) if metal else per(PEOPLE_PER_SMITH),
         one=Text("a smithy"))
    shrines = _count(people, PEOPLE_PER_SHRINE, 1)
    temples = _count(people, PEOPLE_PER_TEMPLE, 1 if people >= 2000 or capital else 0)
    faith_name = faith["name"] or Text("the realm's faith")
    line("temples", temples, Text("temples of {faith}", faith=faith_name),
         per(PEOPLE_PER_TEMPLE, ", and the realm's own at its seat" if capital else ""),
         one=Text("a temple of {faith}", faith=faith_name))
    line("shrines", shrines, Text("wayside shrines and household altars"), per(PEOPLE_PER_SHRINE),
         one=Text("a wayside shrine"))
    line("healers", _count(people, PEOPLE_PER_HEALER, 1 if people >= 300 else 0), Text("healers and herb-wives"),
         per(PEOPLE_PER_HEALER), one=Text("a healer"))
    guilds = []
    if people >= GUILD_FROM:
        seen = set()
        for good in goods:
            trade, guild = _trade(good)
            if guild in seen:
                continue
            seen.add(guild)
            guilds.append({"good": good, "good_label": label(good), "trade": trade, "name": f"Guild of {guild}"})
        guilds = guilds[:MAX_GUILDS]
    line("guilds", len(guilds), Text("guilds"),
         Text("a town of {count} or more people has a guild for each good it makes", count=Figure(GUILD_FROM, ",")),
         one=Text("a guild"),
         names=[row["name"] for row in guilds])
    if capital:
        line("watch", 1, Text("the realm's garrison and palace guard"), Text("the realm's seat"))
    elif people >= 2000:
        line("watch", 1, Text("a town watch and a small garrison"),
             Text("a town of {count} or more people", count="2,000"))
    else:
        line("watch", 1, Text("a reeve and whoever can carry a spear"), Text("too small for a standing watch"))
    if seat:
        towns = max(0, len(((market.get("provenance") or {}).get("scope") or {}).get("settlements") or []) - 1)
        tier = market.get("tier")
        line("market", 1, Text("the {tier} of {market}", tier=tier, market=market.get("name")) if tier
             else Text("the market of {market}", market=market.get("name")),
             Text("the market seat for one town around it") if towns == 1
             else Text("the market seat for {count} towns around it", count=towns))
    elif market:
        line("market", 1, Text("a weekly market; bulk goods go to {market}", market=market.get("name")),
             Text("it trades at a market elsewhere"))
    if port:
        line("harbour", 1, Text("a harbour, with chandlers and a harbourmaster"), Text("a port"))
        if {"timber", "lumber", "hardwoods"} & set(goods):
            line("harbour", 1, Text("shipwrights"), Text("a port with timber of its own"))
    if people >= 2000:
        line("scribes", _count(people, 5000, 1), Text("scribes and notaries"),
             Text("a town of {count} or more people", count="2,000"), one=Text("a scribe and notary"))
    if seat and people >= 3000:
        line("money", _count(people, 10000, 1), Text("moneychangers"),
             Text("a market seat of {count} or more people", count="3,000"), one=Text("a moneychanger"))
    return {
        "schema_version": 1, "id": place_id, "name": row.get("name") or place_id,
        "people": int(round(people)), "people_source": source, "size": size_word(people),
        "tier": row.get("tier"), "capital": capital, "port": port,
        "lat": row.get("lat"), "lon": row.get("lon"),
        "realm": {"id": realm.get("id"), "name": realm.get("name")} if realm else None,
        "faith": faith, "market": ({"id": market.get("id"), "name": market.get("name"), "seat": seat}
                                   if market else None),
        "goods": [{"id": good, "label": label(good)} for good in goods],
        "guilds": guilds, "services": lines,
        "caveat": Text("Rules of thumb for an author, read from the town's reference size, its goods and its "
                       "place; not a census or a modelled economy."),
    }, summary, lore, realm


def _tongue(world_dir: str, summary: Mapping[str, Any], lore: Mapping[str, Any],
            realm: Optional[Mapping[str, Any]]) -> str:
    from .name_forge import realm_tongues
    if realm:
        found = next((row["tongue"] for row in realm_tongues(world_dir, summary, lore)
                      if row["id"] == str(realm.get("id"))), "")
        if found:
            return found
    names = summary.get("names") or {}
    return next(iter(names.get("tongues") or {}), "") or next(iter((names.get("languages") or {}).values()), "")


def saved_roster(lore: Mapping[str, Any], place_id: str) -> Optional[dict]:
    """The roster kept on this settlement, including a deliberately empty list."""
    return next((row["town_roster"] for row in lore.get("settlements") or []
                 if isinstance(row, Mapping) and row.get("id") == place_id and isinstance(row.get("town_roster"), dict)), None)


def clean_roster(raw: Any) -> dict:
    """Accept only the named records read by the sheet, inn cards and city builder."""
    if not isinstance(raw, dict):
        raise ValueError(Text("Invalid town roster"))
    result = {}
    schemas = {
        "inns": ("name", "native", "meaning"), "guilds": ("name", "trade", "good", "good_label"),
        "notables": ("name", "given", "house", "say", "meaning", "role", "trade", "faith", "trait", "form"),
        "townsfolk": ("name", "given", "house", "say", "meaning", "role", "trade", "faith", "trait", "form"),
    }
    def string(value, limit=4000):
        if not isinstance(value, str) or len(value) > limit:
            raise ValueError(Text("Invalid town roster"))
        return value.strip()

    for group in (*schemas, "smithies", "services"):
        rows = raw.get(group)
        if not isinstance(rows, list) or len(rows) > 256:
            raise ValueError(Text("Invalid town roster"))
        result[group] = []
        for row in rows:
            if group == "smithies":
                result[group].append(string(row, 200))
            elif not isinstance(row, dict):
                raise ValueError(Text("Invalid town roster"))
            elif group == "services":
                count = row.get("count")
                if type(count) is not int or not 0 <= count <= 10**7:
                    raise ValueError(Text("Invalid town roster"))
                item = {key: string(row.get(key, "")) for key in ("kind", "what", "why")}
                item["count"] = count
                if isinstance(row.get("names"), list):
                    item["names"] = [string(name) for name in row["names"]]
                # Generated rules carry their translation with them. Edited prose
                # has no sidecar for that field and stays in the author's words.
                if isinstance(row.get("i18n"), dict):
                    item["i18n"] = {k: v for k, v in row["i18n"].items() if k in ("what", "why")}
                result[group].append(item)
            else:
                result[group].append({key: string(row.get(key, ""), 200 if key == "name" else 4000)
                                      for key in schemas[group]})
    roll = raw.get("roll", 0)
    if type(roll) is not int or not 0 <= roll <= 2**31 - 1:
        raise ValueError(Text("Invalid town roster"))
    result["roll"] = roll
    return result


def sheet(world_dir: str, place_id: str, roll: Optional[int] = None, *, plan_population: int | None = None) -> Dict[str, Any]:
    """The services sheet with its inns and smithies named and its notable
    people, plus a roll of ordinary townsfolk (``roll`` 0 is the first)."""
    from .name_forge import taken_names
    out, summary, lore, realm = _services(world_dir, place_id, plan_population)
    roster = saved_roster(lore, place_id)
    saved_roll = (roster or {}).get("roll", 0)
    roll = saved_roll if roll is None else roll
    tongue = _tongue(world_dir, summary, lore, realm)
    out["tongue"] = tongue
    from .names import family_label, installed_tongues
    from .tongues import specs_from_world_dir
    with installed_tongues(specs_from_world_dir(world_dir)):
        out["tongue_label"] = str(family_label(tongue)) if tongue else ""
    if roster and roll == saved_roll:
        out.update(roster, saved=True)
        return out
    taken = taken_names(world_dir, summary)
    salt = f"town:{place_id}"
    counts = {row["kind"]: row["count"] for row in out["services"]}
    inns = _forge_batch(world_dir, summary, lore, taken, tongue, "inn", min(6, counts.get("inns", 0)), salt, 0)
    out["inns"] = [{"name": row["name"], "native": row.get("native") or "", "meaning": row["meaning"]} for row in inns]
    out["notables"] = _people(world_dir, summary, lore, taken, tongue, out, salt, notable=True, roll=0)
    out["townsfolk"] = _people(world_dir, summary, lore, taken, tongue, out, f"{salt}:roll", notable=False, roll=roll)
    out["roll"] = int(roll)
    # A smithy is known by its smith: the notable smith's, then others'.
    smiths = [row["given"] for row in out["notables"] if row["role"] == "smith"]
    more = min(4, counts.get("smiths", 0)) - len(smiths)
    smiths += [row["name"] for row in _forge_batch(world_dir, summary, lore, taken, tongue, "person",
                                                   more, f"{salt}:smithy", 0)]
    out["smithies"] = [f"{name}'s Forge" for name in smiths]
    if roster:
        out.update({key: value for key, value in roster.items()
                    if key not in ("roll", "townsfolk") or roll == saved_roll})
        out["saved"] = roll == saved_roll
    return out


def _people(world_dir, summary, lore, taken, tongue, out, salt, *, notable: bool, roll: int) -> List[Dict[str, Any]]:
    """Townsfolk: the notable heads of the town's services, or a roll of six."""
    counts = {row["kind"]: row["count"] for row in out["services"]}
    if notable:
        roles = []
        for role, kind in ROLES:
            if kind == "guilds":
                roles += [(f"master of the {guild['name']}", guild["trade"]) for guild in out["guilds"][:2]]
            elif kind == "market":
                if out["market"]:
                    roles.append(("merchant", "merchant"))
            elif counts.get(kind, 0) or kind == "watch":
                roles.append((role, role))
        if out["faith"]["clergy"]:
            roles = [(out["faith"]["clergy"] if role == "priest" else role, trade) for role, trade in roles]
    else:
        trades = [_trade(good["id"])[0] for good in out["goods"]] or ["farmer"]
        trades += ["farmer", "labourer", "carter", "baker", "washer", "servant"]
        rng = random.Random(f"{salt}:{roll}:trades")
        roles = [(trade, trade) for trade in rng.sample(trades, min(TOWNSFOLK, len(trades)))]
    batch = roll if not notable else 0
    given = _given_names(world_dir, summary, lore, taken, tongue, len(roles), salt, batch)
    houses = _forge_batch(world_dir, summary, lore, taken, tongue, "family", len(roles), salt, batch)
    rng = random.Random(f"{salt}:{roll}:traits")
    traits = rng.sample(TRAITS, min(len(TRAITS), len(roles)))
    faith = out["faith"]["name"] or "the realm's faith"
    people = []
    for index, (role, trade) in enumerate(roles):
        name = given[index] if index < len(given) else None
        house = houses[index] if index < len(houses) else None
        if name is None:
            break
        people.append({"given": name["name"], "say": name.get("say") or "", "meaning": name.get("meaning") or "",
                       "house": house["stem"] if house else "", "name": f"{name['name']} {house['stem']}" if house else name["name"],
                       "role": role, "trade": trade, "faith": faith, "trait": traits[index % len(traits)],
                       **({"form": name["form"]} if name.get("form") else {})})
    return people


def _forge_batch(world_dir, summary, lore, taken, tongue, kind, count, salt, batch, gender=""):
    from .name_forge import forge
    if not tongue or count <= 0:
        return []
    rows = forge(world_dir, tongue=tongue, kind=kind, count=count, salt=salt, batch=batch,
                 summary=summary, lore=lore, taken=taken, gender=gender)["names"]
    taken.update(row["stem"].casefold() for row in rows)
    return rows


def _given_names(world_dir, summary, lore, taken, tongue, count, salt, batch):
    """``count`` given names for townsfolk: any form, as they always were,
    until the author gives the world's people a form (world/given_forms.py);
    then each person's form is drawn from ``salt`` and their name is in it."""
    from .given_forms import cast_forms, cast_on
    if not cast_on(world_dir):
        return _forge_batch(world_dir, summary, lore, taken, tongue, "person", count, salt, batch)
    forms = cast_forms(f"{salt}:{batch}", count)
    pools = {form: iter(_forge_batch(world_dir, summary, lore, taken, tongue, "person", forms.count(form),
                                     f"{salt}:{form}", batch, gender=form))
             for form in dict.fromkeys(forms)}
    return [row for row in (next(pools[form], None) for form in forms) if row]


# ---------------------------------------------------------------------------
# An inn's card
# ---------------------------------------------------------------------------

#: What an inn pours, by the good the town makes (or the crop it grows), and
#: what each costs against a jug of ale.
DRINKS: Tuple[Tuple[Tuple[str, ...], str, float], ...] = (
    (("beer", "grain"), "barley ale", 1.0),
    (("wine",), "wine of the country", 1.6),
    (("cider", "fruit"), "cider", 1.0),
    (("mead", "honey"), "mead", 1.4),
    (("rice_wine", "rice"), "rice wine", 1.2),
    (("spirits",), "a dram of spirits", 2.0),
    (("tea",), "a pot of tea", 0.6),
    (("coffee",), "a cup of coffee", 0.8),
)
#: What its kitchen serves from the town's own goods, against a hot meal.
DISHES: Tuple[Tuple[Tuple[str, ...], str, float], ...] = (
    (("fish",), "fish stew with bread", 0.9),
    (("livestock",), "roast mutton and turnips", 1.4),
    (("dairy",), "bread, butter and a wedge of cheese", 0.6),
    (("grain",), "barley pottage with bread", 0.5),
    (("rice",), "a bowl of rice and greens", 0.5),
    (("dates",), "dates and flatbread", 0.5),
    (("fruit",), "stewed fruit with cream", 0.6),
    (("horses",), "horse-meat sausages", 0.9),
)
#: The kitchen's dish of the country (world/roll_table_templates.py family).
COUNTRY_DISHES = {"cold": "smoked meat and barley broth", "dry": "goat stew and flatbread",
                  "woodland": "venison and mushroom pie", "wetland": "eel pie",
                  "open": "mutton stew and bread", "water": "fish stew with bread"}
#: One rule of the house, chosen per inn.
HOUSE_RULES = ("No blades drawn indoors; steel stays at the door.", "Pay before you sleep.",
               "No singing after the last bell.", "No credit, not even for the watch.",
               "Fights go outside, and so does whoever starts one.", "Muddy boots stay on the step.",
               "The corner table is kept for the innkeeper's friends.", "No magic in the common room.",
               "Every stranger buys the first round.", "Dogs and goats in the yard, not the hall.",
               "Debts are chalked on the beam and paid by the new moon.",
               "Anyone who breaks a jug buys the house a new one.",
               "No talk of the war at the bar.", "Guests are locked in at midnight and out at dawn.")
REGULARS = 3
#: Talk at the bar for a quiet day, when the living world has no news and
#: the world no rumours table for the town: hooks, named for the town.
RUMOUR_HOOKS = ("Someone in {town} is quietly buying up all the {good}.",
                "A stranger paid a week's lodging in foreign coin and has not come down since.",
                "The tax collector of {realm} is due within the week, and folk are hiding their {good}.",
                "A carter swears he saw lights on the hills where nobody lives.",
                "The old well behind the inn has started to taste of iron.",
                "Two families of {town} have stopped speaking, and nobody will say why.",
                "A pedlar is selling maps of a road that does not exist.",
                "The innkeeper's cellar door has been locked since the last full moon.")


def _country(world_dir: str, lat: Any, lon: Any) -> str:
    """The kind of country the town stands in, or "" when it cannot be read."""
    from .biomes import BIOMES
    from .roll_table_templates import family
    path = os.path.join(world_dir, "world_data.npz")
    if lat is None or lon is None or not os.path.exists(path):
        return ""
    import numpy as np
    with np.load(path, allow_pickle=False) as data:
        if "biome_id" not in data.files:
            return ""
        biome = data["biome_id"]
        h, w = biome.shape
        index = int(biome[min(h - 1, max(0, int((90 - float(lat)) / 180 * h))),
                          int((float(lon) + 180) % 360 / 360 * w) % w])
    return family(BIOMES[index][0]) if 0 <= index < len(BIOMES) else ""


def _tariff(world_dir: str, out: Mapping[str, Any], summary, lore) -> Optional[Dict[str, Any]]:
    """What a traveller pays at this town, in its realm's coins: the price
    list of its market (world/coinage.py), or its realm's purse with grain
    at its gate price when it trades at none. None for a town of no realm."""
    from .coinage import COSTS, _scale, coinage, in_coins, price_list
    if out.get("market"):
        listed = price_list(world_dir, out["market"]["id"])
        coins = listed["coinage"]["coins"]
        costs = {row["id"]: float(row["amount"]) for row in listed["costs"]}
        goods = {row["id"]: float(row["amount"]) for row in listed["goods"]}
        realm = listed["coinage"]["realm"]["name"]
    elif out.get("realm"):
        purse = coinage(world_dir, str(out["realm"]["id"]), summary=summary, lore=lore)
        coins = purse["coins"]
        cart = purse["grain_cart"] * _scale(coins)
        costs = {key: cart * share for key, _what, share, good in COSTS if good is None}
        costs["ale"] = cart / 300.0
        goods = {}
        realm = purse["realm"]["name"]
    else:
        return None
    # A market that sells no beer prices a jug of ale off its meal, as the
    # price list prices the meal off its grain.
    if "ale" not in costs and "meal" in costs:
        costs["ale"] = costs["meal"] * 120 / 300
    return {"coins": coins, "costs": costs, "goods": goods, "realm": realm,
            "say": lambda amount: in_coins(amount, coins)}


def _rumours(world_dir: str, out: Mapping[str, Any], rng: random.Random, count: int = 2) -> List[Any]:
    """What folk in the town are saying: the living world's talk
    (world/living_world.py rumours) by the active campaign's clock, then a
    draw from the rumours table made for where the town stands
    (world/roll_tables.py), then hooks named for the town."""
    from .campaign import load_campaigns
    from .living_world import rumours
    from .roll_tables import draw, table_at
    said: List[Any] = []
    try:
        data = load_campaigns(world_dir)
        campaign = next((row for row in data.get("campaigns") or [] if row.get("id") == data.get("active_id")), {})
        said = [row["text"] for row in rumours(world_dir, campaign, out["id"], count=count)]
    except (OSError, KeyError, LookupError, ValueError, TypeError):
        said = []
    table = (table_at(world_dir, "rumours", out["lat"], out["lon"])
             if len(said) < count and out.get("lat") is not None and out.get("lon") is not None else None)
    for _attempt in range(count * 4 if table else 0):
        text = draw(table, rng.randrange)["text"]
        if text not in said:
            said.append(text)
        if len(said) >= count:
            break
    good = rng.choice([row["label"] for row in out["goods"]] or ["salt"])
    realm = (out.get("realm") or {}).get("name") or "the realm"
    for hook in rng.sample(RUMOUR_HOOKS, len(RUMOUR_HOOKS)):
        if len(said) >= count:
            break
        said.append(hook.format(town=out["name"], good=good, realm=realm))
    return said[:count]


def _keeper(world_dir, out, inn, summary, lore, taken, salt):
    tongue = out.get("tongue") or ""
    keeper = next((row for row in out["notables"] if row["role"] == "innkeeper"), None) if inn == 0 else None
    keepers = [] if keeper else _people(world_dir, summary, lore, taken, tongue, out, f"{salt}:keeper",
                                        notable=False, roll=0)[:1]
    if keepers:
        keeper = {**keepers[0], "role": "innkeeper", "trade": "innkeeper"}
    return keeper


def city_roster(world_dir: str, place_id: str, population: int | None = None) -> dict:
    """Project the existing sheet and its named innkeepers onto a city recipe."""
    from .name_forge import taken_names

    out = sheet(world_dir, place_id, plan_population=population)
    roster = clean_roster(out)
    if not roster["inns"]:
        return roster
    summary = _read(world_dir, "world_summary.json")
    lore = _read(world_dir, "world_lore.json")
    taken = taken_names(world_dir, summary)
    taken.update(str(row["given"]).casefold() for row in out["notables"] + out["townsfolk"])
    for i, sign in enumerate(roster["inns"]):
        # Each inn card starts from the same set of names, including
        # those of the notable people already on the sheet.
        keeper = _keeper(world_dir, out, i, summary, lore, taken.copy(), f"town:{place_id}:inn{i}")
        if keeper:
            sign["keeper"] = keeper["name"]
    return roster


def inn_card(world_dir: str, place_id: str, inn: int = 0) -> Dict[str, Any]:
    """One inn of the services sheet: its bill of fare from the town's own
    goods and country, its prices and rooms in the realm's coins, its
    innkeeper, three regulars named in the town's tongue, a house rule and
    two rumours. The same every time for the same inn of the same world."""
    from .name_forge import taken_names
    out = sheet(world_dir, place_id)
    inns = out.get("inns") or []
    if not 0 <= int(inn) < len(inns):
        raise LookupError(Text("This town has no such inn."))
    inn = int(inn)
    summary = _read(world_dir, "world_summary.json")
    lore = _read(world_dir, "world_lore.json")
    realm = _realm_of(lore, place_id)
    tongue = out.get("tongue") or ""
    taken = taken_names(world_dir, summary)
    taken.update(str(row["given"]).casefold() for row in out["notables"] + out["townsfolk"])
    salt = f"town:{place_id}:inn{inn}"
    rng = random.Random(f"{salt}:card")
    goods = {row["id"] for row in out["goods"]}
    country = _country(world_dir, out.get("lat"), out.get("lon"))
    if out["port"]:
        goods.add("fish")
    tariff = _tariff(world_dir, out, summary, lore)
    costs = tariff["costs"] if tariff else {}

    def priced(what: str, amount: Optional[float]) -> Dict[str, Any]:
        return {"what": what, "price": tariff["say"](amount) if tariff and amount is not None else ""}

    ale = costs.get("ale")
    # Wine is the market's own price where it sells wine.
    drinks = [priced(name, costs["wine"] if name == "wine of the country" and "wine" in costs
                     else ale * factor if ale is not None else None)
              for keys, name, factor in DRINKS if goods & set(keys)][:3]
    if not drinks:
        drinks = [priced("small beer", ale * 0.6 if ale is not None else None)]
    meal = costs.get("meal")
    dishes = [(name, factor) for keys, name, factor in DISHES if goods & set(keys)]
    if country and COUNTRY_DISHES[country] not in {name for name, _factor in dishes}:
        dishes.insert(0, (COUNTRY_DISHES[country], 1.0))
    rng.shuffle(dishes)
    fare = [priced(name, meal * factor if meal is not None else None) for name, factor in dishes[:3]]
    fare.insert(0, priced("the pot of the day", meal))
    rooms = [priced(Text("a bed in the common room"), costs.get("bed")),
             priced(Text("a private room for the night"), costs.get("room")),
             priced(Text("stabling and feed for a horse"), costs.get("stabling"))]
    rooms = [row for row in rooms if row["price"]] or rooms[:2]
    keeper = _keeper(world_dir, out, inn, summary, lore, taken, salt)
    regulars = _people(world_dir, summary, lore, taken, tongue, out, f"{salt}:regulars",
                       notable=False, roll=0)[:REGULARS]
    people = max(1, out["people"])
    count = max(1, sum(row["count"] for row in out["services"] if row["kind"] == "inns"))
    beds = max(2, min(24, int(round(people / count / 120))))
    return {
        "schema_version": 1, "place": {"id": place_id, "name": out["name"]}, "inn": inn,
        "name": inns[inn]["name"], "native": inns[inn]["native"], "meaning": inns[inn]["meaning"],
        "realm": tariff["realm"] if tariff else (out["realm"] or {}).get("name") or "",
        "coins": [{"name": coin["name"], "describe": coin["describe"]} for coin in (tariff or {}).get("coins") or []],
        "rooms_to_let": beds, "drinks": drinks, "fare": fare, "rooms": rooms,
        "innkeeper": keeper, "regulars": regulars, "house_rule": rng.choice(HOUSE_RULES),
        "rumours": _rumours(world_dir, out, rng), "tongue_label": out.get("tongue_label") or "",
        "caveat": Text("Rules of thumb for an author, read from the town's goods, its country and its "
                       "market's prices; not a modelled economy."),
    }


def inn_markdown(card: Mapping[str, Any]) -> str:
    """The inn's card as Markdown, for the game master's notes."""
    lines = [f"# {card['name']}", "",
             f"*An inn of {card['place']['name']}" + (f", {card['realm']}" if card.get("realm") else "")
             + (f"; “{card['meaning']}”" if card.get("meaning") else "") + f". {card['rooms_to_let']} beds to let.*",
             "", "## Bill of fare", ""]
    for row in card["fare"] + card["drinks"]:
        lines.append(f"- {row['what']}" + (f" — {row['price']}" if row["price"] else ""))
    lines += ["", "## Rooms", ""] + [f"- {row['what']}" + (f" — {row['price']}" if row["price"] else "")
                                     for row in card["rooms"]]
    if card.get("coins"):
        lines += ["", "*Coins: " + ", ".join(coin["name"] for coin in card["coins"]) + "*"]
    lines += ["", "## Who is here", ""]
    for row in ([card["innkeeper"]] if card.get("innkeeper") else []) + card["regulars"]:
        lines.append(f"- **{row['name']}**, {row['role']}; {row['trait']}")
    lines += ["", "## House rule", "", card["house_rule"]]
    if card.get("rumours"):
        lines += ["", "## Rumours", ""] + [f"- {text}" for text in card["rumours"]]
    lines += ["", f"_{card['caveat']}_", ""]
    return "\n".join(lines)


def sheet_markdown(result: Mapping[str, Any]) -> str:
    """The sheet as Markdown, to paste into notes or a session plan."""
    lines = [f"# {result['name']}", "",
             f"*{result['size'].capitalize()}, about {result['people']:,} people"
             + (f", of {result['realm']['name']}" if result.get("realm") else "") + ".*", "",
             "## Services", ""]
    for row in result["services"]:
        lines.append(f"- {row['count']} × {row['what']} — {row['why']}" if row["count"] > 1
                     else f"- {row['what']} — {row['why']}")
    if result.get("inns"):
        lines += ["", "## Inns", ""] + [f"- {row['name']} ({row['native']}, “{row['meaning']}”)" for row in result["inns"]]
    if result.get("guilds"):
        lines += ["", "## Guilds", ""] + [f"- {row['name']} ({row['good_label']})" for row in result["guilds"]]
    for title, key in (("Notable people", "notables"), ("Townsfolk", "townsfolk")):
        if result.get(key):
            lines += ["", f"## {title}", ""] + [
                f"- **{row['name']}**, {row['role']}; {row['faith']}; {row['trait']}" for row in result[key]]
    lines += ["", f"_{result['caveat']}_", ""]
    return "\n".join(lines)
