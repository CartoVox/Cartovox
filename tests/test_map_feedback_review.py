"""Regressions found while reviewing the eight map exploration changes."""
from dataclasses import replace

import numpy as np
import pytest

from test_map_feedback import world  # Shared saved-world fixture.
from test_atlas_variants import _tiny_plate_inputs
from world import deferred_atlas
from world.manifest import read_json


@pytest.fixture
def atlas_world(world, monkeypatch):
    grid, cfg, elevation, land, hydrology, biome, canopy, civ, settle, names = _tiny_plate_inputs()
    settle.realm[land & (grid.lon2d_deg > 0)] = 7
    cfg = replace(cfg, out_dir=str(world), plate_width_world=420,
                  plate_width_continent=420, plate_width_region=420)
    inputs = dict(grid=grid, cfg=cfg, elevation=elevation, land=land,
                  hydrology=hydrology, biome_id=biome, canopy=canopy,
                  civilization=civ, settlement=settle, names=names,
                  tectonics=None, fantasy=None)
    def load(*_args):
        return dict(inputs, summary=read_json(str(world / 'world_summary.json')))
    monkeypatch.setattr(deferred_atlas, '_saved_atlas_inputs', load)
    return world, inputs


def options(subject, **values):
    from studio_routes.jobs import _atlas_options
    result, error = _atlas_options({'atlas_options': dict(
        include_world=False, include_continents=False, include_regions=True,
        region_plates=subject, **values)})
    assert error is None
    return result


def test_explicit_suggested_subject_survives_route_normalization():
    assert options('hearths')['region_plates'] == 'hearths'


def test_rectangle_can_switch_to_suggested_regions_and_world_only(atlas_world):
    folder, _inputs = atlas_world
    expected = (folder / 'world_data.npz').read_bytes()
    rectangle = options('rectangle', region_bounds=[-20, 20, 170, -170], region_title='Date-line coast')
    deferred_atlas.render_saved_atlas_variants(str(folder), label_output='both', atlas_options=rectangle)
    kept = [row['path'] for row in read_json(str(folder / 'world_summary.json'))['atlas_plates']
            if row.get('custom_bounds')]
    default = deferred_atlas.render_saved_atlas_variants(
        str(folder), label_output='named', atlas_options=options('hearths'))
    assert default['completed'] and not any(row.get('custom_bounds') for row in default['completed'])
    selection = default['atlas_render']['selection']
    assert selection.get('region_plates', 'hearths') == 'hearths'
    assert 'region_bounds' not in selection and 'region_title' not in selection
    assert all((folder / path).is_file() for path in kept)
    deferred_atlas.render_saved_atlas_variants(str(folder), label_output='named',
        atlas_options=dict(include_world=True, include_continents=False, include_regions=False))
    assert (folder / 'world_data.npz').read_bytes() == expected


@pytest.mark.parametrize('legacy_record', [False, True])
def test_cancelled_all_realms_resume_the_same_subjects(atlas_world, legacy_record):
    folder, _inputs = atlas_world
    paused = deferred_atlas.render_saved_atlas_variants(
        str(folder), label_output='both', atlas_options=options('realms'),
        stop_callback=lambda: any((folder / 'plates').glob('realm-0*.webp')))
    assert paused['stopped'] and len(paused['atlas_render']['deferred']) == 1
    if legacy_record:
        summary = read_json(str(folder / 'world_summary.json'))
        for row in summary['atlas_render']['deferred']:
            row.pop('realm_subject', None); row.pop('realm_id', None)
        from world.manifest import atomic_write_json
        atomic_write_json(str(folder / 'world_summary.json'), summary)
    resumed = deferred_atlas.render_deferred_atlas(str(folder), region_frame='whole', region_outline=False)
    assert {row.get('realm_id') for row in resumed['completed']} == {7}
    assert all(not row.get('subject') for row in resumed['completed'])
    assert resumed['atlas_render']['selection']['region_plates'] == 'realms'
    assert not resumed['deferred']


def test_cancelled_rectangle_keeps_its_exact_frame_and_identity(atlas_world):
    folder, _inputs = atlas_world
    choice = options('rectangle', region_bounds=[-20, 20, 170, -170], region_title='Open ocean')
    paused = deferred_atlas.render_saved_atlas_variants(str(folder), label_output='both',
        atlas_options=choice, stop_callback=lambda: True)
    pending = paused['atlas_render']['deferred']
    assert len(pending) == 1 and pending[0]['custom_bounds']
    resumed = deferred_atlas.render_deferred_atlas(str(folder), region_frame='whole', region_outline=False)
    assert len(resumed['completed']) == 2
    assert all(row['custom_bounds'] and row['region'] == [-20, 20, 170, 190] for row in resumed['completed'])
    assert resumed['atlas_render']['selection']['region_bounds'] == [-20, 20, 170, -170]


