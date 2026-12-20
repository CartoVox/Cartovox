"""Working on a world while it builds (FUTURE-WORKS A-23).

Three promises, each held here:

* the build hands over the fields it already had, cheaply, and a build worked
  on is byte-for-byte the build nobody touched;
* staged edits are a queue that outlives the build it was made during -- a
  cancelled or failed build keeps it -- and applies only once the world is
  saved;
* what the workbench promises about applying (resume from the saved
  simulation, or re-simulate) is what the rebuild planner and the stage
  checkpoint actually decide.
"""

from __future__ import annotations

import ast
import dataclasses
import json
import os
import shutil
import subprocess
import textwrap
import zipfile
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from generate import build_world
from world.config import CONFIG
from world.live_preview import (FIELD_FILES, FRAMES, PREVIEW_DIRNAME,
                                discard_fields, emitter, pack_fields,
                                unpack_fields)
from world.sphere import Grid

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")
needs_node = pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")


def _fields(width=48, height=24):
    grid = Grid(width, height, CONFIG.radius_km)
    lon = np.linspace(-np.pi, np.pi, width)
    lat = np.linspace(-np.pi / 2, np.pi / 2, height)
    elevation = np.outer(np.cos(lat), np.sin(lon)) * 3000.0
    return grid, elevation, elevation > 0


def _node(script: str):
    source = textwrap.dedent(f"""
        const staged = require({json.dumps((WEB / 'staged-edits.js').as_posix())});
        globalThis.AtlasStagedEdits = staged;
        const workbench = require({json.dumps((WEB / 'build-workbench.js').as_posix())});
        function memoryStorage() {{
          const map = new Map();
          return {{ getItem: k => map.has(k) ? map.get(k) : null,
            setItem: (k, v) => map.set(k, String(v)), removeItem: k => map.delete(k), map }};
        }}
        (async () => {{ {script} }})().catch(error => {{ console.error(error.stack); process.exit(1); }});
    """)
    result = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=60)
    if result.returncode != 0:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


# --- the fields the build hands over ------------------------------------------

def test_a_packed_field_reads_back_exactly():
    elevation = np.arange(12, dtype="<f4").reshape(3, 4) - 5.5
    ids = np.arange(12, dtype="u1").reshape(3, 4)
    temp = (np.arange(12, dtype="<i2") * -7).reshape(3, 4)
    data = pack_fields({"width": 4, "height": 3, "stage": "x"},
                       [("ids", ids), ("elevation", elevation), ("temp", temp)])
    header, arrays = unpack_fields(data)
    assert header["stage"] == "x"
    # Every array starts on a four-byte boundary, so a typed view is possible.
    assert (8 + len(data[8:8 + int.from_bytes(data[4:8], "little")])) % 4 == 0
    assert all(row["offset"] % 4 == 0 for row in header["arrays"])
    for name, original in (("ids", ids), ("elevation", elevation), ("temp", temp)):
        assert np.array_equal(arrays[name], original)


def test_each_frame_carries_every_field_written_so_far(tmp_path):
    """The job keeps only the latest frame; a browser that arrives late must
    still find the relief under the biomes."""
    seen = []
    emit = emitter(str(tmp_path), seen.append)
    grid, elevation, land = _fields()
    emit("relief", grid=grid, elevation=elevation, land=land)
    emit.flush()
    biome = np.where(land, 12, 0)
    emit("biomes", biome_id=biome, land=land, grid=grid,
         temperature=np.full(land.shape, 14.26), precipitation=np.full(land.shape, 812.4))
    emit.flush()

    relief_path = f"{PREVIEW_DIRNAME}/{FIELD_FILES['relief']}"
    biome_path = f"{PREVIEW_DIRNAME}/{FIELD_FILES['biomes']}"
    assert seen[0]["field"] == relief_path and seen[0]["fields"] == {"relief": relief_path}
    assert seen[1]["fields"] == {"relief": relief_path, "biomes": biome_path}

    header, arrays = unpack_fields((tmp_path / relief_path).read_bytes())
    assert (header["width"], header["height"]) == (48, 24)
    assert header["radius_km"] == pytest.approx(CONFIG.radius_km)
    assert np.array_equal(arrays["elevation"], elevation.astype("<f4"))

    header, arrays = unpack_fields((tmp_path / biome_path).read_bytes())
    assert header["biome_keys"][12] == "temperate_forest"
    assert np.all(arrays["temperature_c"] == 143)      # tenths of a degree
    assert np.all(arrays["precipitation_mm"] == 812)
    assert np.array_equal(arrays["biome_id"], biome.astype("u1"))


