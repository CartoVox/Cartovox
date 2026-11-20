"""Specific goods and named specialties: what the ground around a town makes, and what it is known for."""
import json

import numpy as np
import pytest

from world import goods, markets, provinces
from world.species_ranges import Habitat, species_by_id
from tests.test_provinces import world as province_world


def _site(**extra):
    return {"temp": 16.0, "warmest": 26.0, "coldest": 6.0, "precip": 480, "elevation": 300,
            "rugged": 0.2, "water": False, **extra}


def test_a_vineyard_town_on_warm_dry_slopes_makes_wine_and_is_known_for_a_named_red():
    place = {"biome": "Mediterranean woodland", "kind": "rain-fed agrarian heartland"}
    evidence = {"species": {"grape": 0.92, "wheat": 0.7, "olive": 0.6}, "site": _site()}
    made, why = markets.goods_at(place, evidence)
    assert "wine" in made and "grain" in made and "oil" in made
    assert why["wine"]["species"] == "grape"
    record = markets._specialty("t3", place, made, why, evidence)
    assert record["good"] == "wine" and record["noun"] == "red"
    assert record["description"] == "a heavy, sun-sweet red from hot, dry hillsides"
    assert markets.specialty_name(record, "Vaniath") == "Vaniath red"
    # The same vines in volcanic ground make a dark, mineral wine instead.
    volcanic = {**evidence, "site": _site(bedrock="volcanic_arc")}
    record = markets._specialty("t3", place, made, why, volcanic)
    assert markets.specialty_name(record, "Vaniath") == "Vaniath black"
    assert "volcanic slopes" in record["description"]


def test_a_cold_barley_and_hops_town_brews_ale_where_the_grape_will_not_ripen():
    place = {"biome": "Temperate broadleaf forest", "kind": "rain-fed agrarian heartland"}
    hops = {"species": {"barley": 0.85, "hops": 0.7}, "site": _site(temp=8.0, warmest=18.0, precip=800)}
    made, why = markets.goods_at(place, hops)
    assert "beer" in made and "wine" not in made
    record = markets._specialty("t1", place, made, why, hops)
    assert record["good"] == "beer" and record["noun"] == "pale ale"
    assert markets.specialty_name(record, "Askdun") == "Askdun pale ale"
    cold = {"species": {"barley": 0.85}, "site": _site(temp=3.0, warmest=14.0, precip=700)}
    made, why = markets.goods_at(place, cold)
    assert markets.specialty_name(markets._specialty("t1", place, made, why, cold), "Askdun") == "Askdun black ale"
    # Where the vines ripen, the same barley makes grain, not ale.
    wine = {"species": {"barley": 0.85, "grape": 0.8}, "site": _site()}
    made, _why = markets.goods_at(place, wine)
    assert "beer" not in made and "wine" in made


def test_a_town_gives_itself_to_the_three_crops_its_ground_suits_best():
    place = {"biome": "Tropical rainforest", "kind": "rain-fed agrarian heartland"}
    evidence = {"species": {"cinnamon": 0.95, "black_pepper": 0.9, "clove": 0.85, "nutmeg": 0.8,
                            "vanilla": 0.7, "sugarcane": 0.6}, "site": _site(temp=26.0, precip=2600)}
    made, _why = markets.goods_at(place, evidence)
    assert {"cinnamon", "pepper", "cloves"} <= set(made)
    assert not {"nutmeg", "vanilla", "sugar", "spirits"} & set(made)
    # The broad "spices" of the biome give way to what the ground names.
    assert "spices" not in made and "hardwoods" in made
    pastoral = {"biome": "Cold steppe", "kind": "steppe margin / pastoral"}
    made, _why = markets.goods_at(pastoral, {"species": {"grape": 0.9, "honeybee": 0.9, "sheep": 0.9},
                                             "site": _site(temp=6.0)})
    assert "wine" not in made and "wool" in made and {"honey", "mead"} <= set(made)


def test_sugar_is_distilled_into_rum_and_a_port_brings_in_what_lives_off_it():
    place = {"biome": "Tropical savanna", "kind": "maritime / archipelagic", "port": True}
    evidence = {"species": {"sugarcane": 0.8}, "sea": {"pearl_oyster": 0.9, "murex": 0.3, "whale": 0.6, "warm_water_fish": 0.8},
                "site": _site(temp=25.0)}
    made, why = markets.goods_at(place, evidence)
    assert {"sugar", "spirits", "pearls", "shells", "whale_oil", "fish"} <= set(made)
    assert "purple_dye" not in made
    assert why["spirits"]["still"] == "cane"
    # A town that is no port has no boats to bring them in.
    made, _why = markets.goods_at({**place, "port": False}, evidence)
    assert "pearls" not in made


