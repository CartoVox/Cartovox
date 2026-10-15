"""Old world and new: the ocean between landmasses, and what it means.

A tester asked for "more diversity than the two language families generated"
and "a greater separation between the 'old world' and 'new world' to allow for
out-of-contact groups". Worlds drew two to four families at random whatever
their geography, a continent with no founding hearth spoke the tongue of the
nearest hearth across the ocean, and nothing kept peoples on far continents
apart. These pin the pieces that answer it: the ocean gaps (world/contact.py),
families that follow the land (names.NameForge), sea lanes and relations that
respect a divide the author keeps, and the brief that asks for two worlds.
"""
from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest

from world import diplomacy
from world.brief import compile_brief, read_thesis, starter_brief
from world.config import CONFIG
from world.contact import (DIVIDE_GAP_KM, SHORE_LINK_KM, Contact, Landmasses,
                           groups_of, label_landmasses)
from world.lore import LoreForge
from world.names import NameForge
from world.settlement import Settlements
from world.sphere import Grid, jump_flood_distance

#: A toy planet: three blocks of land along the equator. The first and last
#: are about 520 km of sea apart across the map's seam -- more than a coast
#: is settled across, less than an ocean that divides -- and the middle one
#: has seven cells (about 1,800 km) of ocean on either side.
SHAPE = (8, 24)
RADIUS = 1000.0
WEST, MIDDLE, EAST = (0, 3), (10, 13), (20, 23)


def toy_land():
    land = np.zeros(SHAPE, dtype=bool)
    for lo, hi in (WEST, MIDDLE, EAST):
        land[3:5, lo:hi] = True
    return land


def toy_grid():
    return Grid(SHAPE[1], SHAPE[0], RADIUS)


def place(row, col, **extra):
    return {"row": row, "col": col, "coast_distance_km": 1.0, "suitability": 0.5, **extra}


# --- the sea between landmasses ---------------------------------------------

def test_landmasses_join_across_the_map_seam():
    land = np.zeros((4, 10), dtype=bool)
    land[1:3, 0:2] = land[1:3, 8:10] = True
    labels = label_landmasses(land)
    assert labels[1, 0] == labels[1, 9] >= 0
    assert labels[0, 5] == -1


def test_the_gap_is_the_shortest_open_sea_between_coasts():
    grid, land = toy_grid(), toy_land()
    masses = Landmasses(grid, land)
    west, middle = masses.at(3, 1), masses.at(3, 11)
    # Brute force over every pair of land cells.
    a, b = grid.xyz[masses.labels == west], grid.xyz[masses.labels == middle]
    truth = RADIUS * np.arccos(np.clip((a @ b.T).max(), -1, 1))
    assert masses.gap_km[west, middle] == pytest.approx(truth, rel=1e-4)
    assert masses.gap_km[west, middle] > DIVIDE_GAP_KM
    # Across the seam is a sea, not an ocean.
    assert SHORE_LINK_KM < masses.gap_km[west, masses.at(3, 21)] < DIVIDE_GAP_KM


def test_groups_number_in_order_of_their_first_member():
    assert groups_of(5, [(3, 4), (0, 2)]).tolist() == [0, 1, 0, 2, 2]


def test_a_divide_counts_only_where_people_live_on_both_sides():
    grid, land = toy_grid(), toy_land()
    both = Contact(grid, land, "out_of_contact", [place(3, 1), place(3, 11)])
    assert both.worlds == 2 and both.divided
    assert both.unreachable(place(3, 21), place(3, 11))
    assert not both.unreachable(place(3, 21), place(3, 1))
    one = Contact(grid, land, "out_of_contact", [place(3, 1), place(3, 21)])
    assert one.worlds == 1 and not one.divided
    connected = Contact(grid, land, "connected", [place(3, 1), place(3, 11)])
    assert connected.worlds == 2 and not connected.divided
    assert connected.summary()["narrowest_divide_km"] > DIVIDE_GAP_KM


# --- language families follow the land -------------------------------------

