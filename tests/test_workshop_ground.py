"""Workshop Shape reads the exact native samples before World Sculptor nudges."""
from dataclasses import replace
import json

import numpy as np
import pytest

from studio_routes.flat_worlds import generate_body
from world import flat_tectonics, flat_world, flat_workshop, paths


CASES = ['flat', 'ellipse', 'wrap', 'torus', 'ringworld', 'floor', 'guide']


def config(root, kind):
    from tests.test_ring_globe_detail import simulated
    from world import tectonic_guide

    route = {'floor': 'ringworld', 'ringworld': 'ringworld', 'torus': 'torus'}.get(kind, 'flat')
    settings = {'ellipse': {'flat_outline': 'ellipse'}, 'wrap': {'flat_edge': 'wrap'},
                'floor': {'ring_globe': 'source'}}.get(kind, {})
    request = generate_body(dict(kind=route, settings=settings, seed=611))
    cfg = flat_workshop.candidate_config(request)
    assert cfg.seed == request['seed']
    if kind == 'floor':
        simulated(root)
    if kind == 'guide':
        h, w = 60, 120
        y, x = np.indices((h, w))
        field = np.where((x-60)**2+(y-30)**2 < 25**2, 1000., -500.)
        src = root / 'map.npz'
        np.savez(src, elevation=field, coverage=x < 90)
        tectonic_guide.write_sidecar(tectonic_guide.sidecar_path(str(src)),
                                     dict(plate_id=x >= 60, authored_land=field > 0,
                                          report={"schema_version": tectonic_guide.SCHEMA_VERSION}))
        cfg = replace(cfg, terrain_heightmap_path=str(src))
    return replace(cfg, width=80, height=40)


def setup(folder):
    folder.mkdir()
    mark = dict(mode='raise', x_km=0, y_km=0, radius_km=640, amount_m=1250)
    (folder/'overrides.json').write_text(json.dumps(dict(flat_sculpt=[mark])))


class Handoff(Exception):
    pass


def before_sun(cfg):
    from unittest.mock import patch

    got = []
    make = flat_tectonics.build

    def capture(*args, **kwargs):
        tec = make(*args, **kwargs)
        got.append(tec)
        return tec

    def stop(_fraction, phase):
        if phase == 'sunlight':
            raise Handoff

    with patch.object(flat_tectonics, 'build', side_effect=capture), pytest.raises(Handoff):
        flat_world._build(cfg, None, stop, None, None)
    return got[0]


FIELDS = ('land', 'elevation', 'plate_id', 'continental', 'vel_e', 'vel_n', 'btype')


@pytest.mark.parametrize("kind", CASES)
def test_selected_card_matches_native_handoff_and_keeps_its_source(tmp_path, monkeypatch, kind):
    monkeypatch.setattr(paths, "worlds_root", lambda: tmp_path)
    cfg = config(tmp_path, kind)
    folder = tmp_path / 'build'
    setup(folder)
    cfg = replace(cfg, out_dir=str(folder))
    marks = flat_world.sculpt_marks(str(folder))
    files = {p: p.read_bytes() for p in tmp_path.rglob('*') if p.is_file()}
    point = flat_workshop.prepare_ground(cfg, marks=marks)
    assert files == {p: p.read_bytes() for p in tmp_path.rglob('*') if p.is_file()}
    assert point.marks == marks
    if kind == 'flat':
        untouched = flat_workshop.prepare_ground(cfg)
        assert not untouched.marks and np.any(point.tec.elevation > untouched.tec.elevation)
    assert point.grid.edge == cfg.flat_edge
    assert point.grid.wraps == (kind in ('wrap', 'torus', 'ringworld', 'floor'))
    assert point.grid.wraps_y == (kind in ('wrap', 'torus'))
    assert not point.tec.land[~point.grid.inside].any()
    if kind == 'guide':
        assert point.coverage.any() and not point.coverage.all()
        np.testing.assert_array_equal(point.tec.plate_id, point.plate_guide['plate_id'])
    actual = before_sun(cfg)
    for key in FIELDS:
        np.testing.assert_array_equal(getattr(point.tec, key), getattr(actual, key))
    if kind == 'floor':
        from world.ring_globe_detail import DETAIL_FILE
        assert (folder / DETAIL_FILE).is_file()
