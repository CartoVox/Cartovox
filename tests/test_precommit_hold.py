"""A rebuild that stops before it commits leaves the world as it was."""

from __future__ import annotations

import json

import pytest

from world import override
from world.jobs import GenerationCancelled
from world.precommit_hold import PreCommitHold


def _world(tmp_path):
    (tmp_path / "world_names.generated.json").write_text('{"world": "Old"}')
    (tmp_path / "simulation_health.json").write_text('{"ok": true}')
    (tmp_path / "lore_overrides.json").write_text('{"notes": {}}')
    (tmp_path / "name_choices.json").write_text('{"entities": {}}')
    (tmp_path / "world_data.npz").write_bytes(b"archive")
    return tmp_path


def test_what_the_rebuild_wrote_is_put_back_and_what_it_added_removed(tmp_path):
    world = _world(tmp_path)
    hold = PreCommitHold(str(world))
    (world / "world_names.generated.json").write_text('{"world": "New"}')
    (world / "atlas_source.json").write_text("{}")
    (world / "world_data.npz").write_bytes(b"not held: written only after the commit")
    assert hold.restore() == ["atlas_source.json", "world_names.generated.json"]
    assert json.loads((world / "world_names.generated.json").read_text()) == {"world": "Old"}
    assert not (world / "atlas_source.json").exists()
    assert (world / "simulation_health.json").read_text() == '{"ok": true}'
    assert hold.copy_dir is None


def test_an_edit_the_author_made_meanwhile_is_kept(tmp_path):
    world = _world(tmp_path)
    hold = PreCommitHold(str(world))
    (world / "lore_overrides.json").write_text('{"notes": {"a": "written during the rebuild"}}')
    (world / "name_choices.json").write_text('{"entities": {"cities:t1": {"selected": "Mine"}}}')
    assert hold.restore() == []
    assert "written during the rebuild" in (world / "lore_overrides.json").read_text()
    assert "Mine" in (world / "name_choices.json").read_text()


def test_name_locks_the_rebuild_wrote_go_back_unless_the_author_has_since_changed_them(tmp_path):
    world = _world(tmp_path)
    hold = PreCommitHold(str(world))
    (world / "name_choices.json").write_text('{"entities": {"realms:C1": {"selected": "Brief"}}}')
    hold.wrote("name_choices.json")
    assert hold.restore() == ["name_choices.json"]
    assert (world / "name_choices.json").read_text() == '{"entities": {}}'

    hold = PreCommitHold(str(world))
    (world / "name_choices.json").write_text('{"entities": {"realms:C1": {"selected": "Brief"}}}')
    hold.wrote("name_choices.json")
    (world / "name_choices.json").write_text('{"entities": {"cities:t1": {"selected": "Mine"}}}')
    assert hold.restore() == []
    assert "Mine" in (world / "name_choices.json").read_text()


@pytest.mark.parametrize("commit_first", [False, True])
def test_resimulation_puts_files_back_only_when_it_stops_before_committing(tmp_path, monkeypatch, commit_first):
    world = _world(tmp_path)

    def fake(world_id, seed, preset, overrides_data, *, commit_callback, precommit_hold, **_):
        (world / "world_names.generated.json").write_text('{"world": "New"}')
        if commit_first:
            commit_callback()
        raise GenerationCancelled("stopped")

    monkeypatch.setattr(override, "_resimulate_with_overrides", fake)
    with pytest.raises(GenerationCancelled):
        override.resimulate_with_overrides("w", 1, None, {}, output_dir=str(world))
    name = json.loads((world / "world_names.generated.json").read_text())["world"]
    assert name == ("New" if commit_first else "Old")


def test_a_failed_commit_callback_still_restores_the_prewrite_inputs(tmp_path, monkeypatch):
    world = _world(tmp_path)

    def fake(*_args, commit_callback, **_kwargs):
        (world / "world_names.generated.json").write_text('{"world": "New"}')
        (world / "atlas_source.json").write_text("{}")
        commit_callback()
        pytest.fail("A failed recovery-copy publication must stop before writing")

    def cannot_publish():
        raise OSError("Recovery copy could not be published")

    monkeypatch.setattr(override, "_resimulate_with_overrides", fake)
    with pytest.raises(OSError, match="Recovery copy"):
        override.resimulate_with_overrides("w", 1, None, {},
            output_dir=str(world), commit_callback=cannot_publish)
    assert json.loads((world / "world_names.generated.json").read_text()) == {"world": "Old"}
    assert not (world / "atlas_source.json").exists()
    assert (world / "world_data.npz").read_bytes() == b"archive"


@pytest.mark.parametrize("before", ["completed", "incomplete"])
@pytest.mark.parametrize("commit_first", [False, True])
def test_direct_rebuild_owns_and_restores_readiness(tmp_path, monkeypatch, before, commit_first):
    from world.manifest import ensure_manifest, load_manifest
    world = _world(tmp_path)
    ensure_manifest(str(world), world_id="w", seed=1, project_status=before)

    def fake(*_args, commit_callback, **_kwargs):
        assert load_manifest(str(world))["project_status"] == "editing"
        if commit_first:
            commit_callback()
        raise RuntimeError("stopped")

    monkeypatch.setattr(override, "_resimulate_with_overrides", fake)
    with pytest.raises(RuntimeError, match="stopped"):
        override.resimulate_with_overrides("w", 1, None, {}, output_dir=str(world))
    assert load_manifest(str(world))["project_status"] == ("incomplete" if commit_first else before)
