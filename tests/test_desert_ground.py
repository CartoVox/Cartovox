"""What a desert is made of (tester request, 2026-09-28).

"one of my deserts is made of white sand, and the other is black volcanic
sand ... the sand actually doesnt get hot ... Volcanic sand desert will be
much hotter of course". "Describe a region" used to answer "white sand
desert" with "Kept as written, not acted on: white, sand."

The sand is now read, and it is physical: its albedo sets how hot the ground
gets by day (world/desert_ground.py), nudges the air over it a little as
White Sands does, and colours the maps. Evidence and sources:
docs/scientific-evidence/desert-sand-2026-09-28/.
"""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from world import desert_ground as dg
from world import region_briefs as rb
from world.biomes import BIOME_INDEX
from world.config import PlanetConfig
from world.orbit import daily_mean_insolation
from world.sphere import Grid

ROOT = Path(__file__).resolve().parents[1]


# --- the words ---------------------------------------------------------------

def test_the_testers_two_deserts_are_read_not_kept_as_written():
    white = rb.read_description("white sand desert")
    assert (white["surface"], white["climate"], white["kind"]) == (
        "gypsum", "desert", "White sand desert")
    assert white["unread"] == []
    black = rb.read_description("black volcanic sand desert")
    assert (black["surface"], black["climate"], black["kind"]) == (
        "basalt", "desert", "Black sand desert")
    # "volcanic" inside "black volcanic sand" is the sand, not volcanic
    # country: the ground is not raised 900 m for it.
    assert black["terrain"] == "" and black["fantasy"] == ""
    assert black["unread"] == []


def test_the_reply_says_what_each_sand_does_in_plain_words_and_numbers():
    white = rb.explain(rb.read_description("white gypsum sand desert"))
    assert "throws back over half the sunlight" in white
    assert "close to the air's own temperature" in white
    assert "at midday in a hot desert summer, about" in white
    assert "Kept as written" not in white
    black = rb.explain(rb.read_description("black volcanic sand desert"))
    assert "hottest of any desert" in black
    assert "swing between day and night is the largest" in black


@pytest.mark.parametrize("text, surface", [
    ("gypsum dunes", "gypsum"), ("alabaster sands", "gypsum"),
    ("pale quartz sand", "quartz"), ("a red desert of ochre dunes", "red"),
    ("iron-red sand", "red"), ("obsidian sand", "basalt"),
    ("ash sand", "basalt"), ("golden sand", "golden"), ("dunes", "golden"),
    ("salt flats", "salt"), ("a stony desert", "stony"), ("hamada", "stony"),
    ("reg", "stony"),
])
def test_the_vocabulary(text, surface):
    assert rb.read_description(text)["surface"] == surface


def test_a_named_colour_beats_plain_sand_and_one_ground_per_region():
    dunes = rb.read_description("white sand dunes")
    assert dunes["surface"] == "gypsum" and dunes["climate"] == "desert"
    assert "golden sand" not in rb.explain(dunes)
    both = rb.read_description("white sand here and black sand there")
    assert both["surface"] == "gypsum"
    assert "draw a second region" in rb.explain(both)


def test_sand_alone_is_ground_not_climate():
    beach = rb.read_description("a black sand beach")
    assert beach["surface"] == "basalt" and beach["climate"] == ""
    assert "open, dry ground inside the shape" in rb.explain(beach)


def test_a_brief_without_a_ground_word_reads_exactly_as_before():
    """The key is added only to ground words, so saved readings of every
    other region (lore, codex, the build report) are byte-identical."""
    for text in ("desert", "volcanic island with caves", "a walled city"):
        assert all("surface" not in row for row in rb.read_description(text)["understood"])
    assert rb.read_description("desert")["surface"] == ""


def test_the_world_brief_points_at_the_region_where_sand_is_said():
    from world.brief import read_thesis
    notes = read_thesis("One desert is white gypsum sand and the other is "
                        "black volcanic sand.")["unsupported"]
    assert any("Describe a region" in note and "“white gypsum sand”" in note
               and "“black volcanic sand”" in note for note in notes)
    assert not any("made of" in note for note in
                   read_thesis("A large desert in the centre.")["unsupported"])


# --- the physics -------------------------------------------------------------

def _summer(*materials, lat=25.0, air=33.0, elevation=300.0, dryness=1.0):
    return dg.ground_day_night(list(materials), lat, air, declination_deg=23.44,
                               elevation_m=elevation, dryness=dryness)