def test_furs_come_from_snow_country_not_from_every_wolf_and_great_cat():
    """Wolves and great cats range far into warm country, so furs were
    credited to 437 of 441 settlements of a warm world."""
    place = {"biome": "Tropical savanna", "kind": "rain-fed agrarian heartland"}
    warm = {"species": {"wolf": 0.9, "great_cat": 0.8}, "site": _site(temp=24.0, coldest=16.0)}
    made, why = markets.goods_at(place, warm)
    assert "furs" not in made and "furs" not in why
    mild = {"species": {"wolf": 0.9, "bear": 0.7}, "site": _site(temp=10.0, coldest=2.0)}
    assert "furs" not in markets.goods_at(place, mild)[0]
    snow = {"species": {"wolf": 0.9, "beaver": 0.7}, "site": _site(temp=3.0, coldest=-8.0)}
    made, why = markets.goods_at({"biome": "Boreal forest", "kind": "highland basin"}, snow)
    assert "furs" in made and why["furs"]["species"] == "wolf"


def test_wood_is_pulped_with_a_chemical_and_paper_needs_pulp_or_rags():
    """Any timber made both cellulose pulp and paper: 42 of 42 markets."""
    timber = {"timber": 3}
    markets.manufacture(timber)
    assert {"charcoal", "lumber"} <= timber.keys() and not {"cellulose", "paper"} & timber.keys()
    for chemical in ({"sulphur": 1}, {"potash": 1}, {"limestone": 1}):
        supply = {"timber": 3, **chemical}
        markets.manufacture(supply)
        assert {"cellulose", "paper"} <= supply.keys(), chemical
    rags = {"timber": 1, "linen": 1}
    markets.manufacture(rags)
    assert "paper" in rags and "cellulose" not in rags


def test_silk_needs_the_silkworm_and_the_silkworm_needs_the_mulberry():
    rows, cols = 18, 36
    lat = np.linspace(85, -85, rows)[:, None] * np.ones((1, cols))
    temp = (28.0 - 0.45 * np.abs(lat)).astype(np.float32)
    fields = {
        "elevation": np.full((rows, cols), 200.0, np.float32), "land": np.ones((rows, cols), bool),
        "temp_annual": temp, "temp_warmest": temp + 6, "temp_coldest": temp - 6,
        "precip_annual": np.full((rows, cols), 1200.0, np.float32), "canopy": np.full((rows, cols), 0.3, np.float32),
        "soil_fertility": np.full((rows, cols), 0.7, np.float32), "soil_drainage": np.full((rows, cols), 0.6, np.float32),
        "is_river": np.zeros((rows, cols), bool), "lake": np.zeros((rows, cols), bool),
        "drainage_km2": np.zeros((rows, cols), np.float32), "biome_id": np.full((rows, cols), 12, np.int16),
    }
    habitat = Habitat(fields)
    silkworm, mulberry = habitat.suitability(species_by_id("silkworm")), habitat.suitability(species_by_id("mulberry"))
    assert (silkworm <= mulberry + 1e-6).all() and silkworm.max() >= markets.GROWS
    place = {"kind": "river-valley irrigation"}
    assert "silk" not in markets.goods_at(place, {"species": {"mulberry": 0.9}, "site": _site()})[0]
    assert "silk" in markets.goods_at(place, {"species": {"mulberry": 0.9, "silkworm": 0.8}, "site": _site()})[0]


def _marketed(ground=None):
    realm, elevation, summary, lore = province_world()
    for row in summary["towns"] + summary["cradles"] + summary["secondary_centres"]:
        row.update({"biome": "Temperate grassland", "kind": "rain-fed agrarian heartland"})
    geometry, _raster = provinces.divide(realm, elevation, None, summary, lore, radius_km=6100.0, seed=7)
    rows = markets.generated(lore, summary, geometry["realms"], summary["names"], radius_km=2000.0, ground=ground)
    lore["markets"] = rows
    return summary, lore


def _ground(**places):
    return {"species_known": True, "deposits_known": True,
            "places": {key: {"site": _site(), **value} for key, value in places.items()}}


