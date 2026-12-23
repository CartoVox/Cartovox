"""A rebuild that changes only the story starts at the names, and draws what a full one draws."""

from __future__ import annotations

import io
import json
import os
import pickle
import re
import shutil
import zipfile
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from world import stage_checkpoint as checkpoint


# ---------------------------------------------------------------------------
# What the checkpoint leaves out is refused, never guessed
# ---------------------------------------------------------------------------

class Stage:
    default = "a class-level default"

    def __init__(self):
        self.kept = 1
        self.default = "the instance's own"
        self.field = np.zeros(4096)


def test_a_dropped_attribute_is_refused_even_where_a_default_would_answer():
    shell = checkpoint._shell(Stage, ("default", "field"))
    stage = object.__new__(shell)
    stage.__dict__.update({"kept": 1})
    assert isinstance(stage, Stage) and stage.kept == 1
    for read in (lambda: stage.field, lambda: getattr(stage, "field", None),
                 lambda: hasattr(stage, "field"), lambda: stage.default):
        with pytest.raises(checkpoint.CheckpointMiss):
            read()
    with pytest.raises(AttributeError):
        stage.never_there
    assert getattr(stage, "never_there", "fallback") == "fallback"


def test_a_miss_cannot_become_a_quietly_deferred_plate():
    # Plates, maps and lore catch Exception so one failure does not sink a rebuild.
    assert not issubclass(checkpoint.CheckpointMiss, Exception)


def test_the_seasons_keep_their_count_and_refuse_their_values():
    seasons = checkpoint._KeysOnly.of({"winter": object(), "summer": object()})
    assert len(seasons) == 2 and "winter" in seasons and list(seasons) == ["winter", "summer"]
    for read in (lambda: seasons["winter"], lambda: seasons.get("winter"),
                 lambda: list(seasons.values()), lambda: list(seasons.items())):
        with pytest.raises(checkpoint.CheckpointMiss):
            read()
    again = checkpoint._Unpickler(io.BytesIO(pickle.dumps(seasons, protocol=5)),
                                  SimpleNamespace(), []).load()
    assert list(again) == ["winter", "summer"]


def test_the_loader_builds_nothing_but_a_saved_world():
    for payload in (pickle.dumps(os.system), pickle.dumps(eval),
                    pickle.dumps(checkpoint.discard)):
        with pytest.raises(pickle.UnpicklingError):
            checkpoint._Unpickler(io.BytesIO(payload), SimpleNamespace(), []).load()


def test_float_fields_are_read_at_the_archive_precision():
    values = np.array([1 / 3, 2 / 3, 1e-3])
    checkpoint._round_to_archive(values)
    assert values.dtype == np.float64
    assert np.array_equal(values, values.astype(np.float32).astype(np.float64))
    whole = np.array([1, 2], dtype=np.int64)
    checkpoint._round_to_archive(whole)
    assert whole.tolist() == [1, 2]


def test_the_checkpoint_is_a_cache_that_never_leaves_its_world():
    from world.storage import backup_excludes, classify_path
    assert classify_path(".stage-cache/simulation.ckpt") == "derived_cache"
    assert backup_excludes(".stage-cache/simulation.sig")
    root = Path(__file__).resolve().parents[1]
    for module in ("rebuild_drafts.py", "rebuild_name_apply.py"):
        source = (root / "world" / module).read_text(encoding="utf-8")
        # Other caches may be left behind beside it (the kept map pictures).
        assert re.search(r"ignore_patterns\([^)]*['\"]\.stage-cache['\"]", source), module


# ---------------------------------------------------------------------------
# The plan says what applying will cost
# ---------------------------------------------------------------------------

def test_a_pin_on_a_world_that_kept_its_simulation_is_priced_as_story():
    from world.edit_plan import plan
    pin = {"custom_pois": [{"id": "pin_a", "name": "Ash Gate", "lat": 1, "lon": 2}]}
    kept = plan(pin, resumes=True)
    assert kept["applied_via"] == "resume" and kept["cost"]["id"] == "late"
    assert kept["waste"] is None and kept["rebuilds"][0]["id"] == "names"
    assert all(row["id"] != "names" for row in kept["untouched"])
    assert "Starts at the names" in kept["estimate"]["text"]
    full = plan(pin)
    assert full["applied_via"] == "resimulation" and full["cost"]["id"] == "full"
    assert "cannot start" not in full["waste"]["text"] and "last rebuild" in full["waste"]["text"]
    # A changed setting reaches the simulation whatever the checkpoint says.
    assert plan(pin, settings_fields=["axial_tilt_deg"], resumes=True)["applied_via"] == "resimulation"


# ---------------------------------------------------------------------------
# A real world: resumed and full rebuilds, file by file
# ---------------------------------------------------------------------------

PIN_A = {"custom_pois": [{"id": "pin_glass", "name": "The Glass Door", "kind": "Mystic Landmark",
                          "lat": 12.5, "lon": 40.0, "description": "Open one night a year."}]}
PIN_B = {"custom_pois": [{"id": "pin_bell", "name": "Bell of Tollmere", "kind": "Ruin",
                          "lat": -20.0, "lon": -60.0, "description": "It rings at low tide."}]}
TIMINGS = {"build_timings", "seconds"}

#: A saved World Brief with every section an author can fill.
BRIEF = {
    "schema_version": 2, "title": "The Inner Sea",
    "thesis": "A warm inner sea binds rival shores; the north is glaciated and difficult.",
    "story_frame": "maritime_rivalry",
    "topology": {"archetype": "inland_sea", "priority": "must", "land_fraction": [0.28, 0.38]},
    "geology": {"age": "young", "coasts": "broken", "mountains": "towering"},
    "climate": {"temperature": "warm", "seasonality": "varied", "wetness": "wet",
                "forests": "natural"},
    "hydrology": {"great_rivers": "several", "lakes": "many"},
    "civilisation": {"density": "dense", "contact": "old_trade_web", "maritime": "seafaring",
                     "lore": "suggestions", "realms": "generated"},
    "magic": {"prevalence": "rare", "source": "geological", "cost": "high"},
    "naming": {"max_syllables": 3, "allowed_families": ["tongue:valoric", "vahlen"],
               "tongues": [{"id": "valoric", "name": "Valoric",
                            "flavours": {"french": 2, "russian": 1, "latin": 1}}]},
    "must_have": [{"rule": "exactly 3 major continents", "priority": "must"}],
    "prefer": [{"rule": "a long coastline", "priority": "prefer"}],
    "avoid": [{"rule": "polar continents", "priority": "avoid"}],
    "climate_zones": [{"climate": "desert", "where": "centre", "size": "large"}],
    "author_notes": "Sea charts first.",
}


def _strip(value):
    if isinstance(value, dict):
        return {key: _strip(item) for key, item in value.items() if key not in TIMINGS}
    if isinstance(value, list):
        return [_strip(item) for item in value]
    return value


def _files(root: Path):
    # Revision objects are the content store of each build's own bookkeeping
    # (world/revision_objects): two builds name them by their own records.
    # Disposable derived caches describe each build's inputs and read history;
    # compare the delivered deposits/goods/maps instead of those receipts.
    caches = {".stage-cache", ".export-cache", ".deposits-cache", ".geosites-cache",
              ".render-cache"}
    return {path.relative_to(root).as_posix() for path in root.rglob("*")
            if path.is_file() and path.relative_to(root).parts[0] not in caches | {"snapshots"}
            and path.relative_to(root).parts[:2] != ("revisions", "objects")}


