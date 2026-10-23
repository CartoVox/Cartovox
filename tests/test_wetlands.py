"""Bogs, marshes, swamps and salt marshes (biome model 3).

A tester asked for "Bogs marshes and swamps". The one "Wetland / marsh" class
became four, told apart the way wetland science tells them apart: where the
water comes from (rain alone, or rivers, lakes and the sea) and whether trees
grow in it. These tests hold the rules on small synthetic worlds, where the
answer is known, and every reader that had to learn the new classes.
"""
from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pytest

from world import biomes
from world.biomes import BIOME_INDEX, BIOMES, classify
from world.config import CONFIG, CONFIG_SCHEMA_VERSION, LIMITS, apply_dict_overrides
from world.sphere import Grid

W, H = 48, 24


def _world(*, t_ann, t_hot, t_cold, precip, slope, dry_share=0.3,
           river=False, floodplain_share=0.0, tides=None, lake=None, latitudes=None):
    """One climate everywhere, on land at 200 m.

    ``latitudes`` (degrees from the equator, both hemispheres) keeps the land
    to the latitudes the climate belongs to, sea elsewhere. The soil's summer
    demand reads each latitude's sunlight (Priestley and Taylor's, from net
    radiation, world/soil_water.py), so a boreal climate spread over the
    tropics would be a boreal summer under a tropical sun.
    """
    grid = Grid(W, H, 6371.0)
    shape = (H, W)
    land = np.ones(shape, bool)
    if latitudes is not None:
        lat = np.abs(np.broadcast_to(grid.lat2d_deg, shape))
        land = (lat >= latitudes[0]) & (lat < latitudes[1])
    full = lambda value: np.full(shape, float(value))
    precip = full(precip)
    climate = SimpleNamespace(
        temp_annual=full(t_ann), temp_warmest=full(t_hot), temp_coldest=full(t_cold),
        precip_annual=precip, precip_driest=precip * dry_share / 4.0,
        precip_wettest=precip / 3.0, precip_warm_season=precip * 0.55,
        precip_cold_season=precip * 0.45)
    cell_km = np.sqrt(np.broadcast_to(grid.cell_area_km2, shape))
    hydro = SimpleNamespace(
        max_slope=full(slope), drainage_km2=np.zeros(shape),
        lake=np.zeros(shape, bool) if lake is None else lake,
        salt_pan=np.zeros(shape, bool), tides=tides,
        is_river=np.full(shape, bool(river)),
        floodplain_width_km=cell_km * floodplain_share)
    return grid, np.where(land, 200.0, -200.0), land, climate, hydro


def _classify(world, **overrides):
    grid, elev, land, climate, hydro = world
    cfg = apply_dict_overrides(CONFIG, {"desert_min_area_km2": 0.0, **overrides})
    return classify(grid, cfg, elev, land, climate, hydro)


_SEA = [BIOME_INDEX[k] for k in ("ocean", "shelf", "reef")]


def _share(biome, key):
    """The share of the land's cells that are ``key``."""
    land = ~np.isin(biome, _SEA)
    return float(np.mean(biome[land] == BIOME_INDEX[key]))


#: A boreal climate at boreal latitudes: Earth's boreal peatlands lie mostly
#: at 50-70°N (Hugelius et al. 2020, *PNAS* 117:20438), and the clay-belt and
#: Hudson Bay lowland mires reach south to about 48°N.
BOREAL = dict(t_ann=0.0, t_hot=15.0, t_cold=-15.0, latitudes=(45.0, 70.0))
WARM_TEMPERATE = dict(t_ann=17.0, t_hot=27.0, t_cold=6.0)
TROPICAL = dict(t_ann=25.0, t_hot=28.0, t_cold=22.0)


# ---- the table -----------------------------------------------------------

