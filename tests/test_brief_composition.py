"""How a world's settings are composed: land shape, planet, brief, Advanced.

Two decisions the author approved on 2026-10-11 (world/composition.py):

* the author's explicit brief choices win over the planet type; the planet
  and the land shape fill only what the brief leaves on its middle, and the
  reading says which of them set each value;
* a graded brief choice is a step from what the land shape and planet make,
  not an absolute -- Warm is warmer than the planet -- and Land coverage's
  bands are targets that win, its default asking for nothing.

The planet used to be applied after the brief, so it silently undid it (a
thin, cold planet turned Lush 1500 mm into 340 mm), and the brief's choices
were absolutes (Warm cooled the tropics' poles from 4 to -3 °C; Cold warmed
the ice age's equator from 22 to 23 °C).
"""

from __future__ import annotations

import copy
import dataclasses

import pytest

from world import brief as B
from world.composition import compose, describe, reading, setting_sources
from world.config import CONFIG
from world.planet_classes import PLANET_PROFILES, resolve
from world.presets import PRESETS

PLANET_FIELDS = ("target_land_fraction", "equator_sst_c", "polar_sst_c",
                 "global_mean_precip_mm", "axial_tilt_deg")


def _brief(archetype="balanced", **choices):
    brief = copy.deepcopy(B.DEFAULT_BRIEF)
    brief["topology"]["archetype"] = archetype
    for path, value in choices.items():
        section, key = path.split("__")
        brief[section][key] = value
    return brief


def _cfg(brief=None, planet=None, advanced=None):
    return compose(brief if brief is not None else _brief(), planet, advanced)["config"]


# --------------------------------------------------------------------------
# The balanced world keeps its familiar range
# --------------------------------------------------------------------------

def test_the_default_brief_on_the_balanced_world_is_cartovoxs_default():
    """It used to ask for 31% land (the Balanced band's middle); the share is
    the land shape's own now, 30%, and nothing else moved."""
    cfg = _cfg()
    moved = {field.name for field in dataclasses.fields(CONFIG)
             if getattr(cfg, field.name) != getattr(CONFIG, field.name)}
    assert moved == set()
    assert compose(None)["config"] == cfg


@pytest.mark.parametrize("path,table", [
    ("climate.temperature", B.TEMPERATURE_BALANCED),
    ("climate.wetness", B.WETNESS_OVERRIDES),
    ("climate.seasonality", B.SEASONS_BALANCED),
    ("geology.coasts", B.COAST_OVERRIDES),
    ("hydrology.great_rivers", B.RIVERS_BALANCED),
    ("geology.age", B.AGE_BALANCED),
    ("climate.forests", {key: {"forest_cover": value}
                         for key, value in B.FOREST_COVER.items()}),
])
def test_on_the_balanced_world_every_choice_gives_the_value_it_always_gave(path, table):
    for choice, values in table.items():
        section, key = path.split(".")
        _archetype, overrides = B.brief_overrides(_brief(**{f"{section}__{key}": choice}))
        assert {name: overrides.get(name) for name in values} == values, (path, choice)


def test_mountains_on_the_balanced_world_give_the_relief_they_always_gave():
    expected = {("young", "subtle"): 0.78, ("young", B.AUTO): 1.28,
                ("young", "towering"): 1.45, (B.AUTO, "subtle"): 0.78,
                (B.AUTO, "towering"): 1.45, ("old", "subtle"): 0.74,
                ("old", B.AUTO): 0.74, ("old", "towering"): 1.45}
    for (age, mountains), relief in expected.items():
        _a, overrides = B.brief_overrides(_brief(geology__age=age,
                                                 geology__mountains=mountains))
        assert overrides["relief_scale"] == relief, (age, mountains)
    assert "relief_scale" not in B.brief_overrides(_brief())[1]


# --------------------------------------------------------------------------
# The planet fills the middle; the author's choices sit on top of it
# --------------------------------------------------------------------------

@pytest.mark.parametrize("profile", [row["profile_id"] for row in PLANET_PROFILES])
def test_each_planet_type_keeps_its_own_values_under_the_default_brief(profile):
    cfg = _cfg(planet=profile)
    planet = resolve(profile, "balanced")["planet_config"]
    for name in PLANET_FIELDS:
        assert getattr(cfg, name) == pytest.approx(planet.get(name, getattr(CONFIG, name))), \
            (profile, name)


