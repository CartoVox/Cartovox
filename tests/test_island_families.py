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


OLD_CHAIN = {"id": "edit_oldchain", "mode": "archipelago", "look": "volcanic", "follow": "line", "count": 4,
             "path": [{"lat": 10.0, "lon": -140.0}, {"lat": 14.0, "lon": -60.0}],
             "min_size_km": 500, "max_size_km": 600, "shelf_amount": 0.5, "seed": 7}


def _old_world(folder, later=(), rows=None):
    """A world whose archipelago was applied before chains were kept."""
    from world.override import apply_elevation_nudges
    grid = Grid(180, 90, 6371)
    base = np.full((90, 180), -3000.0)
    base[60:70, 20:40] = 500.0           # someone else's land
    ops = [OLD_CHAIN, *later]
    field = apply_elevation_nudges(grid, base, ops)
    (folder / "world_config.json").write_text(json.dumps(dict(radius_km=6371)))
    (folder / "overrides.json").write_text(json.dumps({"elevation_nudges": ops}))
    extra = {} if rows is None else {"island_families": np.frombuffer(json.dumps(rows).encode(), np.uint8)}
    np.savez(folder / "world_data.npz", elevation=field, land=field > 0, **extra)
    return grid, base, field


def test_a_chain_drawn_before_chains_were_kept_is_read_from_its_saved_stroke(tmp_path):
    from world.island_families import of_world
    from world.override import apply_elevation_nudges
    from world.sculpt_preview import field_payload
    grid, base, field = _old_world(tmp_path)
    rows = of_world(str(tmp_path))
    assert [row["id"] for row in rows] == [f"edit_oldchain:{k}" for k in range(1, 5)]
    assert all(row["status"] == "present" and row["runs"] for row in rows)
    raw = field_payload(str(tmp_path))
    assert json.loads(raw[8:8 + int.from_bytes(raw[4:8], "little")])["island_families"] == rows
    # Exactly the cells the next rebuild gives it, and the ground is as it was.
    family = Family.empty(field.shape)
    again = apply_elevation_nudges(grid, base, [OLD_CHAIN], family=family)
    np.testing.assert_array_equal(again, field)
    assert family.built(again > 0, [OLD_CHAIN]) == rows
    # So a move of the whole chain takes every island in that rebuild.
    runs = sorted(run for row in rows for run in row["runs"])
    chain = dict(MOVE, source=dict(lat=12, lon=-100), target=dict(lat=12, lon=-20),
                 family_selection=dict(id="edit_oldchain", width=180, height=90, runs=runs, detach=False))
    family = Family.empty(field.shape)
    moved = apply_elevation_nudges(grid, base, [OLD_CHAIN, chain], family=family)
    old_site = selected(grid, chain["family_selection"])
    # Where the chain lands on its own old place it stands; the rest is sea.
    assert not (moved > 0)[old_site & (family.tags == 0)].any()
    assert (moved[60:70, 20:40] == 500.0).all()
    assert {row["group"] for row in family.built(moved > 0, [OLD_CHAIN, chain]) if row["runs"]} == {"edit_oldchain"}


