"""A held pass is a col a road crosses, and every reader counts it by one rule.

Whether it is a chokepoint is measured when it is found and read from the saved
record, never re-derived.
"""
from types import SimpleNamespace

import numpy as np
import pytest

from world.held_passes import (BYPASSED, DEARER_CROSSING, ONLY_CROSSING, attribute_passes,
                               crossing_text, range_crossings_text, range_passes,
                               range_reach_km, strictest)
from world.lore import LoreForge
from world.settlement import (PASS_BYPASS_EASY_EXTRA, PASS_BYPASS_SEARCH_COST,
                              PASS_FLANK_RISE_M, Settlements)
from world.sphere import Grid


def _settlements(elev, roads):
    height, width = elev.shape
    settle = Settlements.__new__(Settlements)
    settle.g = Grid(width, height, 6371.0)
    settle.land = np.ones((height, width), bool)
    settle.elev = elev.astype(float)
    settle.realm = np.zeros((height, width), np.int16)
    settle.roads = [np.asarray(road, int) for road in roads]
    settle.cfg = SimpleNamespace(pass_min_elev_m=900.0, pass_min_climb_m=550.0,
                                 pass_min_separation_km=700.0, road_wall_elev_m=4000.0,
                                 biome_vocabulary="terran")
    # The terrain the roads' own cost reads: flat ground, no rivers or lakes,
    # so height alone makes the ridge dear.
    settle.hyd = SimpleNamespace(max_slope=np.zeros((height, width)),
                                 is_river=np.zeros((height, width)),
                                 lake=np.zeros((height, width), bool))
    settle.biome = np.zeros((height, width), np.int16)
    settle.surface = settle.fant = None
    return settle


def _wall():
    """A north-south wall above the roads' altitude limit, with a 1,500 m col."""
    elev = np.full((180, 360), 200.0)
    elev[60:121, 99:102] = 4500.0
    elev[90, 99:102] = 1500.0
    return elev


def _east_west_road(row, first=88, last=112):
    return [[row, col] for col in range(first, last + 1)]


def test_a_road_crossing_a_ridge_at_its_col_is_a_held_pass():
    elev = np.full((180, 360), 200.0)
    elev[60:121, 99:102] = 3000.0          # a north-south ridge
    elev[89:92, 99:102] = 1500.0           # with a col the road crosses
    forts = _settlements(elev, [_east_west_road(90)]).find_passes()
    assert len(forts) == 1
    fort = forts[0]
    assert fort["row"] == 90 and 99 <= fort["col"] <= 101
    assert fort["elev_m"] == 1500.0 and fort["climb_m"] == 1300.0
    assert min(fort["flank_rise_m"]) >= PASS_FLANK_RISE_M
    # Over a 3,000 m ridge another crossing is possible, at a price.
    assert fort["crossing"] == DEARER_CROSSING
    assert PASS_BYPASS_EASY_EXTRA < fort["bypass_extra_cost"] < PASS_BYPASS_SEARCH_COST - 1.0


@pytest.mark.parametrize("gap_row", [89, 88])
def test_a_col_through_an_unbroken_wall_is_the_only_practical_crossing(gap_row):
    # A lower gap one or two cells aside is the same col, not another
    # crossing: the col's cross-section is closed out to the flank reach.
    elev = _wall()
    elev[gap_row, 99:102] = 1000.0
    road = _east_west_road(90)
    settle = _settlements(elev, [road])
    [fort] = settle.find_passes()
    assert (fort["crossing"], fort["bypass_extra_cost"], fort["bypass_extra_length"]) == (
        ONLY_CROSSING, None, None)
    assert crossing_text(fort) == ("the only practical crossing: no overland route avoids "
                                   "it for less than twice the cost")
    # Measuring the crossing leaves the road as it was.
    assert np.array_equal(settle.roads[0], np.asarray(road, int))


@pytest.mark.parametrize("gap_row,kind", [(87, BYPASSED), (84, DEARER_CROSSING)])
def test_another_col_beyond_the_closed_cross_section_is_measured_as_a_detour(gap_row, kind):
    elev = _wall()
    elev[gap_row, 99:102] = 1500.0
    [fort] = _settlements(elev, [_east_west_road(90)]).find_passes()
    assert fort["crossing"] == kind
    extra = fort["bypass_extra_cost"]
    assert (0.0 < extra <= PASS_BYPASS_EASY_EXTRA if kind == BYPASSED
            else PASS_BYPASS_EASY_EXTRA < extra < PASS_BYPASS_SEARCH_COST - 1.0)
    # Going round by the farther col is longer as well as dearer.
    assert fort["bypass_extra_length"] > 0.0


