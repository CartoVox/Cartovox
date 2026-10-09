"""A border's location, recorded cause and nearby terrain are distinct evidence."""
import math
from pathlib import Path

import numpy as np
import pytest

from world.history_eras import edge_geography, trace_border
from world.measurements import spherical_polyline_distance_km


@pytest.mark.parametrize('radius', [3200., 6371., 10000.])
def test_distances_to_spherical_arcs_use_the_planet_radius_and_seam(radius):
    assert spherical_polyline_distance_km((10, 180), [(0, 179), (0, -179)], radius) == pytest.approx(math.radians(10)*radius)
    # The minor arc crosses the seam, not the opposite side of the world.
    assert spherical_polyline_distance_km((0, 0), [(0, 179), (0, -179)], radius) == pytest.approx(math.radians(179)*radius)
    assert spherical_polyline_distance_km((90, 0), [(80, -90), (80, 90)], radius) == pytest.approx(0, abs=1e-8)
    assert spherical_polyline_distance_km((0, 0), [(0, 10), (0, 20)], radius) == pytest.approx(math.radians(10)*radius)
    assert spherical_polyline_distance_km((90, 0), [(0, 0), (0, 90)], radius) == pytest.approx(math.pi/2*radius)
    assert spherical_polyline_distance_km((0, 0), [(0, 10), (0, 10)], radius) == pytest.approx(math.radians(10)*radius)
    assert spherical_polyline_distance_km((0, 0), [(0, 10)], radius) == pytest.approx(math.radians(10)*radius)


def test_ambiguous_or_invalid_lines_never_invent_a_distance():
    for points in ([], [(91, 0)], [(0, float('nan'))], [(0, 0), (0, 180)]):
        with pytest.raises(ValueError):
            spherical_polyline_distance_km((0, 0), points, 6371.)


def ground_case(tmp_path):
    labels = np.tile([0, 0, 0, 1, 1, 1], (6, 1))
    elevation = np.zeros(labels.shape)
    drainage = np.zeros(labels.shape)
    drainage[2, 2] = 90000.  # One river crossing is not a river-following boundary.
    suitability = np.ones(labels.shape)
    suitability[:, [0, 2, 3, 5]] = .1
    suitability[0, [0, 2, 3, 5]] = .8
    fields = dict(elevation=elevation, drainage_km2=drainage, suitability=suitability)
    np.savez(tmp_path/'world_data.npz', **fields)
    # Deliberately stale old inverse-capacity parcel estimates must not be used.
    parcels = [{'elevation': 999, 'suitability': .99}]*2
    return labels, fields, parcels


def test_terrain_samples_are_facts_not_invented_causes_or_empty_population(tmp_path):
    labels, fields, parcels = ground_case(tmp_path)
    result = edge_geography(str(tmp_path), labels, 0, 1, 1, parcels)
    assert result['evidence']['status'] == 'complete'
    assert 'does not establish that the border follows a river' in result['text']
    assert 'does not measure actual settlement' in result['text']
    assert 'where neither people' not in result['text']
    weights = np.cos(np.radians([75,45,15,-15,-45,-75]))
    expected = np.average(fields['suitability'][:,2], weights=weights)
    assert result['evidence']['edge_suitability'] == round(expected,3)
    assert result['evidence']['sides_elevation_m'] == 0


def test_missing_invalid_and_coarse_measurements_are_disclosed(tmp_path):
    labels, fields, parcels = ground_case(tmp_path)
    (tmp_path/'world_data.npz').unlink()
    missing = edge_geography(str(tmp_path), labels, 0, 1, 1, parcels)
    assert missing['evidence']['status'] == 'unavailable'
    assert 'halfway' not in missing['text'] and 'terrain evidence is unavailable' in missing['text']
    fields['elevation'][0,0] = np.nan
    fields['drainage_km2'] = np.zeros((2,2))
    np.savez(tmp_path/'world_data.npz', **fields)
    partial = edge_geography(str(tmp_path), labels, 0, 1, 1, parcels)
    assert partial['evidence']['status'] == 'partial'
    assert partial['evidence']['fields']['elevation'] == 'invalid measured values'
    assert partial['evidence']['fields']['drainage_km2'] == 'grid does not match the saved parcels'
    json_safe = __import__('json').dumps(partial, allow_nan=False)
    assert json_safe
    np.savez(tmp_path/'world_data.npz', **{k: np.ones((12,12)) for k in fields})
    coarse = edge_geography(str(tmp_path), labels, 0, 1, 2, parcels)
    assert '2 × 2 cell blocks' in coarse['text']


def tracer_case():
    labels = np.tile([0,0,1,1], (4,1))
    run = {'parcels': [{'lat':0.,'lon':-45.},{'lat':0.,'lon':45.}], 'radius_km':3200.,
           'params': {'start_year':0}, 'step':1, 'events':[]}
    eras = {'owners': {'initial':[0,1], 'changes':[]},
            'realms': [{'name':'Authored West'}, {'name':'Imported East'}],
            'geometry': {'edges': [[0,1,[[[0.,-45.],[0.,45.]]]]]}}
    return run, eras, labels


def test_starting_border_does_not_claim_a_generated_growth_origin(tmp_path):
    run, eras, labels = tracer_case()
    answer = trace_border(str(tmp_path), run, eras, labels, -10., 0., 0)
    assert answer['found']
    assert answer['distance_km'] == round(math.radians(10)*3200,1)
    assert 'saved starting ownership' in answer['origin']
    assert 'does not record how this earlier border formed' in answer['origin']
    assert 'grew from' not in answer['origin']
    stale = trace_border(str(tmp_path), run, eras, labels, -10., 0., 0, geography_current=False)
    assert stale['geography']['evidence']['reason'] == 'starting inputs not verified'
    assert stale['origin'] == answer['origin']


def test_stale_ground_does_not_mix_into_saved_history_borders(tmp_path):
    from tests.living_history_world import build
    from world import living_history as lh
    from world.storage import read_json
    world = str(build(tmp_path/'world'))
    lh.run_history(world, {'span':100}, write_chronicle=False)
    run = read_json(str(Path(world)/lh.RUN_FILE), {})
    eras = lh.history_eras(world)
    initial = eras['owners']['initial']
    a, _, _ = next(edge for edge in eras['geometry']['edges'] if initial[edge[0]] != initial[edge[1]])
    point = run['parcels'][a]
    before = lh.why_border(world, point['lon'], point['lat'], -1)
    assert before['found'] and before['geography']['evidence']['status'] == 'complete'
    path = Path(world)/'world_data.npz'
    with np.load(path) as data:
        fields = dict(data)
    fields['elevation'] = fields['elevation']+123
    np.savez_compressed(path, **fields)
    after = lh.why_border(world, point['lon'], point['lat'], -1)
    assert after['found'] and after['geography']['evidence']['status'] == 'unavailable'
    assert after['steps'] == before['steps'] and after['origin'] == before['origin']
