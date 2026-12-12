"""What a realm or a town eats, burns, wears and builds with, read from the world.

The cuisine and material-culture sheet invents nothing. Every line comes from
one of the world's own readings, and says which:

* ``made``: goods the markets model credits to the realm's own towns
  (world/markets.py ``goods_evidence``), each with the species or deposit
  that decided it -- maize for its grain, water buffalo for its dairy;
* ``wild``: wild game, herbs and trees whose ranges (world/species_ranges.py,
  through world/food_web.py ``presence``) cover at least ``WILD_SHARE`` of
  the realm's land, or reach the town's own ground;
* ``rock``: the bedrock under the realm or the town (world/lithology.py
  ``effective``, the author's painted rocks included) and the clay its
  mudstones and river silts give;
* ``farming``: the founder crops of the farming hearth its fields descend
  from (world/domestication.py ``farming_origin``);
* ``trade``: what its markets buy from elsewhere, and from where
  (world/markets.py ``buys``).

The "On the table" lines are prompts composed from those rows, for a writer
to take or leave; they name nothing the rows do not. Nothing is saved.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple

import numpy as np

from .ui_text import Joined, Text, say

#: A wild species belongs to a realm's larder when it can live on this share
#: of the realm's land.
WILD_SHARE = 0.2
#: A rock is named when it underlies this share of the realm's land.
ROCK_SHARE = 0.06
MAX_ROCKS = 3
MAX_ROWS = 8
MAX_TRADE = 10

GROUPS = (
    ("staples", "Staple foods"),
    ("protein", "Meat, fish and dairy"),
    ("fats", "Oils and fats"),
    ("sweet", "Sweet things"),
    ("flavour", "Spices, herbs and salt"),
    ("drink", "Drink"),
    ("fuel", "Fuel and light"),
    ("cloth", "Cloth and leather"),
    ("building", "Building stone and timber"),
    ("metal", "Metals and tools"),
    ("trade", "Arrives by trade"),
    ("farming", "Farming tradition"),
)
SOURCE_LABELS = {"made": "made at home", "market": "at its market", "wild": "wild", "land": "the land would grow it",
                 "rock": "underfoot",
                 "farming": "farming hearth", "trade": "bought in", "derived": "derived"}

#: Market goods by the line of the sheet they belong to.
GOOD_GROUPS = {
    "staples": ("grain", "rice"),
    "protein": ("livestock", "dairy", "fish", "shells"),
    "fats": ("oil", "whale_oil"),
    "sweet": ("honey", "sugar", "dates", "fruit"),
    "flavour": ("salt", "herbs", "spices", "pepper", "cinnamon", "cardamom", "vanilla", "cloves",
                "nutmeg", "saffron"),
    "drink": ("beer", "cider", "rice_wine", "mead", "wine", "spirits", "tea", "coffee", "cacao"),
    "fuel": ("timber", "charcoal", "peat", "coal", "reeds", "pitch", "resin", "whale_oil"),
    "cloth": ("wool", "flax", "linen", "cotton", "hemp_rope", "silk", "textiles", "dyed_cloth", "hides",
              "furs", "dyes", "purple_dye"),
    "building": ("stone", "marble", "dressed_marble", "limestone", "lime", "lumber", "hardwoods", "reeds"),
    "metal": ("iron", "steel", "copper", "tin", "bronze", "lead", "zinc", "silver", "gold", "bullion"),
}
#: Wild species read from their ranges, by the line they belong to.
WILD = {
    "staples": ("potato", "banana"),
    "protein": ("deer", "elk", "caribou", "bison", "rabbit", "ibex", "bear", "ostrich"),
    "flavour": ("garlic", "mint", "oregano", "basil", "ginger", "turmeric"),
    "sweet": ("berries",),
    "building": ("oak", "pine", "birch", "bamboo", "palm", "mangrove", "swamp_cypress"),
}
WILD_IDS = frozenset(key for group in WILD.values() for key in group)
#: Herds whose fat is rendered: lard from pigs, tallow from the cattle kind.
LARD = frozenset({"pig"})
TALLOW = frozenset({"cattle", "sheep", "goat", "yak", "water_buffalo", "camel", "reindeer"})
EGGS = frozenset({"chicken", "duck", "ostrich"})
#: What each rock is to a builder, in a word a reader knows.
ROCK_USE = {
    "limestone": "building stone and lime", "reef_limestone": "building stone and lime",
    "dolostone": "building stone", "chalk": "chalk and lime", "sandstone": "building stone",
    "siltstone": "building stone", "mudstone": "clay for brick and pottery",
    "shale": "clay for brick and pottery", "claystone": "clay for brick and pottery",
    "conglomerate": "rubble and aggregate", "chert": "flint for tools", "rock_salt": "salt",
    "granite": "dressed stone", "diorite": "dressed stone", "gabbro": "dressed stone",
    "rhyolite": "building stone", "andesite": "building stone", "basalt": "dark rubble and setts",
    "dacite": "building stone", "obsidian": "volcanic glass for blades", "marble": "marble",
    "quartzite": "hard building stone", "slate": "roofing slate", "gneiss": "dressed stone",
    "schist": "rough walling stone",
}
CLAY_ROCKS = frozenset({"mudstone", "shale", "claystone"})
#: The founder crops of a farming hearth, as a reader would name them.
CROP_WORDS = {"winter_cereal": "winter grains", "summer_cereal": "summer grains", "wetland_grain": "paddy grain",
              "highland_tuber": "highland tubers", "pulse": "beans and lentils", "oil_tree": "oil and fruit trees",
              "fibre": "fibre plants"}
PRICE_ORDER = {"cheap": 0, "fair": 1, "dear": 2, "rare": 3}
#: The order imports are listed in: what a kitchen and a wardrobe notice first.
TRADE_ORDER = ("spices", "drinks", "staples", "textiles", "sea", "luxuries", "metals", "gems", "materials")

CAVEAT = ("Read from the world's markets, wild ranges, bedrock and farming hearths; the dishes, dress and "
          "houses these suggest are yours to write.")


def _species_name(key: str) -> Any:
    from .species_ranges import MAP_SPECIES_BY_ID
    row = MAP_SPECIES_BY_ID.get(key)
    return Text(row["name"]) if row else str(key)


def _good(key: str) -> Any:
    from .markets import good_word
    return good_word(key)


def _row(label: Any, source: str, detail: Any = "", share: Optional[float] = None) -> Dict[str, Any]:
    row: Dict[str, Any] = {"label": label, "source": source}
    if detail:
        row["detail"] = detail
    if share is not None:
        row["share"] = round(float(share), 3)
    return row


def _named(keys: Iterable[str]) -> Any:
    names = [_species_name(key) for key in keys]
    return Joined(names, ", ") if names else ""


class _Ground:
    """What a realm's markets, ranges and rocks hold: the inputs of one sheet."""

    def __init__(self):
        self.supply: Counter = Counter()
        self.species: Dict[str, Counter] = defaultdict(Counter)
        self.deposits: Dict[str, List[str]] = defaultdict(list)
        self.market_goods: Counter = Counter()
        self.buys: Dict[str, Mapping[str, Any]] = {}
        self.wild: Dict[str, float] = {}
        self.rocks: List[Tuple[str, float]] = []
        self.alluvium = 0.0
        self.origin: Optional[int] = None
        self.origin_share = 0.0
        self.town = False


