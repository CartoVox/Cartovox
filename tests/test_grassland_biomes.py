"""Ecological interpretation boundaries, stable archives and downstream readers."""
from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest

from world import biomes
from world.biomes import BIOME_INDEX as I
from world.config import CONFIG, load_saved_config
from world.reference_worlds import grassland_transect
from world.sphere import Grid


def transect_world():
    ref = grassland_transect()
    f = ref.fields
    h, w = f['land'].shape
    grid = Grid(w, h, CONFIG.radius_km)
    grid.lat2d_deg = f['latitude_deg']
    # The transect's rows are analytic cases at the latitudes above, not the
    # 32 x 64 globe's rows: its cells stand for equal ground both ways, so the
    # globe's polar-row east-west spread (GR3, Grid.zonal_stretch) is off.
    grid.__dict__['zonal_stretch'] = np.ones(h)
    climate = SimpleNamespace(**{key: f[key].copy() for key in (
        'temp_annual', 'temp_warmest', 'temp_coldest', 'precip_annual',
        'precip_driest', 'precip_wettest')})
    climate.precip_warm_half_share = f['warm_half_share'].copy()
    climate.precip_warm_season = f['precip_annual'] * f['warm_half_share']
    climate.precip_cold_season = f['precip_annual'] * (1 - f['warm_half_share'])
    hydro = SimpleNamespace(max_slope=f['max_slope'].copy(), is_river=f['river'].copy(),
        floodplain_width_km=np.sqrt(grid.cell_area_km2) * .5,
        lake=np.zeros((h, w), bool), salt_pan=np.zeros((h, w), bool),
        shoreline_wet_fraction=np.zeros((h, w)), tides=None)
    return ref, grid, climate, hydro


def test_analytical_grassland_transect_exact_classes_and_unchanged_drivers():
    ref, grid, climate, hydro = transect_world()
    before = {key: field.copy() for key, field in ref.fields.items()}
    result, canopy, aridity = biomes.classify(grid, replace(CONFIG,
        biome_smoothing_passes=0, desert_min_area_km2=0.),
        ref.fields['elevation'], ref.fields['land'], climate, hydro)
    np.testing.assert_array_equal(result, ref.fields['expected_biome_id'])
    for key, field in before.items():
        np.testing.assert_array_equal(field, ref.fields[key])
    assert np.isfinite(canopy).all() and np.isfinite(aridity).all()


@pytest.mark.parametrize('rain,warm_share,expected', [
    (349.999, .7, 'short_grass_prairie'), (350., .7, 'short_grass_prairie'),
    (350.001, .7, 'temperate_grass'), (499.999, .7, 'temperate_grass'),
    (500., .5, 'tall_grass_prairie'), (500., .499999, 'temperate_grass'),
])
def test_prairie_thresholds_are_inclusive_and_seasonality_is_not_invented(rain, warm_share, expected):
    out = np.full((2, 3), I['temperate_grass'], np.int16)
    climate = SimpleNamespace(precip_annual=np.full(out.shape, rain),
        precip_warm_season=np.full(out.shape, warm_share * rain),
        precip_cold_season=np.full(out.shape, (1 - warm_share) * rain),
        temp_warmest=np.full(out.shape, 28.))
    result = biomes.refine_grasslands(out, elev=np.full(out.shape, 200.),
        treeline_m=np.full(out.shape, 2500.), slope=np.zeros(out.shape),
        climate=climate, aridity=np.full(out.shape, .8))
    assert (result == I[expected]).all()


@pytest.mark.parametrize('height,warm,slope,aridity,expected', [
    (1500., 21.999, .11999, .5, 'montane_grassland'),
    (1500., 22., .1, .5, 'alpine'),
    (1500., 10., .1, .5, 'montane_grassland'),
    (1500., 9.999, .1, .5, 'alpine'),
    (999., 15., .1, .5, 'alpine'),
    (2700.001, 15., .1, .5, 'alpine'),
    (1500., 15., .12, .5, 'alpine'),
    (1500., 15., .1, .4999, 'alpine'),
])
def test_montane_limits_keep_frozen_rock_desert_cliffs_and_far_uplands(height, warm, slope, aridity, expected):
    shape = (2, 3)
    field = lambda value: np.full(shape, value)
    climate = SimpleNamespace(precip_annual=field(600.), precip_warm_season=field(300.),
        precip_cold_season=field(300.), temp_warmest=field(warm))
    result = biomes.refine_grasslands(field(I['alpine']), elev=field(height),
        treeline_m=field(2000.), slope=field(slope), climate=climate, aridity=field(aridity))
    assert (result == I[expected]).all()


