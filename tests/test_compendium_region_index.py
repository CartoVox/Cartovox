"""One-build Lands lookup keeps saved record identity and author-facing bytes."""
import copy
from types import MappingProxyType

import pytest

from world import codex, physiography


def _report():
    return {'regions': [
        {'id': 'a', 'name': 'Discarded duplicate', 'neighbours': ['b']},
        None, 'not a record', {'name': 'Missing identity'},
        {'id': 'b', 'name': 'The March', 'label': 'temperate hills',
         'neighbours': ['a', 'missing', 'a'], 'dominant_biome_id': 999,
         'dominant_bedrock_id': -4},
        MappingProxyType({'id': 'a', 'name': 'The Coast', 'label': 'storm coast',
                          'neighbours': ('b',), 'dominant_biome_id': 12,
                          'dominant_bedrock_id': 2,
                          'elevation_m': {'min': 5., 'median': 20., 'max': 400.}}),
    ]}


def test_bulk_detail_preserves_last_duplicate_unknown_names_and_saved_shapes():
    report = _report()
    original_neighbours = list(report['regions'][4]['neighbours'])
    detail = physiography.region_details(report)
    assert list(detail) == ['a', 'b']
    assert detail['a']['name'] == 'The Coast'
    assert detail['a']['dominant_biome'] == {'id': 12, 'name': 'Temperate broadleaf forest'}
    assert detail['a']['dominant_bedrock'] == {
        'id': 2, 'key': 'sedimentary_basin', 'name': 'Sedimentary basin'}
    assert detail['a']['neighbours'] == [
        {'id': 'b', 'name': 'The March', 'label': 'temperate hills'}]
    assert detail['b']['neighbours'] == [
        {'id': 'a', 'name': 'The Coast', 'label': 'storm coast'},
        {'id': 'missing', 'name': None, 'label': None},
        {'id': 'a', 'name': 'The Coast', 'label': 'storm coast'}]
    assert detail['b']['dominant_biome'] == {'id': 999, 'name': None}
    assert detail['b']['dominant_bedrock'] == {'id': -4, 'key': None, 'name': None}
    assert report['regions'][4]['neighbours'] == original_neighbours
    assert report['regions'][-1]['neighbours'] == ('b',)
    assert 'dominant_biome' not in report['regions'][-1]
    assert detail['a']['elevation_m'] is report['regions'][-1]['elevation_m']
    # The newly created display dictionaries/lists do not modify saved records.
    detail['a']['neighbours'][0]['name'] = 'Changed display only'
    assert report['regions'][4]['name'] == 'The March'


@pytest.mark.parametrize('value', [None, [], '', {'regions': []}, {'regions': [None, 4, {'id': None}]}])
def test_absent_region_collection_stays_empty(value):
    assert physiography.region_details(value) == {}
    assert physiography.region_detail(value, 'missing') is None


def test_bulk_lookup_is_rebuilt_after_author_rename_and_measurement_change():
    report = {'regions': [{'id': 'a', 'name': 'Coast', 'neighbours': ['b']},
                          {'id': 'b', 'name': 'March', 'area_km2': 17., 'neighbours': []}]}
    first = physiography.region_details(report)
    report['regions'][1]['name'] = 'Authored March'
    report['regions'][1]['area_km2'] = 29.
    second = physiography.region_details(report)
    assert first['a']['neighbours'][0]['name'] == 'March'
    assert second['a']['neighbours'][0]['name'] == 'Authored March'
    assert second['b']['area_km2'] == 29.
    assert first['b']['area_km2'] == 17.


def test_string_equivalent_ids_and_nonintegral_categories_keep_old_semantics():
    report = {'regions': [{'id': 7, 'name': 'First'},
                          {'id': '7', 'name': 'Last', 'neighbours': 'malformed',
                           'dominant_biome_id': True, 'dominant_bedrock_id': 2.5}]}
    details = physiography.region_details(report)
    assert list(details) == ['7']
    assert details['7']['name'] == 'Last'
    assert details['7']['neighbours'] == []
    assert details['7']['dominant_biome'] == {'id': True, 'name': None}
    assert details['7']['dominant_bedrock'] == {'id': 2.5, 'key': None, 'name': None}


def test_compendium_pages_keep_duplicate_lookup_and_refresh_between_builds(tmp_path):
    regions = [{'id': 'a', 'name': 'Old coast', 'neighbours': ['b']},
               {'id': 'b', 'name': 'March', 'neighbours': ['a'], 'area_km2': 20.},
               {'id': 'a', 'name': 'Coast', 'neighbours': ['b'], 'area_km2': 10.}]
    saved = copy.deepcopy(regions)
    pages = codex._land_page_targets(regions)
    args = ({'realms': []}, {'names': {}}, {'detailed_realms': []}, {})
    codex._write_land_files(str(tmp_path), regions, pages, *args)
    coast = (tmp_path / pages['a']['filename']).read_text()
    march = (tmp_path / pages['b']['filename']).read_text()
    assert '# Coast\n' in coast and '**Area**: 10.0 km²' in coast
    assert '**Area**: 20.0 km²' in march
    assert pages['b']['wiki'] in coast and pages['a']['wiki'] in march
    assert regions == saved
    regions[1]['name'] = 'Authored March'
    regions[1]['area_km2'] = 29.
    pages = codex._land_page_targets(regions)
    codex._write_land_files(str(tmp_path), regions, pages, *args)
    coast = (tmp_path / pages['a']['filename']).read_text()
    assert pages['b']['wiki'] in coast
    assert '**Area**: 29.0 km²' in (tmp_path / pages['b']['filename']).read_text()
