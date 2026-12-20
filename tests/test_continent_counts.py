"""A continent count is heard, laid down, searched for and measured.

A tester wrote "The world consists of 30 continents ... divided into 5 zones
of 6 continents each ... the other two zones, frosty, lie separate and cannot
be reached", and both the seed search and the seed preview came back with
four to six. The reading never saw "consists of 30 continents", the
geography could not make more than about ten whatever it was asked, and the
search scored a seed with five exactly as badly as one with twenty-nine.
"""
from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest

from world import brief as B
from world.analysis import label_components
from world.config import CONFIG
from world.metrics import evaluate_brief_contract
from world.preview import generate_preview, structure_for_config
from world.search import _quality
from world.settlement import Settlements
from world.sphere import Grid, jump_flood_distance
from world.story_contract import (continent_band, continent_suggestion,
                                  island_note, number_value, zone_reading)
from world.tectonics import ISOLATION_GAP_KM, continent_plan

TESTER = ("The world consists of 30 continents. 30 continents are divided into "
          "5 zones of 6 continents each, each zones having their own landscape "
          "and temperature and features. While there is a way to travel four "
          "zones from one another, the other two zones, frosty lie separate "
          "and cannot be reached.")


# --- numbers, in words and digits -----------------------------------------

@pytest.mark.parametrize(("token", "value"), [
    ("3", 3), ("30", 30), ("thirty", 30), ("Twenty-five", 25),
    ("twenty five", 25), ("a dozen", 12), ("a score", 20), ("seventeen", 17),
    ("seven", 7), ("zero", 0),
])
def test_numbers_are_read_in_words_and_digits(token, value):
    assert number_value(token) == value


@pytest.mark.parametrize(("rule", "band"), [
    ("exactly 3 major continents", (3, 3)),
    ("thirty continents", (30, 30)),
    ("a dozen continents", (12, 12)),
    ("about 30 major continents", (27, 33)),
    ("around twenty continents", (18, 22)),
    ("20 to 30 major continents", (20, 30)),
    ("20-30 continents", (20, 30)),
    ("between twenty and thirty continents", (20, 30)),
])
def test_rules_read_exact_counts_approximate_counts_and_ranges(rule, band):
    assert continent_band(rule) == band


@pytest.mark.parametrize(("thesis", "rule"), [
    ("The world consists of 30 continents.", "about 30 major continents"),
    ("Thirty continents drift apart.", "about 30 major continents"),
    ("A dozen continents ring the equator.", "exactly 12 major continents"),
    ("The world has between 20 and 30 continents.", "20 to 30 major continents"),
    ("Exactly 30 continents.", "exactly 30 major continents"),
    ("Two continents face each other.", "exactly 2 major continents"),
    ("There are about eight continents.", "about 8 major continents"),
])
def test_a_thesis_count_becomes_the_must_have_that_measures_it(thesis, rule):
    cue = continent_suggestion(thesis, [], 140e6)
    assert cue["rule"] == rule
    assert continent_band(cue["rule"]) == tuple(cue["band"])
    assert cue["label"].startswith(rule)


def test_a_large_count_says_what_it_means_on_this_planet():
    cue = continent_suggestion("Thirty continents.", [], 140e6)
    assert "km across" in cue["label"]
    crowded = continent_suggestion("Fifty-five continents.", [], 100e6)
    assert "expect fewer" in crowded["label"]


def test_the_tester_thesis_is_read_as_thirty_continents_in_five_zones():
    reading = B.read_thesis(TESTER, {})
    count = next(cue for cue in reading["cues"]
                 if cue["field"] == "must_have.continent_count")
    assert count["rule"] == "about 30 major continents"
    zones = next(cue for cue in reading["cues"] if cue["kind"] == "setting")
    assert zones["value"] == {"continent_zones": 5, "continent_cold_zones": 2,
                              "continent_isolated_zones": 2}
    assert "no sea lane" in zones["label"]
    notes = " ".join(reading["unsupported"])
    # Four plus the other two is six, not five: said, not guessed.
    assert "add up to 6, not 5" in notes
    # Their own landscape is heard and answered.
    assert "described region" in notes
    # "frosty" belongs to the two zones, not to the planet.
    assert not any(cue["field"] == "climate.temperature"
                   for cue in reading["cues"])