def test_copper_and_tin_workings_within_reach_of_each_other_are_cast_into_bronze():
    tin = {"minerals": [{"mineral": "tin", "grade": "rich", "name": "Varkesh Tin Mines",
                         "reason": "tin-bearing granite where two plates collided"}]}
    copper = {"minerals": [{"mineral": "copper", "grade": "workable", "name": "The Copper Hills of Brack"}]}
    # Copper at the capital, tin at Brack 980 km off (this world saved no
    # routes, so the straight line stands in for one): the bronze is cast at
    # the capital's own copper with Brack's tin, and costs Brack's distance.
    summary, lore = _marketed(_ground(t1=tin, C1=copper))
    markets.apply(lore, {}, summary["names"])
    by_id = {row["id"]: row for row in lore["markets"]}
    capital, east = by_id["market_C1"], by_id["market_s1"]
    assert {"tin", "copper", "bronze"} <= set(capital["supply"])
    assert "bronze" not in east["supply"]
    assert capital["prices"]["bronze"]["word"] == "fair" and capital["prices"]["bronze"]["origin"] == "t1"
    # Sharing a market is not enough: the two workings must meet. Brack and
    # Cole both bring their metal to the capital but lie 1,676 km apart.
    summary, lore = _marketed(_ground(t1=tin, t2=copper))
    capital = lore["markets"][0]
    assert {"tin", "copper"} <= set(capital["supply"]) and "bronze" not in capital["supply"]
    # Tin alone makes no bronze.
    summary, lore = _marketed(_ground(t1=tin))
    assert "bronze" not in lore["markets"][0]["supply"]


def test_a_market_weaves_its_towns_wool_saws_their_timber_and_names_what_they_are_known_for():
    vines = {"species": {"grape": 0.9, "sheep": 0.9, "oak": 0.8}}
    summary, lore = _marketed(_ground(C1=vines, t1={"species": {"sheep": 0.8, "saffron": 0.7},
                                                     "site": _site(elevation=1200)}))
    markets.apply(lore, {}, summary["names"])
    capital = next(row for row in lore["markets"] if row["id"] == "market_C1")
    assert {"textiles", "lumber", "dyed_cloth"} <= set(capital["supply"])
    names = {item["settlement"]: item["name"] for item in capital["specialties"]}
    assert names["C1"] == "Aldhaven red" and names["t1"] == "the saffron of the Brack hills"
    assert capital["famous_for"] == "Aldhaven red"
    assert markets.specialty_of(lore, "t1")["good"] == "saffron"
    trade = markets.realm_trade(lore, "realm_a")
    assert "Aldhaven red" in trade["specialties"]


def test_the_authors_changes_still_apply_and_a_struck_good_takes_its_specialty():
    summary, lore = _marketed(_ground(C1={"species": {"grape": 0.9}}, t1={"species": {"barley": 0.8}}))
    markets.apply(lore, {"edits": {"market_C1": {"removed": ["wine"], "added": ["silk"],
                                                  "famous_for": "The autumn fair"}}},
                  {"cities": {"C1": "Newhaven", "t1": "Brackwater"}})
    capital = next(row for row in lore["markets"] if row["id"] == "market_C1")
    assert "wine" not in capital["supply"] and "silk" in capital["supply"]
    assert capital["famous_for"] == "The autumn fair"
    assert [item["name"] for item in capital["specialties"]] == ["Brackwater brown ale"]
    assert markets.specialty_of(lore, "C1") is None
    # Taking the edit away gives the world's goods and the wine back, under the town's name as it stands.
    markets.apply(lore, {}, {"cities": {"C1": "Newhaven"}})
    capital = next(row for row in lore["markets"] if row["id"] == "market_C1")
    assert capital["famous_for"] == "Newhaven red" and "wine" in capital["supply"]


def test_without_species_or_deposits_a_world_keeps_the_goods_of_its_summarys_words(tmp_path):
    from tests.professionalization_world import build_professionalization_world
    world_dir = build_professionalization_world(tmp_path)
    summary = json.loads((world_dir / "world_summary.json").read_text())
    rows = {f"C{index}": row for index, row in enumerate(summary["cradles"], 1)}
    reading = goods.read(str(world_dir), rows)
    # This fixture saves no canopy or soils, so the species ranges cannot be read.
    assert reading["species_known"] is False
    for key, row in rows.items():
        made, _why = markets.goods_at(row, reading["places"][key], species_known=False,
                                      deposits_known=reading["deposits_known"])
        expected = [good for good in markets.made_at(row)
                    if not (reading["deposits_known"] and good in markets._DEPOSITS_DECIDE)]
        assert made[:len(expected)] == expected
    assert markets.made_at({"biome": "Mediterranean woodland", "port": True}) == ["wine", "oil", "fruit", "fish"]