def _differences(a: Path, b: Path):
    """Every output that is not the same in two world folders."""
    left, right = _files(a), _files(b)
    out = sorted(left ^ right)
    for name in sorted(left & right):
        if name == "publication_state.json":
            # Each rebuild has its own timestamp/identity and byte hashes
            # (including volatile timings). Verify its recorded files instead
            # of demanding equal transaction identities across two builds.
            from world.publication import verify
            assert verify(a)["verified"] and verify(b)["verified"]
            continue
        first, second = (a / name).read_bytes(), (b / name).read_bytes()
        if first == second:
            continue
        if name.endswith((".json", ".geojson")):
            if _strip(json.loads(first)) == _strip(json.loads(second)):
                continue
        elif name.endswith(".npz"):
            with np.load(a / name) as x, np.load(b / name) as y:
                if set(x.files) == set(y.files) and all(
                        x[key].dtype == y[key].dtype and x[key].tobytes() == y[key].tobytes()
                        for key in x.files):
                    continue
        elif name.endswith(".png"):
            if np.array_equal(np.asarray(Image.open(a / name).convert("RGBA")),
                              np.asarray(Image.open(b / name).convert("RGBA"))):
                continue
        elif name.endswith(".zip"):
            with zipfile.ZipFile(a / name) as x, zipfile.ZipFile(b / name) as y:
                if sorted(x.namelist()) == sorted(y.namelist()) and all(
                        x.read(member) == y.read(member) for member in x.namelist()):
                    continue
        out.append(name)
    return out


@pytest.fixture(scope="module")
def library(tmp_path_factory):
    """A small generated world, and a library folder to rebuild it in.

    Every rebuild runs at the same path, as it does in a real library: the
    world's folder is part of what a checkpoint answers for.
    """
    root = tmp_path_factory.mktemp("stage-checkpoint")
    previous = os.environ.get("CARTOVOX_DATA_DIR")
    os.environ["CARTOVOX_DATA_DIR"] = str(root / "data")
    try:
        from generate import build_world
        from world.config import CONFIG
        built = root / "built"
        build_world(replace(CONFIG, seed=7, width=96, height=48, out_dir=str(built),
                            moisture_iterations=20, current_iterations=40, erosion_passes=1,
                            n_cradles=4, n_secondary=6, n_towns=40), atlas_enabled=False)
        library = SimpleNamespace(root=root, built=built, live=root / "live")

        def rebuild(source: Path, edits, name: str, *, keep: bool = True, merge: bool = True):
            from world.override import resimulate_with_overrides
            shutil.rmtree(library.live, ignore_errors=True)
            shutil.copytree(source, library.live)
            if not keep:
                shutil.rmtree(library.live / checkpoint.CACHE_DIR, ignore_errors=True)
            seed = json.loads((library.live / "world_config.json").read_text())["seed"]
            log = []
            resimulate_with_overrides("probe", int(seed), "balanced", edits,
                                      output_dir=str(library.live), register=False,
                                      name_continuity=True, log_callback=log.append, merge_existing=merge)
            from world.publication import verify
            assert verify(library.live)["verified"], verify(library.live)
            target = root / name
            shutil.rmtree(target, ignore_errors=True)
            os.rename(library.live, target)
            return target, "\n".join(log)

        def place(source: Path) -> Path:
            shutil.rmtree(library.live, ignore_errors=True)
            shutil.copytree(source, library.live)
            return library.live

        library.rebuild, library.place = rebuild, place
        library.first, library.first_log = rebuild(built, PIN_A, "first")
        yield library
    finally:
        if previous is None:
            os.environ.pop("CARTOVOX_DATA_DIR", None)
        else:
            os.environ["CARTOVOX_DATA_DIR"] = previous


def test_a_pin_starts_at_the_names_and_draws_what_a_full_rebuild_draws(library):
    with np.load(library.built / 'world_data.npz', allow_pickle=False) as saved:
        from world.lithology import FIELD_NAMES, FAMILY_IDS
        assert set(FIELD_NAMES).issubset(saved.files)
        assert int(saved['lithology_model_version']) == 1
        np.testing.assert_array_equal(saved['rock_family_id'], FAMILY_IDS[saved['lithology_id']])
        assert saved['present_ice_cover'].dtype == np.bool_
    assert "kept the simulated world" in library.first_log
    assert (library.first / checkpoint.CACHE_DIR / checkpoint.DATA_NAME).is_file()
    resumed, resumed_log = library.rebuild(library.first, PIN_B, "resumed")
    full, full_log = library.rebuild(library.first, PIN_B, "full", keep=False)
    assert "starts at the names" in resumed_log
    assert "settlements kept their numbers" not in resumed_log
    assert "simulating the whole world" in full_log
    # Each build records its timing as what it was: a rebuild's phases are read
    # for the next rebuild's time left, never for a new world's.
    from world.build_history import load
    kinds = [row.get("workload", {}).get("build_kind")
             for row in load(str(library.root / "data"))]
    assert kinds[0] == "generation" and kinds[-2:] == ["names_rebuild", "rebuild"]
    assert _differences(full, resumed) == []
    assert "Bell of Tollmere" in (resumed / "world_summary.json").read_text(encoding="utf-8")
    # The world the resumed rebuild left still answers the next story edit.
    world = library.place(resumed)
    from world.override import get_world_overrides, _merge_overrides
    assert checkpoint.would_resume(str(world), _merge_overrides(get_world_overrides(str(world)), PIN_A)) == (True, "")


def test_what_the_simulation_reads_sends_the_rebuild_back_to_tectonics(library, monkeypatch):
    from world.override import get_world_overrides, _merge_overrides

    def answer(world: Path, edits=None):
        return checkpoint.would_resume(
            str(world), _merge_overrides(get_world_overrides(str(world)), edits or {}))

    world = library.place(library.first)
    assert answer(world, PIN_B) == (True, "")
    nudge = {"elevation_nudges": [{"id": "sc", "lat": 0, "lon": 0, "radius_km": 300,
                                   "mode": "delta", "delta_m": 400}]}
    assert answer(world, nudge) == (False, "an edit other than a story pin changed")

    # Of the World Brief, the simulation reads only the climates it places.
    brief = world / "world_brief.json"
    brief.write_text(json.dumps(dict(BRIEF, climate_zones=[])), encoding="utf-8")
    assert answer(world) == (True, "")
    brief.write_text(json.dumps(BRIEF), encoding="utf-8")
    assert answer(world) == (False, "the world brief's climate zones or the realm roster changed")
    brief.unlink()

    config = json.loads((world / "world_config.json").read_text(encoding="utf-8"))
    (world / "world_config.json").write_text(json.dumps(dict(config, axial_tilt_deg=31.0)), encoding="utf-8")
    assert answer(world) == (False, "a setting changed")

    world = library.place(library.first)
    tectonics = world / "04_tectonics.png"
    tectonics.write_bytes(tectonics.read_bytes())
    assert answer(world) == (False, "a map or report of the simulation changed on disk")

    world = library.place(library.first)
    (world / checkpoint.CACHE_DIR / checkpoint.SIGNATURE_NAME).write_text("0" * 64)
    assert answer(world) == (False, "the saved simulation was not written by this installation")

    world = library.place(library.first)
    monkeypatch.setattr(checkpoint, "_code_fingerprint", lambda stage=None, backend=None: "another build")
    assert answer(world) == (False, "CartoVox itself changed")


