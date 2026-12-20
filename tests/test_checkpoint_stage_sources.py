import os
from pathlib import Path

import pytest

from world import checkpoint_sources, gpu_acceleration, paths, stage_checkpoint
from world.checkpoint_sources import identity


def _tree(root):
    world = root / "world"
    world.mkdir()
    files = {
        "__init__.py": "",
        "override.py": """from .ground import solve
from .people import settle
from .ui import show

def _simulate_terrain():
    return solve()

def _hold_terrain():
    pass

def _simulate_world():
    return settle(_simulate_terrain())

def publish():
    return show()
""",
        "ground.py": "from . import helpers\n\ndef solve():\n    return helpers.depth()\n",
        "helpers.py": "def depth():\n    return 4\n",
        "people.py": "def settle(land):\n    return land + 1\n",
        "ui.py": "def show():\n    return 'first'\n",
        "stage_checkpoint.py": "\n".join(f"def {name}(): pass" for name in (
            "terrain_inputs", "capture_terrain", "_resume_terrain", "head_inputs", "capture", "_resume")),
    }
    for name, body in files.items():
        (world / name).write_text(body)
    return world


def _both(root):
    return tuple(identity(root, stage) for stage in ("terrain", "simulation"))


def test_stage_closure_tracks_direct_transitive_and_unrelated_code(tmp_path):
    world = _tree(tmp_path)
    prior = _both(tmp_path)
    (world / "ui.py").write_text("def show():\n    return 'new label'\n")
    (world / "override.py").write_text((world / "override.py").read_text().replace("return show()", "return 'other export'"))
    assert _both(tmp_path) == prior

    (world / "people.py").write_text("def settle(land):\n    return land + 7\n")
    people = _both(tmp_path)
    assert people[0] == prior[0] and people[1] != prior[1]

    (world / "ground.py").write_text("from . import helpers\n\ndef solve():\n    return 2 * helpers.depth()\n")
    ground = _both(tmp_path)
    assert all(before != after for before, after in zip(people, ground))
    helper = world / "helpers.py"
    stat = helper.stat()
    helper.write_text("def depth():\n    return 8\n")
    os.utime(helper, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    assert stat.st_size == helper.stat().st_size
    assert all(before != after for before, after in zip(ground, _both(tmp_path)))


def test_opaque_dependency_falls_back_to_whole_snapshot(tmp_path, monkeypatch):
    world = _tree(tmp_path)
    monkeypatch.setenv("CARTOVOX_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(paths, "project_root", lambda: tmp_path)
    monkeypatch.setattr(stage_checkpoint.sys, "frozen", False, raising=False)
    monkeypatch.setattr(gpu_acceleration, "choice", lambda: "cpu")
    monkeypatch.setattr(stage_checkpoint, "_native_execution_identity", lambda: (True, "kernel", False, "none"))
    checkpoint = stage_checkpoint._code_fingerprint
    checkpoint.cache_clear()
    try:
        assert checkpoint("terrain").startswith("stage-source-v1:terrain:")
        (world / "ground.py").write_text('def solve():\n    return __import__("world.helpers").depth()\n')
        checkpoint.cache_clear()
        before = checkpoint("terrain")
        assert before.startswith("stage-source-full-v1:terrain:")
        (world / "helpers.py").write_text("def depth():\n    return 9\n")
        checkpoint.cache_clear()
        assert checkpoint("terrain") != before
    finally:
        checkpoint.cache_clear()


def test_restarted_process_snapshot_is_exact_and_signed(tmp_path, monkeypatch):
    world = _tree(tmp_path)
    data = tmp_path / "data"
    monkeypatch.setenv("CARTOVOX_DATA_DIR", str(data))
    monkeypatch.setattr(paths, "project_root", lambda: tmp_path)
    stage_checkpoint._clear_code_identity()
    try:
        original = stage_checkpoint._process_stage_identity("terrain")
        cached = data / "stage-cache.key.source-v1-terrain"
        assert cached.is_file()

        get_identity = checkpoint_sources.identity
        reads = []

        def record(root, stage):
            reads.append(stage)
            return get_identity(root, stage)

        monkeypatch.setattr(checkpoint_sources, "identity", record)
        stage_checkpoint._clear_code_identity()
        assert stage_checkpoint._process_stage_identity("terrain") == original
        assert reads == []

        cached.write_bytes(b"0" * 64 + b"\n" + cached.read_bytes().split(b"\n")[1])
        stage_checkpoint._clear_code_identity()
        assert stage_checkpoint._process_stage_identity("terrain") == original
        assert reads == ["terrain"]

        helper = world / "helpers.py"
        stat = helper.stat()
        helper.write_text(helper.read_text().replace("return 4", "return 9"))
        os.utime(helper, ns=(stat.st_atime_ns, stat.st_mtime_ns))
        stage_checkpoint._clear_code_identity()
        assert stage_checkpoint._process_stage_identity("terrain") != original
        assert reads == ["terrain", "terrain"]
    finally:
        stage_checkpoint._clear_code_identity()


def test_build_venv_links_do_not_disable_importable_stage_sources(tmp_path, monkeypatch):
    _tree(tmp_path)
    # A regular development checkout can have symlinked virtualenv
    # libraries under desktop/.build. The AST resolver cannot import it.
    generated = tmp_path / "desktop" / ".build"
    generated.mkdir(parents=True)
    external = tmp_path / "runtime-library"
    external.mkdir()
    try:
        (generated / "lib64").symlink_to(external, target_is_directory=True)
    except OSError:
        pytest.skip("Directory symlinks unavailable")
    monkeypatch.setenv("CARTOVOX_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(paths, "project_root", lambda: tmp_path)
    checkpoint = stage_checkpoint._code_fingerprint
    checkpoint.cache_clear()
    try:
        assert stage_checkpoint._process_stage_identity("terrain").startswith("stage-source-v1:terrain:")
        # An importable symlink is still opaque. It must not get a narrowed key.
        (tmp_path / "desktop" / "linked").symlink_to(external, target_is_directory=True)
        checkpoint.cache_clear()
        assert stage_checkpoint._process_stage_identity("terrain") == "unavailable-bytes-v2"
    finally:
        checkpoint.cache_clear()


def test_solver_changes_retire_only_their_suffix(tmp_path, monkeypatch):
    """Edit actual reached source bytes, keeping the path, mtime and size."""
    from types import SimpleNamespace
    from world import build_stamp, stage_points as points

    world = _tree(tmp_path)
    (world / "override.py").write_text("""from .tectonics import make
from .hydrology import route
from .settlement import roads
from .fantasy import magic
from .map_tiles import _drawn_parts
from .build_stamp import GENERATOR_EPOCH

def _simulate_terrain():
    return _drawn_parts(route(make() + GENERATOR_EPOCH))

def _simulate_world():
    return roads(magic(_simulate_terrain()))
""")
    monkeypatch.setattr(build_stamp, "GENERATOR_EPOCH", 242)
    (world / "build_stamp.py").write_text("GENERATOR_EPOCH = 242\n")
    for module, fn in [("map_tiles", "_drawn_parts"), ("tectonics", "make"), ("hydrology", "route"),
                       ("settlement", "roads"), ("fantasy", "magic")]:
        (world / (module + ".py")).write_text(f"def {fn}(x=0):\n    return x + 1\n")
    monkeypatch.setattr(paths, "project_root", lambda: tmp_path)
    monkeypatch.setattr(gpu_acceleration, "choice", lambda: "cpu")
    monkeypatch.setenv("CARTOVOX_DATA_DIR", str(tmp_path / "data"))
    ctx = SimpleNamespace(cfg=SimpleNamespace(terrain_heightmap_path=""), overrides_data={})

    def keys():
        stage_checkpoint._clear_code_identity()
        ground = stage_checkpoint._ground_code_fingerprint()
        simulation = stage_checkpoint._grid_code_fingerprint(None, "simulation")
        keys = {"resources": ground, "settle": simulation}
        for stage in points.POINTS:
            code = simulation if stage in ("civ", "fant") else ground
            keys[stage] = points._key(ctx, stage, {"code": code})
        return keys

    try:
        before = keys()
        for module, first in (("settlement", "settle"), ("fantasy", "fant"),
                              ("hydrology", "hyd"), ("map_tiles", "hyd"),
                              ("build_stamp", "hyd"), ("tectonics", "tec")):
            path = world / (module + ".py")
            stamp = path.stat()
            if module == "build_stamp":
                monkeypatch.setattr(build_stamp, "GENERATOR_EPOCH", 243)
                path.write_bytes(path.read_bytes().replace(b"242", b"243"))
            else:
                path.write_bytes(path.read_bytes().replace(b"+ 1", b"+ 2"))
            os.utime(path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
            after = keys()
            stages = stage_checkpoint.STAGES
            assert [s for s in stages if after[s] != before[s]] == list(stages[stages.index(first):])
            before = after
    finally:
        stage_checkpoint._clear_code_identity()


def test_build_task_keeps_both_stage_identities_cacheable(tmp_path):
    # The checkpoint scanner reaches the job runner transitively. A dynamic
    # dispatch here forces every fresh build to rescan the whole checkout.
    from world import build_process
    world = _tree(tmp_path)
    (world / "build_process.py").write_bytes(Path(build_process.__file__).read_bytes())
    (world / "custom_biomes.py").write_text("def current(): pass\n")
    (world / "ground.py").write_text(
        "from .build_process import BuildTask\n\ndef solve():\n    return BuildTask\n")
    assert all(_both(tmp_path))
