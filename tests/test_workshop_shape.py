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
    assert ws.land_hash(base, base.land) == ws.land_hash(base, base.land ^ ~base.inside)
    assert base.display(base.inside).dtype == bool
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


def sheet(tmp_path, kind):
    cfg = config(tmp_path, kind)
    base = ws.prepare(ws.Workshop(kind, cfg, 'fixture'))
    base.land[:] = False
    base.z[:] = -500.
    return base


def metres(b, i, j):
    return [round(b.x[i, j]*1000), round(b.y[i, j]*1000)]


def paint(points, height=280):
    return dict(kind='add' if height > 0 else 'erase', points=points, id='paint', radius_m=100,
                height_m=height, hardness_ppm=500000)


def test_move_sheet_preserves_velocity_and_remote_ground(tmp_path):
    from world.workshop_replay import Replay
    b = sheet(tmp_path, 'ellipse')
    mid = b.grid.h//2, b.grid.w//2
    b.land[mid], b.z[mid] = True, 2210.
    target = ws.select(b, b.land).parts[0]['id']
    source = metres(b, *mid)
    dest = mid[0]-4, mid[1]+6
    op = dict(kind='move', id='move', pivot=source, destination=metres(b, *dest),
              targets=[target], turn_udeg=90000000)
    before = b.tec.plate_id.copy(), b.tec.vel_e[mid], b.tec.vel_n[mid], b.tec.btype[0].copy()
    with pytest.raises(Conflict, match='held'):
        Replay(b, [dict(op, destination=metres(b, 0, 0))])
    assert Replay(b, [dict(op, kind='duplicate')]).land.sum() == 2
    result = Replay(b, [op])
    result.publish()
    assert b.tec.land[dest] and not b.tec.land[mid]
    assert b.tec.elevation[dest] == 2210.
    assert b.tec.plate_id[dest] == before[0][mid]
    assert b.tec.vel_e[dest] == pytest.approx(before[2])
    assert b.tec.vel_n[dest] == pytest.approx(-before[1])
    np.testing.assert_array_equal(b.tec.btype[0], before[3])


def test_wrap_brush_shortest_channel_and_cold_replay(tmp_path):
    from world.workshop_replay import Replay
    b = sheet(tmp_path, 'wrap')
    y = b.grid.h//2
    path = [metres(b, y, 2), metres(b, y, -3)]
    edit = paint(path)
    draft = dict(version=1, frame=b.frame, source=b.spec.source, operations=[edit])
    record = ws.accept(draft, b.spec.source, 3)
    ws.install(tmp_path, {'sheet': record})
    result = Replay(b, ws.validate(ws.read(tmp_path)['sheet']))
    assert result.land.sum() == 6 and len(result.index.parts) == 1
    assert not Replay(b, [edit, paint(path, -250)]).land.any()
    with pytest.raises(Conflict, match='source'):
        ws.validate(record, 'different')
    with pytest.raises(ValueError, match='digest'):
        ws.validate(dict(record, revision=4))


def test_chain_registers_members_and_undo_is_pristine(tmp_path):
    from world.workshop_replay import Replay
    b = sheet(tmp_path, 'flat')
    op = dict(kind='archipelago', id='chain', points=[[-1500000, 0], [1500000, 0]],
              look='volcanic', follow='line', count=3, seed=39)
    group = Replay(b, [op])
    assert len(group.family.groups(group.index)[0]['parts']) == 3
    assert not Replay(b, []).land.any()


@pytest.mark.parametrize("face", ["front", "back"])
def test_disc_hub_seam_plate_motion_and_rim(tmp_path, face):
    from world import disc_worlds as dw, candidate_plates
    from world.config import CONFIG
    from world.workshop_replay import Replay
    disc = dw.clean_disc(dict(diameter_km=6000, faces='two'))
    cfg = replace(CONFIG, seed=611, width=120, height=60, **dw.host_overrides(disc))
    b = ws.prepare(ws.Workshop('disc', cfg, 'fixture', disc, face, str(tmp_path)))
    opposite = ~b.inside
    before = b.land[opposite].copy()
    b.land[b.inside] = False
    b.z[b.inside] = -500
    path = paint([[-280000, 1200000], [280000, 1200000]])
    path.update(radius_m=300000, hardness_ppm=1000000)
    stamp = Replay(b, [path])
    assert len(stamp.index.parts) == 1
    assert stamp.index.labels[:, 0].any() and stamp.index.labels[:, -1].any()
    op = dict(kind='move', id='move', targets=[stamp.index.parts[0]['id']],
              pivot=[0, 1200000], destination=[0, -1200000])
    with pytest.raises(Conflict, match='held'):
        Replay(b, [path, dict(op, destination=[0, 2900000])])
    result = Replay(b, [path, op, paint([[0, 0]])])
    assert result.land[b.inside & (np.hypot(b.x, b.y) < 70)].all()
    assert not result.changed[opposite].any()
    np.testing.assert_array_equal(result.land[opposite], before)
    result.elevation = result.z
    tec, _ = candidate_plates.transport(b.tec, b.land, result)
    assert np.isfinite(tec.vel_vec).all()
    assert result.land[b.inside & (b.y < -900)].any()