def test_a_chain_that_cannot_be_told_from_its_stroke_says_so(tmp_path):
    from world.island_families import of_world
    # One of its islands was carried off by itself: the stroke still draws it
    # at its old place, so the chain is not known until the world is rebuilt.
    grid, _base, field = _old_world(tmp_path)
    first = of_world(str(tmp_path))[0]
    start = first["runs"][len(first["runs"]) // 2][0]
    lat, lon = float(grid.lat_deg[start // 180]), float(grid.lon_deg[start % 180])
    corners = [dict(lat=lat + a, lon=lon + b) for a, b in ((-6, -6), (-6, 6), (6, 6), (6, -6))]
    alone = dict(MOVE, polygon=corners, source=dict(lat=lat, lon=lon), target=dict(lat=lat - 40, lon=lon))
    _old_world(tmp_path, later=[alone])
    assert {row["status"] for row in of_world(str(tmp_path))} == {"unknown"}
    # Rows the file already keeps are as they are, and a hidden stroke has none.
    _old_world(tmp_path, rows=[dict(id="edit_oldchain:1", group="edit_oldchain", runs=[[3, 1]],
                                    touching=False, status="present")])
    assert len(of_world(str(tmp_path))) == 1


@pytest.mark.parametrize("where", ["continent", "region"])
def test_a_finer_map_picks_up_the_whole_chain(tmp_path, where):
    from types import SimpleNamespace
    from world import region_island_moves as rim
    from world.island_families import of_world
    grid, _base, field = _old_world(tmp_path)
    frame = SimpleNamespace(x_min_km=0.0, y_max_km=0.0, cell_km=10.0,
                            forward_km=lambda lat, lon: (np.asarray(lon) * 100.0, np.asarray(lat) * 100.0))
    rows = of_world(str(tmp_path))
    land = moves._land(grid, field)
    landmass = rim._world_component(land, rows[1]["runs"][0][0])
    made_on = {"map": where}
    one = rim.world_pick(str(tmp_path), grid, landmass, made_on, frame)
    assert one["chain"] == {"count": 4, "scope": "one"} and "chain_cells" not in one
    assert one["record"]["family_selection"]["id"] == "edit_oldchain:2"
    whole = rim.world_pick(str(tmp_path), grid, landmass, made_on, frame, "group")
    chosen = whole["record"]["family_selection"]
    assert chosen["id"] == "edit_oldchain" and chosen["runs"] == sorted(r for row in rows for r in row["runs"])
    moves.validate(whole["record"])
    assert len(whole["chain_cells"]) >= 4 and whole["area_km2"] > 2 * one["area_km2"]
    assert whole["outline_cells"] == one["outline_cells"] and whole["record"]["made_on"] == made_on
    # Land in no chain: alone as ever, and Whole chain says what to click.
    other = rim._world_component(land, 65 * 180 + 30)
    alone = rim.world_pick(str(tmp_path), grid, other, made_on, frame)
    assert "chain" not in alone and "family_selection" not in alone["record"]
    with pytest.raises(ValueError, match="Pick an island in a chain"):
        rim.world_pick(str(tmp_path), grid, other, made_on, frame, "group")


@pytest.mark.parametrize("detach", [False, True])
def test_the_browser_finds_a_drawn_chain_before_it_is_applied(tmp_path, detach):
    """The islands of a stroke still pending, and where a pending move put
    them: cell for cell what the rebuild will register."""
    import shutil
    import subprocess
    from tests.test_sculpt_engine_parity import ENGINE
    from world.override import apply_elevation_nudges
    if not shutil.which("node"):
        pytest.skip("node is not installed")
    grid = Grid(180, 90, 6371)
    base = np.full((90, 180), -3000.0)
    base[36:41, 45:49] = 700.0            # land the chain's first island may meet
    stroke = dict(OLD_CHAIN, group_id="edit_new", id="edit_new")
    family = Family.empty(base.shape)
    field = apply_elevation_nudges(grid, base, [stroke], family=family)
    rows = family.built(field > 0, [stroke])
    second = next(row for row in rows if row["id"] == "edit_new:3")
    start = second["runs"][len(second["runs"]) // 2][0]
    here = dict(lat=float(grid.lat_deg[start // 180]), lon=float(grid.lon_deg[start % 180]))
    away = dict(MOVE, source=here, target=dict(lat=here["lat"] - 35, lon=here["lon"]),
                family_selection=dict(id="edit_new:3", width=180, height=90, runs=second["runs"], detach=detach))
    for operations in ([stroke], [stroke, away]):
        family = Family.empty(base.shape)
        field = apply_elevation_nudges(grid, base, operations, family=family)
        wanted = [(row["id"], row["runs"]) for row in family.built(field > 0, operations)]
        path = tmp_path / "in.json"
        path.write_text(json.dumps(dict(elevation=base.ravel().tolist(), operations=operations)))
        said = subprocess.run(["node", "-e", f"""
          const engine = require({json.dumps(ENGINE.as_posix())});
          const data = JSON.parse(require('fs').readFileSync({json.dumps(str(path))}));
          const grid = engine.createGrid(180, 90, 6371, 9.81);
          console.log(JSON.stringify(engine.islandFamilies(grid, Float64Array.from(data.elevation), data.operations)));
        """], capture_output=True, text=True, timeout=60)
        assert said.returncode == 0, said.stderr
        found = json.loads(said.stdout)
        assert [(row["id"], row["runs"]) for row in found] == wanted
        built = {row["id"]: row["status"] for row in family.built(field > 0, operations)}
        assert {row["id"] for row in found if row["status"] == "joined"} == \
            {key for key, status in built.items() if status == "joined"}
