"""The native selection stays exact even when a card cannot show each island."""
import base64
import io
from pathlib import Path
import subprocess
import threading
import uuid
from unittest.mock import patch

import numpy as np
from PIL import Image
import pytest

from studio_routes.actions import dispatch_action_route
from world import candidate_shape as shape, read_caches
from world.candidate_selection import selection
from world.generation_inputs import inputs_hash, structural_inputs
from world.sphere import Grid


def _call(body):
    return dispatch_action_route("/api/preview/shape", body=body, context={})


def _open(**changes):
    raw = dict(seed=636, tier="sketch", preset="balanced", **changes)
    raw.setdefault("inputs_hash", inputs_hash(structural_inputs(raw)))
    return dict(action="open", session=uuid.uuid4().hex, recipe=raw, revision=1)


def test_seam_poles_hole_diagonal_and_one_cell():
    grid = Grid(32, 16, 6100)
    land = np.zeros((16, 32), bool)
    land[0, [0, -1, 15]] = True
    land[1, 16] = land[-1, 15] = True
    land[4:10, 4:11] = True
    land[6, 6] = False
    index = selection(grid, land, "A")
    assert index.hit(0, 0) == index.hit(31, 0)
    assert index.hit(0, 0)["extent"] == [31, 0, 0, 0]
    assert len(index.parts) == 5
    assert index.hit(15, 0)["cells"] == 1
    assert index.hit(15, 0) != index.hit(15, 15)
    assert index.hit(6, 6) is None
    assert len(index.parts[0]["witnesses"]) == 4
    assert all(index.hit(*row["anchor"]) == row for row in index.parts)
    np.testing.assert_array_equal(index.labels > 0, land)
    assert selection(grid, land.copy(), "A").parts == index.parts
    assert selection(grid, land, "B").parts[0]["id"] != index.parts[0]["id"]
    assert not selection(grid, land & False, "A").parts
    assert len(selection(grid, land | True, "A").parts) == 1


def _crowded():
    grid = Grid(80, 40, 6000)
    land = np.indices((40, 80)).sum(axis=0) % 2 == 0
    index = selection(grid, land, "test")
    return shape.NativeView("test", {}, index, Image.fromarray(land))


def test_every_islet_is_in_the_tile_and_paged_list():
    native = _crowded()
    page = native.read({"tile": [0, 0, 80, 40], "hit": [0, 0]})
    assert page["total"] == 1600 and len(page["parts"]) == shape.PAGE
    assert page["hit"]["cells"] == 1
    parts = [row for i in range(0, 1600, shape.PAGE)
             for row in native.read({"offset": i})["parts"]]
    assert len(set(row["id"] for row in parts)) == 1600
    data = page["tile"]
    tile = np.frombuffer(base64.b64decode(data["labels_u32le"]), "<u4").reshape(40, 80)
    picture = Image.open(io.BytesIO(base64.b64decode(data["picture"].split(",")[1])))
    np.testing.assert_array_equal(tile > 0, np.asarray(picture))
    for row in parts:
        x, y = row["anchor"]
        assert parts[tile[y, x] - 1] == row


@pytest.mark.parametrize("bad", [
    {"seed": -1}, {"seed": True}, {"seed": 2**31}, {"tier": "draft"}, {"atlas": 1},
    {"overrides": {"width": 99999}}, {"overrides": {"height": 0}},
    {"overrides": {"terrain_heightmap_path": "a"}}, {"terrain_import": {}},
    {"overrides": {"out_dir": "a"}}, {"land": []}, {"operations": []},
    {"choice_id": 2**53}, {"seed": float("nan")}, {"preset": "x" * shape.MAX_BYTES},
    {"fit_budget_bytes": -1}, {"fit": True, "memory_profile": "low_memory", "tier": "quick"},
])
def test_bad_recipes_never_enter_simulation(bad):
    body = _open()
    body["recipe"].update(bad)
    with patch.object(shape, "_prepare", side_effect=AssertionError):
        assert _call(body).status == 400


def test_admission_before_grid_allocation_and_no_stale_card():
    with patch.object(Grid, "__init__", side_effect=AssertionError):
        assert _call(_open(inputs_hash="wrong")).status == 409
        with patch("world.generation_preflight.memory_estimate", return_value={"fits": False}):
            assert _call(_open()).body == {"error": "memory"}
        with patch.object(shape.MEMORY_GATE, "blocker", return_value="build"):
            assert _call(_open()).body == {"error": "busy"}