@pytest.mark.parametrize("thesis", [
    "Two groups of nomads fight over the steppe.",
    "Five climate zones band the world.",
    "A cold world of ice and tundra.",
])
def test_other_zones_and_groups_are_not_zones_of_continents(thesis):
    assert zone_reading(thesis) is None
    assert not any(cue["kind"] == "setting" and "continent_zones"
                   in cue["value"] for cue in B.read_thesis(thesis)["cues"])


def test_zones_of_them_read_cold_and_cut_off_from_their_own_clause():
    row = zone_reading("Five zones of continents, two of them polar and "
                       "unreachable.")
    assert (row["zones"], row["cold"], row["isolated"]) == (5, 2, 2)


def test_a_count_of_islands_is_answered_not_passed_over():
    reading = B.read_thesis("An archipelago of hundreds of islands.")
    assert any(cue["value"] == "archipelago" for cue in reading["cues"])
    assert island_note("An archipelago of hundreds of islands.") in \
        reading["unsupported"]


def test_a_thesis_without_counts_reads_as_it_always_did():
    reading = B.read_thesis(B.EXAMPLE_THESES["balanced"], {})
    assert not any(cue["field"].startswith("settings.continent")
                   for cue in reading["cues"])
    assert not any("zones" in note or "islands" in note
                   for note in reading["unsupported"])


# --- the count reaches the geography and the search ------------------------

def test_the_must_have_count_is_what_the_geography_aims_at():
    _, compiled = B.brief_overrides({"must_have": ["about 30 major continents"]})
    assert compiled["continent_target"] == 30
    _, compiled = B.brief_overrides({"must_have": ["20 to 30 major continents"]})
    assert compiled["continent_target"] == 25
    _, compiled = B.brief_overrides({})
    assert "continent_target" not in compiled
    assert continent_plan(CONFIG) is None


def _metrics(count):
    return dict(major_continent_count=count, largest_land_share=.2,
                island_count=10, inland_sea_area_mkm2=0., coast_complexity=30,
                twin_mass_ratio=.3, polar_land_share=.1,
                tropical_land_share=.2, shape_signature=[0] * 288)


def test_the_search_ranks_a_near_miss_above_a_far_one():
    brief = B.starter_brief()
    brief["must_have"] = ["about 30 major continents"]
    scores = {}
    for count in (5, 20, 26, 30):
        contract = evaluate_brief_contract(brief, _metrics(count))
        scores[count] = _quality({"contract": contract,
                                  "metrics": _metrics(count)})
    assert scores[30] > scores[26] > scores[20] > scores[5]
    # The silhouette's own "three to seven" does not mark thirty a miss.
    assert evaluate_brief_contract(brief, _metrics(30))["status"] == "match"


# --- what the geography actually makes -----------------------------------

def _count(target, seed, **extra):
    preview = generate_preview(seed, width=240, height=120, include_image=False,
                               overrides={"continent_target": target, **extra})
    return preview["metrics"]["major_continent_count"]


@pytest.mark.parametrize("target", [2, 6, 12, 20, 30])
def test_the_geography_lands_near_the_count_it_was_asked_for(target):
    counts = [_count(target, seed) for seed in (1, 2, 3)]
    assert abs(np.mean(counts) - target) <= max(1.0, 0.15 * target), counts
    assert all(abs(count - target) <= max(1, 0.25 * target)
               for count in counts), counts


def test_frosty_zones_sit_at_the_poles_beyond_every_other_coast():
    cfg = replace(CONFIG, seed=3, width=240, height=120, continent_target=30,
                  continent_zones=5, continent_cold_zones=2,
                  continent_isolated_zones=2)
    grid, tec, _elev, land = structure_for_config(cfg, 3)
    zone = np.argmax(np.einsum("ijk,zk->ijz", grid.xyz,
                               tec.continent_zone_centres), axis=-1)
    assert list(tec.continent_zone_isolated) == [True, True, False, False,
                                                 False]
    for z in (0, 1):
        mine = land & (zone == z)
        assert mine.any()
        assert np.abs(grid.lat2d_deg[mine]).mean() > 60.0
        others, _ = jump_flood_distance(grid, land & (zone != z))
        # Measured land to land on the true sphere, with a cell of slack.
        assert others[mine].min() > ISOLATION_GAP_KM - 2 * grid.dlat_km
    _, comps = label_components(grid, land, min_area_km2=4e4)
    assert sum(c["area_km2"] >= 2e6 for c in comps) >= 24