def _gather_markets(ground: _Ground, markets: Iterable[Mapping[str, Any]], towns: Optional[set]) -> None:
    for market in markets:
        evidence = market.get("goods_evidence") or {}
        for good, rows in evidence.items():
            for row in rows or ():
                if not isinstance(row, Mapping) or (towns is not None and str(row.get("settlement")) not in towns):
                    continue
                weight = int(row.get("weight") or 1)
                ground.supply[good] += weight
                basis = row.get("basis") or {}
                if basis.get("species"):
                    ground.species[good][str(basis["species"])] += weight
                deposit = basis.get("deposit") or {}
                if deposit.get("name") and deposit["name"] not in ground.deposits[good]:
                    ground.deposits[good].append(str(deposit["name"]))
        for good, value in (market.get("supply") or {}).items():
            if not evidence.get(good):
                # A craft of the market (cloth, charcoal, bronze) has no town
                # of its own: it is made where the market collects.
                if towns is None:
                    ground.supply[good] += int(value or 0)
                else:
                    ground.market_goods[good] += int(value or 0)
            elif towns is not None:
                ground.market_goods[good] += int(value or 0)
        for buy in market.get("buys") or ():
            if not isinstance(buy, Mapping) or not buy.get("good"):
                continue
            held = ground.buys.get(buy["good"])
            if held is None or PRICE_ORDER.get(buy.get("word"), 9) < PRICE_ORDER.get(held.get("word"), 9):
                ground.buys[buy["good"]] = buy