# ---------------------------------------------------------------------------
# The World Brief: only its climate zones reach the simulation
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def briefed(library):
    """The world rebuilt in full under a brief, with every read of the saved
    brief recorded by the phase that made it, and every use of the tongues."""
    import collections
    from world import names, override

    phase = ["setup"]
    reads = collections.defaultdict(set)
    tongues = collections.Counter()

    class Recorded(dict):
        def _note(self, key):
            reads[phase[0]].add(key)

        def __getitem__(self, key):
            self._note(key)
            return super().__getitem__(key)

        def get(self, key, default=None):
            self._note(key)
            return super().get(key, default)

        def __contains__(self, key):
            self._note(key)
            return super().__contains__(key)

        def __iter__(self):
            self._note("*")
            return super().__iter__()

        def keys(self):
            self._note("*")
            return super().keys()

        def items(self):
            self._note("*")
            return super().items()

        def values(self):
            self._note("*")
            return super().values()

    real_load = json.load

    def load(handle, *args, **kwargs):
        value = real_load(handle, *args, **kwargs)
        if str(getattr(handle, "name", "")).endswith("world_brief.json") and isinstance(value, dict):
            return Recorded(value)
        return value

    from world import manifest
    real_load_json = manifest.load_json

    # Saved files are read through manifest.load_json (json.loads of the
    # text), so the brief is recorded there as well as at json.load.
    def load_json(path):
        value = real_load_json(path)
        if str(path).endswith("world_brief.json") and isinstance(value, dict):
            return Recorded(value)
        return value

    def in_phase(original, label):
        def run(*args, **kwargs):
            before, phase[0] = phase[0], label
            try:
                return original(*args, **kwargs)
            finally:
                phase[0] = before
        return run

    def counted(original, name):
        def run(*args, **kwargs):
            tongues[(phase[0], name)] += 1
            return original(*args, **kwargs)
        return run

    source = library.root / "briefed-source"
    shutil.rmtree(source, ignore_errors=True)
    shutil.copytree(library.first, source)
    (source / "world_brief.json").write_text(json.dumps(BRIEF), encoding="utf-8")
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(json, "load", load)
        patch.setattr(manifest, "load_json", load_json)
        for name, label in (("_simulate_terrain", "ground"), ("_simulate_peoples", "peoples"),
                            ("_publish_world", "publishing")):
            patch.setattr(override, name, in_phase(getattr(override, name), label))
        for name in ("installed_specs", "family_specs", "family_order"):
            patch.setattr(names, name, counted(getattr(names, name), name))
        world, log = library.rebuild(source, {}, "briefed")
    assert "simulating the whole world" in log
    return SimpleNamespace(world=world, log=log, reads=reads, tongues=tongues)


def test_the_simulation_reads_only_the_climate_zones_of_the_brief(briefed):
    """The proof behind the brief's part of the key, read by read."""
    simulated = briefed.reads["ground"] | briefed.reads["peoples"]
    assert simulated == set(checkpoint.brief_simulation_inputs(str(briefed.world))), dict(briefed.reads)
    assert "climate placed by the author" in briefed.log
    # The tongues are read before the simulation and used only by the names.
    assert briefed.reads["setup"] >= {"naming"}
    assert not [use for use in briefed.tongues if use[0] in ("ground", "peoples")], briefed.tongues
    assert any(use[0] == "publishing" for use in briefed.tongues)


def test_a_thesis_edit_starts_at_the_names_and_draws_what_a_full_rebuild_draws(briefed, library):
    source = library.root / "rewritten-source"
    shutil.rmtree(source, ignore_errors=True)
    shutil.copytree(briefed.world, source)
    (source / "world_brief.json").write_text(json.dumps(dict(
        BRIEF, thesis="A cold inner sea divides rival shores.", title="The Cold Sea",
        must_have=[{"rule": "exactly 1 major continent", "priority": "must"}],
        magic={"prevalence": "absent"})), encoding="utf-8")
    resumed, resumed_log = library.rebuild(source, {}, "rewritten-resumed")
    full, full_log = library.rebuild(source, {}, "rewritten-full", keep=False)
    assert "starts at the names" in resumed_log
    assert "simulating the whole world" in full_log
    assert _differences(full, resumed) == []


# ---------------------------------------------------------------------------
# Atlas plates a story edit does not reach
# ---------------------------------------------------------------------------

def _plates_world():
    from world.config import CONFIG
    from world.sphere import Grid
    grid = Grid(360, 180, 6100.0)
    cfg = replace(CONFIG, atlas_memory_guard=False)
    region = {"kind": "region", "file": "11-coast", "mode": "region", "title": "The Coast",
              "region": (10.0, 30.0, 40.0, 70.0), "width_px": 1800}
    world = {"kind": "world", "file": "00-world", "mode": "world", "title": "Earthsea",
             "region": (-82.0, 82.0, -180.0, 180.0), "width_px": 2600}
    names = {"world": "Earthsea", "cities": {"C1": "Ash"}, "powers": {"P1": "The Old Well"}}
    fantasy = SimpleNamespace(regions=[{"name": "The Old Well", "lat": 20.0, "lon": 50.0,
                                        "area_km2": 400000.0, "fantasy_id": 3}])
    return grid, cfg, region, world, names, fantasy


def _with_pin(names, fantasy, lat, lon, area=150000.0, fantasy_id=None):
    regions = list(fantasy.regions) + [dict(
        {"name": "A Pin", "kind": "Ruin", "lat": lat, "lon": lon, "area_km2": area},
        **({"fantasy_id": fantasy_id} if fantasy_id else {}))]
    powers = dict(names["powers"], **{f"P{len(regions)}": "A Pin"})
    return dict(names, powers=powers), SimpleNamespace(regions=regions)


def _reach_world(grid):
    shape = (grid.h, grid.w)
    hyd = SimpleNamespace(is_river=np.zeros(shape, bool), drainage_km2=np.zeros(shape),
                          lake=np.zeros(shape, bool), salt_pan=np.zeros(shape, bool),
                          river_reaches=[], deltas=[])
    civ = SimpleNamespace(cradles=[{"row": 70, "col": 235}, {"row": 150, "col": 10}],
                          secondary=[], towns=[])
    settle = SimpleNamespace(realm=np.full(shape, -1, np.int16), roads=[], sea_lanes=[],
                             railways=[], forts=[])
    settle.realm[60:80, 225:245] = 0
    settle.realm[140:160, 0:20] = 1
    return SimpleNamespace(elev=np.zeros(shape), land=np.zeros(shape, bool),
                           biome_id=np.zeros(shape, np.uint8), canopy=np.zeros(shape),
                           hyd=hyd, civ=civ, settle=settle, tec=None,
                           fant=SimpleNamespace(regions=[], leylines=[]))


def test_a_local_rebuild_keeps_a_plate_only_while_its_own_ground_and_names_hold():
    grid, cfg, region, world, names, _fantasy = _plates_world()
    names = dict(names, realms={"C1": "Coastmark", "C2": "Farmark"},
                 cities={"C1": "Ash", "C2": "Cinder"})
    sim = _reach_world(grid)
    digest = lambda: checkpoint.plate_reach_digest(region, grid, cfg, sim, names, None)  # noqa: E731
    base = digest()
    reach = checkpoint.plate_reach(region, grid)
    # The coast's frame (rows 60-80, columns 220-250) and a margin round it.
    assert reach[60:80, 220:250].all() and reach[57, 217] and not reach[40, 220]
    # Far away: the ground, a town's and a realm's name are not on the sheet.
    sim.elev[150, 10] = 900.0
    assert digest() == base
    assert checkpoint.plate_reach_digest(region, grid, cfg, sim, dict(
        names, realms={"C1": "Coastmark", "C2": "Elsewhere"},
        cities={"C1": "Ash", "C2": "Ember"}), None) == base
    # Inside the margin, or a name on the sheet: drawn again.
    sim.elev[58, 230] = 900.0
    assert digest() != base
    sim.elev[58, 230] = 0.0
    assert checkpoint.plate_reach_digest(region, grid, cfg, sim, dict(
        names, realms={"C1": "Ashmark", "C2": "Farmark"}), None) != base
    sim.settle.roads = [np.array([[150, 10], [70, 230]])]
    assert digest() != base