def forge(mode, *, relation="related_cluster", family_range=(2, 6), towns=()):
    grid, land = toy_grid(), toy_land()
    cfg = replace(CONFIG, continent_contact=mode, name_family_relation=relation,
                  name_family_min=family_range[0], name_family_max=family_range[1],
                  settled_landmass_min_km2=1.0e4)
    civ = SimpleNamespace(
        cradles=[place(3, 0), place(4, 2)],
        secondary=[place(3, 11, landmass_seat=True), place(4, 21)],
        towns=list(towns), land=land)
    civ.contact = Contact(grid, land, mode, civ.cradles + civ.secondary + civ.towns)
    return NameForge(grid, cfg, civ, 20261015)


def test_a_continent_without_a_hearth_grows_its_own_tongue():
    names = forge("connected")
    # The middle and eastern lands have no cradle; their seats become hearths.
    assert names.hearth_ids == ["C1", "C2", "s1", "s2"]
    families = [language.key for language in names.hearth_lang]
    assert families[2] not in families[:2] and families[3] not in families[:3]
    # Its towns speak its tongue, not that of the nearest cradle overseas.
    assert names.lang_at(4, 12).key == families[2]
    intent = names.language_intent
    assert intent["language_regions"] == 3
    assert intent["geographic_target"] == 3
    assert len(intent["spoken_families"]) == 3


def test_neighbours_on_one_shore_speak_kindred_tongues():
    names = forge("connected")
    # The two cradles stand on one shore, well within one language region:
    # one family, the second a daughter speech.
    rows = names.language_intent["assignments"]
    assert rows[0]["region"] == rows[1]["region"]
    assert rows[1]["inherited_geographically"]
    # The range still has the last word.
    assert len(forge("connected", family_range=(1, 2)).language_intent[
        "spoken_families"]) == 2


def test_out_of_contact_peoples_share_no_family_and_borrow_none():
    names = forge("out_of_contact", relation="related_cluster", family_range=(2, 2))
    rows = {row["hearth_id"]: row for row in names.language_intent["assignments"]}
    middle = rows["s1"]["family"]
    # Two families for three regions: the old world shares one, and the
    # family left over goes across the divide.
    assert middle not in (rows["C1"]["family"], rows["C2"]["family"], rows["s2"]["family"])
    assert rows["C2"]["loan_from"] != middle
    assert rows["s2"]["family"] == rows["C1"]["family"]
    assert names.language_intent["contact"]["divided"] is True
    # A town on the far continent with no hearth of its own is still spoken
    # for from its own side.
    assert names.lang_at(3, 12).key == middle


def test_a_small_island_cut_off_by_the_divide_gets_a_hearth():
    grid = toy_grid()
    land = np.zeros(SHAPE, dtype=bool)
    land[3:5, 0:3] = True
    land[4, 12] = True                    # a lone islet across the ocean
    cfg = replace(CONFIG, continent_contact="out_of_contact")
    civ = SimpleNamespace(cradles=[place(3, 1)], secondary=[], towns=[place(4, 12)],
                          land=land)
    civ.contact = Contact(grid, land, "out_of_contact", civ.cradles + civ.towns)
    names = NameForge(grid, cfg, civ, 7)
    assert names.hearth_ids == ["C1", "t1"]
    assert names.hearth_lang[0].key != names.hearth_lang[1].key


# --- routes and relations respect the divide -------------------------------

def lanes(mode):
    grid, land = toy_grid(), toy_land()
    config = replace(CONFIG, build_roads=False, build_sea_lanes=True,
                     road_coarsen=1, sea_lane_max_km=100000.0,
                     port_max_coast_km=1e9)
    civ = SimpleNamespace(cradles=[place(3, 2)],
                          secondary=[place(3, 20), place(3, 10)])
    civ.contact = Contact(grid, land, mode, civ.cradles + civ.secondary)
    hydrology = SimpleNamespace(max_slope=np.zeros(SHAPE),
                                is_river=np.zeros(SHAPE, dtype=bool))
    settlement = Settlements(grid, config, np.where(land, 100.0, -3000.0), land,
                             hydrology, np.zeros(SHAPE, dtype=np.int16), civ)
    settlement.build_sea_lanes()
    return sorted(sorted(roles) for roles in settlement.sea_lane_roles)


def test_no_generated_sea_lane_crosses_an_ocean_kept_out_of_contact():
    everyone = lanes("connected")
    assert any("s2" in pair for pair in everyone)
    apart = lanes("out_of_contact")
    assert apart and not any("s2" in pair for pair in apart)
    # Distant peoples keep their own tongues but still sail.
    assert lanes("distant") == everyone


