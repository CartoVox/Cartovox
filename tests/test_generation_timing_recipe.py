"""Elapsed build work must match the recipe, current generator and machine."""
from copy import deepcopy
from dataclasses import replace
import json

import pytest

from world.build_history import load, record, workload
from world.config import CONFIG
from world.generation_performance import worker_limit
from world.generation_preflight import REFERENCE_MACHINE, preflight
from world.presets import get_preset_config


@pytest.fixture(autouse=True)
def serial_scope():
    with worker_limit(1):
        yield


@pytest.fixture(autouse=True)
def with_the_transport_kernel(monkeypatch):
    """The reference bands assume the kernel; a checkout without it built
    quotes the slower run (tests/test_generation_preflight.py)."""
    from world import transport_kernel
    monkeypatch.setattr(transport_kernel, 'available', lambda: True)


def timed_row(report, seconds=600):
    shape = report['shape']
    return dict(seconds=seconds, width=shape['grid']['width'], height=shape['grid']['height'],
        atlas=shape['atlas'], atlas_source=shape['atlas_source'], climate_workers=shape['climate_workers'],
        samples_per_year=shape['samples_per_year'], city_maps=shape['city_maps'], output_bytes=250_000_000,
        workload=deepcopy(shape['workload']))


def test_same_grid_different_land_shapes_learn_separate_estimates(tmp_path):
    balanced, shattered = CONFIG, get_preset_config('archipelago')
    rows = [timed_row(preflight(cfg=balanced, tier='full'), 200),
            timed_row(preflight(cfg=shattered, tier='full'), 1200)]
    ordinary = preflight(cfg=balanced, tier='full', history=rows, storage_path=tmp_path)
    islands = preflight(cfg=shattered, tier='full', history=rows, storage_path=tmp_path)
    assert ordinary['time']['samples'] == islands['time']['samples'] == 1
    assert ordinary['time']['range_seconds'] == [150, 300]
    assert islands['time']['range_seconds'] == [900, 1800]
    assert islands['shape']['morphology'] == 'Shattered Archipelago'
    assert ordinary['shape']['workload']['recipe_sha256'] != islands['shape']['workload']['recipe_sha256']
    # Storage has a distinct purpose and still learns from both output grids.
    assert ordinary['storage']['samples'] == islands['storage']['samples'] == 2


@pytest.mark.parametrize('overrides', [{'coast_raggedness': 1.4}, {'land_break_m': 320},
    {'relief_scale': 1.4}, {'moisture_iterations': 350}, {'current_iterations': 1100},
    {'climate_samples_per_year': 12}, {'radius_km': 7000}, {'erosion_passes': 7}])
def test_advanced_physics_and_morphology_are_not_pooled(tmp_path, overrides):
    base = preflight(cfg=CONFIG, tier='full')
    result = preflight(cfg=CONFIG, tier='full', history=[timed_row(base)],
                       overrides=overrides, storage_path=tmp_path)
    assert result['time']['known'] is False
    assert result['time']['range_text'] == 'Not measured'
    assert result['time']['reference_range_seconds'] == [135, 330]
    # The reference names the machine and date it was measured on, and says
    # it is not this recipe's time.
    assert REFERENCE_MACHINE in result['time']['text']
    assert 'take their own time' in result['time']['text']
    assert REFERENCE_MACHINE in result['time']['note']
    assert result['storage']['samples'] == 1


@pytest.mark.parametrize('field,value', [('generator', {'app_version': '0.9.9', 'generator_epoch': 12}),
    ('machine', {'platform': 'another machine'}), ('memory_profile', 'low_memory'),
    ('build_kind', 'version_update'), ('source_kind', 'imported'), ('eligible', False)])
def test_old_generator_machine_profile_and_partial_work_are_not_current_timing(tmp_path, field, value):
    base = preflight(cfg=CONFIG, tier='full')
    row = timed_row(base)
    row['workload'][field] = value
    result = preflight(cfg=CONFIG, tier='full', history=[row], storage_path=tmp_path)
    assert result['time']['samples'] == 0 and not result['time']['known']
    assert result['storage']['samples'] == 1


def test_observed_workers_and_sampling_must_both_match(tmp_path):
    base = preflight(cfg=CONFIG, tier='full')
    row = timed_row(base)
    for changed in ({'climate_workers': 4}, {'samples_per_year': 12}):
        result = preflight(cfg=CONFIG, tier='full', history=[{**row, **changed}], storage_path=tmp_path)
        assert not result['time']['known']


def test_legacy_rows_are_readable_for_storage_but_not_new_timing(tmp_path):
    row = timed_row(preflight(cfg=CONFIG, tier='full'))
    del row['workload']
    (tmp_path / 'build_history.json').write_text(json.dumps({'schema_version': 5, 'builds': [row]}))
    result = preflight(cfg=CONFIG, tier='full', history=load(str(tmp_path)), storage_path=tmp_path)
    assert not result['time']['known'] and result['storage']['samples'] == 1


@pytest.mark.parametrize('field,value', [('width', 'broken'), ('height', {}),
    ('climate_workers', []), ('output_bytes', float('nan')), ('seconds', float('inf')),
    ('seconds', True), ('samples_per_year', 'wrong')])
def test_best_effort_history_cannot_crash_create(tmp_path, field, value):
    row = timed_row(preflight(cfg=CONFIG, tier='full'))
    result = preflight(cfg=CONFIG, tier='full', history=[None, {**row, field: value}], storage_path=tmp_path)
    assert result['time']['known'] is False or field == 'output_bytes'


def test_seed_and_output_directory_do_not_fragment_same_recipe_timings():
    first = workload(CONFIG)
    second = workload(replace(CONFIG, seed=191, story_seed=555, out_dir='/tmp/another-world'))
    assert first == second


