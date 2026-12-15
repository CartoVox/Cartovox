"""Native workshop frames and the shared, revisioned Shape route."""
from dataclasses import replace

import numpy as np
import pytest

from tests.test_workshop_ground import config, CASES
from world import candidate_shape, paths, workshop_shape as ws
from world.candidate_transforms import Conflict


@pytest.mark.parametrize('kind', CASES)
def test_chart_round_trip_and_identity(tmp_path, monkeypatch, kind):
    monkeypatch.setattr(paths, "worlds_root", lambda: tmp_path)
    cfg = config(tmp_path, kind)
    base = ws.prepare(ws.Workshop(kind, cfg, 'fixture'))
    cells, valid = base.sample(base.x, base.y)
    assert np.array_equal(valid, base.inside)
    assert np.array_equal(cells[valid], np.flatnonzero(valid))
    assert not (base.mutable & ~base.inside).any()
    current = ws.render(base, None, [])
    assert np.array_equal(current.index.labels > 0, base.land & valid)
    assert sum(row['area_km2'] for row in current.index.parts) == pytest.approx(base.area[base.land & valid].sum())
    with pytest.raises(Conflict, match='frame'):
        ws.render(base, dict(frame=dict(base.frame, band='other')), [])
    assert ws.accept(None, 'fixture', 1) is None
    assert ws.read(tmp_path) == {}


@pytest.mark.parametrize('face', ['front', 'back'])
def test_disc_host_round_trip_and_face(tmp_path, face):
    from world.config import CONFIG
    from world import disc_worlds as dw
    disc = dw.clean_disc(dict(diameter_km=6000, faces='two'))
    cfg = replace(CONFIG, seed=611, width=120, height=60, **dw.host_overrides(disc))
    base = ws.prepare(ws.Workshop('disc', cfg, 'fixture', disc, face, str(tmp_path)))
    cells, valid = base.sample(base.x, base.y)
    assert np.array_equal(cells[base.inside], np.flatnonzero(base.inside))
    assert valid[base.inside].all()
    assert not base.sample(base.width, 0.)[1]
    assert not (base.display(~base.inside)).any()
    with pytest.raises(Conflict, match='frame'):
        ws.render(base, dict(frame=dict(base.frame, face=None)), [])


def test_workshop_route_pins_the_selected_card(monkeypatch):
    from world import flat_workshop
    resolve = flat_workshop.candidate_config
    monkeypatch.setattr(flat_workshop, 'candidate_config',
                        lambda req: replace(resolve(req), width=80, height=40))
    msg = dict(session='fixture-workshop', action='open', revision=1,
               recipe=dict(workshop='flat', settings={}, seed=611))
    view, status = candidate_shape.request(msg)
    assert status == 200 and view['total'] and not view.get('candidate_shape')
    history = dict(source=view['source'], version=1, frame=view['frame'], operations=[])
    changed = dict(msg, history=history, revision=2, recipe=dict(msg['recipe'], seed=612))
    assert candidate_shape.request(changed) == ({'error': 'source'}, 409)
    assert candidate_shape.request(dict(msg, action='close', recipe=None))[1] == 400
    candidate_shape.request(dict(action='close', session=msg['session'], revision=3))