def test_outline_change_retires_a_mismatched_lettering_companion(atlas_world):
    folder, _inputs = atlas_world
    deferred_atlas.render_saved_atlas_variants(str(folder), label_output='both', atlas_options=options('realms'))
    deferred_atlas.render_saved_atlas_variants(str(folder), label_output='named',
        atlas_options=options('realms', region_outline=False))
    records = read_json(str(folder / 'world_summary.json'))['atlas_plates']
    assert not [row for row in records if row.get('realm_subject') and row.get('variant') == 'unlabelled']
    assert list((folder / 'plates' / 'retired').glob('realm-*-unlabelled*'))


def test_grouped_region_uses_largest_landmass_for_its_island_flag():
    from world.physiography import build_physiography
    from world.sphere import Grid
    grid = Grid(360, 180, 6371)
    land = np.zeros((180, 360), bool)
    # More polar cells can cover less area. The eight-cell islet joins the
    # larger six-cell island, but must not become its apparent landmass.
    land[4, 10:16] = True
    land[1, 10:18] = True
    report = build_physiography(grid, np.where(land, 100., -100.), land, minimum_km2=5000)
    labels = report['region_map']
    joined = report['regions'][labels[1, 10]]
    assert joined['landmass_count'] > 1
    assert joined['landmass_km2'] > report['minimum_region_km2']
    assert joined['isolated'] is False


def test_bookmark_can_keep_lettering_and_legacy_records_remain_valid():
    # The public cleaner is also used when importing/restoring project backups.
    from world.map_views import clean_view
    value = dict(id='v1', name='Map', layer='realms', layer_title='Realms',
        camera=dict(x=.5, y=.5, zoom=2),
        presentation=dict(projection='equirectangular', map_style='natural', shallows='glow'),
        turn=0, filters=None, landmarks=dict(enabled=True, categories=[], realm=''),
        grid=dict(mode='off', size=dict(square='10', hex='500')))
    assert clean_view(value)['landmarks'] == value['landmarks']
    value['landmarks']['lettering'] = dict(text=False, icons=True, fixedSize=True, textSize=1.4, iconSize=.8)
    assert clean_view(value)['landmarks']['lettering'] == value['landmarks']['lettering']


def test_world_rebuild_keeps_all_authored_atlas_areas(atlas_world):
    from types import SimpleNamespace
    from world.override import _chosen_plates, _rebuild_atlas_request
    from world.atlas_subjects import plan, slot
    folder, inputs = atlas_world
    rectangles = [plan(inputs, dict(region_plates='rectangle', region_bounds=bounds))[0]
                  for bounds in ([-20, 20, -80, 20], [-10, 30, 10, 90])]
    realms = plan(inputs, dict(region_plates='realms'))
    summary = dict(atlas_plates=rectangles + realms,
                   atlas_render=dict(selection=dict(include_regions=False)))
    request = _rebuild_atlas_request(str(folder), summary)
    context = SimpleNamespace(cfg=inputs['cfg'], grid=inputs['grid'], out_dir=str(folder),
                              atlas_request=request, step=lambda *_: None)
    simulation = SimpleNamespace(land=inputs['land'], elev=inputs['elevation'], hyd=inputs['hydrology'],
                                 civ=inputs['civilization'], fant=None, settle=inputs['settlement'])
    chosen = _chosen_plates(context, simulation, inputs['names'])
    assert {slot(row) for row in rectangles + realms}.issubset({slot(row) for row in chosen})


@pytest.mark.parametrize('bounds', [[1, 1.2, 2, 2.2], [-20, 20, 170, -170]])
def test_rectangles_with_no_coastline_render_both_letterings(atlas_world, bounds):
    folder, _inputs = atlas_world
    result = deferred_atlas.render_saved_atlas_variants(str(folder), label_output='both',
        atlas_options=options('rectangle', region_bounds=bounds))
    assert len(result['completed']) == 2
    assert all((folder / row['path']).is_file() for row in result['completed'])


def test_island_grouping_crosses_the_date_line_without_chaining():
    from world.physiography import _group_small_islands
    from world.sphere import Grid
    grid = Grid(360, 180, 6371)
    labels = np.full((180, 360), -1, dtype=int)
    labels[85:95, 350:359] = 0
    labels[90, 0] = 1
    labels[90, 2] = 2
    classes = np.zeros_like(labels)
    areas = {0: 1e6, 1: 100, 2: 100}
    grouped, _areas, joined = _group_small_islands(grid, labels, classes, areas, labels, areas, 1000)
    assert joined == 1 and grouped[90, 0] == 0 and grouped[90, 2] == 2
    held, _areas, joined = _group_small_islands(grid, labels, classes, areas, labels, areas, 1000, frozenset({0}))
    assert joined == 0 and np.array_equal(held, labels)


def test_unassigned_tectonic_cells_have_no_invented_plate_number(world):
    from world.layer_reading import plate_reading
    assert plate_reading(str(world), {'plate_id': np.array([[-1]])}, 0, 0, (1, 1)) == {
        'line': 'No saved plate at this cell'}