def test_the_same_world_reads_the_same_goods_and_the_same_names(tmp_path):
    from tests.professionalization_world import build_professionalization_world
    world_dir = build_professionalization_world(tmp_path)
    with np.load(world_dir / "world_data.npz") as data:
        fields = {name: data[name] for name in data.files}
    shape = fields["elevation"].shape
    fields.update(canopy=np.full(shape, 0.3, np.float32), soil_fertility=np.full(shape, 0.7, np.float32),
                  soil_drainage=np.full(shape, 0.6, np.float32))
    np.savez_compressed(world_dir / "world_data.npz", **fields)
    summary = json.loads((world_dir / "world_summary.json").read_text())
    realms = {"realm_1": ["C1"], "realm_2": ["C2", "s1"]} if len(summary["cradles"]) > 1 else {"realm_1": ["C1", "s1"]}
    first = markets.generated({}, summary, realms, summary["names"], world_dir=str(world_dir))
    goods._sample.cache_clear()
    goods._MINERALS.clear()
    again = markets.generated({}, summary, realms, summary["names"], world_dir=str(world_dir))
    assert json.dumps(first, sort_keys=True) == json.dumps(again, sort_keys=True)
    reading = goods.read(str(world_dir), {"C1": summary["cradles"][0]})
    assert reading["species_known"] is True and reading["places"]["C1"]["species"]
    assert "grain" in {good for row in first for good in row["supply"]}


def test_the_market_editor_groups_the_goods():
    options = markets.options()
    assert [row["id"] for row in options] == list(markets.GOODS)
    order = [row["category"] for row in options]
    groups = [key for key, _label in markets.CATEGORIES]
    # Every good in a known group, the groups in the editor's order and each in one run.
    assert set(order) == set(groups)
    runs = [group for index, group in enumerate(order) if index == 0 or order[index - 1] != group]
    assert runs == groups
    assert {row["category_label"] for row in options} == set(markets.CATEGORY_LABELS.values())
    assert markets.categories()[1] == {"id": "drinks", "label": "Drinks"}
    for good in ("wine", "beer", "mead", "cider", "rice_wine", "spirits", "tea", "coffee", "cacao", "cotton",
                 "linen", "silk", "hemp_rope", "textiles", "dyed_cloth", "lumber", "cinnamon", "saffron", "pepper",
                 "cloves", "nutmeg", "vanilla", "cardamom", "sugar", "honey", "tobacco", "pearls", "coral",
                 "purple_dye", "whale_oil", "tin", "silver", "gold", "lead", "mercury", "bronze", "amethyst",
                 "emerald", "ruby", "sapphire", "diamond", "jade", "turquoise", "opal", "garnet", "amber",
                 "marble", "obsidian", "alum", "saltpetre", "spices", "bullion", "shells", "flax", "dyes"):
        assert good in markets.GOODS, good
    from world.deposits import MINERAL_IDS
    # Every worked deposit is a good, by its own id or by the markets' map
    # (oil sells as pitch; gas is not carried to market).
    goods = {markets.DEPOSIT_GOODS.get(mineral, mineral) for mineral in MINERAL_IDS}
    assert goods - {None} <= set(markets.GOODS)
    assert markets.DEPOSIT_GOODS["petroleum"] == "pitch"


@pytest.mark.parametrize("good", sorted(markets._SPECIALTY_RANK))
def test_every_specialty_has_a_name_and_a_line(good):
    reason = {"deposit": {"name": "The Stone Hills of Brack", "grade": "rich", "reason": "old rock"}} \
        if markets._SPECIALTY_RANK[good] == 2 else {}
    noun, form, line = markets._description("t1", good, {}, _site(), reason)
    assert noun and line and form in ("town", "of_town", "of_hills")
    assert markets.specialty_name({"good": good, "noun": noun, "form": form}, "Brack")


def test_saved_goods_reuse_only_unchanged_settlement_windows(tmp_path, monkeypatch):
    from world.species_ranges import REQUIRED_FIELDS

    shape = (36, 72)
    fields = {name: np.ones(shape, dtype=np.float32) for name in REQUIRED_FIELDS}
    fields.update(elevation=np.full(shape, 300, np.float32),
                  land=np.ones(shape, dtype=bool),
                  temp_annual=np.full(shape, 22, np.float32),
                  temp_warmest=np.full(shape, 28, np.float32),
                  temp_coldest=np.full(shape, 15, np.float32),
                  precip_annual=np.full(shape, 900, np.float32),
                  is_river=np.zeros(shape, bool), lake=np.zeros(shape, bool))
    archive = tmp_path / 'world_data.npz'
    np.savez(archive, **fields)
    west, east = (18, 10), (18, 45)
    args = ((west, east), frozenset(), 6100.)
    before = goods._sample(str(archive), ('before',), *args)
    fields['temp_annual'][west] = -20.
    np.savez(archive, **fields)
    called = []
    at_cells = Habitat.at_cells

    def samples(self, rows, columns):
        called.extend(zip(rows.tolist(), columns.tolist()))
        return at_cells(self, rows, columns)

    monkeypatch.setattr(Habitat, 'at_cells', samples)
    after = goods._sample(str(archive), ('after',), *args)
    assert set(called) == {west}
    assert before[east] == after[east]
    assert before[west]['site']['temp'] != after[west]['site']['temp']