def test_new_classes_are_appended_and_old_ids_keep_their_places():
    keys = [row[0] for row in BIOMES]
    assert keys[:4] == ["ocean", "shelf", "reef", "lake"]
    # The one wetland class is the marsh it mostly was, at its old id.
    assert keys[21] == "marsh" and keys[22] == "mangrove"
    assert keys[23:26] == ["swamp", "bog", "salt_marsh"]
    assert keys[26] == "sand_dunes"
    assert "wetland" not in BIOME_INDEX
    assert set(biomes.WETLAND_CLASSES) <= set(keys)


def test_the_model_version_and_the_lever_are_recorded():
    assert CONFIG.biome_model_version == 4
    assert CONFIG.wetland_cover == 1.0
    assert LIMITS["wetland_cover"] == (0.25, 3.0)
    assert CONFIG_SCHEMA_VERSION >= 23


def test_holdridge_potential_evaporation():
    # 58.93 mm per degree of biotemperature; months below 0 count as 0.
    climate = SimpleNamespace(
        seasons={"a": {"temperature": np.array([-20.0])},
                 "b": {"temperature": np.array([10.0])},
                 "c": {"temperature": np.array([20.0])},
                 "d": {"temperature": np.array([34.0])}},
        season_weights=np.array([0.25, 0.25, 0.25, 0.25]),
        precip_annual=np.array([1000.0]))
    assert biomes.biotemperature(climate)[0] == pytest.approx(15.0)
    assert biomes.moisture_index(climate)[0] == pytest.approx(1000.0 / (58.93 * 15.0))


# ---- bog ------------------------------------------------------------------

def test_a_cool_wet_flat_lowland_is_bog_and_the_same_country_on_a_slope_is_forest():
    flat, _c, _a = _classify(_world(**BOREAL, precip=450.0, slope=0.001))
    steep, _c, _a = _classify(_world(**BOREAL, precip=450.0, slope=0.01))
    assert _share(flat, "bog") == 1.0
    assert _share(steep, "bog") == 0.0 and _share(steep, "taiga") == 1.0


def test_blanket_bog_climbs_twice_the_grade_only_in_a_hyper_oceanic_climate():
    grade = 0.002       # between the flat and the blanket limit
    wet, _c, _a = _classify(_world(**BOREAL, precip=700.0, slope=grade))
    humid, _c, _a = _classify(_world(**BOREAL, precip=450.0, slope=grade))
    assert _share(wet, "bog") == 1.0
    assert _share(humid, "bog") == 0.0


def test_no_bog_where_the_rain_does_not_outrun_evaporation_or_summers_are_hot():
    dry, _c, _a = _classify(_world(**BOREAL, precip=250.0, slope=0.0005))
    hot, _c, _a = _classify(_world(**WARM_TEMPERATE, precip=2600.0, slope=0.001))
    desert, _c, _a = _classify(_world(t_ann=22.0, t_hot=32.0, t_cold=12.0,
                                      precip=90.0, slope=0.0001))
    assert _share(dry, "bog") == 0.0
    assert _share(hot, "bog") == 0.0
    assert _share(desert, "bog") == 0.0 and _share(desert, "hot_desert") == 1.0


def test_a_bog_thins_the_forest_the_climate_would_grow():
    bog_world = _world(**BOREAL, precip=450.0, slope=0.001)
    forest_world = _world(**BOREAL, precip=450.0, slope=0.01)
    land = bog_world[2]
    _b, bog_canopy, _a = _classify(bog_world)
    _b, forest_canopy, _a = _classify(forest_world)
    assert bog_canopy[land].mean() < 0.7 * forest_canopy[land].mean()


# ---- rivers: marsh and swamp ------------------------------------------------

def test_a_wide_flat_floodplain_is_swamp_under_hot_forest_and_marsh_elsewhere():
    kwargs = dict(slope=0.0003, river=True, floodplain_share=0.5)
    swamp, _c, _a = _classify(_world(**TROPICAL, precip=2600.0, dry_share=1.0, **kwargs))
    cool, _c, _a = _classify(_world(t_ann=10.0, t_hot=18.0, t_cold=2.0, precip=800.0, **kwargs))
    savanna, _c, _a = _classify(_world(**TROPICAL, precip=1000.0, dry_share=0.02, **kwargs))
    assert _share(swamp, "swamp") == 1.0
    assert _share(cool, "marsh") == 1.0
    assert _share(savanna, "flooded_grassland") == 1.0