def _roads_over_one_col(gap_row):
    """A wall with the col at row 90 and another gap at ``gap_row``. The long
    road finds the pass; a short road crosses the same col with its places
    near it; one road ends in the col's cross-section and one turns back in
    it, and neither crosses."""
    elev = _wall()
    elev[gap_row, 99:102] = 1500.0
    ends_in = [[90, 104], [90, 103], [90, 102], [90, 101]]
    turns_back = [[85, 97], [86, 98], [87, 99], [88, 99], [89, 99], [90, 98], [91, 97]]
    settle = _settlements(elev, [_east_west_road(90), _east_west_road(90, 97, 103),
                                 ends_in, turns_back])
    settle.road_ends = [["C1", "C2"], ["t1", "t2"], ["t3", "t4"], ["t5", "t6"]]
    return settle


def test_every_road_over_the_col_is_measured_and_the_pass_reads_the_dearest():
    settle = _roads_over_one_col(87)
    [fort] = settle.find_passes()
    found, short = fort["roads"]
    # The road the pass was found on reads as it did alone.
    [alone] = _settlements(settle.elev, settle.roads[:1]).find_passes()
    assert {key: found[key] for key in ("crossing", "bypass_extra_cost", "bypass_extra_length")} == {
        key: alone[key] for key in ("crossing", "bypass_extra_cost", "bypass_extra_length")}
    assert (found["road"], found["ends"], found["crossing"]) == (0, ["C1", "C2"], BYPASSED)
    # Its places near the col, the short road loses more going round.
    assert (short["road"], short["ends"], short["crossing"]) == (1, ["t1", "t2"], DEARER_CROSSING)
    assert short["bypass_extra_cost"] > found["bypass_extra_cost"]
    assert (fort["crossing"], fort["bypass_extra_cost"], fort["bypass_extra_length"]) == (
        DEARER_CROSSING, short["bypass_extra_cost"], short["bypass_extra_length"])
    more = round(short["bypass_extra_cost"] * 100)
    assert crossing_text(fort) == (f"an alternative crossing costs up to {more}% more "
                                   "for the 2 roads over it")
    assert crossing_text(fort, brief=True) == f"alternative costs up to {more}% more (2 roads)"


def test_a_col_one_of_its_roads_cannot_go_round_is_the_only_practical_crossing_for_it():
    [fort] = _roads_over_one_col(83).find_passes()
    assert [(row["road"], row["crossing"]) for row in fort["roads"]] == [
        (0, DEARER_CROSSING), (1, ONLY_CROSSING)]
    assert (fort["crossing"], fort["bypass_extra_cost"], fort["bypass_extra_length"]) == (
        ONLY_CROSSING, None, None)
    assert crossing_text(fort) == ("the only practical crossing for 1 of the 2 roads over it: "
                                   "no overland route avoids it for less than twice the cost")
    assert crossing_text(fort, brief=True) == "only practical crossing for 1 of 2 roads"
    assert range_crossings_text("Gate Range", [fort]) == (
        "Roads across [[Gate Range]] climb through 1 held pass, the only practical crossing "
        "for 1 of the 2 roads over it: no overland route goes round it for less than twice "
        "the cost.")
    assert range_crossings_text("Gate Range", [fort, {**_GATE, **fort, "col": 1}]) == (
        "Roads across [[Gate Range]] climb through 2 held passes, each the only practical "
        "crossing for at least one road over it, with no overland route round for less "
        "than twice the cost.")


def test_a_pass_reads_the_strictest_of_its_measured_roads():
    easy = {"crossing": BYPASSED, "bypass_extra_cost": 0.1, "bypass_extra_length": 0.2}
    dear = {"crossing": DEARER_CROSSING, "bypass_extra_cost": 0.4, "bypass_extra_length": 0.3}
    dearer = {"crossing": DEARER_CROSSING, "bypass_extra_cost": 0.9, "bypass_extra_length": 0.5}
    only = {"crossing": ONLY_CROSSING, "bypass_extra_cost": None, "bypass_extra_length": None}
    unmeasured = {"crossing": None, "bypass_extra_cost": None, "bypass_extra_length": None}
    assert strictest([easy, dearer, dear, unmeasured]) == dearer
    assert strictest([dearer, only, easy]) == only
    assert strictest([unmeasured]) == strictest([]) == unmeasured
    pass_ = {**easy, "roads": [easy, {**easy, "bypass_extra_cost": 0.004}]}
    assert crossing_text({**pass_, "bypass_extra_cost": 0.004}) == (
        "easily bypassed: an alternative crossing costs no more for the 2 roads over it")
    assert crossing_text(pass_, brief=True) == (
        "easily bypassed (alternative costs up to 10% more, 2 roads)")