def test_native_route_limits_cache_and_cold_reconstruction():
    first = _open()
    opened = _call(first)
    assert opened.status == 200
    page = opened.body
    assert page["frame"]["seam_shift_cells"] == 81
    assert page["overview"].startswith("data:image/png;")
    read = dict(action="read", session=first["session"], revision=1, source=page["source"], view=4)
    hit = page["parts"][0]["anchor"]
    rgb = Image.open(io.BytesIO(base64.b64decode(page["labels"].split(",")[1])))
    assert int.from_bytes(bytes(rgb.getpixel(tuple(hit))), "little") == page["parts"][0]["label"]
    response = _call(dict(read, query={"hit": hit, "tile": [0, 0, 128, 64]}))
    assert response.body["hit"] == page["parts"][0] and response.body["view"] == 4
    assert _call(dict(read, source="wrong", query={})).status == 409
    for query in ({"tile": [-1, 0, 5, 1]}, {"tile": [0, 0, 257, 1]}, {"hit": [360, 0]},
                  {"hit": [0, 180]}, {"offset": -1}, {"limit": shape.PAGE + 1},
                  {"tile": [359, 0, 2, 1]}, {"hit": [1.25, 4]}, {"limit": False}):
        assert _call(dict(read, query=query)).status == 400
    read_caches.release()
    assert _call(dict(read, query={})).status == 409
    cold = _call(dict(first, revision=2)).body
    assert cold["parts"] == page["parts"] and cold["frame"] == page["frame"]
    assert _call(first).status == 409
    assert _call(dict(action="close", session=read["session"], revision=2)).status == 200
    assert not shape._views


def test_cancel_in_flight_cannot_replace_newer_view(monkeypatch):
    started, resume = threading.Event(), threading.Event()
    first = _open()
    answers = []
    def slow(source, spec):
        started.set()
        assert resume.wait(10)
        shape.checkpoint()
        raise AssertionError
    monkeypatch.setattr(shape, "_prepare", slow)
    thread = threading.Thread(target=lambda: answers.append(_call(first)))
    thread.start()
    try:
        assert started.wait(10)
        assert _call(dict(action="close", session=first["session"], revision=2)).status == 200
    finally:
        resume.set()
        thread.join(10)
    assert answers[0].status == 200 and answers[0].body["cancelled"] and not shape._views
    assert _call(first).status == 409
    assert shape.MEMORY_GATE.blocker("candidate_search") is None


def test_client_rejects_late_wrong_view_and_wrong_source_replies():
    script = """
    const {create} = require('./web/candidate-shape.js');
    const assert = require('node:assert/strict');
    const pending = [];
    function send(url, options) {
      const body = JSON.parse(options.body);
      return new Promise(resolve => pending.push((fields={}) =>
        resolve({ok:true, json:()=>({source:'A', ...body, ...fields})})));
    }
    (async () => {
      const client = create(send, 'abcdefgh');
      const first = client.open({seed:1}), second = client.open({seed:2});
      pending[1]({source:'B'});
      assert.equal((await second).source, 'B');
      pending[0]();
      assert.equal(await first, null);
      const old = client.read({});
      client.changeView();
      pending[2]();
      assert.equal(await old, null);
      const wrong = client.read({});
      pending[3]({source:'A'});
      assert.equal(await wrong, null);
      const read = client.read({});
      const close = client.close();
      pending[4]();
      pending[5]();
      assert.equal(await read, null);
      await close;
      assert.equal(await client.read({}), null);
    })().catch(error=>{console.error(error);process.exitCode=1;});
    """
    subprocess.run(["node", "-e", script], cwd=Path(__file__).parents[1], check=True)


def test_choice_and_native_spec_follow_generate_even_for_fit(tmp_path):
    from tests.test_studio_job_routes import _dispatch
    from world import job_runners

    card = _open(choice_id=2**40, overrides={"n_plates": 9}, fit=True,
                 fit_budget_bytes=3 * 1024**3, atlas=False)["recipe"]
    source, spec = shape.recipe(card)
    other, _ = shape.recipe(dict(card, choice_id=2**40 + 1))
    assert source != other
    response, launcher = _dispatch(tmp_path, "/api/generate", card)
    assert response.status == 200
    with patch.object(job_runners, "run_generation") as run:
        launcher.launches[0].runner("handle")
    build = run.call_args.args[1]
    for name in ("user_overrides", "planet_profile", "seed", "tier", "preset", "world_brief",
                 "tectonic_intent", "fit_grid", "memory_profile"):
        assert getattr(spec, name) == getattr(build, name)