def test_no_river_wetland_on_a_slope_or_a_narrow_floodplain():
    steep, _c, _a = _classify(_world(**TROPICAL, precip=1000.0, dry_share=0.02,
                                     slope=0.004, river=True, floodplain_share=0.5))
    narrow, _c, _a = _classify(_world(**TROPICAL, precip=1000.0, dry_share=0.02,
                                      slope=0.0003, river=True, floodplain_share=0.02))
    for biome in (steep, narrow):
        assert not np.isin(biome, [BIOME_INDEX[k] for k in biomes.WETLAND_CLASSES]).any()


def test_a_desert_river_keeps_a_marsh_only_on_the_flattest_ground():
    hot_desert = dict(t_ann=24.0, t_hot=34.0, t_cold=14.0, precip=60.0,
                      river=True, floodplain_share=0.5)
    flattest, _c, _a = _classify(_world(**hot_desert, slope=0.0001))
    gentle, _c, _a = _classify(_world(**hot_desert, slope=0.0004))
    assert _share(flattest, "marsh") == 1.0
    assert _share(gentle, "marsh") == 0.0 and _share(gentle, "hot_desert") == 1.0


def test_a_lake_shore_grows_a_marsh_fringe_but_not_in_a_desert():
    lake = np.zeros((H, W), bool)
    lake[8:16, 20:28] = True
    fringe = np.zeros((H, W), bool)
    fringe[7:17, 19:29] = True
    fringe &= ~lake
    wet, _c, _a = _classify(_world(t_ann=10.0, t_hot=18.0, t_cold=2.0, precip=800.0,
                                   slope=0.0005, lake=lake))
    dry, _c, _a = _classify(_world(t_ann=24.0, t_hot=34.0, t_cold=14.0, precip=60.0,
                                   slope=0.0005, lake=lake))
    assert np.all(wet[lake] == BIOME_INDEX["lake"])
    assert np.mean(wet[fringe] == BIOME_INDEX["marsh"]) > 0.9
    assert not np.any(dry[fringe] == BIOME_INDEX["marsh"])


def test_settled_water_over_most_of_a_cell_is_a_wetland_even_alone_on_a_slope():
    # A closed hollow's water spreads level over most of one cell without the
    # depth to draw as a lake (lake routing model 2). The map must not draw
    # forest or bare rock there, and the one-cell patch must survive smoothing.
    world = _world(t_ann=10.0, t_hot=18.0, t_cold=2.0, precip=900.0, slope=0.05)
    share = np.zeros((H, W))
    share[10, 20], share[10, 30], share[14, 24] = 0.89, 0.49, 0.6
    world[4].shoreline_wet_fraction = share
    biome, _c, _a = _classify(world)
    wetlands = [BIOME_INDEX[k] for k in ("marsh", "swamp", "bog")]
    assert biome[10, 20] in wetlands and biome[14, 24] in wetlands
    assert biome[10, 30] not in wetlands               # under half wet stays dry ground
    assert np.isin(biome, wetlands).sum() == 2
    # A desert's shallow water is salt and bare flats, not reeds.
    desert = _world(t_ann=24.0, t_hot=34.0, t_cold=14.0, precip=60.0, slope=0.05)
    desert[4].shoreline_wet_fraction = share
    dry, _c, _a = _classify(desert)
    assert not np.isin(dry, wetlands).any()


def test_a_wetland_on_a_hollow_floor_says_so():
    why = biomes.explain_wetland("marsh", warmest_c=18.0, coldest_c=2.0, annual_c=10.0,
                                 precip_mm=900.0, lake_shore=True, hollow=True)
    assert "closed hollow's floor" in why and "lake's shore" not in why


