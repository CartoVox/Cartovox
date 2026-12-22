"""A saved family is a set of tagged cells, never a polygon around its members."""
import json

import numpy as np
import pytest

from tests.test_sculpt_engine_parity import MOVE, _browser
from world import island_moves as moves
from world.island_families import Family, selected, validate
from world.sphere import Grid


def fixture():
    grid = Grid(180, 90, 6371)
    family = Family.empty((90, 180))
    family.register("arc", 4)
    family.tags[40:45, 166:169] = 1
    family.tags[42, 166:169] = 0  # a cut split member one
    family.tags[40:45, 173:176] = 2
    family.tags[20, 109] = 3     # submerged
    field = np.where(family.tags > 0, 480., -2000.)
    field[20, 109] = -100
    field[42, 170] = 2500  # someone else's ground in between
    return grid, family, field


def move(family, field, key='arc', detach=False, degrees=40):
    rows = json.loads(json.dumps(family.built(field > 0, [])))
    runs = sorted(run for m in rows if key in (m['id'], m['group']) for run in m['runs'])
    pick = dict(id=key, width=180, height=90, runs=runs, detach=detach)
    return dict(MOVE, source=dict(lat=0, lon=150), target=dict(lat=0, lon=150+degrees-360),
                family_selection=pick)


@pytest.mark.parametrize("key,detach", [('arc', False), ('arc:1', False), ('arc:1', True)])
def test_split_reopen_cross_the_seam_detach_and_undo(key, detach):
    grid, family, field = fixture()
    old = family.copy()
    before = field.copy()
    op = move(family, field, key, detach)
    picked = selected(grid, op['family_selection'])
    assert picked.sum() == (27 if key == 'arc' else 12)
    assert family.built(field > 0, [])[2]['status'] == 'submerged'
    assert family.built(field > 0, [])[3]['status'] == 'removed'
    landings = []
    moves.apply(grid, field, op, family=family, landings=landings)
    assert np.all(field[picked] < 0) and field[42, 170] == 2500
    assert not family.tags[picked].any()
    assert len(landings[0][0]) == picked.sum()
    assert np.all(field[np.roll(picked, 20, axis=1)] == pytest.approx(480))
    rows = json.loads(json.dumps(family.built(field > 0, [op])))
    assert rows[0]['status'] == ('detached' if detach else 'present')
    assert sum(n for _, n in rows[0]['runs']) == (0 if detach else 12)
    assert sum(n for _, n in rows[1]['runs']) == 15
    assert family.tags[40, 173] == (0 if key == 'arc' else 2)
    np.testing.assert_allclose(_browser(grid, before, [op]), field, atol=1e-6)
    # A saved place on the other member follows only the group. Undo the
    # committed operation via the same inverse carrier as the rebuild.
    carry = moves.carrier([], [op])
    back = moves.carrier([op], [])
    for col in [167, 170, 174]:
        source = (grid.lat_deg[40], grid.lon_deg[col])
        target = carry(*source)
        assert back(*target[:2])[:2] == pytest.approx(source)
        assert (abs(target[1]-source[1]) > 1) == bool(picked[40, col])
    assert old.names == family.names


def test_foreign_ground_forged_runs_and_mismatched_grid():
    grid, family, field = fixture()
    field[41, 169] = 400
    assert family.built(field > 0, [])[0]['status'] == 'joined'
    pick = move(family, field)['family_selection']
    assert not selected(grid, dict(pick, runs=[[0, 180*90]]), family)[42, 170]
    for runs in [[], [[0,1], [0,9]], [[-1,1]], [[True, 4]], [[0, 180*90+1]]]:
        with pytest.raises(ValueError):
            validate(dict(pick, runs=runs))
    with pytest.raises(ValueError):
        selected(grid, dict(pick, height=91))


def test_rebuild_then_second_reopen_has_only_the_remaining_chain(tmp_path):
    from world.sculpt_preview import field_payload
    from world.override import apply_elevation_nudges

    grid, original, base = fixture()
    (tmp_path / "world_config.json").write_text(json.dumps(dict(radius_km=6371)))

    def rebuild(ops):
        family = original.copy()
        field = apply_elevation_nudges(grid, base, ops, family=family)
        index = family.built(field > 0, ops)
        np.savez(tmp_path / 'world_data.npz', elevation=field, land=field > 0,
                 island_families=np.frombuffer(json.dumps(index).encode(), np.uint8))
        raw = field_payload(str(tmp_path))
        saved = json.loads(raw[8:8+int.from_bytes(raw[4:8], 'little')])
        assert saved['island_families'] == index
        return family, field, index

    first, field, members = rebuild([])
    detach = move(first, field, 'arc:1', True)
    changed, second, reopened = rebuild([detach])
    assert reopened[0]['status'] == 'detached'
    chain = move(changed, second, degrees=70)
    assert chain['family_selection']['runs'] == members[1]['runs']
    _, result, saved = rebuild([detach, chain])
    assert saved[1]['runs'] != members[1]['runs']
    np.testing.assert_array_equal(result[:, 6:9], second[:, 6:9])
    assert result[42, 170] == base[42, 170]
    # Undo either transaction by dropping the tail on the next rebuild.
    np.testing.assert_array_equal(rebuild([detach])[1], second)
    np.testing.assert_array_equal(rebuild([])[1], base)


def test_the_editor_outlines_every_island_of_a_chain_and_grips_any_of_them():
    import shutil
    import subprocess
    from pathlib import Path
    if not shutil.which("node"):
        pytest.skip("node is not installed")
    grid, family, field = fixture()
    family.tags[42, 166:169] = 1  # whole: three islands' cells, one far off
    field[42, 166:169] = 480
    op = move(family, field)
    lone = move(family, field, "arc:1")
    points = [(float(grid.lat_deg[r]), float(grid.lon_deg[c]))
              for r, c in ((42, 167), (42, 174), (42, 170), (10, 10))]
    script = """
      globalThis.window = globalThis;
      const engine = require(process.argv[1]);
      const { chain, lone, points } = JSON.parse(require('fs').readFileSync(0, 'utf8'));
      const grid = engine.createGrid(180, 90, 6371);
      console.log(JSON.stringify({
        chain: engine.selectionOutlines(grid, chain.family_selection),
        lone: engine.selectionOutlines(grid, lone.family_selection).length,
        other: engine.selectionOutlines(engine.createGrid(90, 45, 6371), chain.family_selection).length,
        holds: points.map(p => engine.moveHolds(chain, ...p)),
        one: points.map(p => engine.moveHolds(lone, ...p)),
      }));"""
    root = Path(__file__).resolve().parents[1]
    run = subprocess.run(["node", "-e", script, str(root / "web/sculpt-engine.js")],
                         input=json.dumps(dict(chain=op, lone=lone, points=points)),
                         capture_output=True, text=True, check=True)
    out = json.loads(run.stdout)
    assert len(out["chain"]) == 2 and out["lone"] == 1 and out["other"] == 0
    # One cell out from each coast, and only round the chain's own islands:
    # the stranger's ground at column 170 between them is not taken.
    assert out["holds"] == [True, True, False, False]
    assert out["one"] == [True, False, False, False]
    for outline, r, c in zip(out["chain"], (42, 42), (167, 174)):
        assert moves.inside(np.array([[q["lat"], q["lon"]] for q in outline]),
                            float(grid.lat_deg[r]), float(grid.lon_deg[c]))
