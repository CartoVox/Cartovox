"""An update keeps a world's saved ground when it did not change how ground is made.

An installed build binds the saved ground (world/stage_checkpoint.py
``terrain.ckpt``) to the ground's generator epoch, not to its executable's
bytes, which every update changes; a source checkout keeps the byte identity.
"""
import dataclasses
import json
from types import SimpleNamespace

import pytest

from world import build_stamp, gpu_acceleration, paths, stage_checkpoint as checkpoint


@pytest.fixture
def installed(tmp_path, monkeypatch):
    """An installed build whose executable can be replaced by an update."""
    root = tmp_path / "source"
    (root / "world").mkdir(parents=True)
    (root / "world" / "physics.py").write_text("VALUE = 1\n")
    executable = tmp_path / "CartoVox"
    executable.write_bytes(b"release-one")
    native = [True, "kernel-one", True, "allocator-one"]
    monkeypatch.setattr(paths, "project_root", lambda: root)
    monkeypatch.setattr(checkpoint.sys, "frozen", True, raising=False)
    monkeypatch.setattr(checkpoint.sys, "executable", str(executable))
    monkeypatch.setattr(gpu_acceleration, "choice", lambda: "cpu")
    monkeypatch.setattr(checkpoint, "_native_execution_identity", lambda: tuple(native))
    checkpoint._code_fingerprint.cache_clear()
    yield SimpleNamespace(executable=executable, native=native)
    checkpoint._code_fingerprint.cache_clear()


def fresh_ground_identity():
    # A new application process: the update's executable and native files.
    checkpoint._code_fingerprint.cache_clear()
    return checkpoint._ground_code_fingerprint()


def test_an_update_that_leaves_the_ground_alone_keeps_the_saved_ground(installed):
    before = fresh_ground_identity()
    installed.executable.write_bytes(b"release-two, other names and maps")
    installed.native[1], installed.native[3] = "kernel-relinked", "allocator-relinked"
    assert fresh_ground_identity() == before
    assert before.startswith(f"ground-epoch-v1:{build_stamp.ground_epoch()}:")


def test_an_update_that_changes_the_ground_refuses_it(installed, monkeypatch):
    before = fresh_ground_identity()
    epoch = build_stamp.GENERATOR_EPOCH + 1
    monkeypatch.setattr(build_stamp, "GENERATOR_EPOCH", epoch)
    assert fresh_ground_identity() != before
    # Listed as one that left the ground alone, the same epoch keeps it.
    monkeypatch.setattr(build_stamp, "GROUND_KEEPING_EPOCHS",
                        build_stamp.GROUND_KEEPING_EPOCHS | {epoch})
    assert fresh_ground_identity() == before


def test_the_runtime_and_the_processor_still_qualify_the_ground(installed, monkeypatch):
    before = fresh_ground_identity()
    installed.native[0] = False
    assert fresh_ground_identity() != before
    installed.native[0] = True
    monkeypatch.setattr(gpu_acceleration, "choice", lambda: "metal")
    metal = fresh_ground_identity()
    assert metal != before and ":processor-v1:metal:" in metal
    assert fresh_ground_identity() == metal
    monkeypatch.setattr(gpu_acceleration, "choice", lambda: "cpu")
    assert checkpoint._ground_code_fingerprint(SimpleNamespace(gpu_backend="metal")) == metal
    assert fresh_ground_identity() == before


def test_an_update_keeps_the_story_keys_of_an_installed_build(installed, monkeypatch):
    monkeypatch.setattr(build_stamp, "release_line", lambda version=None: "1.3")
    checkpoint._code_fingerprint.cache_clear()
    story = checkpoint._grid_code_fingerprint(None, "simulation")
    assert story.startswith("story-epoch-v1:") and story == checkpoint._code_fingerprint()
    installed.executable.write_bytes(b"release-two, a patch")
    installed.native[1], installed.native[3] = "kernel-relinked", "allocator-relinked"
    checkpoint._code_fingerprint.cache_clear()
    assert checkpoint._grid_code_fingerprint(None, "simulation") == story


def test_a_source_checkout_keeps_the_byte_identity(installed, monkeypatch):
    monkeypatch.setattr(checkpoint.sys, "frozen", False)
    checkpoint._code_fingerprint.cache_clear()
    ground = checkpoint._ground_code_fingerprint()
    assert ground == checkpoint._grid_code_fingerprint(stage="terrain")
    assert ground.startswith("stage-source-full-v1:terrain:")
    # The incomplete checkout conservatively hashes every source byte.
    _, _, fallback = ground.split(":", 2)
    assert fallback == checkpoint._grid_code_fingerprint().split(":", 1)[1]


def test_the_ground_epoch_skips_the_epochs_that_kept_the_ground():
    keeping = build_stamp.GROUND_KEEPING_EPOCHS
    epoch = build_stamp.ground_epoch()
    assert epoch not in keeping and epoch <= build_stamp.GENERATOR_EPOCH
    assert all(since in keeping for since in range(epoch + 1, build_stamp.GENERATOR_EPOCH + 1))
    assert keeping <= {since for since, _release, _text in build_stamp.GENERATOR_CHANGES}