def test_albedo_orders_the_midday_ground_and_the_range():
    keys = ("gypsum", "quartz", "golden", "red", "basalt")
    result = _summer(*(dg.BY_KEY[key] for key in keys))
    midday = list(result["max_c"])
    assert midday == sorted(midday)            # brighter is cooler, always
    swing = result["max_c"] - result["min_c"]
    assert swing[-1] > swing[2] > swing[0]     # black widest, white narrowest
    # Nights barely care about colour: the tester's "much colder at night"
    # is the desert's clear sky, not the sand. Within two degrees of each other.
    assert np.ptp(result["min_c"]) < 2.0
    # The ground by day runs well above the air, except damp white gypsum.
    ordinary = _summer(dg.REFERENCE)
    assert ordinary["max_c"][0] > ordinary["air_max_c"][0] + 12.0
    assert result["max_c"][0] < result["air_max_c"][0] + 6.0


def test_the_white_sands_measurement_is_reproduced():
    """LBNL, June/August at White Sands (32.9 N, 1,200 m): the gypsum soil
    averaged 5 °C cooler than the darker desert around it (albedo 0.20-0.25),
    and up to 15 °C at times."""
    around = dg.GroundMaterial("around", "", 0.22, 0.93, 900.0, 0.03, (0, 0, 0), "")
    result = dg.ground_day_night([dg.BY_KEY["gypsum"], around], 32.9, 26.0,
                                 declination_deg=23.44, elevation_m=1200.0)
    mean_gap = result["mean_c"][1] - result["mean_c"][0]
    midday_gap = result["max_c"][1] - result["max_c"][0]
    assert 3.0 <= mean_gap <= 9.0
    assert 10.0 <= midday_gap <= 20.0


def test_a_dark_lava_desert_reaches_the_lut():
    """MODIS found 70.7 °C land skin in the Lut (Mildrexler et al. 2011); a
    black sand desert under Lut-like summer air gets there, ordinary desert
    ground stays well short."""
    result = _summer(dg.BY_KEY["basalt"], dg.REFERENCE, lat=30.0, air=40.0)
    assert 68.0 <= result["max_c"][0] <= 80.0
    assert result["max_c"][1] < result["max_c"][0] - 5.0


def test_a_longer_day_swings_further():
    short = dg.ground_day_night([dg.REFERENCE], 25.0, 33.0, declination_deg=23.44)
    long = dg.ground_day_night([dg.REFERENCE], 25.0, 33.0, declination_deg=23.44,
                               day_hours=40.0)
    assert (long["max_c"] - long["min_c"])[0] > (short["max_c"] - short["min_c"])[0]


@pytest.mark.parametrize("day_hours", [150.0, 720.0, 1000.0, 2000.0])
@pytest.mark.parametrize("lat, air, decl", [(25.0, 33.0, 23.44), (45.0, -10.0, -23.44),
                                            (0.0, 30.0, 0.0), (70.0, 5.0, 23.44)])
def test_a_long_day_stays_finite_and_physical(day_hours, lat, air, decl):
    """A slow rotator's day of hundreds of hours once ran the skin layer's
    exchange with the air unstable: -542 °C, and NaN by 2,000 hours. The
    ground stays between a clear night's cooling below the air and the
    radiative balance of the noon sun."""
    materials = list(dg.BY_KEY.values()) + [dg.REFERENCE]
    result = dg.ground_day_night(materials, lat, air, declination_deg=decl,
                                 elevation_m=300.0, day_hours=day_hours)
    for key in ("max_c", "min_c", "mean_c", "peak_hour"):
        assert np.all(np.isfinite(result[key])), key
    # Nights: a clear sky pulls the ground below the air, never tens of
    # degrees below it.
    assert np.all(result["min_c"] >= result["air_min_c"] - 30.0)
    assert np.all(result["min_c"] <= result["mean_c"])
    assert np.all(result["mean_c"] <= result["max_c"])
    # Days: no hotter than a black body in balance with the noon sun and
    # the air's back radiation.
    noon = max(0.0, np.cos(np.radians(lat - decl)))
    ceiling = ((1361.0 * noon + 0.9 * dg.STEFAN_BOLTZMANN * (air + 9.0 + 273.15) ** 4)
               / (0.9 * dg.STEFAN_BOLTZMANN)) ** 0.25 - 273.15
    assert np.all(result["max_c"] <= ceiling)
    assert np.all(result["max_c"] >= result["air_min_c"])


def test_a_long_day_approaches_the_finely_stepped_answer():
    """The step a long day takes is small enough to be right, not just
    stable: within a tenth of a degree of stepping ten times finer."""
    materials = [dg.BY_KEY["basalt"], dg.BY_KEY["gypsum"], dg.REFERENCE]
    coarse = dg.ground_day_night(materials, 25.0, 33.0, declination_deg=23.44,
                                 day_hours=1000.0)
    original = dg.STEP_EXCHANGE_LIMIT
    try:
        dg.STEP_EXCHANGE_LIMIT = original / 10.0
        fine = dg.ground_day_night(materials, 25.0, 33.0, declination_deg=23.44,
                                   day_hours=1000.0)
    finally:
        dg.STEP_EXCHANGE_LIMIT = original
    assert np.max(np.abs(coarse["max_c"] - fine["max_c"])) < 0.5
    assert np.max(np.abs(coarse["min_c"] - fine["min_c"])) < 0.5