@pytest.mark.parametrize("planet,archetype", [
    ("tropical", "balanced"), ("glaciated", "balanced"), ("thin_cold", "balanced"),
    (None, "tropical"), (None, "ice_age"), (None, "thin_cold")])
def test_every_word_moves_the_planet_the_way_it_says(planet, archetype):
    base = _cfg(_brief(archetype), planet)
    warm = _cfg(_brief(archetype, climate__temperature="warm"), planet)
    cold = _cfg(_brief(archetype, climate__temperature="cold"), planet)
    lush = _cfg(_brief(archetype, climate__wetness="lush"), planet)
    arid = _cfg(_brief(archetype, climate__wetness="arid"), planet)
    for name in ("equator_sst_c", "polar_sst_c"):
        assert getattr(warm, name) >= getattr(base, name) >= getattr(cold, name), name
    assert lush.global_mean_precip_mm > base.global_mean_precip_mm > arid.global_mean_precip_mm
    assert lush.subsidence_suppression < base.subsidence_suppression < arid.subsidence_suppression


def test_the_three_cases_that_ran_backwards_now_run_forwards():
    tropics = _cfg(_brief("tropical", climate__temperature="warm"))
    assert tropics.polar_sst_c == PRESETS["tropical"]["config"]["polar_sst_c"]
    rain = _cfg(_brief("tropical", climate__wetness="lush"))
    assert rain.global_mean_precip_mm > 1600.0                                  # was 1500
    ice = _cfg(_brief("ice_age", climate__temperature="cold"))
    # The ice age's poles are already colder than Cold's and stay; its milder
    # tropics are completed to Cold's, never warmed and never stepped twice.
    assert ice.polar_sst_c == PRESETS["ice_age"]["config"]["polar_sst_c"]
    assert ice.equator_sst_c == 23.0
    lush = _cfg(_brief(climate__wetness="lush"), "thin_cold")
    assert lush.global_mean_precip_mm > 340.0                                   # was 340


def test_a_land_band_is_a_target_that_wins_and_its_default_asks_for_nothing():
    assert _cfg(planet="thin_cold").target_land_fraction == 0.52
    balanced = copy.deepcopy(_brief())
    balanced["topology"]["land_fraction"] = list(B.LAND_BANDS["balanced"])
    assert _cfg(balanced, "thin_cold").target_land_fraction == pytest.approx(0.31)
    assert _cfg(_brief("pangaea")).target_land_fraction == PRESETS["pangaea"]["config"]["target_land_fraction"]


def test_an_advanced_change_wins_over_the_brief_and_the_planet():
    cfg = _cfg(_brief(climate__wetness="lush", climate__seasonality="extreme"), "thin_cold",
               {"global_mean_precip_mm": 500.0, "axial_tilt_deg": 30.0})
    assert cfg.global_mean_precip_mm == 500.0 and cfg.axial_tilt_deg == 30.0


def test_large_and_small_continents_on_a_counted_world_are_laid_down_so():
    """Counted continents are drawn near one size: four of them met "graded
    continent sizes" on one seed in thirty-two. The rule now grows the
    larger half, and only where continents are counted."""
    brief = _brief()
    brief["prefer"] = ["large and small continents"]
    assert "continent_size_grading" not in compose(brief, None, {})["overrides"]
    brief["must_have"] = ["exactly 4 major continents"]
    assert compose(brief, None, {})["overrides"]["continent_size_grading"] == 2.5
    assert _cfg(brief, None, {}).continent_size_grading == 2.5
    brief["prefer"] = ["continents of similar size"]
    assert "continent_size_grading" not in compose(brief, None, {})["overrides"]
    assert CONFIG.continent_size_grading == 1.0


def test_the_build_compiles_what_the_cards_compile(tmp_path):
    from world.generation_inputs import compiled_overrides
    from world.config import apply_dict_overrides
    from world.presets import get_preset_config
    brief = _brief(climate__wetness="lush", climate__temperature="warm",
                   geology__coasts="fjorded")
    inputs = {"brief": brief, "overrides": {"n_plates": 9},
              "planet_profile": "glaciated", "tectonic_intent": None}
    archetype, compiled = compiled_overrides(inputs)
    searched = apply_dict_overrides(get_preset_config(archetype), compiled)
    built, _brief_read, _messages = B.compile_brief(
        brief, seed=CONFIG.seed, expert_overrides={"n_plates": 9},
        planet_profile="glaciated")
    assert dataclasses.replace(searched, seed=built.seed) == built