def test_a_range_that_ends_beyond_the_col_is_easily_bypassed():
    elev = np.full((180, 360), 200.0)
    elev[86:95, 99:102] = 4500.0
    elev[90, 99:102] = 1500.0
    [fort] = _settlements(elev, [_east_west_road(90)]).find_passes()
    assert fort["crossing"] == BYPASSED
    assert crossing_text(fort, brief=True).startswith("easily bypassed (alternative costs")


def test_a_pass_saved_before_crossings_were_measured_reads_as_not_measured():
    old = {"row": 1, "col": 0, "elev_m": 1500.0, "climb_m": 900.0, "range": "M1"}
    assert crossing_text(old) == "whether another route avoids it was not measured"
    assert crossing_text(old, brief=True) == "not measured"
    assert range_crossings_text("Gate Range", [old]) == (
        "Roads across [[Gate Range]] climb through 1 held pass, a col between higher "
        "ground; whether another route avoids it was not measured.")


def test_a_road_summit_on_a_hillside_is_not_a_pass():
    # The road tops out at 1,500 m with a 3,000 m slope above it to the north,
    # but the ground falls away to the south: a traveller could go round lower.
    elev = np.full((180, 360), 200.0)
    for row, height in ((88, 3000.0), (89, 2500.0), (90, 1500.0), (91, 600.0)):
        elev[row, 95:106] = height
    assert _settlements(elev, [_east_west_road(90)]).find_passes() == []


def test_a_pass_belongs_to_the_range_whose_high_ground_flanks_it():
    grid = Grid(360, 180, 6371.0)                 # cells about 111 km
    ranges = {"M1": np.array([[90, c] for c in range(170, 176)]),
              "M2": np.array([[90, c] for c in range(178, 190)])}
    passes = [{"row": 91, "col": 176},            # beside both: M1's end is nearer
              {"row": 92, "col": 182},            # two cells below M2
              {"row": 60, "col": 180}]            # far from every range
    attribute_passes(passes, ranges, grid)
    assert [row["range"] for row in passes] == ["M1", "M2", None]
    found = range_passes(passes + ["not a pass"], "M2", (180, 360))
    assert [row for row, _lat, _lon in found] == [passes[1]]
    assert range_reach_km({}) == 400.0 and range_reach_km({"length_km": 3000.0}) == 1500.0


def _forge(passes):
    grid = Grid(8, 4, 3200)
    cities = [{"row": 1, "col": 0, "lat": 22.5, "lon": -157.5}]
    names = {"world": "Passes", "cities": {"C1": "Ash"}, "ranges": {"M1": "Gate Range"}}
    settle = SimpleNamespace(g=grid, land=np.ones((4, 8), bool), realm_seats=cities,
                             roads=[], road_ends=[], sea_lanes=[], sea_lane_roles=[],
                             railways=[], railway_ends=[])
    stats = {"planet": {"radius_km": 3200},
             "mountain_ranges": [{"length_km": 2000.0, "area_km2": 1.0e5,
                                  "centroid": "22.5°N 157.5°W"}],
             "passes": passes}
    return LoreForge(7, names, SimpleNamespace(cradles=cities, secondary=[], towns=[]),
                     None, None, settle, stats)


_GATE = {"row": 1, "col": 0, "elev_m": 1500.0, "climb_m": 900.0, "range": "M1"}
_ELSEWHERE = {"row": 1, "col": 1, "elev_m": 1400.0, "climb_m": 800.0, "range": "M9",
              "crossing": ONLY_CROSSING, "bypass_extra_cost": None, "bypass_extra_length": None}


@pytest.mark.parametrize("measured,chokepoints,expected", [
    ({"crossing": ONLY_CROSSING, "bypass_extra_cost": None, "bypass_extra_length": None}, 1,
     "Roads across [[Gate Range]] climb through 1 held pass, the only practical crossing for "
     "its road: no overland route goes round it for less than twice the cost."),
    ({"crossing": DEARER_CROSSING, "bypass_extra_cost": 0.418, "bypass_extra_length": 0.0}, 0,
     "Roads across [[Gate Range]] climb through 1 held pass; going round it by another "
     "crossing costs 42% more."),
    ({"crossing": BYPASSED, "bypass_extra_cost": 0.06, "bypass_extra_length": 0.08}, 0,
     "Roads across [[Gate Range]] climb through 1 held pass, but it is easily bypassed: "
     "another crossing costs 6% more."),
    ({}, 0,
     "Roads across [[Gate Range]] climb through 1 held pass, a col between higher ground; "
     "whether another route avoids it was not measured."),
])
def test_realm_prose_calls_a_pass_a_chokepoint_only_where_it_was_measured_as_one(
        measured, chokepoints, expected):
    # The pass of another range is not counted, chokepoint though it is.
    realm = _forge([{**_GATE, **measured}, _ELSEWHERE])._generate_realms([])[0]
    assert realm["strategic_vulnerability"] == expected
    mountain = next(row for row in realm["pressures"]["nearby_features"] if row["id"] == "M1")
    assert (mountain["held_passes"], mountain["chokepoint_passes"]) == (1, chokepoints)