def test_nobody_watching_means_no_field_is_written(tmp_path):
    emit = emitter(str(tmp_path), None)
    grid, elevation, land = _fields()
    emit("relief", grid=grid, elevation=elevation, land=land)
    emit.flush()
    assert not (tmp_path / PREVIEW_DIRNAME).exists()


def test_a_field_that_cannot_be_written_still_lets_the_picture_through(tmp_path, monkeypatch):
    import world.live_preview as live

    def broken(*_args, **_kwargs):
        raise MemoryError()

    monkeypatch.setattr(live, "relief_field", broken)
    seen = []
    emit = emitter(str(tmp_path), seen.append)
    grid, elevation, land = _fields()
    emit("relief", grid=grid, elevation=elevation, land=land)
    emit.flush()
    assert len(seen) == 1 and seen[0]["field"] is None and seen[0]["fields"] == {}
    assert (tmp_path / seen[0]["file"]).is_file()


def test_the_fields_go_when_the_build_ends_and_the_pictures_stay(tmp_path):
    emit = emitter(str(tmp_path), lambda _frame: None)
    grid, elevation, land = _fields()
    emit("relief", grid=grid, elevation=elevation, land=land)
    emit.flush()
    (tmp_path / PREVIEW_DIRNAME / f".tmp-{FIELD_FILES['biomes']}-1a2b3c4d").write_bytes(b"half")
    discard_fields(str(tmp_path))
    names = sorted(os.listdir(tmp_path / PREVIEW_DIRNAME))
    assert names == [FRAMES["relief"]["file"]]
    discard_fields(str(tmp_path / "gone"))   # a trashed folder is no error


def test_every_way_a_generation_ends_discards_the_fields():
    source = (ROOT / "world" / "job_runners.py").read_text(encoding="utf-8")
    functions = {node.name: node for node in ast.parse(source).body
                 if isinstance(node, ast.FunctionDef)}
    # run_generation may prepare a Discover era first; every path then hands
    # the build to _build_generation, which owns the endings.
    entry = ast.get_source_segment(source, functions["run_generation"])
    assert entry.count("_build_generation(handle, spec)") == 2
    # _build_generation runs the steps and sends a cancel raised during setup
    # (REGION-CANCEL) to the same _cancelled_generation the steps' own
    # handler uses, which discards the fields first.
    wrapper = ast.get_source_segment(source, functions["_build_generation"])
    assert "_build_generation_steps(handle, spec)" in wrapper
    assert wrapper.index("except GenerationCancelled") < wrapper.index("_cancelled_generation(")
    cancel = ast.get_source_segment(source, functions["_cancelled_generation"])
    assert cancel.index("_discard_live_fields(out_dir)") < cancel.index("handle.cancelled(")
    body = ast.get_source_segment(source, functions["_build_generation_steps"])
    completed = body.index('update_manifest(out_dir, {"project_status": "completed"})')
    cancelled = body.index("except GenerationCancelled")
    to_cancel = body.index("_cancelled_generation(", cancelled)
    failed = body.index("except Exception as exc:", cancelled)
    calls = [i for i in range(len(body)) if body.startswith("_discard_live_fields(out_dir)", i)]
    assert len(calls) == 2
    assert calls[0] < completed < cancelled < to_cancel < failed < calls[1]


# --- a build worked on is the build nobody touched -----------------------------

def _tiny_config(out_dir):
    return dataclasses.replace(
        CONFIG, seed=24681357, width=120, height=60, out_dir=str(out_dir),
        moisture_iterations=12, current_iterations=24, erosion_passes=1,
        n_cradles=3, n_secondary=4, n_towns=20, fantasy_enabled=False)


_TIMING = {"build_timings", "seconds", "elapsed_s", "generated_at",
           "created_at", "updated_at", "timestamp"}


def _strip(value):
    if isinstance(value, dict):
        return {k: _strip(v) for k, v in value.items() if k not in _TIMING}
    if isinstance(value, list):
        return [_strip(v) for v in value]
    return value