def _ghost_ridge_cells(elev, land):
    """Thin shallow ridges standing in deep ocean, in components of 8+ cells.

    A cell counts when it is sea shallower than 1,000 m with water deeper
    than 3,000 m on opposite sides (west and east, or north and south)
    within three cells. Arcs and coastal fringes make a background of these
    on every world; a submerged continent's outline makes hundreds more.
    """
    deep = elev < -3000.0
    west, east = np.zeros_like(deep), np.zeros_like(deep)
    north, south = np.zeros_like(deep), np.zeros_like(deep)
    for k in (1, 2, 3):
        west |= np.roll(deep, k, axis=1)
        east |= np.roll(deep, -k, axis=1)
        north[k:] |= deep[:-k]
        south[:-k] |= deep[k:]
    ridge = ~land & (elev > -1000.0) & ((west & east) | (north & south))
    labels = -np.ones(ridge.shape, dtype=np.int64)
    sizes = []
    for start in zip(*np.nonzero(ridge)):
        if labels[start] >= 0:
            continue
        labels[start] = len(sizes)
        stack, size = [start], 0
        while stack:
            row, col = stack.pop()
            size += 1
            for dr in (-1, 0, 1):
                for dc in (-1, 0, 1):
                    r, c = row + dr, (col + dc) % ridge.shape[1]
                    if 0 <= r < ridge.shape[0] and ridge[r, c] and labels[r, c] < 0:
                        labels[r, c] = len(sizes)
                        stack.append((r, c))
        sizes.append(size)
    return sum(size for size in sizes if size >= 8)


def test_an_arm_cut_off_by_a_moat_sinks_with_its_margin():
    # Owner, 22 October: "someone submerged a continent and only its borders
    # are above water". The cut-off arm's crust went under, but its slope,
    # a few tens of kilometres below zero, was lifted by the coast warp into
    # a ring of shelf at about -400 m in -4,800 m ocean. This seed drew 875
    # such cells before; worlds without a count draw 130 to 250.
    cfg = replace(CONFIG, seed=2, width=360, height=180, continent_target=12,
                  continent_zones=3)
    _grid, _tec, elev, land = structure_for_config(cfg, 2)
    assert _ghost_ridge_cells(elev, land) < 300


def test_no_sea_lane_reaches_a_zone_set_beyond_reach():
    shape = (8, 24)
    grid = Grid(shape[1], shape[0], 1000.0)
    land = np.zeros(shape, dtype=bool)
    land[:, 0:3] = land[:, 10:13] = land[:, 20:23] = True
    config = replace(CONFIG, build_roads=False, build_sea_lanes=True,
                     road_coarsen=1, sea_lane_max_km=100000.0,
                     port_max_coast_km=1e9)
    civilization = SimpleNamespace(
        cradles=[{"row": 3, "col": 2, "coast_distance_km": 1.0}],
        secondary=[{"row": 3, "col": 20, "coast_distance_km": 1.0},
                   {"row": 3, "col": 10, "coast_distance_km": 1.0}])
    hydrology = SimpleNamespace(
        max_slope=np.zeros(shape), is_river=np.zeros(shape, dtype=bool))
    centres = np.array([grid.xyz[3, col] for col in (1, 11, 21)])

    def lanes(zones):
        settlement = Settlements(
            grid, config, np.where(land, 100.0, -3000.0), land, hydrology,
            np.zeros(shape, dtype=np.int16), civilization, zones=zones)
        settlement.build_sea_lanes()
        return sorted(sorted(roles) for roles in settlement.sea_lane_roles)

    everyone = lanes(None)
    cut_off = lanes((centres, [False, True, False]))
    assert any("s2" in pair for pair in everyone)
    assert cut_off and not any("s2" in pair for pair in cut_off)


# --- one island definition, one continent threshold -----------------------

