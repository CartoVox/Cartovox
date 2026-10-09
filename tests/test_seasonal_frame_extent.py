"""Compression must cover the same globe that readers assign to its pixels."""
from types import SimpleNamespace

import numpy as np
import pytest

from world.grid_sampling import box_grid, compact_shape
from world.climate import seasonal_frames, SEASONAL_FRAME_VERSION


def reference(values, shape, maximum=False):
    """Independent slow rectangle intersection on normalized pixel edges."""
    h, w = values.shape
    out = np.empty(shape)
    for r in range(shape[0]):
        for c in range(shape[1]):
            total, area, found = 0., 0., []
            for y in range(h):
                dy = max(0., min((r+1)/shape[0], (y+1)/h) - max(r/shape[0], y/h))
                for x in range(w):
                    dx = max(0., min((c+1)/shape[1], (x+1)/w) - max(c/shape[1], x/w))
                    weight = dx * dy
                    if weight > 1e-15:
                        total += values[y,x] * weight; area += weight; found.append(values[y,x])
            out[r,c] = max(found) if maximum else total/area
    return out


@pytest.mark.parametrize("source,target", [((5,9),(2,4)), ((7,8),(3,4)), ((4,7),(2,3)),
                                         ((3,5),(7,9)), ((4,8),(2,4))])
@pytest.mark.parametrize("maximum", [False, True])
def test_complete_footprint_matches_independent_intersections(source, target, maximum):
    values = np.random.default_rng(293).uniform(-10,30,source).astype(np.float32)
    out = box_grid(values, target, maximum=maximum)
    np.testing.assert_allclose(out, reference(values, target, maximum), rtol=1e-6, atol=1e-6)
    assert out.min() >= values.min() and out.max() <= values.max()
    if not maximum:
        assert out.astype(float).mean() == pytest.approx(values.astype(float).mean(), abs=1e-6)


@pytest.mark.parametrize("shape", [(90,180),(720,1440),(3,7),(5,9)])
def test_storage_shape_and_even_world_precision_are_preserved(shape):
    values = np.random.default_rng(22).uniform(-20,40,shape).astype(np.float32)
    frame = seasonal_frames(SimpleNamespace(seasons={"spring":{"temperature":values}}))['season_spring_temperature']
    assert frame.shape == compact_shape(shape) and frame.dtype == np.float16
    if not any(n % 2 for n in shape):
        expected = values.reshape(shape[0]//2,2,shape[1]//2,2).mean((1,3)).astype(np.float16)
        np.testing.assert_array_equal(frame, expected)
    elif min(shape)//2 < 2:
        np.testing.assert_array_equal(frame,values.astype(np.float16))


def test_last_row_and_column_are_not_lost():
    values = np.zeros((5,9),np.float32); values[-1,:]=9.;values[:,-1]=9.
    frame = seasonal_frames(SimpleNamespace(seasons={"spring":{"precip_raw":values}}))['season_spring_precip_raw']
    assert frame[-1,-1] > 0 and frame[-1,0] > 0 and frame[0,-1] > 0
    assert frame.astype(float).mean() == pytest.approx(values.mean(), abs=.002)


def make_world(root, version):
    from tests.test_weather_year import build_world, SEASONS
    build_world(str(root), height=9, width=18, tides=False)
    with np.load(root/'world_data.npz') as archive:
        fields = dict(archive)
    fields['land'][-2:]=True
    fields['elevation'][-2:]=100.
    fields['coastal_tidal_range_m'] = np.zeros((9,18))
    fields['coastal_tidal_range_m'][-1]=9.
    sources = {s:{'temperature':np.full((9,18),10.,np.float32),
                  'pressure':np.ones((9,18),np.float32),
                  'wind_u':np.ones((9,18),np.float32),
                  'wind_v':np.ones((9,18),np.float32),
                  'precip_raw':np.ones((9,18),np.float32)} for s in SEASONS}
    sources['spring']['temperature'][-1] = 50.
    if version == 2:
        fields.update(seasonal_frames(SimpleNamespace(seasons=sources)))
        fields['seasonal_frame_version'] = np.array(SEASONAL_FRAME_VERSION,dtype=np.int16)
    else:
        fields.update({f'season_{s}_{key}':v[:8].reshape(4,2,9,2).mean((1,3)).astype(np.float16)
                       for s,parts in sources.items() for key,v in parts.items()})
    np.savez_compressed(root/'world_data.npz',**fields)


@pytest.mark.parametrize("version", [1,2])
def test_weather_context_matches_declared_storage_extent(tmp_path,version):
    from world import weather_year as wy
    from world.climate_lab import seasonal_frames as read_seasons
    make_world(tmp_path,version)
    year = wy.load_year(str(tmp_path))
    assert year.legacy_cropped_extent == (version == 1)
    assert year.seasonal_frame_version == version
    assert year.coastal_tide_m[-1,-1] == (9 if version == 2 else 0)
    assert bool(year.land[-1,-1]) == (version == 2)
    assert wy.frame_png(str(tmp_path),'temperature',0).startswith(b'\x89PNG')
    reading = read_seasons(str(tmp_path))
    assert reading['evidence']['seasonal_frame_version'] == version
    assert reading['evidence']['legacy_cropped_extent'] == (version == 1)


def test_particle_vectors_do_not_discard_edge_flow():
    from world.weather_year import _thin_to
    values = np.zeros((5,9),np.float32); values[-1]=20.
    assert _thin_to(values,2,4).mean() == pytest.approx(4.)


def test_versioned_storage_requires_all_frames_and_supported_version():
    from tests.test_scientific_validation import _valid_legacy_fields
    from world.scientific_validation import validate_archive_fields
    from world.field_schema import SEASONAL_FIELDS
    fields = _valid_legacy_fields((5,9))
    fields.update({key:np.ones((2,4),np.float16) for key in SEASONAL_FIELDS})
    fields['seasonal_frame_version']=np.array(2,np.int16)
    assert validate_archive_fields(fields)['passed']
    fields['seasonal_frame_version']=np.array(3,np.int16)
    assert not validate_archive_fields(fields)['passed']
    fields['seasonal_frame_version']=np.array(2,np.int16)
    del fields['season_spring_temperature']
    assert not validate_archive_fields(fields)['passed']


def test_partial_or_damaged_weather_year_is_not_interpolated_as_complete(tmp_path):
    from world import weather_year as wy
    from tests.test_seasonal_reader_guards import rewrite
    make_world(tmp_path,2)
    rewrite(tmp_path,'season_spring_temperature',np.full((4,9),np.nan))
    with pytest.raises(ValueError, match='finite real'):
        wy.load_year(str(tmp_path))
    rewrite(tmp_path,'season_spring_temperature',None)
    out=wy.year_index(str(tmp_path))
    assert not out['available'] and 'complete set' in out['note']