def _same(a: Path, b: Path) -> bool:
    left, right = a.read_bytes(), b.read_bytes()
    if a.parts[-2:] == (".deposits-cache", "deposits.json"):
        from world.deposits import fingerprint
        # Each build's freshness key includes its own files' stat stamps.
        # Check both keys against their worlds and compare every deposit.
        x, y = json.loads(left), json.loads(right)
        return (x.pop("fingerprint") == fingerprint(str(a.parents[1]))
                and y.pop("fingerprint") == fingerprint(str(b.parents[1]))
                and x == y)
    if left == right:
        return True
    if a.suffix == ".json":
        return _strip(json.loads(left)) == _strip(json.loads(right))
    if a.suffix == ".zip":
        with zipfile.ZipFile(a) as x, zipfile.ZipFile(b) as y:
            return (sorted(x.namelist()) == sorted(y.namelist())
                    and all(x.read(n) == y.read(n) for n in x.namelist()))
    if a.suffix == ".npz":
        with np.load(a) as x, np.load(b) as y:
            return set(x.files) == set(y.files) and all(
                np.array_equal(x[k], y[k]) for k in x.files)
    return False


#: Not part of the comparison: the pictures and fields themselves, the derived
#: checkpoint (keyed by folder path), summaries filed under the clock time, and
#: the publication record of this particular build (its id, times and hashes).
#: Since dfeccf6a a summary snapshot's content lives in revisions/objects under
#: its hash, and the summary carries the clock time, so the store is left out
#: with snapshots/.
_UNCOMPARED = {PREVIEW_DIRNAME, ".stage-cache", "snapshots", "publication_state.json"}


def _saved_files(root: Path):
    return {str(path.relative_to(root)) for path in root.rglob("*")
            if path.is_file() and not _UNCOMPARED & set(path.relative_to(root).parts)
            and path.relative_to(root).parts[:2] != ("revisions", "objects")}


def test_a_build_handing_over_its_fields_saves_exactly_what_an_unwatched_one_does(tmp_path):
    """Every saved file, not only the archive: the fields are copies of arrays
    the pipeline already held, taken at two points it passes anyway."""
    # Both at one folder path, since the path is written into the config.
    live, quiet, watched = tmp_path / "live", tmp_path / "quiet", tmp_path / "watched"
    build_world(_tiny_config(live), atlas_enabled=False)
    live.rename(quiet)
    frames = []
    build_world(_tiny_config(live), atlas_enabled=False, preview_callback=frames.append)
    live.rename(watched)
    assert set(frames[-1]["fields"]) == {"relief", "biomes"}

    names = _saved_files(quiet)
    assert names == _saved_files(watched)
    differing = [name for name in sorted(names)
                 if not _same(quiet / name, watched / name)]
    assert differing == [], differing


# --- the staging queue ---------------------------------------------------------

@needs_node
def test_the_queue_keeps_edits_across_a_cancelled_build_and_hands_them_over_once():
    result = _node("""
      const storage = memoryStorage();
      const prepare = (bucket, value) => ({ ...value, id: value.id || `edit_${bucket}_000000001` });
      const first = staged.createQueue({ storage, prepare, now: () => 1 });
      first.bind({ world_id: 'world_a' });
      const raise = first.add('elevation_nudges',
        { mode: 'delta', lat: 10, lon: 20, radius_km: 300, delta_m: 1500, id: 'edit_raise_00000001' },
        { stage: 'relief', label: 'peak' });
      first.add('custom_pois', { name: 'Ash Gate', lat: -5, lon: 7, id: 'edit_pin_000000001' });
      const refused = [];
      for (const [bucket, value] of [
        ['feature_removals', { lat: 0, lon: 0 }],
        ['elevation_nudges', { lat: 95, lon: 0, radius_km: 10 }],
        ['elevation_nudges', { lat: 0, lon: 0 }],
        ['custom_pois', { lat: 0, lon: 0, name: '  ' }],
      ]) {
        try { first.add(bucket, value); } catch (error) { refused.push(error.message); }
      }
      // The build is cancelled: a new page (or the next build) reads the same queue.
      first.settle('world_a', 'cancelled');
      const second = staged.createQueue({ storage });
      second.bind({ world_id: 'world_b' });
      const kept = second.list().map(edit => edit.value.id);
      const origin = second.origin();
      const removed = second.remove('edit_pin_000000001');
      const taken = second.take();
      const third = staged.createQueue({ storage });
      console.log(JSON.stringify({ raise, refused, kept, origin, removed,
        taken: taken.map(edit => [edit.bucket, edit.value.id, edit.label]),
        after: third.count(), stored: storage.map.has(staged.STORAGE_KEY) }));
    """)
    assert result["raise"]["stage"] == "relief" and result["raise"]["value"]["delta_m"] == 1500
    assert result["refused"] == [
        "Only terrain edits and story pins can be staged while a world builds.",
        "An edit needs a place on the map.",
        "A terrain edit needs a size.",
        "A story pin needs a name.",
    ]
    assert result["kept"] == ["edit_raise_00000001", "edit_pin_000000001"]
    # Where the edits began is remembered, not overwritten by the next build.
    assert result["origin"] == {"world_id": "world_a", "seed": None}
    assert result["removed"] is True
    assert result["taken"] == [["elevation_nudges", "edit_raise_00000001", "peak"]]
    assert result["after"] == 0 and result["stored"] is False