def test_forest_paint_turns_a_hot_marsh_to_swamp_and_a_clearing_turns_it_back():
    # Swamp is forest standing in water: the Forest brush and Clearing brush
    # move the wetland's kind the way they move the dry country's.
    world = _world(**TROPICAL, precip=1000.0, dry_share=0.02, slope=0.0003,
                   river=True, floodplain_share=0.5)
    grid, elev, land, climate, hydro = world
    cfg = apply_dict_overrides(CONFIG, {"desert_min_area_km2": 0.0})
    marsh, _c, _a = classify(grid, cfg, elev, land, climate, hydro)
    painted, _c, _a = classify(grid, cfg, elev, land, climate, hydro,
                               woodland=np.full((H, W), 3.0))
    assert _share(marsh, "flooded_grassland") == 1.0
    assert _share(painted, "swamp") == 1.0


# ---- the coast ----------------------------------------------------------

def _tides(intertidal_rows, tide_range):
    intertidal = np.zeros((H, W), bool)
    intertidal[intertidal_rows] = True
    return SimpleNamespace(enabled=True, intertidal=intertidal,
                           coastal_range_m=np.full((H, W), float(tide_range)))


def test_salt_marsh_on_a_temperate_tidal_coast_and_mangrove_on_a_tropical_one():
    rows = slice(10, 12)
    temperate, _c, _a = _classify(_world(t_ann=10.0, t_hot=18.0, t_cold=2.0, precip=800.0,
                                         slope=0.01, tides=_tides(rows, 3.0)))
    tropical, _c, _a = _classify(_world(**TROPICAL, precip=2000.0, dry_share=1.0,
                                        slope=0.01, tides=_tides(rows, 3.0)))
    microtidal, _c, _a = _classify(_world(t_ann=10.0, t_hot=18.0, t_cold=2.0, precip=800.0,
                                          slope=0.01, tides=_tides(rows, 0.5)))
    assert np.all(temperate[rows] == BIOME_INDEX["salt_marsh"])
    assert _share(temperate, "salt_marsh") == pytest.approx(2 / H)
    assert np.all(tropical[rows] == BIOME_INDEX["mangrove"])
    assert _share(microtidal, "salt_marsh") == 0.0


def test_a_desert_tidal_flat_is_not_salt_marsh():
    desert, _c, _a = _classify(_world(t_ann=24.0, t_hot=34.0, t_cold=14.0, precip=60.0,
                                      slope=0.01, tides=_tides(slice(10, 12), 3.0)))
    assert _share(desert, "salt_marsh") == 0.0


# ---- the lever -----------------------------------------------------------

def test_wetland_cover_moves_only_the_drainage_never_the_kind():
    # A boreal plain on a grade just steeper than a bog tolerates.
    world = _world(**BOREAL, precip=450.0, slope=0.0025)
    one, _c, _a = _classify(world)
    more, _c, _a = _classify(world, wetland_cover=2.0)
    less, _c, _a = _classify(_world(**BOREAL, precip=450.0, slope=0.001),
                             wetland_cover=0.5)
    assert _share(one, "bog") == 0.0
    assert _share(more, "bog") == 1.0
    assert _share(less, "bog") == 0.0
    # At 1 the lever is invisible.
    again, _c, _a = _classify(world, wetland_cover=1.0)
    assert np.array_equal(one, again)


# ---- what an author asks for ----------------------------------------------

def test_a_painted_wetland_takes_the_kind_its_climate_grows():
    for climate, precip, expected in ((BOREAL, 450.0, "bog"),
                                      (TROPICAL, 2600.0, "swamp"),
                                      (dict(t_ann=10.0, t_hot=18.0, t_cold=2.0), 700.0, "marsh")):
        grid, elev, land, clim, hydro = _world(**climate, precip=precip, slope=0.01,
                                               dry_share=1.0)
        cfg = apply_dict_overrides(CONFIG, {"desert_min_area_km2": 0.0})
        painted = {"classes": np.zeros((H, W), np.uint8), "class_ids": ["wetland"]}
        biome, _c, _a = classify(grid, cfg, elev, land, clim, hydro, painted=painted)
        assert _share(biome, expected) == 1.0, expected