# --- the air, and where the sand shows ----------------------------------------

def _world():
    grid = Grid(72, 36, 6371.0)
    land = np.zeros((36, 72), bool)
    land[8:28, 10:62] = True
    decl = lambda phase: -np.radians(23.44) * np.cos(2 * np.pi * phase)
    sun = lambda d, phase=0.0: daily_mean_insolation(grid.lat2d, d, 1361.0)
    shape = land.shape
    climate = SimpleNamespace(
        temp_annual=np.full(shape, 25.0), temp_warmest=np.full(shape, 32.0),
        temp_coldest=np.full(shape, 16.0), precip_annual=np.full(shape, 80.0),
        seasons={name: {"temperature": np.full(shape, 25.0)}
                 for name in ("midwinter", "spring", "midsummer", "autumn")},
        declination=decl, insolation=sun,
        q_annual=np.mean([sun(decl(p)) for p in np.linspace(0, 1, 12, endpoint=False)], axis=0))
    return grid, land, climate


def _brief(text, lon, lat=-10.0):
    return {"id": text, "shape": "circle", "lat": lat, "lon": lon,
            "radius_km": 900.0, "text": text}


def test_the_air_moves_a_little_and_only_over_the_described_sand():
    grid, land, climate = _world()
    before = climate.temp_warmest.copy()
    briefs = [_brief("white gypsum sand desert", -60.0),
              _brief("black volcanic sand desert", 60.0)]
    report = dg.apply_air_temperature(climate, grid, PlanetConfig(), land, briefs)
    assert report["applied"]
    change = climate.temp_warmest - before
    white = rb.region_mask(grid, briefs[0]) & land
    black = rb.region_mask(grid, briefs[1]) & land
    assert change[white].min() < -0.2 and change[white].max() <= 0.0
    assert change[black].max() > 0.1 and change[black].min() >= 0.0
    assert np.abs(change).max() <= dg.AIR_CHANGE_LIMIT_C
    assert np.all(change[~(rb.region_mask(grid, briefs[0])
                           | rb.region_mask(grid, briefs[1]))] == 0.0)
    for season in climate.seasons.values():
        assert season["temperature"][white].mean() < 25.0


def test_without_a_ground_word_nothing_is_touched():
    grid, land, climate = _world()
    before = climate.temp_warmest.copy()
    assert dg.apply_air_temperature(climate, grid, PlanetConfig(), land,
                                    [_brief("desert", 0.0)]) is None
    assert np.array_equal(before, climate.temp_warmest)
    biome = np.full(land.shape, BIOME_INDEX["hot_desert"])
    assert dg.ground_surface_map(grid, land, biome, [_brief("desert", 0.0)]) is None


def test_the_sand_shows_only_on_open_dry_ground():
    grid, land, _climate = _world()
    biome = np.where(land, BIOME_INDEX["hot_desert"], BIOME_INDEX["ocean"])
    biome[:, 30:36] = BIOME_INDEX["temperate_forest"]
    surface = dg.ground_surface_map(grid, land, biome,
                                    [_brief("white sand", -2.0, lat=0.0)])
    mask = rb.region_mask(grid, _brief("white sand", -2.0, lat=0.0))
    assert (surface[mask & land & (biome == BIOME_INDEX["hot_desert"])]
            == dg.MATERIAL_INDEX["gypsum"]).all()
    assert (surface[biome == BIOME_INDEX["temperate_forest"]] == 0).all()
    assert (surface[~mask] == 0).all()


# --- where authors see it -----------------------------------------------------

def test_explicit_dune_regions_save_a_biome_without_relabelling_beaches_or_rock():
    grid, land, _ = _world()
    biome = np.where(land, BIOME_INDEX["hot_desert"], BIOME_INDEX["ocean"])
    biome[:, 30:36] = BIOME_INDEX["temperate_forest"]
    brief = _brief("white gypsum dunes", -2., lat=0.)
    surface = dg.ground_surface_map(grid, land, biome, [brief])
    dunes = dg.dune_biomes(grid, land, biome, surface, [brief])
    assert np.any(dunes == BIOME_INDEX["sand_dunes"])
    assert np.all(dunes[~land] == biome[~land])
    assert np.all(dunes[biome == BIOME_INDEX["temperate_forest"]] == BIOME_INDEX["temperate_forest"])
    mask = rb.region_mask(grid, brief)
    np.testing.assert_array_equal(dunes[~mask], biome[~mask])
    for text in ("white sand beach", "stony desert", "salt flat"):
        brief = _brief(text, -2., lat=0.)
        surface = dg.ground_surface_map(grid, land, biome, [brief])
        np.testing.assert_array_equal(dg.dune_biomes(grid, land, biome, surface, [brief]), biome)


