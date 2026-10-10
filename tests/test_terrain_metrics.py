"""Ground relief must not inherit a basin's hydraulic flat surface."""
from dataclasses import replace,asdict
import json
import numpy as np
import pytest
from world.config import CONFIG
from world.sphere import Grid
from world.hydrology import Hydrology,erosion_increment
from world.terrain_metrics import maximum_descent,saved_check,FIELD,VERSION_FIELD
from world.scientific_validation import validate_archive_fields


def hollow():
    g=Grid(16,10,50.)
    land=np.zeros((g.h,g.w),bool);land[1:-1,1:-1]=True
    z=np.where(land,2000.,-500.)
    z[5,6]=800.;z[5,7]=400.
    cfg=replace(CONFIG,width=g.w,height=g.h,radius_km=g.radius_km,erosion_passes=0,
                hillslope_diffusion_scale=0.)
    m=Hydrology(g,cfg,z,land,np.full(z.shape,1500.),np.full(z.shape,15.))
    m.fill_depressions();m.flow_directions()
    return g,cfg,z,land,m


def oracle(g,z):
    adjacent=g.neighbors8(z)
    dx=(0,1,1,1,0,-1,-1,-1);dy=(-1,-1,0,1,1,1,0,-1)
    result=np.zeros(z.shape)
    for row in range(g.h):
        for col in range(g.w):
            result[row,col]=max(0.,*(float(z[row,col]-adjacent[k,row,col])/
                (np.hypot(dx[k]*g.dlon_km[row,col],dy[k]*g.dlat_km)*1000.) for k in range(8)))
    return result


@pytest.mark.parametrize('width',[15,16])
def test_ground_stencil_matches_explicit_native_recurrence_at_poles_and_seam(width):
    g=Grid(width,9,3200.)
    z=np.random.default_rng(115).normal(size=(g.h,g.w))*900.
    np.testing.assert_allclose(maximum_descent(g,z),oracle(g,z),rtol=1e-15,atol=0.)
    np.testing.assert_array_equal(z,np.random.default_rng(115).normal(size=z.shape)*900.)


def test_uncut_hollow_keeps_real_slope_and_minimum_is_zero():
    g,cfg,z,land,m=hollow()
    expected=400./(g.dlon_km[5,6]*1000.)
    assert m.routing_elevation[5,6]==m.routing_elevation[5,7]
    assert m.max_slope[5,6]==pytest.approx(expected)
    assert m.max_slope[5,7]==0.
    np.testing.assert_allclose(m.max_slope,oracle(g,z),rtol=1e-15)
    np.testing.assert_array_equal(m.elev,z)


def test_real_slope_drives_infiltration_and_stream_power_in_unrepaired_basin():
    g,cfg,z,land,m=hollow()
    permeability=m._substrate_permeability()
    expected=.40*(1-.62*np.clip(m.max_slope[5,6]/.08,0,1))
    assert permeability[5,6]==pytest.approx(expected)
    assert permeability[5,6]<permeability[5,7]==.40
    drainage=np.full(z.shape,100000.)
    cut=erosion_increment(g,z,land,drainage,m.max_slope,cfg)
    flat=erosion_increment(g,z,land,drainage,np.zeros(z.shape),cfg)
    assert cut['elevation'][5,6]<flat['elevation'][5,6]


def saved(tmp_path,z=None):
    g,cfg,ground,land,m=hollow()
    if z is not None:ground=z
    fields={'elevation':ground.astype('f4'),FIELD:maximum_descent(g,ground).astype('f4'),
            VERSION_FIELD:np.asarray(1,np.int16)}
    (tmp_path/'world_config.json').write_text(json.dumps(asdict(cfg)))
    return fields


def test_saved_quantization_bound_retains_actual_numerical_measurement(tmp_path):
    fields=saved(tmp_path,np.random.default_rng(82).normal(size=(10,16))*21000.)
    result=saved_check(tmp_path,fields)
    assert result.status=='pass' and result.evidence['units']=='m/m'


@pytest.mark.parametrize('damage',['routing_flat','units','negative','shape','nan','overflow','precision_overflow','marker','partial'])
def test_saved_proof_rejects_false_ground_metrics(tmp_path,damage):
    fields=saved(tmp_path)
    if damage=='routing_flat':fields[FIELD][5,6]=0.
    if damage=='units':fields[FIELD]*=1000.
    if damage=='negative':fields[FIELD][5,7]=-1.
    if damage=='shape':fields[FIELD]=fields[FIELD][:-1]
    if damage=='nan':fields[FIELD][5,6]=np.nan
    if damage=='overflow':fields[FIELD]=np.full(fields[FIELD].shape,1e300)
    if damage=='precision_overflow':fields['elevation'].fill(np.finfo(np.float32).max)
    if damage=='marker':fields[VERSION_FIELD]=np.array(2)
    if damage=='partial':del fields[VERSION_FIELD]
    assert saved_check(tmp_path,fields).status=='error'


def test_legacy_unverified_and_partial_archive_cannot_downgrade(tmp_path):
    assert saved_check(tmp_path,{}).status=='warning'
    from tests.test_scientific_validation import _valid_legacy_fields
    fields=_valid_legacy_fields();fields[FIELD]=np.zeros(fields['elevation'].shape)
    assert not validate_archive_fields(fields)['passed']


def test_new_export_preserves_metrics_without_claiming_cached_legacy(tmp_path):
    g,cfg,z,land,m=hollow();m.run(erosion_passes=0)
    fields=m.export_fields()
    assert int(fields[VERSION_FIELD])==1
    np.testing.assert_array_equal(fields[FIELD],m.max_slope.astype('f4'))
    del m.terrain_slope_model_version
    old=m.export_fields();assert FIELD not in old and VERSION_FIELD not in old