def test_a_written_wetland_holds_on_any_slope_but_never_over_a_desert():
    wish = np.zeros((H, W), np.int8)
    wish[:, :24] = biomes.WETLAND_WISHES.index("bog") + 1
    grid, elev, land, clim, hydro = _world(**BOREAL, precip=450.0, slope=0.02)
    cfg = apply_dict_overrides(CONFIG, {"desert_min_area_km2": 0.0})
    biome, _c, _a = classify(grid, cfg, elev, land, clim, hydro, wetland_wish=wish)
    assert np.all(biome[:, :24][land[:, :24]] == BIOME_INDEX["bog"])
    assert np.all(biome[:, 24:][land[:, 24:]] == BIOME_INDEX["taiga"])

    grid, elev, land, clim, hydro = _world(t_ann=22.0, t_hot=32.0, t_cold=12.0,
                                           precip=90.0, slope=0.0)
    biome, _c, _a = classify(grid, cfg, elev, land, clim, hydro, wetland_wish=wish)
    assert not np.any(biome == BIOME_INDEX["bog"])


def test_a_region_brief_reads_a_boggy_moor_without_sinking_it():
    from world.region_briefs import read_description, wetland_field
    reading = read_description("a boggy moor")
    assert reading["wetland"] == "bog"
    assert reading["kind"] == "Moorland"
    assert reading["terrain"] == ""        # a moor is high ground; do not drown it
    assert reading["unread"] == []
    for text, wish in (("a cypress swamp", "swamp"), ("salt marshes", "salt_marsh"),
                       ("the fens", "wetland"), ("muskeg", "bog"),
                       ("reed beds", "marsh"), ("a bayou", "swamp")):
        assert read_description(text)["wetland"] == wish, text
    grid = Grid(W, H, 6371.0)
    field = wetland_field(grid, [{"shape": "circle", "lat": 0.0, "lon": 0.0,
                                  "radius_km": 1500.0, "text": "a boggy moor"}])
    assert set(np.unique(field)) == {0, biomes.WETLAND_WISHES.index("bog") + 1}
    assert wetland_field(grid, [{"shape": "circle", "lat": 0.0, "lon": 0.0,
                                 "radius_km": 1500.0, "text": "a dry plain"}]) is None


def test_region_briefs_and_the_thesis_understand_the_cold_words():
    from world.brief import read_thesis
    from world.region_briefs import read_description
    assert read_description("tundra")["climate"] == "cold"
    assert read_description("taiga")["vegetation"] == "forest"
    assert read_description("boreal")["vegetation"] == "forest"
    cues = read_thesis("A cold boreal world of taiga, tundra and muskeg")["cues"]
    fields = {cue["field"] for cue in cues}
    assert "climate.temperature" in fields and "climate.forests" in fields
    wetland = next(cue for cue in cues if "wetland_cover" in cue["field"])
    assert wetland["value"]["wetland_cover"] > 1.0


# ---- the readers ----------------------------------------------------------

def test_every_wetland_is_known_to_the_palettes_and_the_prose():
    from world import atlas, gazetteer, markets
    from world.map_illustration import PAINT_COLORS
    assert len(PAINT_COLORS) == len(BIOMES)
    for key in ("marsh", "swamp", "bog", "salt_marsh"):
        name = BIOMES[BIOME_INDEX[key]][1]
        for palette, *_rest in atlas.PALETTES.values():
            assert name in palette, (key, name)
        assert name in gazetteer.BIOME_SENSES and name in gazetteer.BIOME_LIVING
        assert name in markets._BIOME
    assert "peat" in markets._BIOME["Bog and fen"]