def _rocks(world_dir: str, mask: np.ndarray, area: np.ndarray) -> Tuple[List[Tuple[str, float]], float]:
    from .lithology import COVERS, ROCKS, effective
    try:
        fields, _source, _overrides = effective(world_dir)
    except (OSError, ValueError, KeyError):
        return [], 0.0
    rock = np.asarray(fields["lithology_id"])
    if rock.shape != mask.shape or not mask.any():
        return [], 0.0
    weights = area[mask]
    total = float(weights.sum()) or 1.0
    held = np.bincount(rock[mask].astype(np.int64), weights=weights, minlength=len(ROCKS))
    rows = [(ROCKS[index][0], float(held[index]) / total) for index in np.argsort(-held)
            if index > 0 and held[index] / total >= ROCK_SHARE][:MAX_ROCKS]
    alluvium = 0.0
    cover = fields.get("surface_cover_id")
    if cover is not None and np.shape(cover) == mask.shape:
        silt = np.isin(np.asarray(cover)[mask], [COVERS.index("Alluvium"), COVERS.index("Lake sediment")])
        alluvium = float(weights[silt].sum()) / total
    return rows, alluvium


def _origin(world_dir: str, mask: np.ndarray, area: np.ndarray) -> Tuple[Optional[int], float]:
    import os
    with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as data:
        if "farming_origin" not in data.files:
            return None, 0.0
        origin = np.asarray(data["farming_origin"])
    if origin.shape != mask.shape:
        return None, 0.0
    farmed = mask & (origin >= 0)
    if not farmed.any():
        return None, 0.0
    held = np.bincount(origin[farmed].astype(np.int64), weights=area[farmed])
    best = int(np.argmax(held))
    return best, float(held[best]) / (float(area[mask].sum()) or 1.0)


def _cell_mask(shape: Tuple[int, int], row: int, col: int) -> np.ndarray:
    """A town's own cell and its neighbours, wrapping east to west."""
    mask = np.zeros(shape, dtype=bool)
    for dr in (-1, 0, 1):
        r = row + dr
        if 0 <= r < shape[0]:
            for dc in (-1, 0, 1):
                mask[r, (col + dc) % shape[1]] = True
    return mask


def _area(world_dir: str, shape: Tuple[int, int]) -> np.ndarray:
    from .grid_for import is_flat
    if is_flat(world_dir):
        return np.ones(shape, dtype=np.float64)
    lats = 90.0 - (np.arange(shape[0]) + 0.5) * 180.0 / shape[0]
    return np.broadcast_to(np.cos(np.radians(lats))[:, None], shape).astype(np.float64)


def _land_and_realm(world_dir: str) -> Tuple[np.ndarray, Optional[np.ndarray]]:
    import os
    with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as data:
        land = np.asarray(data["land"], dtype=bool)
        realm = np.asarray(data["realm"]) if "realm" in data.files else None
    return land, realm


def realm_ground(world, fid: str) -> _Ground:
    """The inputs of a realm's sheet (``fid`` the gazetteer's ``C3``)."""
    from .food_web import presence
    ground = _Ground()
    lore = world.lore_realm_by_fid.get(fid) or {}
    realm_id = str(lore.get("id") or "")
    markets = [row for row in world.lore.get("markets") or []
               if isinstance(row, Mapping) and realm_id and str(row.get("realm_id")) == realm_id]
    _gather_markets(ground, markets, None)
    try:
        index = int(str(fid)[1:]) - 1
    except ValueError:
        index = -1
    land, realm = _land_and_realm(world.dir)
    if realm is not None and index >= 0:
        mask = land & (realm == index)
        area = _area(world.dir, mask.shape)
        ground.rocks, ground.alluvium = _rocks(world.dir, mask, area)
        ground.origin, ground.origin_share = _origin(world.dir, mask, area)
        seen = presence(world.dir, only=WILD_IDS)
        for keys in WILD.values():
            for key in keys:
                share = seen.in_realm(key, index)
                if share >= WILD_SHARE:
                    ground.wild[key] = share
    return ground


