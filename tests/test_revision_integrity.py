"""Revisions are whole or absent, and a restore is whole or refused."""
import json
import os

import pytest

from world import manifest as mf


def _world(tmp_path):
    world = tmp_path / "world"
    world.mkdir()
    (world / "world_config.json").write_text('{"seed": 1}', encoding="utf-8")
    (world / "overrides.json").write_text('{"elevation_nudges": []}', encoding="utf-8")
    (world / "world_summary.json").write_text('{"names": {}}', encoding="utf-8")
    return world


def test_a_revision_folder_the_manifest_never_recorded_does_not_wedge_the_next(tmp_path):
    world = _world(tmp_path)
    first = mf.record_revision(str(world), kind="generation")
    # A crash after the snapshot was published but before the manifest named
    # it leaves r0002 on disk. Every later revision used to fail on that name.
    orphan = world / "revisions" / "r0002"
    orphan.mkdir()
    (orphan / "overrides.json").write_text("{}", encoding="utf-8")
    second = mf.record_revision(str(world), kind="sculpt")
    assert (first["id"], second["id"]) == ("r0001", "r0003")
    assert orphan.exists(), "the orphan is left as evidence, not removed"
    assert mf.load_manifest(str(world))["active_revision"] == "r0003"


def test_a_failed_snapshot_leaves_no_revision_behind(tmp_path, monkeypatch):
    world = _world(tmp_path)
    mf.record_revision(str(world), kind="generation")
    # Only content the store lacks is copied, so give the second one some.
    (world / "overrides.json").write_text('{"elevation_nudges": [1]}', encoding="utf-8")

    def short_copy(source, target):
        with open(target, "wb") as handle:
            handle.write(b"{")
        raise OSError(f"Revision copy of {os.path.basename(source)} is incomplete")

    monkeypatch.setattr(mf, "_copy_verified", short_copy)
    with pytest.raises(OSError, match="incomplete"):
        mf.record_revision(str(world), kind="sculpt")
    assert sorted(os.listdir(world / "revisions")) == ["objects", "r0001"]
    assert [row["id"] for row in mf.load_manifest(str(world))["revisions"]] == ["r0001"]
    assert not [name for name in os.listdir(world / "revisions" / "objects")
                if name.startswith(".tmp-")], "no half-copied object is left"


def test_every_snapshot_file_is_synced_digested_and_kept_out_of_the_manifest(tmp_path):
    world = _world(tmp_path)
    record = mf.record_revision(str(world), kind="generation")
    sidecar = json.loads((world / "revisions" / "r0001" / "revision.json").read_text())
    assert set(sidecar["file_digests"]) == set(record["files"])
    assert sidecar["file_digests"]["overrides.json"] == mf._file_digest(
        str(world / "overrides.json"))
    manifest = mf.load_manifest(str(world))
    assert "file_digests" not in manifest["revisions"][0], "the manifest stays small"


def test_a_snapshot_with_a_missing_or_changed_file_restores_nothing(tmp_path):
    world = _world(tmp_path)
    mf.record_revision(str(world), kind="generation")
    (world / "overrides.json").write_text('{"elevation_nudges": [1]}', encoding="utf-8")
    mf.record_revision(str(world), kind="sculpt")
    current = (world / "overrides.json").read_bytes()

    summary = mf.revision_file(str(world), "r0001", "world_summary.json")
    kept = open(summary, "rb").read()
    os.unlink(summary)
    with pytest.raises(ValueError, match=r"world_summary.json is missing\); nothing was restored"):
        mf.restore_revision_files(str(world), "r0001")
    assert (world / "overrides.json").read_bytes() == current
    assert (world / "world_summary.json").exists()

    with open(summary, "wb") as handle:
        handle.write(kept)
    with open(mf.revision_file(str(world), "r0001", "overrides.json"), "w") as handle:
        handle.write('{"tampered": true}')
    with pytest.raises(ValueError, match="overrides.json has changed"):
        mf.restore_revision_files(str(world), "r0001")
    assert (world / "overrides.json").read_bytes() == current


def test_an_intact_snapshot_still_restores_exactly(tmp_path):
    world = _world(tmp_path)
    mf.record_revision(str(world), kind="generation")
    original = (world / "overrides.json").read_bytes()
    (world / "overrides.json").write_text('{"elevation_nudges": [1]}', encoding="utf-8")
    mf.record_revision(str(world), kind="sculpt")
    restored = mf.restore_revision_files(str(world), "r0001")
    assert "overrides.json" in restored["files"]
    assert (world / "overrides.json").read_bytes() == original


