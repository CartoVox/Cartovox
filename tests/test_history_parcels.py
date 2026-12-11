"""History preserves the source cells and stores them without lossy coercion."""
import base64
import copy
import zlib

import numpy as np
import pytest

from world.history_ground import build_ground, geometry
from world.history_parcels import MAX_HISTORY_CELLS, encode_labels, parcel_labels


def world(land, *, owners=None, suitability=None, radius=6371):
    shape = land.shape
    return {'seed': 60613, 'arrays': {
        'land': land, 'lake': np.zeros(shape, bool),
        'realm': np.where(land, 0, -1) if owners is None else owners,
        'suitability': land * .7 if suitability is None else suitability,
        'elevation': np.zeros(shape), 'precip_annual': np.full(shape, 600.),
        'drainage_km2': np.zeros(shape), 'resource_development_potential': np.full(shape, .4)},
        'summary': {'planet': {'radius_km': radius}},
        'lore': {'realms': [{'id': 'realm_1', 'name': 'First'},
                            {'id': 'realm_8', 'name': 'Eighth'}]}, 'routes': []}


def assert_connected(labels):
    """Independent traversal: one four-edge component per parcel, with seam wrap."""
    unseen = set(map(tuple, np.argwhere(labels >= 0)))
    seen_parcels = set()
    height, width = labels.shape
    while unseen:
        start = unseen.pop()
        parcel = labels[start]
        assert parcel not in seen_parcels, f'disconnected parcel {parcel}'
        seen_parcels.add(parcel)
        stack = [start]
        while stack:
            r, c = stack.pop()
            for point in ((r-1, c), (r+1, c), (r, (c-1) % width), (r, (c+1) % width)):
                if 0 <= point[0] < height and point in unseen and labels[point] == parcel:
                    unseen.remove(point)
                    stack.append(point)


@pytest.mark.parametrize('fraction', [1, 2, 3])
def test_native_cells_owners_and_nonlinear_capacity_survive_small_features(fraction):
    # Wider than the old history grid. A one-cell realm or coastline is still real.
    yy, xx = np.indices((12, 1440))
    land = xx % 3 < fraction
    owners = np.where(land, np.where(xx % 11 == 0, 7, 0), -1)
    suitability = np.where(xx % 3 == 0, .1, .9)
    state = world(land, owners=owners, suitability=suitability, radius=3200)
    state['arrays']['lake'][5, 300] = True
    on = land & ~state['arrays']['lake']
    ground = build_ground(state, 60613)
    assert ground.shape == land.shape and ground.step == 1
    np.testing.assert_array_equal(ground.labels >= 0, on)
    np.testing.assert_array_equal(ground.initial_owner[ground.labels[on]], owners[on])
    # Independently integrate each latitude band; no source-field averaging before power.
    edges = np.deg2rad(np.linspace(90, -90, 13))
    area = 3200**2 * (2*np.pi / 1440) * np.diff(-np.sin(edges))[:, None]
    expected_area = float((area * on).sum())
    expected_capacity = float((area * on * 30 * np.maximum(suitability-.08, 0)**1.6).sum())
    assert ground.area.sum() == pytest.approx(expected_area, rel=1e-12)
    assert ground.capacity.sum() == pytest.approx(expected_capacity, rel=1e-12)
    assert_connected(ground.labels)


def test_tiny_islands_and_corner_contacts_do_not_share_a_parcel():
    land = np.zeros((40, 80), bool)
    land[10:25, 20:40] = True
    land[25, 40] = land[26, 41] = True  # Corner touches are not land crossings.
    land[12, 42] = land[12, 44] = True  # Nearby, disconnected specks.
    land[30:33, :2] = land[30:33, -2:] = True  # This island crosses the seam.
    ground = build_ground(world(land, radius=100), 60613)
    assert_connected(ground.labels)
    singletons = [(25, 40), (26, 41), (12, 42), (12, 44)]
    for cell in singletons:
        p = ground.labels[cell]
        assert (ground.labels == p).sum() == 1
        assert not ground.neighbours[p]
    assert ground.labels[31, 0] == ground.labels[31, -1]


def test_geometry_bounding_boxes_preserve_rings_including_holes_and_the_seam():
    # Compare against the original whole-grid tracer using the same lossless labels.
    from world.realm_shapes import _rings, _simplify
    land = np.ones((14, 28), bool)
    land[3:7, 4:8] = False
    owners = np.where(np.indices(land.shape)[1] % 7 == 0, 7, 0)
    ground = build_ground(world(land, owners=owners, radius=100), 60613)
    rendered = geometry(ground)
    height, width = land.shape
    for p, actual in enumerate(rendered['parcels']):
        expected = []
        for ring in _rings(ground.labels == p):
            points = _simplify([(float(y), float(x)) for y, x in ring], .35)
            expected.append([[round(-180+x*360/width, 3), round(90-y*180/height, 3)] for y, x in points])
        assert actual == expected