@pytest.mark.parametrize('permanent,authored,expected', [
    (False, False, 'flooded_grassland'), (True, False, 'marsh'),
    (False, True, 'marsh'),
])
def test_seasonal_flood_potential_preserves_standing_water_and_authored_marsh(permanent, authored, expected):
    from tests.test_wetlands import _world, TROPICAL
    grid, elev, land, climate, hydro = _world(**TROPICAL, precip=1000.,
        dry_share=.02, slope=.0003, river=True, floodplain_share=.5)
    hydro.shoreline_wet_fraction = np.full(land.shape, .6 if permanent else 0.)
    wish = np.full(land.shape, biomes.WETLAND_WISHES.index('marsh') + 1) if authored else None
    result, _, _ = biomes.classify(grid, replace(CONFIG, desert_min_area_km2=0.),
        elev, land, climate, hydro, wetland_wish=wish)
    assert (result == I[expected]).all()


@pytest.mark.parametrize('ratio,expected', [
    (.399999, 'flooded_grassland'), (.4, 'marsh'), (.400001, 'marsh'),
])
def test_flooded_grassland_dry_wet_ratio_boundary(ratio, expected):
    from tests.test_wetlands import _world, TROPICAL
    grid, elev, land, climate, hydro = _world(**TROPICAL, precip=1000.,
        dry_share=.02, slope=.0003, river=True, floodplain_share=.5)
    climate.precip_wettest[:] = 1500.
    climate.precip_driest[:] = 1500. * ratio
    result, _, _ = biomes.classify(grid, replace(CONFIG, desert_min_area_km2=0.),
        elev, land, climate, hydro)
    assert (result == I[expected]).all()


def test_painted_wetland_and_lake_labels_have_priority_over_grass_refinement():
    from tests.test_wetlands import _world, TROPICAL
    grid, elev, land, climate, hydro = _world(**TROPICAL, precip=1000.,
        dry_share=.02, slope=.0003, river=True, floodplain_share=.5)
    guide = {'classes': np.zeros(land.shape, np.uint8), 'class_ids': ['wetland']}
    result, _, _ = biomes.classify(grid, replace(CONFIG, desert_min_area_km2=0.),
        elev, land, climate, hydro, painted=guide)
    assert (result == I['marsh']).all()
    hydro.lake[:] = True
    result, _, _ = biomes.classify(grid, CONFIG, elev, land, climate, hydro)
    assert (result == I['lake']).all()


def test_old_ids_and_model_migration_keep_legacy_archives_readable():
    assert [row[0] for row in biomes.BIOMES[:27]] == [
        'ocean', 'shelf', 'reef', 'lake', 'salt_pan', 'ice_cap', 'polar_desert',
        'tundra', 'alpine', 'taiga', 'cold_steppe', 'cold_desert',
        'temperate_forest', 'temperate_rain', 'temperate_grass', 'mediterranean',
        'hot_desert', 'semi_arid', 'savanna', 'monsoon_forest', 'tropical_rain',
        'marsh', 'mangrove', 'swamp', 'bog', 'salt_marsh', 'sand_dunes']
    assert [row[0] for row in biomes.BIOMES[27:31]] == [
        'tall_grass_prairie', 'short_grass_prairie', 'flooded_grassland', 'montane_grassland']
    # Appended after them, never inserted: a built island's paved ground.
    assert [row[0] for row in biomes.BIOMES[31:32]] == ['built_ground']
    # Then the slots an author's own biomes take (world/custom_biomes.py).
    assert [row[0] for row in biomes.BIOMES[32:]] == [f'custom_{n}' for n in range(1, 13)]
    assert I['temperate_grass'] == 14 and I['savanna'] == 18 and I['sand_dunes'] == 26
    cfg, report = load_saved_config({'biome_model_version': 3})
    assert cfg.biome_model_version == 4 and 'biome_model_version' in report['clamped']
    from world.build_stamp import GENERATOR_EPOCH, GENERATOR_CHANGES
    # Epoch 13 is the grassland change; later epochs stack on top of it.
    grassland = [row for row in GENERATOR_CHANGES if row[0] == 13]
    assert GENERATOR_EPOCH >= 13 and len(grassland) == 1 and 'grassland' in grassland[0][2]


def test_every_new_class_has_paint_traits_hex_and_saved_vegetation():
    from world import map_illustration, hex_map, vegetation_types
    from world.biome_traits import terran_vocabulary
    keys = tuple(row[0] for row in biomes.BIOMES[27:31])
    shape = (1, 4)
    biome = np.array([[I[key] for key in keys]])
    for key in keys:
        assert key in map_illustration._PAINT and key in hex_map.BIOME_TERRAIN
        assert biomes.explain_grassland(key)
    vocab = terran_vocabulary()
    assert vocab.weight(biome, 'waterlogged')[0, 2] == .6
    assert not vocab.mask(biome, 'aquatic').any()
    values = vegetation_types.classify_arrays(land=np.ones(shape, bool),
        elevation=np.zeros(shape), biome_id=biome, temp_coldest=np.zeros(shape),
        temp_warmest=np.full(shape, 25.), precip_annual=np.full(shape, 1000.))
    np.testing.assert_array_equal(values, [[11, 13, 24, 25]])