def town_ground(world, fid: str) -> _Ground:
    """The inputs of a settlement's sheet: its own goods, its market's, the
    wild things at its cell and the rock around it."""
    from .food_web import presence
    ground = _Ground()
    ground.town = True
    markets = [row for row in world.lore.get("markets") or [] if isinstance(row, Mapping)
               and (str(row.get("settlement")) == fid or fid in [str(key) for key in row.get("towns") or ()])]
    _gather_markets(ground, markets, {fid})
    town = world.settlements_by_id.get(fid) or {}
    row, col = town.get("row"), town.get("col")
    if isinstance(row, (int, float)) and isinstance(col, (int, float)):
        land, _realm = _land_and_realm(world.dir)
        mask = _cell_mask(land.shape, int(row), int(col)) & land
        if mask.any():
            area = _area(world.dir, mask.shape)
            ground.rocks, ground.alluvium = _rocks(world.dir, mask, area)
            ground.origin, ground.origin_share = _origin(world.dir, mask, area)
        seen = presence(world.dir, only=WILD_IDS)
        for keys in WILD.values():
            for key in keys:
                if seen.at_town(key, fid):
                    ground.wild[key] = 1.0
    return ground


def _species_of(ground: _Ground, good: str, limit: int = 4) -> List[str]:
    return [key for key, _weight in ground.species.get(good, Counter()).most_common(limit)]


def _made_rows(ground: _Ground, group: str, *, market: bool = False) -> List[Dict[str, Any]]:
    held = ground.market_goods if market else ground.supply
    rows = []
    for good in GOOD_GROUPS.get(group, ()):
        if held.get(good, 0) <= 0 or (market and ground.supply.get(good, 0) > 0):
            continue
        species = _species_of(ground, good) if not market else []
        if len(species) == 1 and str(_species_name(species[0])).casefold()[:4] == str(_good(good)).casefold()[:4]:
            # "cinnamon, from Cinnamon" says nothing twice.
            species = []
        detail: Any = ""
        if species:
            detail = Text("from {names}", names=_named(species))
        elif ground.deposits.get(good) and not market:
            detail = Text("from {names}", names=Joined(ground.deposits[good][:3], ", "))
        rows.append(_row(_good(good), "market" if market else "made", detail))
    return rows


def _wild_rows(ground: _Ground, group: str) -> List[Dict[str, Any]]:
    keys = sorted((key for key in WILD.get(group, ()) if key in ground.wild),
                  key=lambda key: (-ground.wild[key], key))
    return [_row(_species_name(key), "wild", "", None if ground.town else ground.wild[key]) for key in keys]


def _fat_rows(ground: _Ground) -> List[Dict[str, Any]]:
    rows = _made_rows(ground, "fats")
    herds = set(_species_of(ground, "livestock", 8)) | set(_species_of(ground, "dairy", 8))
    if ground.supply.get("dairy"):
        rows.append(_row(Text("butter"), "made",
                         Text("from {names}", names=_named(_species_of(ground, "dairy")))))
    if herds & LARD:
        rows.append(_row(Text("lard"), "made", Text("from {names}", names=_named(sorted(herds & LARD)))))
    if herds & TALLOW:
        rows.append(_row(Text("tallow"), "made", Text("from {names}", names=_named(sorted(herds & TALLOW)))))
    from .species_ranges import MAP_SPECIES_BY_ID
    pressed = sorted({key for good in ("linen", "flax", "cotton", "hemp_rope") for key in _species_of(ground, good)
                      if "oil" in (MAP_SPECIES_BY_ID.get(key, {}).get("uses") or ())})
    if pressed:
        rows.append(_row(Text("seed oil"), "made", Text("pressed from {names}", names=_named(pressed))))
    if "palm" in ground.wild:
        rows.append(_row(Text("palm oil"), "wild", "", None if ground.town else ground.wild["palm"]))
    return rows