def test_high_resolution_and_large_parcel_ids_round_trip_without_int16_overflow():
    labels = np.full((720, 1440), -1, np.int32)
    labels[200:600, 300:1200] = 40001
    encoded = encode_labels(labels)
    assert len(encoded['data']) < 20000
    np.testing.assert_array_equal(parcel_labels(encoded), labels)
    np.testing.assert_array_equal(parcel_labels(labels.tolist()), labels)
    # The decoder must not hand out writable backing storage of an immutable snapshot.
    assert not parcel_labels(encoded).flags.writeable


@pytest.mark.parametrize('value', [[], [[1.5]], [[-2]], [[True]], [[2**31]],
                                  [[1], [2, 3]], np.zeros((2, 2, 1), int)])
def test_invalid_legacy_labels_are_not_silently_coerced(value):
    with pytest.raises(ValueError):
        parcel_labels(value)


@pytest.mark.parametrize('damage', ['size', 'extra', 'truncated', 'base64', 'negative', 'huge', 'float_shape'])
def test_compressed_labels_reject_damage_and_unbounded_expansion(damage):
    encoded = encode_labels(np.zeros((3, 4), np.int32))
    if damage == 'size':
        encoded['data'] = base64.b64encode(zlib.compress(bytes(4_000_000))).decode()
    elif damage == 'extra':
        encoded['data'] = base64.b64encode(base64.b64decode(encoded['data']) + b'extra').decode()
    elif damage == 'truncated':
        encoded['data'] = base64.b64encode(base64.b64decode(encoded['data'])[:-1]).decode()
    elif damage == 'base64':
        encoded['data'] = 'invalid!'
    elif damage == 'negative':
        encoded['data'] = base64.b64encode(zlib.compress(np.full((3, 4), -2, '<i4').tobytes())).decode()
    else:
        encoded['shape'] = [MAX_HISTORY_CELLS, 2] if damage == 'huge' else [3., 4]
    with pytest.raises(ValueError):
        parcel_labels(encoded)


@pytest.mark.parametrize('problem', ['no_land', 'radius', 'realm_fraction', 'unknown_owner', 'land_mask',
                                     'lake_mask', 'rain_shape', 'nan_elevation', 'seasonal_shape'])
def test_invalid_ground_is_reported_before_inventing_history(problem):
    state = world(np.ones((6, 12), bool))
    arrays = state['arrays']
    if problem == 'no_land':
        arrays['land'][:] = False
    elif problem == 'radius':
        state['summary']['planet']['radius_km'] = 0
    elif problem == 'realm_fraction':
        arrays['realm'] = arrays['realm'].astype(float) + .1
    elif problem == 'unknown_owner':
        arrays['realm'][:] = 3
    elif problem == 'land_mask':
        arrays['land'] = np.full((6, 12), 2)
    elif problem == 'lake_mask':
        arrays['lake'] = np.full((6, 12), np.nan)
    elif problem == 'rain_shape':
        arrays['precip_annual'] = np.ones((3, 6))
    elif problem == 'nan_elevation':
        arrays['elevation'][0, 0] = np.nan
    else:
        for name in ('midwinter', 'spring', 'midsummer', 'autumn'):
            arrays[f'season_{name}_precip_raw'] = np.ones((2, 3, 4))
    with pytest.raises(ValueError):
        build_ground(state, 60613)


def test_legacy_fallbacks_are_reported_separately_from_measured_ground():
    state = world(np.ones((6, 12), bool))
    for field in ('suitability', 'resource_development_potential', 'lake'):
        del state['arrays'][field]
    ground = build_ground(copy.deepcopy(state), 60613)
    assert set(ground.evidence['fallback_fields']) == {
        'suitability', 'resource_development_potential', 'lake', 'seasonal_rain'}
    assert 'scenario' in ground.evidence['capacity_basis'].lower()
    assert 'inferred' in ground.evidence['variability_basis'].lower()


def _parcels(labels, keep):
    """Each parcel lying wholly in ``keep``, as its set of cells."""
    out = set()
    for parcel in np.unique(labels[labels >= 0]):
        cells = labels == parcel
        if keep[cells].all():
            out.add(frozenset(map(tuple, np.argwhere(cells).tolist())))
    return out


def test_a_lake_added_far_away_leaves_the_other_parcels_as_they_were():
    """The ground's free seeds were taken in a shuffle of the land's cells, so
    one lake an edit added anywhere moved every later cell's place in it and
    re-cut the parcels, and every realm's reference residents, the world over
    (a local rebuild's far realms changed their Compendium pages). Each cell
    now draws its own place, and parcels away from the lake stand."""
    yy, xx = np.indices((48, 96))
    land = (yy > 8) & (yy < 40)
    owners = np.where(land, np.where(xx < 48, 0, 7), -1)
    suitability = np.where(land, .4 + .5 * ((xx * 7 + yy * 3) % 11) / 10, 0.)
    state = world(land, owners=owners, suitability=suitability)
    state['lore']['realms'] = [{'id': 'realm_1', 'name': 'First'}, {'id': 'realm_8', 'name': 'Eighth'}]
    before = build_ground(copy.deepcopy(state), 60613)
    state['arrays']['lake'][24, 10] = True
    after = build_ground(state, 60613)
    far = np.zeros(land.shape, bool)
    far[:, 40:80] = True
    kept = _parcels(before.labels, far)
    assert kept and kept == _parcels(after.labels, far)