def test_islands_are_counted_from_the_size_the_author_is_told(tmp_path):
    import json
    from unittest.mock import patch
    from world.analysis import (CONTINENT_MIN_AREA_KM2, ISLAND_DEFINITION,
                                ISLAND_MIN_AREA_KM2, landmass_counts)
    from world.manager import get_world
    from world.metrics import describe_brief_contract
    from world.story_contract import CONTINENT_METHOD, island_note
    assert landmass_counts([3e6, 2e6, 1.9e6, 4e4, 39_999, 8_000]) == (2, 2)
    # The thesis reading, the search's method and the card say one size.
    assert f"{ISLAND_MIN_AREA_KM2:,.0f} km²" in island_note("hundreds of islands")
    assert f"{CONTINENT_MIN_AREA_KM2 / 1e6:g} million km²" in CONTINENT_METHOD
    assert describe_brief_contract({})["island_definition"] == ISLAND_DEFINITION
    # The saved world's landmass list runs down to 8,000 km² so that small
    # islands can be named; the library counted all of them as islands.
    folder = tmp_path / "world_islands"
    folder.mkdir()
    (folder / "world.json").write_text("{}")
    (folder / "world_summary.json").write_text(json.dumps({"landmasses": [
        {"area_km2": area} for area in (3e6, 2.5e6, 1.2e6, 6e4, 4e4, 3e4, 9e3)]}))
    with patch("world.paths.worlds_root", return_value=tmp_path):
        stats = get_world(folder.name)["stats"]
    assert (stats["continent_count"], stats["island_count"]) == (2, 3)
    # ...and says what each count counts, beside the list's own rows.
    assert stats["listed_island_count"] == 5
    assert (stats["island_min_area_km2"], stats["listed_min_area_km2"]) == (4e4, 8e3)


def test_the_library_says_what_its_island_counts_count():
    """The audit: the Library said "1 island" while the landmass table listed
    thirteen; both were right, at sizes nobody was told."""
    import json
    import shutil
    import subprocess
    from pathlib import Path
    module = (Path(__file__).resolve().parents[1] / "web" / "library.js").as_posix()
    node = shutil.which("node")
    if not node:
        pytest.skip("node is required to exercise browser modules")
    script = """
      const library = require(MODULE);
      const hero = { innerHTML: '', hidden: true, querySelectorAll: () => [] };
      // The figures are in World details since the Library brought records
      // together (1d0ddfe0f), not on the hero.
      const drawer = { innerHTML: '', hidden: true, dataset: {}, scrollTop: 0,
        querySelector: () => null, querySelectorAll: () => [], replaceChildren() {} };
      const nodes = { 'library-continue': hero, 'library-details': drawer };
      const world = { id: 'd', name: 'D', ready: true, updated_at: 1, stats: {
        continent_count: 5, island_count: 1, listed_island_count: 13,
        island_min_area_km2: 40000, listed_min_area_km2: 8000 } };
      const state = {};
      const controller = library.create({
        document: { getElementById: id => nodes[id] || null, dispatchEvent() {} },
        state, elements: { archiveGrid: { innerHTML: '', querySelectorAll: () => [] } },
        value: v => Number(v).toLocaleString('en-GB'), displayUnit: (kind, v) => `${Number(v).toLocaleString('en-GB')} km²`,
      });
      controller.render([world]);
      state.savedWorlds = state.savedWorlds || [world];
      controller.showDetails('d');
      process.stdout.write(JSON.stringify(drawer.innerHTML));
    """.replace("MODULE", json.dumps(module))
    out = subprocess.run([node, "-e", script], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    html = json.loads(out.stdout)
    # The count is a figure under the world's name; what it counts is its note.
    assert ("<dt>Continents</dt><dd>5<small class=\"library-continue-figure-note\">"
            "1 island over 40,000 km² · 13 over 8,000 km²</small></dd>") in html


def test_the_search_counts_islands_with_the_same_definition():
    preview = generate_preview(7, width=240, height=120, include_image=False)
    assert preview["stats"]["island_count"] == preview["metrics"]["island_count"]
    assert preview["stats"]["continent_count"] == preview["metrics"]["major_continent_count"]
    # Whether it keeps its promise is the search's to say, against the brief.
    assert "contract" not in preview and "story_affordances" not in preview