def test_a_river_renumbered_away_from_a_plate_keeps_it():
    """A local rebuild renumbers the rivers round its edit (two ranks swap,
    feature_order says so): a plate those rivers never cross is kept, and a
    river it letters, renamed or renumbered, draws it again."""
    grid, cfg, region, world, names, _fantasy = _plates_world()
    sim = _reach_world(grid)
    flat = lambda cells: [r * grid.w + c for r, c in cells]  # noqa: E731
    # One river across the coast's sheet, two far from it.
    sim.hyd.rivers = [{"path": flat([(70, 226), (70, 230), (70, 234)]), "drainage_km2": 9000.0},
                      {"path": flat([(150, 5), (150, 9)]), "drainage_km2": 5000.0},
                      {"path": flat([(140, 5), (140, 9)]), "drainage_km2": 4000.0}]
    names = dict(names, rivers={"R1": "Coastwater", "R2": "Farwater", "R3": "Fenwater"})
    digest = lambda n: checkpoint.plate_reach_digest(region, grid, cfg, sim, n, None)  # noqa: E731
    base = digest(names)
    swapped = dict(names, rivers={"R1": "Coastwater", "R2": "Fenwater", "R3": "Farwater"},
                   feature_order={"rivers": [0, 2, 1], "lakes": [1, 0]})
    assert digest(swapped) == base
    assert digest(dict(names, rivers={"R1": "Shorewater", "R2": "Farwater", "R3": "Fenwater"})) != base
    assert digest(dict(names, feature_order={"rivers": [1, 0, 2]})) != base


def test_a_plate_keeps_its_digest_when_list_numbers_move_elsewhere():
    """A local rebuild that takes out three deltas and builds two renumbers
    every fan after them, on the fans (``fan_index``) and on the reaches that
    run into them (``delta_index``), and renumbers the unnamed courses after
    the named ones: on a Quick world every far plate's digest moved and a 1%
    sculpt redrew 12 of 12 plates. None of those numbers is drawn."""
    grid, cfg, region, world, names, _fantasy = _plates_world()
    sim = _reach_world(grid)
    flat = lambda cells: [r * grid.w + c for r, c in cells]  # noqa: E731
    sim.hyd.rivers = [{"path": flat([(70, 226), (70, 230), (70, 234)]), "drainage_km2": 9000.0},
                      {"path": flat([(72, 226), (72, 230)]), "drainage_km2": 800.0}]
    sim.hyd.river_reaches = [{"path": np.asarray(flat([(70, 226), (70, 230)])), "delta_index": 4,
                              "stream_order": 2}]
    sim.hyd.deltas = [{"row": 70, "col": 234, "fan_index": 7, "reach_km": 40.0}]
    names = dict(names, rivers={"R1": "Coastwater"})
    digest = lambda: checkpoint.plate_reach_digest(region, grid, cfg, sim, names, None)  # noqa: E731
    base = digest()
    sim.hyd.deltas[0]["fan_index"] = 6
    sim.hyd.river_reaches[0]["delta_index"] = 3
    # The unnamed course numbered after the named one moves to the end.
    sim.hyd.rivers.insert(1, {"path": flat([(150, 5), (150, 9)]), "drainage_km2": 900.0})
    assert digest() == base
    # What a plate draws still counts: a delta's length, a reach's order.
    sim.hyd.deltas[0]["reach_km"] = 55.0
    assert digest() != base
    sim.hyd.deltas[0]["reach_km"] = 40.0
    sim.hyd.river_reaches[0]["stream_order"] = 3
    assert digest() != base


def test_a_plate_digest_reads_what_the_plate_draws_not_list_numbers_or_far_names():
    """A local rebuild routes the water again over the whole world and
    places the peoples against the saved ones: a road's number in the list
    moves when one fewer is routed near the edit, a reach's flood figures
    move in the fifth figure, and a gulf beside the edit grows. On the
    example world every far plate's digest moved with them and a 3% valley
    redrew 12 of 12 plates; none of them is drawn on a far plate."""
    grid, cfg, region, world, names, _fantasy = _plates_world()
    sim = _reach_world(grid)
    flat = lambda cells: [r * grid.w + c for r, c in cells]  # noqa: E731
    sim.settle.roads = [np.array([[150, 10], [150, 14]]), np.array([[70, 226], [70, 236]])]
    sim.settle.road_class = ["track", "highway"]
    sim.hyd.river_reaches = [{"path": np.asarray(flat([(70, 226), (70, 230)])), "stream_order": 2,
                              "mean_discharge_m3s": 120.0, "peak_discharge_m3s": 410.0,
                              "bankfull_width_m": 61.0}]
    names = dict(names, water_sites=[
        {"row": 70, "col": 238, "name": "Coast Bay", "kind": "bay", "area_km2": 9000.0},
        {"row": 150, "col": 12, "name": "Far Gulf", "kind": "gulf", "area_km2": 2.0e6}])
    digest = lambda n=names: checkpoint.plate_reach_digest(region, grid, cfg, sim, n, None)  # noqa: E731
    base = digest()
    # The far road taken out: the coast's highway is now road 0.
    sim.settle.roads, sim.settle.road_class = sim.settle.roads[1:], sim.settle.road_class[1:]
    sim.hyd.river_reaches[0].update(peak_discharge_m3s=410.0004, bankfull_width_m=61.00002)
    far = [dict(site) for site in names["water_sites"]]
    far[1].update(area_km2=2.1e6, name="Far Sound")
    assert digest(dict(names, water_sites=far)) == base
    # The deserts ranked again elsewhere: no plate letters their order.
    assert digest(dict(names, feature_order={"deserts": [1, 0, 2]})) == base
    # What the plate draws: the bay on it, the highway's class, the reach's flow.
    near = [dict(far[0], name="Coast Sound"), far[1]]
    assert digest(dict(names, water_sites=near)) != base
    sim.settle.road_class = ["road"]
    assert digest() != base
    sim.settle.road_class = ["highway"]
    sim.hyd.river_reaches[0]["mean_discharge_m3s"] = 240.0
    assert digest() != base