@needs_node
def test_a_finished_worlds_queue_is_never_carried_to_the_next_world():
    """Edits staged over world A's build belong to A. Only a build that was
    cancelled or failed hands its queue to the next one; a finished build's
    queue waits for A, and one whose end was never heard waits too."""
    result = _node("""
      const storage = memoryStorage();
      const pin = (name, lon) => ({ name, lat: 1, lon });
      const queue = staged.createQueue({ storage });
      queue.bind({ world_id: 'world_a' });
      queue.add('custom_pois', pin('Staged over A', 1));
      queue.settle('world_a', 'completed');
      // A new page, and a new world builds before A's edits were applied.
      const later = staged.createQueue({ storage });
      later.bind({ world_id: 'world_b' });
      const onB = later.count();
      later.add('custom_pois', pin('Staged over B', 2));
      later.settle('world_b', 'failed');
      const bOffered = later.belongsTo('world_b');
      // The next build takes B's (failed) queue and nothing of A's.
      later.bind({ world_id: 'world_c' });
      const onC = later.list().map(edit => edit.value.name);
      // A build whose end nobody heard is neither carried nor lost.
      later.settle('world_c', 'cancelled');
      later.bind({ world_id: 'world_d' });
      later.add('custom_pois', pin('Staged over D', 4));
      later.bind({ world_id: 'world_e' });
      const onE = later.list().map(edit => edit.value.name);
      const unsettled = later.unsettled();
      // A's queue is still A's, and is what A offers when A is shown again.
      const page = staged.createQueue({ storage });
      page.settle('world_a', 'completed');
      console.log(JSON.stringify({ onB, bOffered, onC, onE, unsettled,
        aHas: page.belongsTo('world_a'), aEdits: page.list().map(edit => edit.value.name),
        bHas: page.belongsTo('world_b') }));
    """)
    assert result["onB"] == 0
    assert result["bOffered"] is True
    assert result["onC"] == ["Staged over B"]
    # C was cancelled, so D took C's queue; D never reported its end.
    assert result["onE"] == []
    assert result["unsettled"] == ["world_d"]
    assert result["aHas"] is True and result["aEdits"] == ["Staged over A"]
    assert result["bHas"] is False


def _workbench_harness():
    return """
      const storage = memoryStorage();
      const listeners = {};
      const nodes = {};
      const node = id => (nodes[id] ||= { id, hidden: true, textContent: '',
        classList: { toggle(name, on) { if (name === 'hidden') node(id).hidden = on; }, add() {}, remove() {},
          contains: () => false },
        addEventListener() {}, setAttribute() {}, toggleAttribute() {} });
      const doc = { getElementById: node, querySelectorAll: () => [], querySelector: () => null,
        addEventListener: (type, fn) => { listeners[type] = fn; } };
      const statuses = {};
      const fetch = async url => {
        const id = decodeURIComponent(String(url).split('world_id=')[1] || '');
        return { ok: id in statuses, json: async () => ({ status: statuses[id] }) };
      };
      const win = { AtlasStagedEdits: staged, localStorage: storage,
        AtlasSculptPreview: { operationForTool: (tool, radius_km, delta_m) => ({ mode: tool, radius_km, delta_m }) } };
      const session = () => workbench.create({ document: doc, window: win, storage, fetch }).init();
      const say = (worldId, status, extra = {}) => listeners['cartovox:build-status']({
        detail: { worldId, kind: 'generation', status, ...extra } });
      const offer = () => ({ hidden: node('btn-apply-staged-edits').hidden,
        text: node('btn-apply-staged-edits').textContent });
      const relief = { stage: 'relief', file: 'previews/live-relief.png',
        fields: { relief: 'previews/live-relief.cvlf' } };
    """