@pytest.mark.parametrize('tube', [0., 1.])
def test_torus_corner_bridge_winding_and_turn(tmp_path, tube):
    from world.workshop_replay import Replay, winds
    cfg = replace(config(tmp_path, 'torus'), torus_tube_scale=tube)
    b = ws.prepare(ws.Workshop('torus', cfg, 'fixture'))
    b.land[:] = False
    b.z[:] = -3000.
    path = paint([metres(b, -2, -2), metres(b, 1, 1)])
    path.update(radius_m=int(b.cell*1200), hardness_ppm=1000000)
    first = Replay(b, [path])
    assert len(first.index.parts) == 1 and first.land[0, 0] and first.land[-1, -1]
    op = dict(id='move', kind='move', targets=[first.index.parts[0]['id']],
              pivot=path['points'][0], destination=path['points'][1], turn_udeg=90000000)
    moved = Replay(b, [path, op])
    assert moved.land[1, 1] and not moved.land[-2, -2]
    assert moved.index.parts[0]['area_km2'] == pytest.approx(b.area[moved.land].sum())
    assert np.isfinite(ws.sunlight(b, moved)['bands']).all()
    b.land[2] = True
    b.z[2] = 1000.
    assert winds(b.land, b.width, b.height)
    op.update(targets=[ws.select(b, b.land).parts[0]['id']])
    with pytest.raises(Conflict, match='winding'):
        Replay(b, [op])
    assert Replay(b, [dict(op, turn_udeg=0)]).land.sum() == b.grid.w
    cut = Replay(b, [paint([metres(b, 0, 4), metres(b, 4, 4)], -300)])
    assert not winds(cut.land, b.width, b.height)


@pytest.mark.parametrize('kind', ['ringworld','floor'])
def test_floor_and_strip_keep_both_rims(tmp_path, monkeypatch, kind):
    from world.workshop_replay import Replay
    monkeypatch.setattr(paths, 'worlds_root', lambda: tmp_path)
    cfg = replace(config(tmp_path, kind), ring_edge_treatment='spillways')
    b = ws.prepare(ws.Workshop('ringworld', cfg, 'fixture'))
    assert b.wrap_x and not b.wrap_y and not b.mutable[[0,-1]].any()
    y = b.grid.h//2
    with pytest.raises(Conflict, match='held'):
        Replay(b, [paint([metres(b, 0, 2)])])
    path = [metres(b, y, -2), metres(b, y, 1)]
    changed = Replay(b, [paint(path), paint(path, -500)])
    assert not changed.land[y, [0,-1]].any()
    np.testing.assert_array_equal(changed.z[~b.mutable], b.z[~b.mutable])


@pytest.mark.parametrize('paired', [True, False])
def test_system_band_identity_and_lighting(monkeypatch, paired):
    from world import ring_system
    from tests.test_planet_ring import request
    from tests.test_ring_system import _small_ring_cfg
    monkeypatch.setattr(ring_system, 'build_ring_config', _small_ring_cfg)
    system = ring_system.validate_system(request() if paired else ring_system.preset_spec('coplanar', 2))
    band = system['rings'][0]['id']
    spec = ws.system_band(system, band)
    assert spec.band == band
    assert spec.lighting or not paired
    b = ws.prepare(spec)
    view = ws.render(b, None, [])
    assert view.frame['band'] == band and view.reading.summary['texture']
    draft = dict(version=1, source=spec.source, frame=b.frame, operations=[paint([[0, 0]])])
    record = ws.accept(draft, spec.source, 2)
    ws.validate_bands(system, {band:record})
    other = 'planet' if paired else system['rings'][1]['id']
    with pytest.raises(Conflict, match='source'):
        ws.validate_bands(system, {other:record})
    system['rings'][0]['seed'] += 1
    with pytest.raises(Conflict, match='source'):
        ws.validate_bands(system, {band:record})


def test_saved_chain_contacts_follow_real_seams():
    from world.island_families import Family
    family = Family.empty((5, 8))
    family.tags[0, 2] = family.register('line', 2)
    family.tags[2, 0] = 2
    land = family.tags > 0
    land[-1, 2] = land[2, -1] = True
    for wx, wy in ((True, False), (False, False), (True, True)):
        members = family.built(land, [], wrap_x=wx, wrap_y=wy)
        assert [m['touching'] for m in members] == [wy, wx]