def test_realm_prose_counts_the_chokepoints_among_several_passes():
    passes = [{**_GATE, "crossing": ONLY_CROSSING},
              {**_GATE, "col": 1, "crossing": BYPASSED, "bypass_extra_cost": 0.1},
              {**_GATE, "col": 2, "crossing": DEARER_CROSSING, "bypass_extra_cost": 0.5}]
    realm = _forge(passes)._generate_realms([])[0]
    assert realm["strategic_vulnerability"] == (
        "Roads across [[Gate Range]] climb through 3 held passes; 1 of them is the only "
        "practical crossing for its road, with no overland route round for less than "
        "twice the cost.")
    assert range_crossings_text("Gate Range", passes[1:]) == (
        "Roads across [[Gate Range]] climb through 2 held passes; another crossing avoids "
        "each, for at most 50% more.")
    assert range_crossings_text("Gate Range", passes[1:2] * 2) == (
        "Roads across [[Gate Range]] climb through 2 held passes, but all are easily "
        "bypassed: another crossing avoids each for at most 10% more.")
    assert range_crossings_text("Gate Range", passes[1:] + [_GATE]) == (
        "Roads across [[Gate Range]] climb through 3 held passes; another crossing avoids "
        "each of the 2 measured for at most 50% more, and 1 was not measured.")


def test_realm_prose_leaves_the_crossing_open_where_no_road_crosses_at_a_pass():

    none = _forge([])._generate_realms([])[0]
    assert "small number of passes" not in none["strategic_vulnerability"]
    assert none["strategic_vulnerability"].startswith(
        "No generated road crosses [[Gate Range]] at a held pass")
    assert next(row for row in none["pressures"]["nearby_features"]
                if row["id"] == "M1")["held_passes"] == 0


@pytest.mark.parametrize("held,chokepoints,expected", [
    (2, None, "the mapped proximity of Gate Range and the 2 held passes its roads cross."),
    (2, 1, "the mapped proximity of Gate Range and the 2 held passes its roads cross, 1 of "
           "them the only practical crossing for a road over it."),
    (2, 2, "the mapped proximity of Gate Range and the 2 held passes its roads cross, 2 of "
           "them the only practical crossing for a road over each."),
    (2, 0, "the mapped proximity of Gate Range and the 2 held passes its roads cross, none "
           "of them measured as a chokepoint."),
    (0, None, "the mapped proximity of Gate Range; usable passes are not recorded"),
])
def test_government_frontier_options_cite_the_recorded_passes(held, chokepoints, expected):
    import json
    realm = {"capital": "Ash", "neighbours": [], "pressures": {"nearby_features": [
        {"id": "M1", "name": "Gate Range", "distance_km": 200,
         **({"held_passes": held} if held else {}),
         **({"chokepoint_passes": chokepoints} if chokepoints is not None else {})}]}}
    LoreForge._enrich_government_alternatives([realm], {"routes": [], "resources": []})
    assert expected in json.dumps(realm["government_alternatives"])