def test_a_label_redraw_restamps_the_plates_it_drew(tmp_path, monkeypatch):
    """Refresh atlas labels draws every plate's file again, so the record no
    longer matched them and the next small sculpt redrew the whole atlas. The
    redraw now records each plate with its new files and names, and a plate
    the rename did not reach is kept by the next local rebuild."""
    monkeypatch.setenv("CARTOVOX_DATA_DIR", str(tmp_path / "data"))
    grid, cfg, region, world, names, _fantasy = _plates_world()
    names = dict(names, realms={"C1": "Coastmark"}, cities={"C1": "Ash", "C2": "Cinder"})
    sim = _reach_world(grid)
    folder = tmp_path / "world"
    (folder / "plates").mkdir(parents=True)
    (folder / checkpoint.CACHE_DIR).mkdir()
    (folder / checkpoint.CACHE_DIR / checkpoint.DATA_NAME).write_bytes(b"checkpoint")
    files = ["plates/11-coast.webp"]
    (folder / files[0]).write_bytes(b"coast")
    plan = [1800, 1200, 2]
    reach = checkpoint.plate_reach_record(region, grid, cfg, sim, names, None)
    checkpoint.write_plate_record(str(folder), {"11-coast": ("fp", plan, files, reach)})
    # A town far from the coast renamed, and its labels redrawn.
    renamed = dict(names, cities={"C1": "Ash", "C2": "Ember"})
    (folder / files[0]).write_bytes(b"coast, lettered again")
    assert not checkpoint.kept_plate(str(folder), checkpoint.plate_record(str(folder)), "11-coast",
                                     reach["reach"], plan, files, key="reach")
    assert checkpoint.restamp_plates(
        str(folder), {"11-coast": {"plan": plan, "title": region["title"]}}, renamed) == 1
    record = checkpoint.plate_record(str(folder))
    now = checkpoint.plate_reach_digest(region, grid, cfg, sim, renamed, None)
    assert checkpoint.kept_plate(str(folder), record, "11-coast", now, plan, files, key="reach")
    # The story-only rebuild's fingerprint was read with the old names.
    assert not checkpoint.kept_plate(str(folder), record, "11-coast", "fp", plan, files)
    # The town on the coast renamed: the plate letters it, so it is drawn again.
    near = dict(renamed, cities={"C1": "Cinderford", "C2": "Ember"})
    assert not checkpoint.kept_plate(
        str(folder), record, "11-coast",
        checkpoint.plate_reach_digest(region, grid, cfg, sim, near, None), plan, files, key="reach")
    # A plate drawn to no known plan is dropped from the record.
    checkpoint.restamp_plates(str(folder), {"11-coast": {"plan": None}}, renamed)
    assert checkpoint.plate_record(str(folder)) == {}


def test_a_plate_reads_only_the_story_inside_it():
    grid, cfg, region, world, names, fantasy = _plates_world()
    fingerprint = lambda plate, n, f: checkpoint.plate_fingerprint(plate, grid, n, f)  # noqa: E731
    base = {plate["file"]: fingerprint(plate, names, fantasy) for plate in (region, world)}
    far_names, far = _with_pin(names, fantasy, -40.0, -120.0)
    near_names, near = _with_pin(names, fantasy, 22.0, 55.0)
    # A small story pin far away reaches neither sheet; beside the coast it
    # reaches the coast's sheet, and the world sheet never letters it.
    assert fingerprint(region, far_names, far) == base["11-coast"]
    assert fingerprint(region, near_names, near) != base["11-coast"]
    assert fingerprint(world, near_names, near) == base["00-world"]
    # A large place of power, or one with a magical class, is on the world sheet.
    large_names, large = _with_pin(names, fantasy, -40.0, -120.0, area=900000.0)
    classed_names, classed = _with_pin(names, fantasy, -40.0, -120.0, fantasy_id=5)
    assert fingerprint(world, large_names, large) != base["00-world"]
    assert fingerprint(world, classed_names, classed) != base["00-world"]
    # Every sheet letters the world's names, so a rename reaches all of them.
    renamed = dict(names, cities={"C1": "Cinder"})
    assert all(fingerprint(plate, renamed, fantasy) != base[plate["file"]]
               for plate in (region, world))


def test_a_plate_is_kept_only_while_its_files_are_the_ones_recorded(tmp_path, monkeypatch):
    monkeypatch.setenv("CARTOVOX_DATA_DIR", str(tmp_path / "data"))
    world = tmp_path / "world"
    (world / "plates").mkdir(parents=True)
    (world / "plates" / "11-coast.png").write_bytes(b"coast")
    assert checkpoint.plate_record(str(world)) == {}
    (world / checkpoint.CACHE_DIR).mkdir()
    (world / checkpoint.CACHE_DIR / checkpoint.DATA_NAME).write_bytes(b"checkpoint")
    plan = [3600, 2520, 2]
    checkpoint.write_plate_record(
        str(world), {"11-coast": ("fp", plan, ["plates/11-coast.png"], "reach")})
    record = checkpoint.plate_record(str(world))
    files = ["plates/11-coast.png"]
    assert checkpoint.kept_plate(str(world), record, "11-coast", "fp", plan, files)
    assert not checkpoint.kept_plate(str(world), record, "11-coast", "other", plan, files)
    # A local rebuild compares what the plate shows round its frame instead.
    assert checkpoint.kept_plate(str(world), record, "11-coast", "reach", plan, files,
                                 key="reach")
    assert not checkpoint.kept_plate(str(world), record, "11-coast", "fp", plan, files,
                                     key="reach")
    # Drawn now at another supersampling, it would not come out the same.
    assert not checkpoint.kept_plate(str(world), record, "11-coast", "fp", [3600, 2520, 3], files)
    (world / "plates" / "11-coast.png").write_bytes(b"coast, redrawn by hand")
    assert not checkpoint.kept_plate(str(world), record, "11-coast", "fp", plan, files)
    checkpoint.discard(str(world))
    assert checkpoint.plate_record(str(world)) == {}
    assert not (world / checkpoint.CACHE_DIR).exists()


@pytest.mark.parametrize('ground', [False, True])
def test_opaque_legacy_code_identity_is_refused_before_unpickling(library, monkeypatch, ground):
    """A valid local signature cannot turn old stat identity into byte proof."""
    world = library.place(library.first)
    data_name = checkpoint.TERRAIN_DATA_NAME if ground else checkpoint.DATA_NAME
    signature_name = checkpoint.TERRAIN_SIGNATURE_NAME if ground else checkpoint.SIGNATURE_NAME
    folder = world / checkpoint.CACHE_DIR
    with zipfile.ZipFile(folder / data_name) as archive:
        members = {name: archive.read(name) for name in archive.namelist()}
    meta = json.loads(members['meta.json'])
    meta['components']['code'] = 'source:old-version:opaque-stat-key'
    meta['key'] = checkpoint._key(meta['components'])
    members['meta.json'] = json.dumps(meta).encode()
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as archive:
        for name, payload in members.items():
            archive.writestr(name, payload)
    payload = buffer.getvalue()
    (folder / data_name).write_bytes(payload)
    (folder / signature_name).write_text(checkpoint._sign(checkpoint._secret(False), payload))
    monkeypatch.setattr(checkpoint._Unpickler, 'load',
                        lambda *a: pytest.fail('A legacy opaque identity must not unpickle'))
    ctx = checkpoint._planning_ctx(str(world), {})
    resumed, reason = (checkpoint.resume_terrain(ctx) if ground else checkpoint.resume(ctx))
    # The saved ground names its own code reason, as the rebuild review says it.
    assert resumed is None and reason == (
        checkpoint.GROUND_CODE_REASON if ground else 'CartoVox itself changed')
    (folder / signature_name).write_text('0' * 64)
    resumed, reason = (checkpoint.resume_terrain(ctx) if ground else checkpoint.resume(ctx))
    assert resumed is None and 'not written by this installation' in reason