def test_serialized_new_and_legacy_ids_keep_their_saved_cell_and_vegetation_reading(tmp_path):
    from tests.professionalization_world import build_professionalization_world
    from world.cell_inspector import inspect_world_cell
    from world.vegetation_types import classify_saved_world
    path = build_professionalization_world(tmp_path)
    with np.load(path / 'world_data.npz', allow_pickle=False) as data:
        fields = {key: data[key] for key in data.files}
    row, col = np.argwhere(fields['land'])[0]
    h, w = fields['land'].shape
    lat, lon = 90 - (row + .5) * 180 / h, -180 + (col + .5) * 360 / w
    for key, vegetation in [('temperate_grass', 11), ('tall_grass_prairie', 11),
                            ('short_grass_prairie', 13), ('flooded_grassland', 24),
                            ('montane_grassland', 25)]:
        fields['biome_id'][row, col] = I[key]
        fields['precip_annual'][row, col] = 550.
        fields['temp_coldest'][row, col] = -2.
        np.savez_compressed(path / 'world_data.npz', **fields)
        cell = inspect_world_cell(str(path), lat, lon)
        assert cell['ecology']['biome'] == biomes.BIOME_NAMES[I[key]]
        assert classify_saved_world(str(path))[row, col] == vegetation
        reading = cell['ecology']['grassland']
        assert (reading is None) == (key == 'temperate_grass')
        if reading:
            assert reading['kind'] == key and reading['why'] == biomes.explain_grassland(key)


def test_prairies_and_upland_grass_carry_no_tree_symbols():
    """Open grassland has no trees: neither the plates nor their key stamp any."""
    import inspect
    from world import atlas_legend, atlas_stages
    stages = inspect.getsource(atlas_stages)
    for name in ('Tall-grass prairie', 'Short-grass prairie', 'Montane grassland',
                 'Temperate grassland'):
        assert name not in atlas_legend._TREES
        assert f'"{name}": (' not in stages
    # Savanna keeps its scattered trees and flooded grass its reeds.
    assert atlas_legend._TREES['Tropical savanna'][0] == 'broad'
    assert atlas_legend._TREES['Flooded grassland'][0] == 'marsh'


def test_pampas_is_the_mild_winter_tall_grass_prairie():
    from world import vegetation_types as vt
    land = np.ones((1, 3), dtype=bool)
    fields = dict(land=land, elevation=np.full((1, 3), 100.),
                  biome_id=np.array([[I['tall_grass_prairie']] * 2 + [I['temperate_grass']]]),
                  temp_coldest=np.array([[6., -8., 6.]]), temp_warmest=np.array([[24.] * 3]),
                  precip_annual=np.array([[700., 700., 420.]]))
    got = [vt.class_row(v)[0] for v in vt.classify_arrays(**fields)[0]]
    assert got == ['humid_grassland', 'tall_grass', 'short_grass']


def test_every_grassland_class_has_senses_and_living_text():
    from world.gazetteer import BIOME_LIVING, BIOME_SENSES
    for key in ('tall_grass_prairie', 'short_grass_prairie', 'flooded_grassland', 'montane_grassland'):
        name = biomes.BIOMES[I[key]][1]
        assert set(BIOME_SENSES[name]) == {'sight', 'sound', 'smell', 'touch'}
        assert all(BIOME_SENSES[name].values()) and BIOME_LIVING[name]


@pytest.mark.parametrize('t_ann,t_hot,t_cold,rain,forest,expected', [
    # Köppen-dry with a winter month under -3 °C: the Kazakh steppe.
    (5., 22., -6., 200., 1., 'cold_steppe'),
    (5., 22., -3., 200., 1., 'short_grass_prairie'),
    # Mild winters but no month at 18 °C (k′): the Patagonian steppe.
    (7., 14., 1., 200., 1., 'cold_steppe'),
    (7., 18., 1., 200., 1., 'short_grass_prairie'),
    # Open only because trees close in slowly: not Köppen-dry, not steppe.
    (5., 22., -6., 300., .7, 'short_grass_prairie'),
])
def test_cold_dry_open_ground_is_cold_steppe_warm_of_the_boreal_line(
        t_ann, t_hot, t_cold, rain, forest, expected):
    from tests.test_wetlands import _world, _classify
    world = _world(t_ann=t_ann, t_hot=t_hot, t_cold=t_cold, precip=rain, slope=.01)
    result, _, aridity = _classify(world, forest_cover=forest)
    assert (result == I[expected]).all(), (biomes.BIOMES[int(result[0, 0])][0], float(aridity[0, 0]))


def test_painted_grassland_is_cold_steppe_where_the_classifier_draws_it():
    shape = (2, 3)
    field = lambda value: np.full(shape, float(value))
    out = biomes.follow_painted(
        np.full(shape, I['temperate_forest'], np.int16), np.ones(shape, bool),
        np.zeros(shape, np.uint8), ['grassland'], t_ann=field(5.), t_hot=field(22.),
        t_cold=np.array([[-6., -6., -6.], [2., 2., 2.]]), p_ann=field(400.),
        p_dry=field(20.), summer_dry=np.zeros(shape, bool), cfg=CONFIG)
    assert (out[0] == I['cold_steppe']).all() and (out[1] == I['temperate_grass']).all()
    assert '−3 °C' in biomes.explain_grassland('cold_steppe')