def test_edit_request_checks_frame_and_source_and_reuses_the_base():
    first = _open()
    page = _call(first).body
    row = page["parts"][0]
    history = {"source": page["source"], "frame": page["frame"], "version": 1,
               "operations": [{"kind": "delete", "id": "a", "targets": [row["id"]]}]}
    with patch.object(shape, "_prepare", side_effect=AssertionError):
        changed = _call(dict(first, history=history, revision=2))
        assert changed.status == 200
        assert changed.body["total"] == page["total"] - 1
        read = dict(action="read", session=first["session"], revision=2,
                    source=page["source"], query={"hit": row["anchor"]})
        assert _call(read).body["hit"] is None
        undone = _call(dict(first, revision=3, history=dict(history, operations=[])))
        assert undone.body["overview"] == page["overview"]
        assert undone.body["parts"] == page["parts"]
        for version in (True, 2):
            assert _call(dict(first, revision=4, history=dict(history, version=version))).status == 400
        stale = _call(dict(first, revision=4, history=dict(history, source="x")))
        assert stale.body == {"error": "source"}
        wrong = _call(dict(first, revision=4, history=dict(history, frame={})))
        assert wrong.body == {"error": "frame"}
    assert _call(dict(action="close", session=first["session"], revision=5)).status == 200


def test_plate_overlay_and_brush_report_undo_on_native_candidate():
    first = _open()
    page = _call(first).body
    read = dict(action="read", session=first["session"], revision=1,
                source=page["source"], query={"tile": [0, 0, 96, 64]})
    tile = _call(read).body["tile"]
    assert len(base64.b64decode(tile["plates_u32le"])) == 96 * 64 * 4
    # Begin on a known sea cell from this exact candidate.
    labels = np.frombuffer(base64.b64decode(tile["labels_u32le"]), dtype="<u4").reshape(64, 96)
    y, x = np.argwhere(labels == 0)[-1].tolist()
    lon, lat = (x - 180) * 1000000 + 500000, (90 - y) * 1000000 - 500000
    history = dict(source=page["source"], frame=page["frame"], version=1,
                   operations=[dict(kind="add", id="grow", points=[[lon, lat], [lon, lat - 20000000]],
                                    radius_m=400000, height_m=150)])
    changed = _call(dict(first, history=history, revision=2))
    assert changed.status == 200
    assert changed.body["reports"][0]["core_cells"] > 10
    assert changed.body["plate_transport"]["flooded"] > 0
    # Exercise the route's re-acceptance after rematching, even when both
    # size settings resolve to identical cells. Bind the new revision.
    base = shape._views[(first["session"], 2)].base
    with patch.object(shape, "_prepare", return_value=base):
        reviewed = _call(dict(first, history=history, revision=3, previous_grid={"tier": "sketch"}))
    assert reviewed.status == 200
    assert reviewed.body["candidate_shape"]["revision"] == 3
    from world.candidate_build import accept
    assert reviewed.body["candidate_shape"] == accept(history, 3)
    restored = _call(dict(first, history=dict(history, operations=[]), revision=4)).body
    assert "plate_transport" not in restored and _call(dict(read, revision=4)).body["tile"] == tile
    assert _call(dict(action="close", session=first["session"], revision=5)).status == 200


def test_tier_review_matches_ids_and_registered_longitudes_without_mutating_the_draft():
    from types import SimpleNamespace
    from world.candidate_transforms import Conflict
    grid = Grid(144, 72, 6371)
    land = np.zeros((72, 144), bool)
    land[25:46, 30:53] = True
    old = SimpleNamespace(frame=dict(shift_turns=.25), grid=grid, index=selection(grid, land, "A"))
    bigger = Grid(288, 144, 6371)
    mask = np.roll(np.repeat(np.repeat(land, 2, 0), 2, 1), -72, 1)
    new = SimpleNamespace(frame=dict(shift_turns=0), grid=bigger, index=selection(bigger, mask, "A"))
    history = dict(frame=old.frame, operations=[
        dict(targets=[old.index.parts[0]["id"]], pivot=[0, 0], destination=[-100000000, 0]),
        dict(points=[[0, 100], [0, -100]])])
    result = shape.rematch_history(old, new, history)
    move, brush = result["operations"]
    assert move["targets"] == [new.index.parts[0]["id"]]
    assert move["pivot"] == [-90000000, 0] and move["destination"] == [170000000, 0]
    assert brush["points"][0] == [-90000000, 100]
    assert history["operations"][0]["pivot"] == [0, 0]
    mask[70] = False
    new.index = selection(bigger, mask, "A")
    with pytest.raises(Conflict):
        shape.rematch_history(old, new, history)