def _protein_rows(ground: _Ground) -> List[Dict[str, Any]]:
    rows = _made_rows(ground, "protein")
    herds = set(_species_of(ground, "livestock", 8))
    if herds & EGGS:
        rows.append(_row(Text("eggs"), "made", Text("from {names}", names=_named(sorted(herds & EGGS)))))
    for row in _wild_rows(ground, "protein"):
        rows.append({**row, "detail": Text("hunted")})
    return rows


def _fuel_rows(ground: _Ground) -> List[Dict[str, Any]]:
    rows = _made_rows(ground, "fuel")
    burns = {"timber", "charcoal", "peat", "coal"}
    if not any(ground.supply.get(good) for good in burns) and ground.supply.get("livestock"):
        rows.append(_row(Text("dried dung"), "derived",
                         Text("its markets record no wood, charcoal, peat or coal, but herds")))
    return rows


def _building_rows(ground: _Ground) -> List[Dict[str, Any]]:
    from .lithology import INDEX, ROCKS
    rows = [_row(Text(ROCKS[INDEX[key]][1]), "rock", Text(ROCK_USE.get(key, "building stone")), share)
            for key, share in ground.rocks]
    clay = any(key in CLAY_ROCKS for key, _share in ground.rocks)
    if not clay and ground.alluvium >= 0.15:
        rows.append(_row(Text("river clay"), "rock", Text("clay for brick and pottery"), ground.alluvium))
    rows.extend(_made_rows(ground, "building"))
    timber = _species_of(ground, "timber", 4)
    if timber:
        rows.append({**_row(_good("timber"), "made", Text("from {names}", names=_named(timber))),
                     "timber": [_species_name(key) for key in timber]})
    trees = sorted((key for key in WILD["building"] if key in ground.wild and key not in timber),
                   key=lambda key: (-ground.wild[key], key))
    rows.extend(_row(_species_name(key), "wild", "", None if ground.town else ground.wild[key]) for key in trees)
    return rows


def _trade_rows(ground: _Ground) -> List[Dict[str, Any]]:
    from .markets import GOODS
    rows = []
    for good, buy in ground.buys.items():
        if ground.supply.get(good) or ground.market_goods.get(good):
            continue
        category = GOODS.get(good, ("", ""))[1]
        rank = TRADE_ORDER.index(category) if category in TRADE_ORDER else len(TRADE_ORDER)
        word = str(buy.get("word") or "")
        detail = (Text("from {market}, {price}", market=str(buy.get("from_name") or ""), price=Text(word))
                  if buy.get("from_name") and word in PRICE_ORDER else "")
        rows.append((rank, PRICE_ORDER.get(word, 9), good, _row(_good(good), "trade", detail)))
    rows.sort(key=lambda item: item[:3])
    return [item[3] for item in rows[:MAX_TRADE]]


def _farming_rows(world, ground: _Ground) -> List[Dict[str, Any]]:
    if ground.origin is None:
        return []
    saved = world._json("domestication.json", {}) or {}
    centres = saved.get("centres") or []
    if not 0 <= ground.origin < len(centres):
        return []
    crops = [Text(CROP_WORDS[key]) for key in centres[ground.origin].get("founder_crops") or () if key in CROP_WORDS]
    if not crops:
        return []
    return [_row(Joined(crops, ", "), "farming",
                 Text("the package its fields descend from, on {share}% of its land",
                      share=f"{ground.origin_share * 100:.0f}"))]