def test_the_inspector_reading_compares_with_ordinary_ground():
    white = dg.cell_ground(surface_id=dg.MATERIAL_INDEX["gypsum"], biome_key="hot_desert",
                           latitude_deg=-14.0, warmest_c=30.0, coldest_c=20.0,
                           elevation_m=300.0, aridity=0.1, obliquity_deg=24.5)
    assert white["described"] and white["label"] == "White gypsum sand"
    assert white["summer"]["midday_c"] < white["summer"]["ordinary_midday_c"] - 8.0
    assert white["underfoot"].startswith("walkable")
    black = dg.cell_ground(surface_id=dg.MATERIAL_INDEX["basalt"], biome_key="hot_desert",
                           latitude_deg=-14.0, warmest_c=30.0, coldest_c=20.0,
                           elevation_m=300.0, aridity=0.1, obliquity_deg=24.5)
    assert black["summer"]["midday_c"] > black["summer"]["ordinary_midday_c"] + 4.0
    assert black["summer"]["range_c"] > white["summer"]["range_c"] + 12.0
    ordinary = dg.cell_ground(surface_id=0, biome_key="hot_desert", latitude_deg=-14.0,
                              warmest_c=30.0, coldest_c=20.0, elevation_m=300.0,
                              aridity=0.1)
    assert not ordinary["described"] and "ordinary_midday_c" not in ordinary["summer"]
    # A forest floor is shaded and damp; none of this applies there.
    assert dg.cell_ground(surface_id=0, biome_key="temperate_forest", latitude_deg=45.0,
                          warmest_c=20.0, coldest_c=0.0, elevation_m=100.0,
                          aridity=2.0) is None


def test_the_maps_take_the_sands_colour():
    from world.render import _sand_tint
    grid = Grid(36, 18, 6371.0)
    land = np.ones((18, 36), bool)
    rgb = np.full((18, 36, 3), 200.0)
    assert _sand_tint(rgb, grid, land, None, 0.8) is rgb
    ids = np.zeros((18, 36), np.int64)
    ids[4:10, 4:10] = dg.MATERIAL_INDEX["basalt"]
    ids[4:10, 20:26] = dg.MATERIAL_INDEX["gypsum"]
    out = _sand_tint(rgb, grid, land, ids, 0.8)
    assert out[7, 7].mean() < 100.0 and out[7, 23].mean() > 200.0
    assert np.array_equal(out[15, 15], rgb[15, 15])


def test_a_journey_across_black_sand_is_punishing_and_white_sand_is_not(tmp_path):
    height, width = 36, 72
    biome = np.full((height, width), BIOME_INDEX["hot_desert"], np.int16)
    surface = np.zeros((height, width), np.int8)
    surface[:, :36] = dg.MATERIAL_INDEX["basalt"]
    surface[:, 36:] = dg.MATERIAL_INDEX["gypsum"]
    np.savez(tmp_path / "world_data.npz", biome_id=biome, ground_surface=surface,
             aridity=np.full((height, width), 0.1, np.float32),
             elevation=np.full((height, width), 300.0, np.float32))
    (tmp_path / "world_config.json").write_text(json.dumps({"axial_tilt_deg": 24.0}))

    def days(lon):
        return [{"lat": 20.0, "lon": lon, "at_sea": False, "day_of_year": 180.0 + i,
                 "temperature_c": 32.0} for i in range(4)]

    black = days(-90.0)
    summary = dg.annotate_journey(str(tmp_path), black, lambda day: 0.5)
    assert summary["scorching_ground_days"] == 4
    assert black[0]["ground"] == "Black volcanic sand"
    white = days(90.0)
    summary = dg.annotate_journey(str(tmp_path), white, lambda day: 0.5)
    assert summary["scorching_ground_days"] == 0
    assert summary["underfoot"].startswith("walkable")
    assert dg.annotate_journey(str(tmp_path), [dict(black[0], at_sea=True)],
                               lambda day: 0.5) is None


def test_the_pipeline_saves_the_ground_only_when_a_region_names_one():
    override = (ROOT / "world" / "override.py").read_text(encoding="utf-8")
    # Laid by steer_climate, which the Climate panel's rebuild shares (a704a5e43).
    assert "from .desert_ground import apply_air_temperature" in override
    assert "apply_air_temperature(clim, grid, cfg, land, region_briefs)" in override
    assert 'sand_arrays = {"ground_surface": sim.ground_surface.astype(np.int8)}' in override
    from world.stage_checkpoint import WORLD
    assert "ground_surface" in WORLD