def test_touch_only_source_reuses_both_checkpoints_real_bytes_refuse_both(
        library, monkeypatch, tmp_path):
    from world import paths, transport_kernel
    from world.override import get_world_overrides
    world = library.place(library.first)
    source = Path(paths.project_root())
    copied = tmp_path / 'copied-code'
    copied.mkdir()
    from world.checkpoint_sources import LOCAL_PACKAGES
    packages = (source / name for name in LOCAL_PACKAGES)
    python_files = [*source.glob('*.py'), *(path for package in packages for path in package.rglob('*.py'))]
    for path in python_files:
        relative = path.relative_to(source)
        target = copied / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)
    native_path = transport_kernel.library_path()
    monkeypatch.setattr(transport_kernel, 'library_path', lambda: native_path)
    monkeypatch.setattr(paths, 'project_root', lambda: copied)
    edits = get_world_overrides(str(world))
    def decisions():
        checkpoint._code_fingerprint.cache_clear()
        return (checkpoint.would_resume(str(world), edits),
                checkpoint.would_resume_terrain(str(world), edits))
    try:
        assert decisions() == ((True, ''), (True, ''))
        for path in copied.rglob('*.py'):
            stat = path.stat()
            os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000))
        assert decisions() == ((True, ''), (True, ''))
        frontend = copied / 'world' / 'offline_web_map.py'
        frontend.write_bytes(frontend.read_bytes().replace(b'Offline', b'Offsite', 1))
        assert decisions() == ((True, ''), (True, ''))
        physical = copied / 'world' / 'climate.py'
        stat = physical.stat()
        data = physical.read_bytes()
        physical.write_bytes(data.replace(b'0.0', b'0.1', 1))
        os.utime(physical, ns=(stat.st_atime_ns, stat.st_mtime_ns))
        assert physical.stat().st_size == stat.st_size
        assert decisions() == ((False, 'CartoVox itself changed'),
                               (False, checkpoint.GROUND_CODE_REASON))
    finally:
        checkpoint._code_fingerprint.cache_clear()


def test_a_checkpoint_archive_is_the_one_zipfile_writes_member_by_member(monkeypatch):
    # The members are compressed on threads beforehand; the archive must be
    # byte for byte what writing them one by one makes.
    import time
    monkeypatch.setattr(time, 'time', lambda: 1_790_000_000.0)
    rng = np.random.default_rng(5)
    stored = {f'arrays/{n:04d}.npy': array for n, array in enumerate((
        rng.normal(size=(180, 360)), np.zeros((90, 180), dtype=np.int16),
        rng.integers(0, 7, size=(300, 200)).astype(np.uint8), np.arange(5.0)))}
    stored.update({f'arrays/{n:04d}.npy': rng.random((40, 40)) for n in range(4, 30)})
    meta = {'schema_version': 1, 'buffers': [{'member': name} for name in stored]}
    state = pickle.dumps({'kept': list(range(5000))})
    expected = io.BytesIO()
    with zipfile.ZipFile(expected, 'w', zipfile.ZIP_DEFLATED,
                         compresslevel=checkpoint.COMPRESS_LEVEL) as archive:
        archive.writestr('meta.json', json.dumps(meta, default=str))
        archive.writestr('state.pickle', state)
        for member, array in stored.items():
            payload = io.BytesIO()
            np.save(payload, array, allow_pickle=False)
            archive.writestr(member, payload.getvalue())
    assert checkpoint._zip_members(meta, state, stored) == expected.getvalue()


def test_terrain_archive_replays_exact_deflate_only_from_matching_members(monkeypatch):
    import time

    monkeypatch.setattr(time, 'time', lambda: 1_790_000_000.0)
    before = {"arrays/old.npy": np.arange(200, dtype=np.float32)}
    old = {"stored_codec": [np.__version__, checkpoint.COMPRESS_LEVEL],
           "stored_digests": {"arrays/old.npy": "same"}}
    previous_bytes = checkpoint._zip_members(old, b"old state", before)
    after = {"arrays/new.npy": before["arrays/old.npy"].copy(),
             "arrays/changed.npy": before["arrays/old.npy"] + 1}
    digests = {"arrays/new.npy": "same", "arrays/changed.npy": "new"}
    seen = []
    compressed = checkpoint._compressed_member

    def remember(archive, name, size):
        seen.append(name)
        return compressed(archive, name, size)

    monkeypatch.setattr(checkpoint, "_compressed_member", remember)
    with zipfile.ZipFile(io.BytesIO(previous_bytes)) as previous:
        replayed = checkpoint._zip_members({}, b"new state", after, previous, digests)
    assert seen == ["arrays/old.npy"]
    assert replayed == checkpoint._zip_members({}, b"new state", after)


def test_the_world_archive_is_indexed_from_the_arrays_it_was_written_from(tmp_path, monkeypatch):
    # The checkpoints take the index of world_data.npz from the arrays in
    # hand; it must be the one reading the archive back gives.
    from world.manifest import atomic_savez_compressed
    monkeypatch.setattr(checkpoint, '_NPZ_INDEX', [None])
    rng = np.random.default_rng(3)
    arrays = {
        'elevation': rng.normal(size=(60, 120)).astype(np.float32),
        'land': rng.random((60, 120)) > 0.5,
        'plate_id': np.asfortranarray(rng.integers(0, 9, (60, 120)).astype(np.int16)),
        'copy': rng.normal(size=(60, 120)).astype(np.float32),
        'tiny': np.arange(5, dtype=np.int16),
        'swapped': rng.normal(size=(40, 40)).astype('>f8'),
    }
    arrays['again'] = arrays['copy'].copy()
    path = str(tmp_path / 'world_data.npz')
    atomic_savez_compressed(path, **arrays)
    remembered = checkpoint._npz_index(path)
    assert remembered == checkpoint._read_npz_index(path)
    assert remembered and 'tiny' not in remembered.values()
    # A file replaced since is read back, not taken from memory.
    other = {'elevation': rng.normal(size=(60, 120)).astype(np.float32)}
    np.savez_compressed(path, **other)
    assert checkpoint._npz_index(path) == checkpoint._read_npz_index(path)


def test_a_held_field_is_tried_against_the_archive_only_where_its_samples_match(tmp_path, monkeypatch):
    # Each held field is cast to each dtype the archive holds at its shape;
    # the few values sampled say which casts can match before a whole field
    # is cast and hashed, and every field the archive holds still matches.
    from world.manifest import atomic_savez_compressed
    monkeypatch.setattr(checkpoint, '_NPZ_INDEX', [None])
    monkeypatch.setattr(checkpoint, '_NPZ_SAMPLES', [None])
    rng = np.random.default_rng(5)
    height = rng.normal(size=(60, 120)).astype(np.float32)
    plates = rng.integers(0, 9, (60, 120)).astype(np.int16)
    land = rng.random((60, 120)) > 0.5
    path = str(tmp_path / 'world_data.npz')
    atomic_savez_compressed(path, elevation=height, plate_id=plates, land=land)
    index = checkpoint._npz_index(path)
    for samples in (checkpoint._npz_samples(path), None):
        if samples is None:
            # Read back from the file, as a later process indexes it.
            monkeypatch.setattr(checkpoint, '_NPZ_INDEX', [None])
            index = checkpoint._npz_index(path)
            samples = checkpoint._npz_samples(path)
        for held in (height.astype(np.float64), plates.astype(np.int64), land):
            matches = [np.dtype(dtype) for (shape, dtype, _digest) in index
                       if checkpoint._sample_key(held, dtype) in samples]
            whole = [np.dtype(dtype) for (shape, dtype, digest) in index
                     if checkpoint._array_digest(held.astype(dtype)) == digest]
            assert whole and set(whole) <= set(matches)
        moved = height.astype(np.float64)
        moved[::7, ::3] += 1.0
        assert checkpoint._sample_key(moved, np.float32) not in samples
    # A file replaced since has no samples in hand: every cast is tried.
    np.savez_compressed(path, elevation=height)
    assert checkpoint._npz_samples(path) is None


