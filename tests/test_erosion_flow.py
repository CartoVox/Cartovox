"""Production erosion must not inherit a virtual escape from an uncut bowl."""
from types import SimpleNamespace
import numpy as np
import pytest
from world.erosion_flow import contributing_area
from world.surface_flow import split_drainage
from world.surface_water_boundary import OceanBoundaryError
from world.hydrology import erosion_increment
from world.terrain_metrics import maximum_descent
from tests.test_terrain_metrics import hollow
from world import erosion_lab


def explicit_area(g,z,land,sources):
    flow=split_drainage(g,z,land)
    area=np.where(sources,g.cell_area_km2,0.).ravel().copy()
    for cell in flow.order:
        for receiver,share in ((flow.receiver_a,flow.fraction_a),(flow.receiver_b,flow.fraction_b)):
            if share.ravel()[cell]>0:
                area[receiver.ravel()[cell]]+=area[cell]*share.ravel()[cell]
    return area.reshape(z.shape),flow


def test_hollow_stops_at_pit_and_does_not_borrow_an_ocean_escape_catchment():
    g,cfg,z,land,m=hollow();m.run(erosion_passes=0)
    actual=contributing_area(g,z,land)
    expected,flow=explicit_area(g,z,land,land)
    np.testing.assert_allclose(actual,expected,rtol=1e-14)
    terminal=(flow.fraction_a+flow.fraction_b)==0
    assert actual[terminal].sum()==pytest.approx(g.cell_area_km2[land].sum(),rel=1e-14)
    assert flow.receiver_a[5,7]==flow.receiver_b[5,7]==-1
    assert actual[5,7]>0
    assert np.any(actual[land]!=m.drainage_km2[land])
    # Test the actual production increment, not only the standalone adapter.
    revised=erosion_increment(g,z,land,actual,m.max_slope,cfg)['elevation']
    previous=erosion_increment(g,z,land,m.drainage_km2,m.max_slope,cfg)['elevation']
    assert np.any(revised[land]!=previous[land])
    m.erode();np.testing.assert_array_equal(m.elev,revised)
    assert m.erosion_flow_model_version==1


@pytest.mark.parametrize('width',[15,16])
def test_sealed_sources_polar_flats_and_nonmutation(width):
    from world.sphere import Grid
    g=Grid(width,9,100.)
    z=np.random.default_rng(91).integers(1,30,(9,width)).astype(float)
    land=np.ones(z.shape,bool);land[4,0]=False;z[~land]=-20.
    sources=land.copy();sources[2:4,5:7]=False
    before=z.copy();mask_before=sources.copy()
    area=contributing_area(g,z,land,source_mask=sources)
    expected,flow=explicit_area(g,z,land,sources)
    np.testing.assert_allclose(area,expected,rtol=1e-14)
    terminal=(flow.fraction_a+flow.fraction_b)==0
    assert area[terminal].sum()==pytest.approx(g.cell_area_km2[sources].sum(),rel=1e-14)
    np.testing.assert_array_equal(z,before);np.testing.assert_array_equal(sources,mask_before)


def test_lab_and_production_share_ground_area_and_slope_on_one_resolution():
    g,cfg,z,land,m=hollow();m.run(erosion_passes=0)
    bench=SimpleNamespace(grid=g,elevation=z,land=land,cfg=cfg,area_scale=1.)
    np.testing.assert_array_equal(erosion_lab._drainage(bench,z),contributing_area(g,z,land))
    np.testing.assert_array_equal(erosion_lab._max_slope(g,z),maximum_descent(g,z))
    settings={'passes':1,'fluvial':1.,'hillslope':0.}
    result=erosion_lab.run_passes(bench,settings)
    m.erode();np.testing.assert_array_equal(m.elev,result['elevation'])


def test_production_excludes_sealed_local_sources():
    g,cfg,z,land,m=hollow();m.sealed=np.zeros(z.shape,bool);m.sealed[2:5,2:5]=True
    m.run(erosion_passes=0)
    expected=erosion_increment(g,z,land,
        contributing_area(g,z,land,source_mask=land & ~m.sealed),m.max_slope,cfg)['elevation']
    m.erode();np.testing.assert_array_equal(m.elev,expected)


def test_unsupported_ocean_boundary_and_invalid_sources_never_get_filled_fallback():
    g,cfg,z,land,m=hollow();z[1,1]=-1.
    with pytest.raises(OceanBoundaryError,match='Below-sea coastal'):
        contributing_area(g,z,land)
    for source in (np.ones((2,2),bool),np.ones(land.shape),np.ones(land.shape,bool)):
        with pytest.raises(ValueError,match='sources'):
            contributing_area(g,m.elev,land,source_mask=source)


def test_zero_erosion_and_cached_legacy_do_not_invent_model_marker():
    g,cfg,z,land,m=hollow();m.run(erosion_passes=0)
    assert 'erosion_flow_model_version' not in m.export_fields()
    m.erode();assert m.export_fields()['erosion_flow_model_version']==1
    del m.erosion_flow_model_version
    assert 'erosion_flow_model_version' not in m.export_fields()