def test_group_move_keeps_subcell_member_and_rejects_grid_change(tmp_path):
    from world.workshop_replay import Replay
    b = sheet(tmp_path, 'flat')
    b.land[16:19, 30:34] = True
    b.land[15, 41] = True
    pieces = ws.select(b, b.land).parts
    move = dict(kind='move', id='both', pivot=metres(b, 17, 31), destination=metres(b, 23, 33),
                targets=[p['id'] for p in pieces], scale_ppm=520000, turn_udeg=12000000)
    moved = Replay(b, [move])
    assert len(moved.index.parts) == 2
    with pytest.raises(Conflict, match='frame'):
        ws.render(b, dict(frame=dict(b.frame, native=[81, 40])), [move])


@pytest.mark.parametrize('kind', ['flat', 'wrap', 'torus', 'ringworld', 'disc'])
def test_pointer_keyboard_and_python_agree_on_cell_centres(tmp_path, kind):
    """Use the real map and keyboard adapter, including both torus seams."""
    import json
    import subprocess
    if kind == 'disc':
        from world.config import CONFIG
        from world import disc_worlds as dw
        disc = dw.clean_disc(dict(diameter_km=6000, faces='two'))
        cfg = replace(CONFIG, seed=611, width=120, height=60, **dw.host_overrides(disc))
        b = ws.prepare(ws.Workshop('disc', cfg, 'fixture', disc, 'back', str(tmp_path)))
    else:
        b = sheet(tmp_path, kind)
    frame = b.frame
    cells = np.argwhere(b.display(b.mutable))[::17][:40]
    if b.wrap_x:
        cells = np.vstack([cells, [b.rows//2, b.cols-1]])
    answer = json.loads(subprocess.check_output(['node', '-e', """
      require('./web/workshop-shape.js');
      const [frame,cells]=JSON.parse(process.argv[1]);
      const el=()=>({previousElementSibling:{},querySelector:()=>({}),removeAttribute(){},
        getContext:()=>({}),width:800,height:420});
      const chart=AtlasWorkshopShape.create({s:{base:{frame}},el,t:k=>k,on(){}});
      console.log(JSON.stringify(cells.map(([i,j])=>{
        const p=chart.anchor(j,i,frame.width,frame.height);
        const hit=chart.map.pick(...chart.map.project(p));
        return [chart.cell(...hit,frame.width,frame.height),chart.metres(hit),chart.nudge(hit,90,1)];
      })));
    """, json.dumps([frame, cells.tolist()])]))
    for (i, j), (pick, hit, east) in zip(cells, answer, strict=True):
        assert pick == [j, i]
        pos, valid = b.sample(*(np.array(hit)/1000))
        assert valid and int(pos) == (b.cells[i, j] if kind == 'disc' else i*b.cols+j)
        step = 1/frame['scale'][i] if 'scale' in frame else 1
        assert east[0] == pytest.approx(hit[0]/1000+step, abs=.00051)


@pytest.mark.parametrize('kind', ['ringworld', 'floor'])
def test_floor_move_through_the_seam_carries_the_plate_and_stops_at_wall(tmp_path, monkeypatch, kind):
    from world.workshop_replay import Replay
    monkeypatch.setattr(paths, 'worlds_root', lambda: tmp_path)
    b = sheet(tmp_path, kind)
    y = b.grid.h//2
    b.land[y, -1], b.z[y, -1] = True, 839.
    plate = b.tec.plate_id[y, -1]
    op = dict(kind='move', id='across', targets=[ws.select(b, b.land).parts[0]['id']],
              pivot=metres(b, y, -1), destination=metres(b, y, 1))
    with pytest.raises(Conflict, match='held'):
        Replay(b, [dict(op, destination=metres(b, 0, 1))])
    moved = Replay(b, [op])
    moved.publish()
    assert moved.land.sum() == 1 and moved.z[y, 1] == 839.
    assert b.tec.plate_id[y, 1] == plate


def test_sheet_group_can_be_rerolled_lifted_and_restored(tmp_path):
    from world import archipelago
    from world.workshop_replay import Replay
    b = sheet(tmp_path, 'wrap')
    for look in archipelago.LOOKS:
        op = dict(kind='archipelago', id='arc', points=[[-2200000, 0], [2200000, 0]],
                  look=look, follow='line', count=3, seed=39)
        redo = dict(kind='reroll', id='again', group_id='arc', seed=40)
        history = dict(version=1, frame=b.frame, source=b.spec.source, operations=[op, redo])
        accepted = ws.accept(history, b.spec.source, 2)
        chain = Replay(b, ws.validate(accepted))
        expected = Replay(b, [dict(op, seed=40)])
        np.testing.assert_array_equal(chain.z, expected.z)
        group, = chain.family.groups(chain.index)
        assert group['parts'] and not group['joined']
        move = dict(kind='move', id='north', pivot=[0, 0], destination=[0, 1600000],
                    targets=[row['id'] for row in group['parts']])
        history['operations'] = [op, redo, move]
        restored = Replay(b, ws.validate(ws.accept(history, b.spec.source, 3)))
        assert restored.family.names == chain.family.names
        assert not (restored.land & chain.land).any()
        np.testing.assert_array_equal(Replay(b, ws.validate(accepted)).land, chain.land)