@needs_node
def test_the_workbench_offers_staged_edits_only_to_the_world_they_were_staged_over():
    result = _node(_workbench_harness() + """
      let wb = session();
      say('world_a', 'running', { frame: relief });
      wb.state.relief = { header: { radius_km: 6371 } };
      wb.setTool('raise');
      wb.stage({ lat: 10, lon: 20 });
      say('world_a', 'completed');
      const onA = offer();
      // The app reloads before Apply; the next new world is built and saved.
      wb = session();
      say('world_b', 'running');
      say('world_b', 'completed');
      const onB = offer();
      const countB = wb.queue.count();
      // Reopening A's finished build still offers A's edit.
      say('world_a', 'completed');
      const backOnA = offer();
      console.log(JSON.stringify({ onA, onB, countB, backOnA }));
    """)
    assert result["onA"] == {"hidden": False, "text": "Apply your 1 staged edit"}
    assert result["onB"]["hidden"] is True
    assert result["countB"] == 0
    assert result["backOnA"] == {"hidden": False, "text": "Apply your 1 staged edit"}


@needs_node
def test_a_queued_build_offers_no_shaping_and_says_when_it_will():
    """The audit's queued build said the plates were still moving and offered
    "Shape the terrain now" before it had started."""
    result = _node(_workbench_harness() + """
      session();
      say('world_q', 'queued');
      const queued = { button: node('btn-build-workbench').hidden, line: node('generation-live-work').textContent };
      say('world_q', 'running');
      const started = { button: node('btn-build-workbench').hidden, line: node('generation-live-work').textContent };
      console.log(JSON.stringify({ queued, started }));
    """)
    assert result["queued"] == {"button": True,
                                "line": "Shaping opens once the build reaches the terrain."}
    assert result["started"]["button"] is False
    assert "plates are still moving" in result["started"]["line"]


@needs_node
def test_a_cancelled_build_hands_its_queue_to_the_next_build_even_across_a_reload():
    result = _node(_workbench_harness() + """
      let wb = session();
      say('world_a', 'running', { frame: relief });
      wb.state.relief = { header: { radius_km: 6371 } };
      wb.setTool('pin');
      wb.stage({ lat: 3, lon: 4 });
      say('world_a', 'cancelled');
      const kept = node('generation-live-work').textContent;
      say('world_b', 'running');
      const onB = wb.queue.list().map(edit => edit.value.name);
      say('world_b', 'completed');
      const offeredB = offer();
      // A build cancelled while no page watched: the server is asked how it
      // ended before its edits are carried.
      wb = session();
      say('world_c', 'running', { frame: relief });
      wb.state.relief = { header: { radius_km: 6371 } };
      wb.setTool('pin');
      node('build-workbench-pin-name').value = 'Door of C';
      wb.stage({ lat: 5, lon: 6 });
      wb = session();
      statuses.world_c = 'cancelled';
      say('world_d', 'running');
      await new Promise(resolve => setTimeout(resolve, 10));
      const onD = wb.queue.list().map(edit => edit.value.name);
      console.log(JSON.stringify({ kept, onB, offeredB, onD }));
    """)
    assert "kept for the next build" in result["kept"]
    assert result["onB"] == ["Unnamed landmark"]
    assert result["offeredB"] == {"hidden": False, "text": "Apply your 1 staged edit"}
    # C's edit, and not B's finished-but-unapplied one.
    assert result["onD"] == ["Door of C"]