def _sheet_groups(world, ground: _Ground, *, town: bool) -> List[Dict[str, Any]]:
    build = {
        "staples": lambda: _made_rows(ground, "staples") + [{**row, "source": "land"}
                                                            for row in _wild_rows(ground, "staples")],
        "protein": lambda: _protein_rows(ground),
        "fats": lambda: _fat_rows(ground),
        "sweet": lambda: _made_rows(ground, "sweet") + _wild_rows(ground, "sweet"),
        "flavour": lambda: _made_rows(ground, "flavour") + _wild_rows(ground, "flavour"),
        "drink": lambda: _made_rows(ground, "drink"),
        "fuel": lambda: _fuel_rows(ground),
        "cloth": lambda: _made_rows(ground, "cloth"),
        "building": lambda: _building_rows(ground),
        "metal": lambda: _made_rows(ground, "metal"),
        "trade": lambda: _trade_rows(ground),
        "farming": lambda: _farming_rows(world, ground),
    }
    groups = []
    for key, title in GROUPS:
        rows = build[key]()
        if town and key not in ("trade", "farming", "building"):
            rows += _made_rows(ground, key, market=True)
        if rows:
            groups.append({"id": key, "title": Text(title), "rows": rows[:MAX_ROWS]})
    return groups


def _labels(groups: Mapping[str, Dict[str, Any]], key: str, limit: int = 3,
            sources: Optional[Iterable[str]] = None) -> List[Any]:
    rows = (groups.get(key) or {}).get("rows") or []
    wanted = set(sources) if sources is not None else None
    return [row["label"] for row in rows if wanted is None or row["source"] in wanted][:limit]


def table_lines(groups: List[Dict[str, Any]]) -> List[Text]:
    """A few sentences a writer can set a scene with, composed only from the
    sheet's own rows."""
    by_id = {group["id"]: group for group in groups}
    lines: List[Text] = []
    staples = _labels(by_id, "staples", 3, ("made", "market", "land"))
    protein = _labels(by_id, "protein", 3, ("made", "market"))
    game = _labels(by_id, "protein", 3, ("wild",))
    fats = _labels(by_id, "fats", 2)
    if staples and protein:
        lines.append(Text("A meal is built on {staples}, with {protein}.", staples=Joined(staples, ", "),
                          protein=Joined(protein, ", ")))
    elif staples:
        lines.append(Text("A meal is built on {staples}.", staples=Joined(staples, ", ")))
    elif protein:
        lines.append(Text("A meal is mostly {protein}.", protein=Joined(protein, ", ")))
    if game:
        lines.append(Text("Hunters bring in {game}.", game=Joined(game, ", ")))
    if fats:
        lines.append(Text("Food is cooked in {fats}.", fats=Joined(fats, ", ")))
    flavour = _labels(by_id, "flavour", 3) + _labels(by_id, "trade", 1, ())
    home = _labels(by_id, "flavour", 3)
    spices_in = [row["label"] for row in (by_id.get("trade") or {}).get("rows") or []
                 if row["label"] in _spice_words()][:2]
    if home and spices_in:
        lines.append(Text("It is seasoned with {home}, and with {bought} bought from afar.",
                          home=Joined(home, ", "), bought=Joined(spices_in, ", ")))
    elif home:
        lines.append(Text("It is seasoned with {home}.", home=Joined(home, ", ")))
    elif spices_in:
        lines.append(Text("What spice there is, {bought}, is bought from afar.", bought=Joined(spices_in, ", ")))
    sweet = _labels(by_id, "sweet", 2)
    if sweet:
        lines.append(Text("Sweetness is {sweet}.", sweet=Joined(sweet, ", ")))
    drink = _labels(by_id, "drink", 3)
    if drink:
        lines.append(Text("People drink {drink}.", drink=Joined(drink, ", ")))
    fuel = _labels(by_id, "fuel", 2)
    if fuel:
        lines.append(Text("Hearths burn {fuel}.", fuel=Joined(fuel, ", ")))
    building = (by_id.get("building") or {}).get("rows") or []
    stone = [row["label"] for row in building if row["source"] == "rock"][:2]
    wood = [name for row in building if row["source"] == "made" and row.get("timber")
            for name in row["timber"]][:2] or [row["label"] for row in building if row["source"] == "wild"][:2]
    if stone and wood:
        lines.append(Text("Walls are of {stone}; beams and doors of {wood}.",
                          stone=Joined(stone, ", "), wood=Joined(wood, ", ")))
    elif stone:
        lines.append(Text("Walls are of {stone}.", stone=Joined(stone, ", ")))
    elif wood:
        lines.append(Text("Houses are built of {wood}.", wood=Joined(wood, ", ")))
    cloth = _labels(by_id, "cloth", 3)
    if cloth:
        lines.append(Text("Clothes are of {cloth}.", cloth=Joined(cloth, ", ")))
    trade = _labels(by_id, "trade", 3)
    if trade:
        lines.append(Text("Merchants bring {goods}.", goods=Joined(trade, ", ")))
    return lines