def lore_for(mode):
    grid, land = toy_grid(), toy_land()
    seats = [place(3, 1), place(3, 11), place(4, 21)]
    civ = SimpleNamespace(cradles=seats, secondary=[], towns=[])
    civ.contact = Contact(grid, land, mode, seats)
    forge = LoreForge(1, {}, civ, None, None, SimpleNamespace(realm_seats=seats), {})
    realms = [{"id": f"realm_{i + 1}", "name": name, "culture_id": f"c{i}",
               "allies": [], "rivals": []}
              for i, name in enumerate(("Aster", "Brume", "Corvale"))]
    apart = forge._contact_notes(realms, seats)
    return realms, apart


def test_realms_out_of_contact_know_nothing_of_each_other():
    realms, apart = lore_for("out_of_contact")
    assert (0, 1) in apart and (1, 2) in apart and (0, 2) not in apart
    assert realms[1]["out_of_contact_ids"] == ["realm_1", "realm_3"]
    assert "Knows nothing" in realms[1]["known_world"]
    assert "Aster" in realms[1]["known_world"]
    table = diplomacy.generated(realms)
    assert table["realm_1|realm_2"] == "no contact"
    assert table["realm_1|realm_3"] == "neutral"
    lore = {"realms": realms}
    diplomacy.apply(lore, {})
    # Said once, in the realm's own sentence, not listed pair by pair.
    assert not any("No contact" in label for label, _ in diplomacy.notable(realms[1]))
    from world.gazetteer import _relations_section
    section = _relations_section(realms[1])
    assert section is None or not any("No contact" in fact["label"]
                                      for fact in section["facts"])
    # Generated lore off keeps the divide: it is the author's setting.
    lore["generated_lore"] = "none"
    diplomacy.apply(lore, {})
    assert {item["stance"] for item in realms[1]["relations"]} == {"no contact"}


def test_distant_realms_know_of_each_other_by_rumour_only():
    realms, apart = lore_for("distant")
    assert apart == set()
    assert "only by rumour" in realms[1]["known_world"]
    assert "out_of_contact_ids" not in realms[1]
    assert lore_for("connected")[0][1].get("known_world") is None


# --- the brief asks for two worlds ------------------------------------------

def test_two_worlds_and_contact_compile_through_the_brief():
    brief = starter_brief()
    brief["topology"]["ocean_divide"] = "wide"
    brief["civilisation"]["overseas_contact"] = "out_of_contact"
    cfg, brief, _messages = compile_brief(brief, seed=3)
    assert cfg.continent_zones == 2
    assert cfg.continent_zone_gap_km >= 2 * DIVIDE_GAP_KM
    assert cfg.continent_contact == "out_of_contact"
    plain, _brief, _messages = compile_brief(starter_brief(), seed=3)
    assert (plain.continent_zones, plain.continent_contact) == (0, "connected")
    assert plain.name_family_max == 6


@pytest.mark.parametrize("thesis", [
    "An old world and a new world, out of contact for a thousand years.",
    "Somewhere across a vast ocean lies an undiscovered continent.",
])
def test_the_thesis_hears_an_old_world_and_a_new_one(thesis):
    brief = starter_brief()
    brief["thesis"] = thesis
    cues = {(cue["field"], cue["value"]) for cue in read_thesis(brief)["cues"]}
    assert ("topology.ocean_divide", "wide") in cues
    assert ("civilisation.overseas_contact", "out_of_contact") in cues


def test_a_wide_zone_gap_keeps_the_two_worlds_an_ocean_apart():
    from world.preview import structure_for_config
    cfg = replace(CONFIG, seed=5, width=240, height=120, continent_zones=2,
                  continent_zone_gap_km=2600.0)
    grid, tec, _elev, land = structure_for_config(cfg, 5)
    zone = np.argmax(np.einsum("ijk,zk->ijz", grid.xyz,
                               tec.continent_zone_centres), axis=-1)
    mine = land & (zone == 0)
    others, _ = jump_flood_distance(grid, land & (zone == 1))
    # Land may reach 300 km into the moat from either side; a cell of slack.
    assert others[mine].min() > 2600.0 - 2 * 300.0 - 2 * grid.dlat_km