@pytest.mark.parametrize('source', ['terrain_heightmap_path', 'geologic_foundation_path', 'tectonic_intent_path'])
def test_external_source_configs_do_not_borrow_procedural_timings(source):
    base = preflight(cfg=CONFIG, tier='full')
    result = preflight(cfg=replace(CONFIG, **{source: '/tmp/input'}), tier='full', history=[timed_row(base)])
    assert result['shape']['workload']['eligible'] is False
    assert result['time']['known'] is False
    assert 'excluded from procedural timings' in result['time']['note']


def test_worksheet_composes_chosen_variation_and_planet_inputs_without_reapplying_advanced(tmp_path):
    from studio_routes.creation import post_creation_checklist
    from world.brief import starter_brief
    base = {'brief': starter_brief('archipelago'), 'planet_profile': 'ice_age',
            'overrides': {'coast_raggedness': 1.7, 'climate_samples_per_year': 12}}
    request = {'preset': 'balanced', 'tier': 'full', 'atlas': False,
               'values': {'coast_raggedness': 1.2}, 'generation_inputs': base}
    result = post_creation_checklist(request).body['preflight']
    from world.composition import compose
    effective = compose(base['brief'], base['planet_profile'], base['overrides'])['config']
    expected = preflight(cfg=effective, tier='full')['shape']['workload']
    assert result['shape']['workload'] == expected
    assert result['shape']['samples_per_year'] == 12
    assert 'Shattered Archipelago' in result['shape']['morphology']
    imported = post_creation_checklist({**request, 'terrain_import': True}).body['preflight']
    assert imported['shape']['workload']['eligible'] is False
    assert imported['shape']['workload']['source_kind'] == 'imported'
    # The map is the land shape: the recipe's land shape is not named as
    # though it were built (the 22 October audit's "Shattered Archipelago").
    assert imported['shape']['morphology'] == 'Your imported map'
    # Motions given to an imported plate map's regions keep it an import.
    moved = post_creation_checklist({**request, 'terrain_import': True, 'generation_inputs': {
        **base, 'tectonic_intent': {'plates': [{'id': 'plate-map-1', 'lat': 0, 'lon': 0,
                                                'guide_region': 0, 'drift_bearing_deg': 90}]}}}).body['preflight']
    assert moved['shape']['workload']['source_kind'] == 'imported'
    assert moved['shape']['morphology'] == 'Your imported map'


@pytest.mark.parametrize('overrides', ['bad', [], 4, True])
def test_cost_request_rejects_malformed_nested_overrides(overrides):
    from studio_routes.creation import post_creation_checklist
    answer = post_creation_checklist({'generation_inputs': {'overrides': overrides}})
    assert answer.status == 400
    assert answer.body['error'] == 'Generation overrides must be an object'


def test_fresh_generation_records_actual_recipe_and_normalized_empty_edits(tmp_path, monkeypatch):
    from generate import build_world
    monkeypatch.setenv('CARTOVOX_DATA_DIR', str(tmp_path / 'app'))
    cfg = replace(get_preset_config('archipelago'), seed=60613, width=180, height=90,
        out_dir=str(tmp_path / 'world'), moisture_iterations=8, current_iterations=12,
        erosion_passes=0, n_cradles=4, n_secondary=6, n_towns=20,
        fantasy_enabled=False, generate_city_maps=False)
    build_world(cfg, atlas_enabled=False, prepare_deferred_atlas=True)
    rows = load()
    assert len(rows) == 1
    actual = rows[0]
    assert actual['workload']['eligible'] is True
    assert actual['workload'] == workload(cfg)
    assert actual['climate_workers'] == 1 and actual['samples_per_year'] == cfg.climate_samples_per_year
    quote = preflight(cfg=cfg, tier='sketch', width=180, height=90, history=rows)
    # Preflight enforces tier budgets. It must not borrow this shortened test
    # fixture for a standard Sketch/Quick/Full solve merely because grids match.
    assert not quote['time']['known']


def test_unknown_and_non_generation_recorders_do_not_invent_a_fresh_recipe(tmp_path):
    assert record(10, cfg=CONFIG, build_kind='version_update', data_root=str(tmp_path))
    assert record(10, data_root=str(tmp_path))
    rows = load(str(tmp_path))
    assert rows[0]['workload']['eligible'] is False
    assert 'workload' not in rows[1]


def test_real_atlas_record_keeps_its_source_and_matches_requested_recipe(tmp_path, monkeypatch):
    from generate import build_world
    from world.generation_quality import apply_atlas_finish, enforce_studio_quality
    monkeypatch.setenv('CARTOVOX_DATA_DIR', str(tmp_path / 'app'))
    cfg, _ = enforce_studio_quality(replace(CONFIG, seed=60613, fantasy_enabled=False,
        generate_city_maps=False, plate_width_world=240, plate_width_continent=240,
        plate_width_region=200), tier='sketch')
    cfg = apply_atlas_finish(replace(cfg, width=180, height=90, out_dir=str(tmp_path / 'world')), 'draft')
    options = {'quality': 'draft', 'include_world': True, 'include_continents': False,
               'include_regions': False, 'world_format': 'rectangular', 'label_output': 'named'}
    build_world(cfg, atlas_enabled=True, atlas_plan=options)
    actual = load()[0]
    assert actual['atlas_source'] is True and (tmp_path / 'world/atlas_source.json').is_file()
    assert actual['requested_plate_count'] == actual['completed_plate_count'] == 1
    quote = preflight(cfg=cfg, tier='sketch', atlas=True, atlas_options=options,
                      width=180, height=90, history=[actual])
    assert quote['shape']['atlas_source'] is True
    assert quote['time']['known'] is True and quote['time']['samples'] == 1