def _held(*arrays):
    arrays = list(arrays)
    return checkpoint.Capture(state=b"state", buffers=arrays, digests=checkpoint._digests(arrays),
                              placed_order={}, kept_order={})


@pytest.mark.parametrize("signed", [False, True])
def test_a_checkpoint_packed_ahead_is_the_one_made_when_it_is_saved(tmp_path, monkeypatch, signed):
    # A local rebuild compresses what the archive does not hold before the
    # archive is in its place; the checkpoint must be the same to the byte.
    from world.manifest import StagedArchive
    monkeypatch.setattr(checkpoint, '_NPZ_INDEX', [None])
    monkeypatch.setattr(checkpoint, '_NPZ_SAMPLES', [None])
    rng = np.random.default_rng(6)
    height = rng.normal(size=(60, 120)).astype(np.float32)
    path = tmp_path / 'world_data.npz'
    buffers = (height.astype(np.float64), rng.normal(size=(60, 120)),
               rng.integers(0, 9, (60, 120)), np.arange(4.0))
    staged = StagedArchive(str(path), {"elevation": height}, checked=False)
    held = _held(*buffers)
    checkpoint.pack(held, staged.index, signed=signed)
    assert held.packed is not None and len(held.packed.streams) == 3
    staged.publish()

    ahead = checkpoint._kept_buffers(held, str(tmp_path), signed=signed)
    assert held.packed is None
    later = checkpoint._kept_buffers(_held(*buffers), str(tmp_path), signed=signed)
    assert ahead[0] == later[0]
    assert ahead[0][0]["archive"] == "elevation" and ("digest" in ahead[0][0]) == signed
    stamp = lambda: 1_790_000_000.0  # noqa: E731
    monkeypatch.setattr("time.time", stamp)
    assert (checkpoint._zip_members({}, b"state", ahead[1], streams=ahead[3])
            == checkpoint._zip_members({}, b"state", later[1]))
    assert ahead[2] == dict(zip(later[1], checkpoint._digests(list(later[1].values()))))


def test_a_pack_made_against_another_archive_is_made_again(tmp_path, monkeypatch):
    monkeypatch.setattr(checkpoint, '_NPZ_INDEX', [None])
    monkeypatch.setattr(checkpoint, '_NPZ_SAMPLES', [None])
    height = np.random.default_rng(6).normal(size=(60, 120)).astype(np.float32)
    held = _held(height)
    checkpoint.pack(held, checkpoint.archive_index({"elevation": height}))
    assert held.packed.specs[0]["archive"] == "elevation"
    np.savez_compressed(tmp_path / 'world_data.npz', elevation=height + 1)
    specs, stored, digests, streams = checkpoint._kept_buffers(held, str(tmp_path))
    assert "archive" not in specs[0] and len(stored) == 1 and digests is None and not streams


def test_both_checkpoints_are_written_side_by_side_and_errors_become_reasons(tmp_path, monkeypatch):
    import threading
    ctx = SimpleNamespace(out_dir=str(tmp_path))
    seen = {}
    meeting = [threading.Barrier(2, timeout=10)]

    def save(_ctx, _sim, held, step=None, *, cleared=False):
        seen['simulation'] = (held, cleared)
        meeting[0].wait()
        return None

    def save_terrain(_ctx, _sim, held, *, cleared=False):
        seen['terrain'] = (held, cleared)
        meeting[0].wait()
        raise OSError('disk full')

    monkeypatch.setattr(checkpoint, 'save', save)
    monkeypatch.setattr(checkpoint, 'save_terrain', save_terrain)
    monkeypatch.setenv('CARTOVOX_DATA_DIR', str(tmp_path / 'data'))
    # Each waits for the other, so this returns only if they ran together.
    assert checkpoint.save_both(ctx, None, 'sim', 'ground') == (None, 'OSError: disk full')
    assert seen == {'simulation': ('sim', True), 'terrain': ('ground', True)}
    assert checkpoint.save_both(ctx, None, None, None) == (None, None)
    from world.generation_performance import worker_limit
    meeting[0] = threading.Barrier(1)
    with worker_limit(1):
        # Low memory writes one, then the other, on this thread.
        assert checkpoint.save_both(ctx, None, 'sim', 'ground') == (None, 'OSError: disk full')


def test_archive_members_made_when_read_write_the_same_archive(tmp_path, monkeypatch):
    # A world archive's float32 copies are given as calls, made one at a
    # time as the checks, the writer and the index read them; the file and
    # its index are the ones the arrays themselves give.
    import time
    from world.manifest import atomic_savez_compressed
    monkeypatch.setattr(time, 'time', lambda: 1_790_000_000.0)
    rng = np.random.default_rng(11)
    source = {name: rng.normal(size=(60, 120)) for name in ('elevation', 'canopy', 'copy')}
    plain = {name: value.astype(np.float32) for name, value in source.items()}
    plain['land'] = source['elevation'] > 0
    made = {name: (lambda value=value: value.astype(np.float32)) for name, value in source.items()}
    made['land'] = plain['land']
    monkeypatch.setattr(checkpoint, '_NPZ_INDEX', [None])
    first, second = tmp_path / 'a' / 'world_data.npz', tmp_path / 'b' / 'world_data.npz'
    atomic_savez_compressed(str(first), **plain)
    plain_index = checkpoint._npz_index(str(first))
    atomic_savez_compressed(str(second), **made)
    made_index = checkpoint._npz_index(str(second))
    assert first.read_bytes() == second.read_bytes()
    assert made_index == plain_index == checkpoint._read_npz_index(str(second))


