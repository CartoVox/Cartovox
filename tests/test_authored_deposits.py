"""Mineral wishes reach durable pins, while geological placement stays distinct."""
import dataclasses

import numpy as np
import pytest

from test_deposits import _world, _fields
from test_resources import synthetic_resource_world
from world import deposits
from world.brief import read_thesis
from world.override import save_world_overrides
from world.region_briefs import read_description, region_mask
from world.resources import GeologicalResources
from world.sphere import Grid


def _region(text='amethyst, tin and silver deposits', **changes):
    return dict({'id': 'mineral_patch', 'shape': 'circle', 'lat': 3.123456,
                 'lon': -120.123456, 'radius_km': 1100, 'name': 'Crown workings',
                 'text': text}, **changes)


@pytest.mark.parametrize('text,wanted,groups', [
    ('amethyst deposit', ['amethyst'], []),
    ('tin and silver deposits', ['tin', 'silver'], []),
    ('metal-rich mountains', [], ['metals']),
    ('gem rich hills', [], ['gems']),
    ('no silver deposits', [], []),
    ('a silver forest with golden dunes', [], []),
    ('rich tin deposits but no gold', ['tin'], []),
    ('a rich kingdom of salt traders', [], []),
    ('hills rich in gold and silver', ['silver', 'gold'], []),
    ('the old deposits of salt', ['salt'], []),
])
def test_region_reader_understands_minerals_without_guessing_colours_or_negatives(text, wanted, groups):
    reading = read_description(text)
    assert reading['minerals'] == wanted
    assert reading['mineral_groups'] == groups
    if 'mountains' in text:
        assert reading['terrain'] == 'raise'


def test_specific_minerals_keep_exact_authored_positions_names_and_generated_sites(tmp_path):
    world = _world(tmp_path)
    baseline = deposits.world_deposits(str(world))['deposits']
    with np.load(world / 'world_data.npz') as data:
        ground = data['elevation'].copy()
    save_world_overrides(str(world), {'region_briefs': [_region()]})
    result = deposits.world_deposits(str(world))
    authored = [row for row in result['deposits'] if row.get('origin') == 'authored']
    assert {row['mineral'] for row in authored} == {'amethyst', 'tin', 'silver'}
    for row in authored:
        assert (row['lat'], row['lon']) == (3.123456, -120.123456)
        assert row['name'].startswith('Crown workings')
        assert row['setting'] == 'authored' and 'author' in row['reason']
    assert [row for row in result['deposits'] if row.get('origin') != 'authored'] == baseline
    # Simulate a new process, and an unrelated saved edit: no duplicate or moving pins.
    deposits._MEMORY.clear()
    assert deposits.world_deposits(str(world))['deposits'] == result['deposits']
    save_world_overrides(str(world), {'region_briefs': [_region()], 'custom_pois': [{'name': 'Unrelated'}]})
    assert [row for row in deposits.world_deposits(str(world))['deposits'] if row.get('origin') == 'authored'] == authored
    with np.load(world / 'world_data.npz') as data:
        np.testing.assert_array_equal(data['elevation'], ground)
    exported = [f for f in deposits.geojson_features(str(world)) if f['properties']['origin'] == 'authored']
    assert len(exported) == 3
    assert all(f['geometry']['coordinates'] == [-120.123456, 3.123456] for f in exported)
    near = deposits.deposits_near(str(world), 3.123456, -120.123456)
    assert len([row for row in near if row.get('origin') == 'authored']) == 3


@pytest.mark.parametrize('action', ['disable', 'remove', 'water'])
def test_disabled_removed_and_water_requests_do_not_leave_stale_pins(tmp_path, action):
    world = _world(tmp_path)
    save_world_overrides(str(world), {'region_briefs': [_region()]})
    assert any(row.get('origin') == 'authored' for row in deposits.world_deposits(str(world))['deposits'])
    regions = [] if action == 'remove' else [_region(enabled=False)] if action == 'disable' else [_region(lat=80)]
    save_world_overrides(str(world), {'region_briefs': regions})
    result = deposits.world_deposits(str(world))
    assert not any(row.get('origin') == 'authored' for row in result['deposits'])
    if action == 'water':
        assert len(result['authored_requests']) == 3
        assert {row['status'] for row in result['authored_requests']} == {'unplaced'}