@needs_node
def test_the_queue_is_bounded_and_survives_a_damaged_record():
    result = _node("""
      const storage = memoryStorage();
      storage.setItem(staged.STORAGE_KEY, '{not json');
      const queue = staged.createQueue({ storage });
      const empty = queue.count();
      for (let i = 0; i < staged.MAX_STAGED; i += 1) {
        queue.add('custom_pois', { name: `Pin ${i}`, lat: 0, lon: i % 180 });
      }
      let message = '';
      try { queue.add('custom_pois', { name: 'One more', lat: 0, lon: 0 }); }
      catch (error) { message = error.message; }
      console.log(JSON.stringify({ empty, count: queue.count(), message }));
    """)
    assert result["empty"] == 0
    assert result["count"] == 160
    assert "apply these first" in result["message"]


@needs_node
def test_what_cannot_be_done_yet_is_listed_with_the_reason():
    result = _node("""
      const rows = stages => Object.fromEntries(staged.availability(stages.stages, stages.status)
        .map(row => [row.key, [row.ready, row.text]]));
      console.log(JSON.stringify({
        before: rows({ stages: [], status: 'running' }),
        relief: rows({ stages: ['relief'], status: 'running' }),
        biomes: rows({ stages: ['relief', 'biomes'], status: 'running' }),
        cancelled: rows({ stages: [], status: 'cancelled' }),
        saved: rows({ stages: ['relief', 'biomes'], status: 'completed' }),
      }));
    """)
    keys = ["terrain", "pins", "inspect", "climate", "towns", "features", "lore", "advisor"]
    for moment in result.values():
        assert list(moment) == keys   # every row, always: nothing silently absent
    assert not any(ready for ready, _ in result["before"].values())
    assert result["before"]["terrain"][1] == "Waiting for the plates to settle."
    assert [k for k, (ready, _) in result["relief"].items() if ready] == ["terrain", "pins", "inspect"]
    assert result["biomes"]["climate"][0] is True
    for key in ("towns", "features", "lore", "advisor"):
        assert result["biomes"][key][0] is False and result["biomes"][key][1]
    assert "Editing them before they exist is not possible" in result["biomes"]["lore"][1]
    assert "stopped before" in result["cancelled"]["terrain"][1]
    # Once saved, staging is over: the Sculptor and editors take it from there.
    # Towns and realms are ready then: the Sculptor founds, moves, removes and
    # draws them, rebuilding from the peoples onward.
    assert result["saved"]["terrain"][0] is False
    assert "Sculptor" in result["saved"]["terrain"][1]
    assert result["saved"]["advisor"][0] is True
    assert result["saved"]["towns"][0] is True and "Realm" in result["saved"]["towns"][1]


# --- the promise about applying matches the planner ---------------------------

def _head_edits(overrides, tmp_path):
    from world.generation_policy import story_config
    from world.stage_checkpoint import head_inputs

    cfg = dataclasses.replace(CONFIG, out_dir=str(tmp_path))
    ctx = SimpleNamespace(cfg=cfg, seed=cfg.seed, out_dir=str(tmp_path),
                          overrides_data=overrides, terrain_protection=None,
                          names_before=None, previous_summary={},
                          name_continuity=False,
                          story_seed=int(story_config(cfg).seed))
    return head_inputs(ctx)["edits"]


@needs_node
def test_the_apply_promise_is_what_the_checkpoint_and_the_planner_decide(tmp_path):
    """Pins alone leave the simulation's inputs unchanged, so a rebuild can
    resume from the saved simulation; any terrain edit cannot."""
    from world.edit_plan import plan as rebuild_plan

    batches = {
        "pins": [["custom_pois", {"id": "edit_pin_000000001", "name": "Ash Gate", "lat": 1, "lon": 2}]],
        "terrain": [["elevation_nudges", {"id": "edit_raise_00000001", "mode": "delta",
                                          "lat": 1, "lon": 2, "radius_km": 300, "delta_m": 900}]],
    }
    batches["both"] = batches["pins"] + batches["terrain"]
    promised = _node(f"""
      const batches = {json.dumps(batches)};
      const out = {{}};
      for (const [name, rows] of Object.entries(batches)) {{
        out[name] = staged.plan(rows.map(([bucket, value]) => ({{ bucket, value }}))).path;
      }}
      out.none = staged.plan([]).path;
      console.log(JSON.stringify(out));
    """)
    assert promised == {"pins": "resume", "terrain": "resimulation",
                        "both": "resimulation", "none": "none"}

    untouched = _head_edits({}, tmp_path)
    for name, rows in batches.items():
        overrides = {}
        for bucket, value in rows:
            overrides.setdefault(bucket, []).append(value)
        keeps_simulation = _head_edits(overrides, tmp_path) == untouched
        assert keeps_simulation == (promised[name] == "resume"), name
        # The planner, told the saved simulation answers, says the same.
        assert rebuild_plan(overrides, resumes=keeps_simulation)["applied_via"] == promised[name]