def _late_edit(world, kind):
    """Real targets from the published world, in the same units Sculpt submits."""
    from world import lake_suggestions
    from world.sphere import Grid

    if kind == "lake":
        basin = lake_suggestions.survey(str(world))["basins"][0]["id"]
        return lake_suggestions.survey(str(world), basin=basin)["operation"]
    summary = json.loads((world / "world_summary.json").read_text())
    seat = summary["towns"][0] if kind == "move" else summary["cradles"][1]
    site = dict(lat=seat["lat"], lon=seat["lon"])
    if kind == "realm":
        return dict(site, domain="settlement", feature_type="realm", action="remove",
                    feature_id="settlement:realm:1:0-0", seat_lat=seat["lat"], seat_lon=seat["lon"], realm_id=1)
    with np.load(world / "world_data.npz") as data:
        land, rivers = data["land"], data["is_river"]
    h, w = land.shape
    grid = Grid(w, h, 6371, drawing=True)
    if kind == "move":
        for group in ("cradles", "secondary_centres", "towns"):
            for occupied in summary[group]:
                land[occupied["row"], occupied["col"]] = False
        y, x = np.where(land)
        i = np.argmin((y - seat["row"]) ** 2 + (x - seat["col"]) ** 2)
        return dict(site, domain="civilization", feature_type="settlement", action="move",
                    feature_id="civilization:settlement:t1", feature_role="t1",
                    target_lat=float(grid.lat_deg[y[i]]), target_lon=float(grid.lon_deg[x[i]]))
    cells = np.flatnonzero(rivers & land)
    if kind == "remove_branch":
        from world.river_branches import read
        with np.load(world / "world_data.npz") as data:
            receiver, flow = data["channel_receiver"], data["discharge_mean_m3s"]
        cell = next(c for c in cells if "cells" in read(rivers, receiver, flow, c))
    else:
        cell = cells[len(cells) // 2]
    y, x = divmod(cell, w)
    lat, lon = float(grid.lat_deg[y]), float(grid.lon_deg[x])
    return dict(domain="hydrology", feature_type="river", action=kind, lat=lat, lon=lon,
                **({"points": [[lon, lat], [lon + 8, lat + 2]]} if kind == "draw" else {}))


@pytest.mark.parametrize("kind,previous", [("draw", "glaciation"), ("move", "fantasy"),
                                           ("remove_branch", "glaciation"), ("lake", "glaciation"),
                                           ("realm", "resources")])
def test_late_edit_reuses_its_prefix_and_matches_every_field(library, kind, previous):
    op = _late_edit(library.first, kind)
    edits = {"feature_removals": [op]}
    fast, log = library.rebuild(library.first, edits, kind + "-fast")
    expected = "starts at the peoples" if previous == "resources" else f"rebuild resumes after {previous}"
    assert expected in log and "did not hold" not in log, log
    full, _ = library.rebuild(library.first, edits, kind + "-full", keep=False)
    assert _differences(full, fast) == []
    report = json.loads((fast / "world_summary.json").read_text())["feature_edits"]
    assert any(row["status"] == "applied" for row in report[op["domain"]]), report


def test_a_missing_ice_attribute_refuses_the_point_and_restarts_from_climate(library, monkeypatch):
    from world import stage_points
    from world.generation_policy import story_config
    from world.override import _merge_overrides, get_world_overrides
    from world.sphere import Grid

    world = str(library.place(library.first))
    edits = {"feature_removals": [_late_edit(library.first, "draw")]}
    ctx = checkpoint._planning_ctx(world, _merge_overrides(get_world_overrides(world), edits))
    ctx.grid = Grid(ctx.cfg.width, ctx.cfg.height, ctx.cfg.radius_km)
    ctx.story_cfg = story_config(ctx.cfg)
    saved = stage_points._index(ctx)
    assert set(saved) | {"resources", "settle"} == set(checkpoint.STAGES)
    assert stage_points.resume(ctx)[0] == "glacial"
    load = stage_points._Reader.load

    def drop_ice(reader):
        point = load(reader)
        if hasattr(point, "glacial"):
            del point.glacial.elevation
        return point

    monkeypatch.setattr(stage_points._Reader, "load", drop_ice)
    with pytest.raises(checkpoint.CheckpointMiss):
        stage_points._load(ctx, saved["glacial"])
    assert stage_points.resume(ctx)[0] == "clim"
    # Damage shared by several points can only lead to earlier work.
    folder = stage_points._folder(ctx)
    (folder / saved["clim"]["parts"][0][0]).write_bytes(b"broken")
    assert stage_points.resume(ctx)[0] == "tec"
    (folder / stage_points.INDEX).write_bytes(b"unsigned\n{}")
    assert stage_points.resume(ctx) == (None, None)


def test_undoing_a_river_reuses_the_same_ice_but_not_the_edited_water(library):
    from world.override import get_world_overrides

    original = get_world_overrides(str(library.first))
    edited, _ = library.rebuild(library.first, {"feature_removals": [_late_edit(library.first, "draw")]},
                                "before-undo")
    fast, log = library.rebuild(edited, original, "undo-fast", merge=False)
    assert "rebuild resumes after glaciation" in log and "did not hold" not in log
    full, _ = library.rebuild(edited, original, "undo-full", merge=False, keep=False)
    assert _differences(full, fast) == []
    assert not json.loads((fast / "world_summary.json").read_text())["feature_edits"]["hydrology"]


def test_first_move_after_generation_reports_reusing_the_seam(library):
    """The first generation chose the seam. Even the very first edit reuses it."""
    from generate import build_world
    from world.config import CONFIG

    world = library.root / "fresh"
    build_world(replace(CONFIG, seed=7, width=180, height=90, out_dir=str(world),
                        moisture_iterations=20, current_iterations=40, erosion_passes=1,
                        n_cradles=4, n_secondary=6, n_towns=40), atlas_enabled=False)
    edits = {"feature_removals": [_late_edit(world, "move")]}
    fast, log = library.rebuild(world, edits, "fresh-fast")
    assert "rebuild resumes after fantasy" in log and "did not hold" not in log
    full, _ = library.rebuild(world, edits, "fresh-full", keep=False)
    assert json.loads((fast / "world_summary.json").read_text())["frame"]["reused"]
    assert _differences(full, fast) == []


@pytest.mark.parametrize("stage", ["tec", "clim", "hyd", "surface"])
def test_reduced_intermediate_fields_can_finish_the_world(library, stage):
    """Even the less common fallback points must carry the next solver's inputs."""
    from world import stage_points

    edits = {"feature_removals": [_late_edit(library.first, "draw" if stage in ("tec", "clim") else "realm")]}
    source = library.root / ("through-" + stage)
    shutil.copytree(library.first, source)
    ctx = SimpleNamespace(out_dir=str(source))
    records = stage_points._index(ctx)
    # Remove the publication point and the later intermediate states.
    (source / checkpoint.CACHE_DIR / checkpoint.TERRAIN_DATA_NAME).unlink()
    for later in stage_points.POINTS[stage_points.POINTS.index(stage) + 1:]:
        (stage_points._folder(ctx) / records[later]["parts"][0][0]).unlink(missing_ok=True)
    fast, log = library.rebuild(source, edits, stage + "-fast")
    assert f"rebuild resumes after {stage_points.STAGE_NAMES[stage]}" in log and "did not hold" not in log, log
    full, _ = library.rebuild(source, edits, stage + "-full", keep=False)
    assert _differences(full, fast) == []


def test_an_upgraded_world_accepts_a_drawn_road_and_calibrated_markets(library):
    from world.lore_override import save_lore_overrides
    from world.sphere import Grid

    old = library.root / "old-edition"
    shutil.copytree(library.built, old)
    config = json.loads((old / "world_config.json").read_text())
    config.update(config_schema_version=45, made_with={
        "app_version": "0.9.17", "release": "Delta V16", "generator_epoch": 174})
    (old / "world_config.json").write_text(json.dumps(config))
    upgraded, _ = library.rebuild(old, {}, "upgraded", keep=False)

    # Trace a known connected path. The author drew the line and named
    # its first town, leaving the label of the road itself to the map.
    source = json.loads((upgraded / "transport_source.json").read_text())
    routes = source["settlement"]
    grid = Grid(**source["grid"])
    ends = routes["road_ends"][0]
    points = [[float(grid.lon_deg[c]), float(grid.lat_deg[r])] for r, c in routes["roads"][0]]
    road = dict(domain="settlement", feature_type="road", action="draw", ends=ends,
                points=points, lon=points[0][0], lat=points[0][1])
    save_lore_overrides(str(upgraded), {
        "renames": {"cities": {ends[0]: "Ash Bay"}},
        "markets": {"currency": {"name": "crowns", "per_index": 2},
                    "edits": {"market_C1": {"notes": "By boat", "added": ["gold"]}}},
    })
    after, _ = library.rebuild(upgraded, {"feature_removals": [road]}, "added-road")
    lore = json.loads((after / "world_lore.json").read_text())
    drawn, = [r for r in lore["trade"]["routes"] if r["evidence"]["edit_id"]]
    assert drawn["name"] == f"Ash Bay–{drawn['destination']} road"
    assert drawn["field_status"]["name"] == "generated"
    market = next(m for m in lore["markets"] if m["id"] == "market_C1")
    assert market["notes"] == "By boat" and market["field_status"]["notes"] == "author"
    assert market["prices"]["gold"]["suggested_currency"]["name"] == "crowns"