def test_bog_ground_is_peat_rich_in_carbon_and_poor_for_farming():
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from test_surface_geology import synthetic_surface_world
    from world.surface import SOIL_INDEX, SurfaceGeology
    args = list(synthetic_surface_world())
    grid, land, biome = args[0], args[3], args[7]
    taiga = biome.copy()
    band = land & (np.abs(grid.lat2d_deg) > 40.0) & (np.abs(grid.lat2d_deg) < 60.0)
    taiga[band] = BIOME_INDEX["taiga"]
    bog = taiga.copy()
    bog[band] = BIOME_INDEX["bog"]
    args[7] = taiga
    dry = SurfaceGeology(*args).run()
    args[7] = bog
    wet = SurfaceGeology(*args).run()
    assert np.all(wet.soil_id[band] == SOIL_INDEX["peat"])
    assert wet.organic_carbon[band].mean() > dry.organic_carbon[band].mean() + 0.2
    assert wet.fertility[band].mean() < 0.85 * dry.fertility[band].mean()
    outside = land & ~band
    assert np.array_equal(wet.soil_id[outside], dry.soil_id[outside])


def test_travel_names_every_wetland_it_crosses():
    from pathlib import Path
    source = (Path(__file__).resolve().parents[1] / "world" / "travel.py").read_text()
    for key in ("marsh", "swamp", "bog", "salt_marsh", "mangrove"):
        assert f'("{key}",' in source


def test_a_mostly_bog_region_is_named_and_described_as_a_bog():
    from world import physiography as phys
    from world.names import KIND_NOUNS, WETLAND_GENERICS
    biomes_in = np.full(100, BIOME_INDEX["taiga"])
    biomes_in[:55] = BIOME_INDEX["bog"]
    reading = phys._wetland_character(biomes_in, np.ones(100))
    assert reading["naming_kind"] == "bog" and reading["share"] == pytest.approx(0.55)
    assert reading["share"] >= phys.WETLAND_REGION_SHARE
    for kind in set(phys.WETLAND_NAMING.values()):
        assert kind in KIND_NOUNS and kind in WETLAND_GENERICS
        assert kind in phys.WETLAND_LABELS
    assert phys._label_for("plain", phys.WETLAND_LABELS["bog"]) == "boggy plain"


def test_the_inspector_says_why_a_cell_is_a_bog():
    why = biomes.explain_wetland("bog", warmest_c=15.0, coldest_c=-18.0, annual_c=-1.0,
                                 precip_mm=500.0)
    assert why.startswith("Bog and fen:") and "times what warmth can evaporate" in why
    marsh = biomes.explain_wetland("marsh", warmest_c=28.0, coldest_c=20.0, annual_c=24.0,
                                   precip_mm=900.0, river=True)
    assert "floodplain" in marsh
    assert biomes.explain_wetland("taiga", warmest_c=15.0, coldest_c=-18.0,
                                  annual_c=-1.0, precip_mm=500.0) is None


def test_why_here_names_standing_water_as_a_decisive_cause_of_a_wetland():
    from world.why_here import build_why_here
    why = biomes.explain_wetland("bog", warmest_c=15.0, coldest_c=-18.0, annual_c=-1.0,
                                 precip_mm=500.0)
    cell = {
        "coordinates": {"row": 4, "column": 7, "cell_center_latitude": 60.0,
                        "cell_center_longitude": 10.0},
        "surface": {"kind": "land", "elevation_m": 120.0},
        "climate": {"koppen": {"code": "Dfc", "name": "Subarctic"},
                    "temperature_annual_c": -1.0, "precipitation_annual_mm": 500.0},
        "ecology": {"biome_id": BIOME_INDEX["bog"], "biome": "Bog and fen",
                    "canopy_fraction": 0.2, "wetland": {"kind": "bog", "why": why}},
    }
    target = next(row for row in build_why_here(cell)["targets"] if row["id"] == "biome")
    water = next(row for row in target["evidence"] if row["label"] == "Standing water")
    assert water["role"] == "decisive" and water["note"] == why