def _spice_words() -> set:
    return {_good(good) for good in GOOD_GROUPS["flavour"]}


def sheet(world_dir: str, entry_id: str, *, world=None) -> Dict[str, Any]:
    """The cuisine and material-culture sheet for ``realms:C3`` or
    ``cities:t12``. KeyError when the world has no such realm or town."""
    from .gazetteer import _World
    world = world if world is not None else _World(world_dir)
    kind, _, fid = str(entry_id or "").partition(":")
    if kind == "realms":
        name = (world.names.get("realms") or {}).get(fid)
        if not name:
            raise KeyError(Text("No realm of that name in this world."))
        ground = realm_ground(world, fid)
        town = False
    elif kind == "cities":
        place = world.settlements_by_id.get(fid)
        if not place:
            raise KeyError(Text("No settlement of that name in this world."))
        name = place["name"]
        ground = town_ground(world, fid)
        town = True
    else:
        raise KeyError(Text("A cuisine sheet is made for a realm or a settlement."))
    groups = _sheet_groups(world, ground, town=town)
    return {"schema_version": 1, "entry": f"{kind}:{fid}", "kind": "settlement" if town else "realm",
            "name": str(name), "groups": groups, "table": table_lines(groups),
            "sources": {key: Text(label) for key, label in SOURCE_LABELS.items()},
            "caveat": Text(CAVEAT)}


def _row_text(row: Mapping[str, Any], lang: str) -> str:
    text = say(row["label"], lang)
    if row.get("detail"):
        text += f" — {say(row['detail'], lang)}"
    if row.get("share") is not None and row["source"] in ("wild", "land", "rock"):
        text += " " + say(Text("({share}% of the land)", share=f"{row['share'] * 100:.0f}"), lang)
    return text


def markdown(value: Mapping[str, Any], lang: str = "en", *, heading: bool = True, plain: bool = False) -> str:
    """The sheet as Markdown, in interface language ``lang``; ``plain``
    leaves out the emphasis, for the World Bible's text pages."""
    mark = "" if plain else "*"
    lines: List[str] = []
    if heading:
        lines += [f"# {say(Text('Cuisine and material culture: {name}', name=value['name']), lang)}", ""]
    if value.get("table"):
        lines += [f"## {say(Text('On the table'), lang)}", ""]
        lines += [f"- {say(line, lang)}" for line in value["table"]] + [""]
    sources = value.get("sources") or {}
    for group in value.get("groups") or ():
        lines += [f"## {say(group['title'], lang)}", ""]
        for row in group["rows"]:
            source = sources.get(row["source"])
            tail = f" {mark}({say(source, lang)}){mark}" if source else ""
            lines.append(f"- {_row_text(row, lang)}{tail}")
        lines.append("")
    lines.append(f"{mark}{say(value['caveat'], lang)}{mark}")
    return "\n".join(lines).strip() + "\n"


def pdf(value: Mapping[str, Any], lang: str = "en", paper: str = "a4") -> bytes:
    from .print_text import markdown_pdf
    return markdown_pdf(markdown(value, lang), title=str(value["name"]), paper=paper)


def bible_rows(world_dir: str, lang: str = "en") -> List[Tuple[str, str]]:
    """Every realm's sheet for the World Bible: (realm name, its text)."""
    from .gazetteer import _World
    world = _World(world_dir)
    realms = world.names.get("realms") or {}
    rows = []
    for fid in sorted(realms, key=lambda key: (len(str(key)), str(key))):
        try:
            value = sheet(world_dir, f"realms:{fid}", world=world)
        except (KeyError, OSError, ValueError):
            continue
        if value["groups"]:
            rows.append((str(realms[fid]), markdown(value, lang, heading=False, plain=True)))
    return rows