# --- the browser's side of the fields ----------------------------------------

@needs_node
def test_the_browser_reads_the_packed_field_the_build_wrote(tmp_path):
    seen = []
    emit = emitter(str(tmp_path), seen.append)
    grid, elevation, land = _fields(36, 18)
    emit("relief", grid=grid, elevation=elevation, land=land)
    emit.flush()
    emit("biomes", biome_id=np.where(land, 16, 0), land=land, grid=grid,
         temperature=np.full(land.shape, 25.0), precipitation=np.full(land.shape, 150.0))
    emit.flush()
    relief = tmp_path / seen[-1]["fields"]["relief"]
    biomes = tmp_path / seen[-1]["fields"]["biomes"]
    result = _node(f"""
      const fs = require('fs');
      const read = path => {{ const b = fs.readFileSync(path);
        return b.buffer.slice(b.byteOffset, b.byteOffset + b.length); }};
      const relief = workbench.decodeLiveField(read({json.dumps(str(relief))}));
      const biomes = workbench.decodeLiveField(read({json.dumps(str(biomes))}));
      const rows = workbench.knownSoFar(relief, biomes);
      console.log(JSON.stringify({{
        header: relief.header, first: relief.arrays.elevation[0],
        max: Math.max(...relief.arrays.elevation), count: relief.arrays.elevation.length,
        rows,
        quarter: workbench.greatCircleKm(6371, {{lat: 0, lon: 0}}, {{lat: 0, lon: 90}}),
      }}));
    """)
    assert (result["header"]["width"], result["header"]["height"]) == (36, 18)
    assert result["count"] == 36 * 18
    assert result["first"] == pytest.approx(float(elevation.astype("<f4")[0, 0]))
    assert result["max"] == pytest.approx(float(elevation.astype("<f4").max()))
    readings = dict(result["rows"])
    assert readings["Highest ground"] == f"{round(float(elevation.astype('<f4').max())):,} m"
    assert readings["Mean land temperature"] == "25.0 °C"
    assert readings["Most of the land is"].startswith("Subtropical desert 100%")
    assert result["quarter"] == pytest.approx(6371 * np.pi / 2)


@needs_node
def test_the_runner_tells_the_workbench_about_every_poll():
    module = (WEB / "generation-runner.js").as_posix()
    script = f"""
      const runner = require({json.dumps(module)});
      const events = [];
      class Event {{ constructor(type, init) {{ this.type = type; this.detail = init.detail; }} }}
      let tick = null;
      const doc = {{ getElementById: () => null, dispatchEvent: event => events.push(event) }};
      const controller = runner.create({{ document: doc, state: {{}}, elements: {{}},
        CustomEvent: Event,
        fetch: async () => ({{ ok: true, json: async () => ({{ status: 'running', kind: 'generation',
          progress: 12, current_step: 'climate', live_preview: {{ stage: 'relief',
            file: 'previews/live-relief.png', fields: {{ relief: 'previews/live-relief.cvlf' }} }} }}) }}),
        setInterval: callback => {{ tick = callback; return 1; }}, clearInterval() {{}} }}).init();
      controller.poll('world_a');
      await tick();
      console.log(JSON.stringify(events.map(event => [event.type, event.detail])));
    """
    source = textwrap.dedent(f"(async () => {{ {script} }})().catch(e => {{ console.error(e.stack); process.exit(1); }});")
    result = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    events = json.loads(result.stdout)
    assert events == [["cartovox:build-status", {
        "worldId": "world_a", "kind": "generation", "status": "running", "progress": 12,
        "currentStep": "climate",
        "frame": {"stage": "relief", "file": "previews/live-relief.png",
                  "fields": {"relief": "previews/live-relief.cvlf"}}}]]