@dataclasses.dataclass
class _Settings:
    seed: int = 1
    sea_level: float = 0.5
    new_knob: float = 2.0


def test_a_setting_added_since_counts_only_when_moved_off_its_default():
    saved = checkpoint._terrain_config_digest(_Settings(), ["seed", "sea_level"])
    old_build = checkpoint._digest_bytes(checkpoint._canonical(
        {"seed": 1, "sea_level": 0.5}).encode())
    assert saved == old_build
    assert checkpoint._terrain_config_digest(_Settings(new_knob=3.0), ["seed", "sea_level"]) != old_build
    # A setting the saved build knew and this one lacks is a change.
    with_gone = checkpoint._digest_bytes(checkpoint._canonical(
        {"seed": 1, "sea_level": 0.5, "gone": 4}).encode())
    assert checkpoint._terrain_config_digest(_Settings(), ["seed", "sea_level", "gone"]) != with_gone
    assert checkpoint._terrain_config_digest(_Settings(), None) != old_build


def test_ground_made_by_another_version_is_said_once_with_what_happens(tmp_path, monkeypatch):
    from world import edit_influence
    from world.ui_text import Text
    monkeypatch.setattr(checkpoint, "would_resume_terrain",
                        lambda *_args, **_kwargs: (False, checkpoint.GROUND_CODE_REASON))
    reason = edit_influence.saved_ground_reason(str(tmp_path), {})
    assert isinstance(reason, Text)
    assert "solves the whole world once" in reason and "cannot be read back" not in reason
    monkeypatch.setattr(checkpoint, "would_resume_terrain",
                        lambda *_args, **_kwargs: (False, "there is no saved ground"))
    assert edit_influence.saved_ground_reason(str(tmp_path), {}) == \
        "the saved ground cannot be read back: there is no saved ground"


def test_a_changed_build_is_the_only_reason_given(tmp_path, monkeypatch):
    components = {"code": "a", "config": "b", "seed": 1}
    meta = {"schema_version": checkpoint.SCHEMA_VERSION, "key": "old",
            "components": {"code": "z", "config": "y", "seed": 1}}

    class Archive:
        def read(self, _name):
            return json.dumps(meta).encode()

        def close(self):
            pass

    monkeypatch.setattr(checkpoint, "_read", lambda *_args: (Archive(), ""))
    monkeypatch.setattr(checkpoint, "terrain_inputs", lambda *_args, **_kwargs: components)
    _archive, _meta, reason = checkpoint._open_terrain(SimpleNamespace(out_dir=str(tmp_path)))
    assert reason == checkpoint.GROUND_CODE_REASON


def test_a_local_rebuild_keeps_an_older_generators_stamp(tmp_path):
    from world.override import _kept_stamp
    old = {"app_version": "0.9.16", "release": "Delta V15", "generator_epoch": 119}
    (tmp_path / "world_config.json").write_text(json.dumps({"seed": 1, "made_with": old}))
    local = SimpleNamespace(out_dir=str(tmp_path), local_influence=object())
    assert _kept_stamp(local) == old
    assert _kept_stamp(SimpleNamespace(out_dir=str(tmp_path), local_influence=None)) is None
    current = dict(old, generator_epoch=build_stamp.GENERATOR_EPOCH)
    (tmp_path / "world_config.json").write_text(json.dumps({"seed": 1, "made_with": current}))
    assert _kept_stamp(local) is None


def test_only_ground_from_another_build_turns_a_missing_attribute_into_a_whole_rebuild():
    from world.override import _ground_fell_short
    assert _ground_fell_short(AttributeError("x"), SimpleNamespace(other_build=True))
    assert not _ground_fell_short(AttributeError("x"), SimpleNamespace(other_build=False))
    assert not _ground_fell_short(AttributeError("x"), None)
    assert _ground_fell_short(checkpoint.CheckpointMiss("Climate.x"), None)


@pytest.mark.parametrize("source", [False, True])
def test_river_epoch_keeps_the_ice_but_retires_water(installed, monkeypatch, source):
    from world import stage_points

    def keys():
        code = ("stage-source-v1:terrain:1.3:" + "a" * (6 * 64) + ":runtime-v1:cpu"
                if source else fresh_ground_identity())
        return {s: stage_points._prefix_code(code, s) for s in ("tec", "clim", "glacial", "hyd", "surface")}

    river = 243
    monkeypatch.setattr(build_stamp, "GENERATOR_EPOCH", river - 1)
    old = keys()
    monkeypatch.setattr(build_stamp, "GENERATOR_EPOCH", river)
    new = keys()
    assert [s for s in new if new[s] == old[s]] == ["tec", "clim", "glacial"]
    monkeypatch.setattr(build_stamp, "GENERATOR_EPOCH", river + 1)
    monkeypatch.delitem(stage_points.FIRST_CHANGED_STAGE, river + 1, raising=False)
    monkeypatch.setattr(build_stamp, "GROUND_KEEPING_EPOCHS", build_stamp.GROUND_KEEPING_EPOCHS - {river + 1})
    assert all(value != new[s] for s, value in keys().items())