def test_saved_lore_check_recounts_a_realms_held_passes(tmp_path):
    import json
    from world.lore_evidence import check_saved_lore
    from test_transport_facts import example
    from world.export import export_geojson
    from world.transport_facts import write_transport_source
    forge, _ = example()
    forge.settle.realm = np.full((4, 8), -1, np.int16)
    forge.settle.realm[1, 0], forge.settle.realm[1, 7] = 0, 1
    forge.settle.land = np.ones((4, 8), bool)
    forge.names["ranges"] = {"M1": "Gate Range"}
    ranges = [{"length_km": 2000.0, "area_km2": 1.0e5, "centroid": "22.5°N 157.5°W"}]
    passes = [{"row": 1, "col": 0, "elev_m": 1500.0, "climb_m": 900.0, "range": "M1",
               "crossing": ONLY_CROSSING, "bypass_extra_cost": None,
               "bypass_extra_length": None}]
    forge.stats.update(mountain_ranges=ranges, passes=passes)
    realms = forge._generate_realms([])
    lore = {"geographic_evidence_version": 1, "realms": realms,
            "trade": forge._generate_trade_and_resources(realms)}
    summary = {"names": forge.names, "mountain_ranges": ranges, "passes": passes}
    for name, contents in {"world_lore.json": lore, "world_summary.json": summary,
                           "world_config.json": {"radius_km": forge.settle.g.radius_km}}.items():
        (tmp_path / name).write_text(json.dumps(contents))
    write_transport_source(tmp_path, forge.settle, forge.settle.g, forge.names)
    np.savez(tmp_path / "world_data.npz", realm=forge.settle.realm)
    export_geojson(str(tmp_path), forge.settle.g, forge.settle.realm >= 0,
                   SimpleNamespace(), forge.civ, None, forge.settle, forge.names)
    result = check_saved_lore(tmp_path)
    assert result.status == "pass" and result.evidence["held_pass_records"] >= 1, result
    # The chokepoint count is derived from the saved measurement too.
    summary["passes"] = [{**passes[0], "crossing": BYPASSED, "bypass_extra_cost": 0.1}]
    (tmp_path / "world_summary.json").write_text(json.dumps(summary))
    result = check_saved_lore(tmp_path)
    assert result.status == "error"
    assert any("chokepoint passes near Gate Range" in issue
               for issue in result.evidence["issues"])
    summary["passes"] = []
    (tmp_path / "world_summary.json").write_text(json.dumps(summary))
    result = check_saved_lore(tmp_path)
    assert result.status == "error"
    assert any("held passes near Gate Range" in issue for issue in result.evidence["issues"])


def test_the_lore_overlay_places_held_passes_saved_by_their_cell(tmp_path):
    """Passes are saved by grid cell, not latitude and longitude; read through
    the overlay's point lookup alone, none of them reached the lore map."""
    import json
    from world.lore_map import build_lore_overlay
    (tmp_path / "world_summary.json").write_text(json.dumps(
        {"passes": [{"row": 6, "col": 10, "elev_m": 1400, "range": "M1"}], "names": {}}))
    (tmp_path / "world_config.json").write_text(json.dumps({"width": 48, "height": 24}))
    (tmp_path / "world_lore.json").write_text("{}")
    passes = [row for row in build_lore_overlay(str(tmp_path))["features"]
              if row["category"] == "passes"]
    assert [(row["lat"], row["lon"]) for row in passes] == [(41.25, -101.25)]


def test_a_pass_is_named_for_its_range_or_the_town_its_road_leads_to(tmp_path):
    """The owner's disc lettered "Pass 3" over its own name: passes were never
    named, so every map numbered them. A pass is named for the range it
    crosses; another over the same range, or one over no named range, for
    the nearest named town at an end of its roads; a summary's own name
    stands. The lore overlay reads the same rule."""
    import json
    from world.held_passes import pass_names
    from world.lore_map import build_lore_overlay
    summary = {
        "passes": [{"row": 6, "col": 10, "range": "M1", "roads": [{"ends": ["C1", "C2"]}]},
                   {"row": 7, "col": 30, "range": "M1", "roads": [{"ends": ["C1", "C2"]}]},
                   {"row": 7, "col": 31, "range": None, "roads": [{"ends": ["C1", "C2"]}]},
                   {"row": 9, "col": 4, "range": None, "roads": []},
                   {"row": 9, "col": 5, "range": "M2", "name": "The Gate"}],
        "cradles": [{"lat": 41.0, "lon": -100.0}, {"lat": 33.0, "lon": 75.0}],
        "names": {"ranges": {"M1": "The Teeth of Kalun", "M2": "Arvo"},
                  "etymology": {"ranges": {"M1": {"stem": "Kalun"}}},
                  "cities": {"C1": "Wakapara", "C2": "Ururoa's Ford"}}}
    names = pass_names(summary, (24, 48))
    assert names == ["Kalun Pass", "Pass of Ururoa's Ford", "Wakapara Pass", None, "The Gate"]
    (tmp_path / "world_summary.json").write_text(json.dumps(summary))
    (tmp_path / "world_config.json").write_text(json.dumps({"width": 48, "height": 24}))
    (tmp_path / "world_lore.json").write_text("{}")
    lettered = [row["name"] for row in build_lore_overlay(str(tmp_path))["features"]
                if row["category"] == "passes"]
    assert sorted(lettered) == sorted(["Kalun Pass", "Pass of Ururoa's Ford", "Wakapara Pass", "Pass 4",
                                      "The Gate"])