def test_the_brief_is_saved_once_and_every_revision_carries_it(tmp_path):
    world = _world(tmp_path)
    mf.save_world_brief(str(world), {"thesis": "A warm inner sea.", "climate_zones": []})
    mf.record_revision(str(world), kind="generation")
    mf.save_world_brief(str(world), {"thesis": "A cold inner sea.", "climate_zones": []})
    mf.record_revision(str(world), kind="canon_edit")
    # The manifest keeps no copy of its own to drift from the file.
    assert "brief" not in mf.load_manifest(str(world))
    assert "brief" not in mf.update_manifest(str(world), {"brief": {"thesis": "stray"}})
    with open(mf.revision_file(str(world), "r0001", "world_brief.json"), encoding="utf-8") as handle:
        snapshot = json.load(handle)
    assert snapshot["thesis"] == "A warm inner sea."
    mf.restore_revision_files(str(world), "r0001")
    assert mf.load_world_brief(str(world))["thesis"] == "A warm inner sea."
    # A world made without a brief has none, and an unreadable one reads as none.
    (world / "world_brief.json").write_text("{", encoding="utf-8")
    assert mf.load_world_brief(str(world)) is None
    assert mf.load_world_brief(str(tmp_path / "nowhere")) is None


def test_a_copied_world_leaves_its_revision_copies_as_they_were_captured(tmp_path):
    from world.rebuild_drafts import _relocate_config

    world = _world(tmp_path)
    (world / "world_config.json").write_text(
        json.dumps({"seed": 1, "out_dir": str(world)}), encoding="utf-8")
    # A revision folder written before the store keeps its own copy.
    folder = world / "revisions" / "r0001"
    folder.mkdir(parents=True)
    (folder / "world_config.json").write_bytes((world / "world_config.json").read_bytes())
    captured = (folder / "world_config.json").read_bytes()
    _relocate_config(str(world), str(world), str(tmp_path / "elsewhere"))
    assert json.loads((world / "world_config.json").read_text())["out_dir"] == str(
        tmp_path / "elsewhere")
    assert (folder / "world_config.json").read_bytes() == captured


def _legacy_relocated_copy(tmp_path):
    """A kept copy as Delta V8 left it: its revision folder's own
    world_config.json moved to the copy's folder after it was captured."""
    original_dir = tmp_path / "world_a61ff50d2e7e"
    world = tmp_path / "world_1fd8fe1e631e"
    world.mkdir()
    mf.atomic_write_json(str(world / "world_config.json"),
                         {"seed": 1, "out_dir": str(original_dir)})
    (world / "overrides.json").write_text('{"elevation_nudges": []}', encoding="utf-8")
    (world / "world_summary.json").write_text('{"names": {}}', encoding="utf-8")
    mf.record_revision(str(world), kind="generation")
    # A folder written before the store kept its own copies.
    folder = world / "revisions" / "r0001"
    digests = json.loads((folder / "revision.json").read_text())["file_digests"]
    for name, digest in digests.items():
        with open(mf.object_path(str(world), digest), "rb") as handle:
            (folder / name).write_bytes(handle.read())
    captured = (folder / "world_config.json").read_bytes()
    for path in (folder / "world_config.json", world / "world_config.json"):
        mf.atomic_write_json(str(path), {"seed": 1, "out_dir": str(world)})
    manifest = mf.load_manifest(str(world))
    manifest["kept_version"] = {"world_id": original_dir.name}
    mf.atomic_write_json(str(world / "world.json"), manifest)
    return world, folder, captured


def test_a_revision_a_copy_relocated_restores_exactly_as_captured(tmp_path):
    world, folder, captured = _legacy_relocated_copy(tmp_path)
    moved = (folder / "world_config.json").read_bytes()
    assert moved != captured
    mf.check_revision(str(world), "r0001")
    restored = mf.restore_revision_files(str(world), "r0001")
    assert "world_config.json" in restored["files"]
    assert (world / "world_config.json").read_bytes() == captured
    assert (folder / "world_config.json").read_bytes() == moved, "history is not rewritten"


def test_a_revision_changed_beyond_the_relocation_is_still_refused(tmp_path):
    world, folder, _captured = _legacy_relocated_copy(tmp_path)
    mf.atomic_write_json(str(folder / "world_config.json"),
                         {"seed": 2, "out_dir": str(world)})
    before = (world / "world_config.json").read_bytes()
    with pytest.raises(ValueError, match="world_config.json has changed"):
        mf.check_revision(str(world), "r0001")
    with pytest.raises(ValueError, match="world_config.json has changed"):
        mf.restore_revision_files(str(world), "r0001")
    assert (world / "world_config.json").read_bytes() == before