def test_rich_country_spreads_metal_deposits_only_inside_the_drawn_land(tmp_path):
    world = _world(tmp_path)
    region = _region('metal-rich mountains', lat=1, lon=-120, radius_km=1800)
    save_world_overrides(str(world), {'region_briefs': [region]})
    rows = [row for row in deposits.world_deposits(str(world))['deposits'] if row.get('origin') == 'authored']
    assert {row['mineral'] for row in rows} == {'iron', 'copper', 'tin', 'silver', 'gold'}
    mask = region_mask(Grid(180, 90, 6100), region)
    assert len({(row['lat'], row['lon']) for row in rows}) > 1
    assert all(mask[row['row'], row['col']] and row['grade'] == 'rich' for row in rows)


def test_world_brief_proposes_metal_rich_mountains_and_rejects_negation():
    reading = read_thesis('A world with metal rich mountains.')
    cue = next(row for row in reading['cues'] if row['kind'] == 'setting' and 'resource_mountain_bias' in row['value'])
    assert cue['value'] == {'resource_mountain_bias': 1.0}
    for text in ('no metal-rich mountains', 'avoid metal-rich mountains', 'without metal rich mountains'):
        assert not any(row['kind'] == 'setting' and 'resource_mountain_bias' in row['value'] for row in read_thesis(text)['cues'])


def test_mountain_bias_enriches_metals_in_existing_hosts_and_leaves_fuels_alone():
    args = list(synthetic_resource_world())
    ordinary = GeologicalResources(*args[:8], glaciation=args[8]).run()
    args[1] = dataclasses.replace(args[1], resource_mountain_bias=1.0)
    rich = GeologicalResources(*args[:8], glaciation=args[8]).run()
    mountain = args[2] > 900
    assert np.any(rich.copper_potential[mountain] > ordinary.copper_potential[mountain])
    for key in ('hydrocarbons', 'coal', 'evaporites', 'geothermal'):
        np.testing.assert_array_equal(rich.potentials[key], ordinary.potentials[key])
    fields = _fields()
    fields['elevation'] = np.where(fields['land'], 2000., fields['elevation'])
    plain = deposits.place(fields, seed=991)
    boosted = deposits.place(fields, seed=991, mountain_bias=1)
    assert [row for row in boosted if deposits.MINERALS_BY_ID[row['mineral']]['group'] != 'metals'] == [
        row for row in plain if deposits.MINERALS_BY_ID[row['mineral']]['group'] != 'metals']
    hosts = deposits.mineral_scores(fields)
    for row in boosted:
        if deposits.MINERALS_BY_ID[row['mineral']]['group'] == 'metals':
            assert hosts[row['mineral']][row['row'], row['col']] > 0


def test_metal_rich_mountains_follow_converging_plates_not_height():
    from world.resources import orogen_enrichment
    from world.surface import BEDROCK_INDEX
    fields = _fields()
    # The ancient shield raised into a high plateau, far from the trench.
    craton = fields['land'] & (fields['bedrock_id'] == BEDROCK_INDEX['ancient_shield'])
    fields['elevation'] = np.where(craton, 2400., fields['elevation']).astype(np.float32)
    ground = deposits.Ground(fields)
    convergent = np.minimum(ground.d_collide, ground.d_arc)
    factor = orogen_enrichment(1.0, convergent, ground.orogen)
    assert craton.any() and np.all(factor[craton] == 1.0)
    beside = fields['land'] & (ground.d_arc < 250.0)
    assert beside.any() and np.all(factor[beside] > 1.5)
    metals = {m['id'] for m in deposits.MINERALS if m['group'] == 'metals'}
    on_plateau = [[row for row in deposits.place(fields, seed=991, mountain_bias=bias)
                   if row['mineral'] in metals and craton[row['row'], row['col']]]
                  for bias in (0.0, 1.0)]
    assert len(on_plateau[1]) <= len(on_plateau[0])
    # Banded iron is a marine sediment of the early ocean, not mountain ore.
    args = list(synthetic_resource_world())
    ordinary = GeologicalResources(*args[:8], glaciation=args[8]).run()
    args[1] = dataclasses.replace(args[1], resource_mountain_bias=2.0)
    rich = GeologicalResources(*args[:8], glaciation=args[8]).run()
    np.testing.assert_array_equal(rich.potentials['banded_iron'], ordinary.potentials['banded_iron'])


def test_the_deposit_cache_keeps_through_edits_that_place_no_deposit(tmp_path):
    world = _world(tmp_path)
    before = deposits.fingerprint(str(world))
    save_world_overrides(str(world), {'custom_pois': [{'name': 'Old Mill', 'lat': 1.0, 'lon': 2.0}]})
    assert deposits.fingerprint(str(world)) == before
    save_world_overrides(str(world), {'region_briefs': [_region()]})
    assert deposits.fingerprint(str(world)) != before
