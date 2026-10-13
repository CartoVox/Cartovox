"""A marine catchment offers ground-reachable quays, not coast proximity."""
import json

import numpy as np
import pytest

from world.decision_maps import maritime_accessibility_fields, reachable_maritime_ports
from world.dynamic_map_controls import dynamic_map_spec
from world.dynamic_maps import render_dynamic_map
from world.travel_geometry import TravelGrid


def saved_ports(root):
    shape = (180, 360)
    land = np.ones(shape, bool)
    land[44, 44] = False
    lake = np.zeros(shape, bool)
    lake[60, 59] = True
    z = np.zeros(shape, np.float32)
    data = dict(land=land, lake=lake, elevation=np.where(land, 100., -1000.),
                temp_annual=z+15., wind_u=z, wind_v=z, current_u=z, current_v=z,
                ice_fraction=z, suitability=z+.5, resource_prospectivity=z+.5)
    for season in ('midwinter', 'spring', 'midsummer', 'autumn'):
        data[f'season_{season}_temperature'] = data['temp_annual']
        data[f'season_{season}_wind_u'] = z
        data[f'season_{season}_wind_v'] = z
    np.savez_compressed(root/'world_data.npz', **data)
    rows = []
    for row, col in ((45, 45), (44, 45), (60, 60), (80, 80)):
        rows.append(dict(row=row, col=col, lat=90-(row+.5), lon=-180+(col+.5),
                         port=True, coast_distance_km=100.))
    (root/'world_summary.json').write_text(json.dumps(dict(cradles=rows,
        names=dict(cities={'C1': 'Near but blocked', 'C2': 'Quay',
                           'C3': 'Lake shore', 'C4': 'Old inland port'}))))
    (root/'world_config.json').write_text(json.dumps(dict(radius_km=6100.,
                                                        port_max_coast_km=160.)))
    return data


def test_near_coast_default_uses_a_reachable_native_quay(tmp_path):
    data = saved_ports(tmp_path)
    grid = TravelGrid(360, 180, 6100.)
    # A saved coast distance is legitimately within reach; its two-edge
    # ground approach exceeds reach. A diagonal cannot become a quay step.
    assert grid.great_circle_km(grid.xyz[45, 45], grid.xyz[44, 44]) < 160.
    assert [p['id'] for p in reachable_maritime_ports(str(tmp_path), data)] == ['C2']
    spec = dynamic_map_spec(str(tmp_path), 'maritime_accessibility')
    origins = spec['parameters'][0]
    assert origins['default'] == 'C2'
    assert [p['key'] for p in origins['options']] == ['C2']
    assert render_dynamic_map(str(tmp_path), 'maritime_accessibility').startswith(b'\x89PNG')
    result = maritime_accessibility_fields(data, world_dir=str(tmp_path),
                                          origin_id='C2', radius_km=6100.)
    assert np.isfinite(result['sailing_travel_days'][44, 44])
    assert np.isnan(result['sailing_travel_days'][data['land'] | data['lake']]).all()
    for origin in ('C1', 'C3', 'C4'):
        with pytest.raises(ValueError, match='No marine shore is reachable from the selected port'):
            render_dynamic_map(str(tmp_path), 'maritime_accessibility', origin=origin)
        with pytest.raises(ValueError, match='No marine shore is reachable'):
            maritime_accessibility_fields(data, world_dir=str(tmp_path),
                                         origin_id=origin, radius_km=6100.)


def test_no_reachable_ports_remain_explicitly_unavailable(tmp_path):
    data = saved_ports(tmp_path)
    data['lake'][44, 44] = True
    np.savez_compressed(tmp_path/'world_data.npz', **data)
    assert reachable_maritime_ports(str(tmp_path)) == []
    assert dynamic_map_spec(str(tmp_path), 'maritime_accessibility') is None
    with pytest.raises(ValueError, match='No marine shore is reachable from any saved port'):
        render_dynamic_map(str(tmp_path), 'maritime_accessibility')


def test_saved_reach_and_ground_edits_refresh_origin_choices(tmp_path):
    data = saved_ports(tmp_path)
    (tmp_path/'world_config.json').write_text(json.dumps(dict(radius_km=6100.,
                                                        port_max_coast_km=220.)))
    spec = dynamic_map_spec(str(tmp_path), 'maritime_accessibility')
    assert spec['parameters'][0]['default'] == 'C1'
    assert [p['key'] for p in spec['parameters'][0]['options']] == ['C1', 'C2']
    data['lake'][44, 44] = True
    np.savez_compressed(tmp_path/'world_data.npz', **data)
    assert dynamic_map_spec(str(tmp_path), 'maritime_accessibility') is None