# --------------------------------------------------------------------------
# Saying who set each value
# --------------------------------------------------------------------------

def test_the_reading_says_which_layer_set_each_graded_value():
    rows = {row["field"]: row for row in reading(_brief(), "thin_cold", {})["rows"]}
    assert rows["climate.wetness"]["text"] == \
        "Rainfall 340 mm a year — set by Thin air, cold desert"
    assert rows["topology.land_fraction"]["layer"] == "planet"
    assert rows["climate.seasonality"]["source"] == "CartoVox's default"

    chosen = _brief(climate__wetness="lush")
    chosen["topology"]["land_fraction"] = list(B.LAND_BANDS["balanced"])
    rows = {row["field"]: row for row in reading(chosen, "thin_cold",
                                                 {"axial_tilt_deg": 30.0})["rows"]}
    assert rows["climate.wetness"]["source"] == "Lush, on top of Thin air, cold desert"
    assert rows["topology.land_fraction"]["source"] == "Balanced, set in your brief"
    assert rows["climate.seasonality"]["source"] == "set in Advanced"

    tropics = {row["field"]: row for row in describe(
        compose(_brief("tropical", climate__temperature="warm")))}
    assert tropics["climate.temperature"]["source"] == \
        "Warm, already supplied by the Lush Tropical World preset"


def test_the_advanced_sheet_starts_from_the_composed_values():
    from studio_routes.settings import post_config
    body = post_config({"preset": "balanced", "planet_profile": "thin_cold",
                        "brief": _brief(climate__temperature="warm")}).body
    values = {field["name"]: field["value"]
              for group in body["groups"] for field in group["fields"]}
    assert values["global_mean_precip_mm"] == 340.0
    assert values["equator_sst_c"] == 28.5 and values["target_land_fraction"] == 0.52
    assert body["sources"]["equator_sst_c"]["text"] == \
        "Climate: Warm, on top of Thin air, cold desert"
    radius = body["sources"]["radius_km"]
    assert (radius["layer"], radius["text"]) == ("planet", "set by Thin air, cold desert")
    # The sheet says it in the reader's language from the message beside it.
    assert radius["i18n"]["text"]["key"] == "set by {origin}"
    sources = setting_sources(compose(_brief(), None, {"n_plates": 9}))
    assert sources["n_plates"]["text"] == "set in Advanced"


def test_the_brief_reading_route_carries_the_composition():
    from studio_routes.create import post_brief_reading
    body = post_brief_reading({"thesis": "", "brief": _brief(),
                               "planet_profile": "dim_star"}).body
    rows = {row["field"]: row for row in body["composition"]["rows"]}
    assert rows["climate.seasonality"]["text"].endswith("set by Dim star")
    assert body["composition"]["planet"] == "Dim star"


# --------------------------------------------------------------------------
# Old briefs and recipes
# --------------------------------------------------------------------------

@pytest.mark.parametrize("path,old", [
    ("climate.temperature", "temperate"), ("climate.wetness", "varied"),
    ("climate.seasonality", "varied"), ("geology.mountains", "prominent"),
    ("geology.age", "mature"), ("geology.coasts", "varied"),
    ("hydrology.great_rivers", "several")])
def test_an_old_brief_reads_its_retired_middle_as_the_new_one_and_says_so(path, old):
    section, key = path.split(".")
    read, notes = B.read_brief({section: {key: old}})
    assert read[section][key] == B.AUTO
    assert any(note["field"] == path and B.BRIEF_FIELDS[path].option_label(B.AUTO)
               in note["message"] for note in notes), notes


def test_a_world_recipe_carries_the_planet_as_itself():
    from world.world_recipe import normalise_recipe
    recipe = {"kind": "cartovox-world-recipe", "schema_version": 1, "seed": 4,
              "preset": "balanced", "overrides": {"n_plates": 9},
              "planet_profile": "thin_cold", "brief": _brief()}
    result = normalise_recipe(recipe)
    assert result["recipe"]["planet_profile"] == "thin_cold"
    assert "Thin air, cold desert" in result["summary"]["line"]
    unknown = normalise_recipe({**recipe, "planet_profile": "gas_giant_moon"})
    assert unknown["recipe"]["planet_profile"] is None
    assert any("planet type" in note for note in unknown["notes"])
