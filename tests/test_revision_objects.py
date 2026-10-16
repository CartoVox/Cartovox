"""Revision content is stored once, pruned safely, and restores in both layouts."""
import json
import os
import shutil
import time
import zipfile

import numpy as np
import pytest

from world import diff
from world import manifest as mf


def _world(tmp_path):
    world = tmp_path / "world"
    world.mkdir()
    (world / "world_config.json").write_text('{"seed": 1}', encoding="utf-8")
    (world / "overrides.json").write_text('{"elevation_nudges": []}', encoding="utf-8")
    mf.atomic_write_json(str(world / "world_summary.json"), {"names": {"C0": "Ardel"}})
    return world


def _objects(world):
    folder = world / "revisions" / "objects"
    return sorted(name for name in os.listdir(folder) if not name.startswith("."))


def _legacy_revision(world, revision_id, *, label="Before the store"):
    """A revision folder as written before the store: its own copies."""
    folder = world / "revisions" / revision_id
    folder.mkdir(parents=True)
    digests, files = {}, []
    for name in ("world_config.json", "overrides.json", "world_summary.json"):
        shutil.copyfile(world / name, folder / name)
        digests[name] = mf._file_digest(str(folder / name))
        files.append(name)
    record = {"id": revision_id, "parent": None, "kind": "generation",
              "label": label, "created_at": 1, "files": files}
    mf.atomic_write_json(str(folder / "revision.json"), {**record, "file_digests": digests})
    manifest = mf.ensure_manifest(str(world))
    manifest.setdefault("revisions", []).append(record)
    manifest["active_revision"] = revision_id
    mf.atomic_write_json(mf.manifest_path(str(world)), manifest)
    return folder


def test_unchanged_files_are_stored_once(tmp_path):
    world = _world(tmp_path)
    mf.record_revision(str(world), kind="generation")
    (world / "overrides.json").write_text('{"elevation_nudges": [1]}', encoding="utf-8")
    mf.record_revision(str(world), kind="sculpt")
    mf.record_revision(str(world), kind="canon_edit")
    # Three revisions of three files, four distinct contents.
    assert len(_objects(world)) == 4
    for revision_id in ("r0001", "r0002", "r0003"):
        assert os.listdir(world / "revisions" / revision_id) == ["revision.json"]
    first = mf.revision_file(str(world), "r0001", "world_summary.json")
    assert first == mf.revision_file(str(world), "r0003", "world_summary.json")
    assert os.path.basename(first) == mf._file_digest(str(world / "world_summary.json"))


def test_a_new_layout_revision_restores_exactly(tmp_path):
    world = _world(tmp_path)
    mf.record_revision(str(world), kind="generation")
    original = (world / "overrides.json").read_bytes()
    (world / "overrides.json").write_text('{"elevation_nudges": [1]}', encoding="utf-8")
    (world / "lore_overrides.json").write_text("{}", encoding="utf-8")
    mf.record_revision(str(world), kind="sculpt")
    restored = mf.restore_revision_files(str(world), "r0001")
    assert set(restored["files"]) == {"world_config.json", "overrides.json", "world_summary.json"}
    assert (world / "overrides.json").read_bytes() == original
    assert not (world / "lore_overrides.json").exists(), "absence is restored too"


def test_an_old_layout_revision_restores_before_and_after_it_moves_into_the_store(tmp_path):
    world = _world(tmp_path)
    folder = _legacy_revision(world, "r0001")
    original = {name: (world / name).read_bytes() for name in os.listdir(world)
                if name.endswith(".json") and name != "world.json"}
    (world / "overrides.json").write_text('{"elevation_nudges": [7]}', encoding="utf-8")

    mf.restore_revision_files(str(world), "r0001")  # read straight from the folder
    assert (world / "overrides.json").read_bytes() == original["overrides.json"]

    (world / "overrides.json").write_text('{"elevation_nudges": [8]}', encoding="utf-8")
    mf.record_revision(str(world), kind="sculpt")  # the first write moves it
    assert os.listdir(folder) == ["revision.json"]
    assert json.loads((folder / "revision.json").read_text())["storage"] == "objects"
    # world_config and world_summary are shared with r0002; overrides twice.
    assert len(_objects(world)) == 4

    mf.restore_revision_files(str(world), "r0001")
    for name, data in original.items():
        assert (world / name).read_bytes() == data, name


def test_an_old_folder_with_a_changed_file_is_left_exactly_as_it_was(tmp_path):
    world = _world(tmp_path)
    folder = _legacy_revision(world, "r0001")
    # A copy rewritten after capture (moving a world once rewrote the config).
    (folder / "world_config.json").write_text('{"seed": 1, "out_dir": "/x"}', encoding="utf-8")
    before = {name: (folder / name).read_bytes() for name in os.listdir(folder)
              if name != "revision.json"}
    mf.record_revision(str(world), kind="sculpt")
    after = {name: (folder / name).read_bytes() for name in os.listdir(folder)
             if name != "revision.json"}
    assert after == before
    sidecar = json.loads((folder / "revision.json").read_text())
    assert sidecar["storage"] == "folder"
    assert "world_config.json" in sidecar["storage_note"]
    mf.record_revision(str(world), kind="canon_edit")  # marked, not hashed again
    assert {name: (folder / name).read_bytes() for name in after} == before


def test_a_move_interrupted_part_way_still_restores_and_finishes_later(tmp_path):
    world = _world(tmp_path)
    folder = _legacy_revision(world, "r0001")
    original = (world / "overrides.json").read_bytes()
    # The crash: one file renamed into the store, the sidecar never updated.
    digest = mf._file_digest(str(folder / "overrides.json"))
    os.makedirs(mf.objects_dir(str(world)))
    os.replace(folder / "overrides.json", mf.object_path(str(world), digest))
    (world / "overrides.json").write_text('{"elevation_nudges": [3]}', encoding="utf-8")
    mf.restore_revision_files(str(world), "r0001")
    assert (world / "overrides.json").read_bytes() == original

    (world / "overrides.json").write_text('{"elevation_nudges": [4]}', encoding="utf-8")
    mf.record_revision(str(world), kind="sculpt")
    assert os.listdir(folder) == ["revision.json"]
    mf.restore_revision_files(str(world), "r0001")
    assert (world / "overrides.json").read_bytes() == original


def test_pruning_keeps_every_named_object_and_young_strays(tmp_path):
    world = _world(tmp_path)
    mf.record_revision(str(world), kind="generation")
    named = set(_objects(world))
    stray = mf.store_json_object(str(world), {"never": "named"})
    leftover = os.path.join(mf.objects_dir(str(world)), ".tmp-crashed")
    with open(leftover, "wb") as handle:
        handle.write(b"{")

    assert mf.prune_revision_objects(str(world)) == 0, "too young to judge"
    later = time.time() + mf.OBJECT_GRACE_SECONDS + 5
    assert mf.prune_revision_objects(str(world), now=later) > 0
    assert set(_objects(world)) == named
    assert stray not in os.listdir(mf.objects_dir(str(world)))
    assert not os.path.exists(leftover)
    mf.restore_revision_files(str(world), "r0001")


def test_an_unreadable_revision_record_stops_pruning(tmp_path):
    world = _world(tmp_path)
    mf.record_revision(str(world), kind="generation")
    (world / "overrides.json").write_text('{"elevation_nudges": [2]}', encoding="utf-8")
    mf.record_revision(str(world), kind="sculpt")
    (world / "revisions" / "r0001" / "revision.json").write_text("{", encoding="utf-8")
    count = len(_objects(world))
    later = time.time() + mf.OBJECT_GRACE_SECONDS + 5
    assert mf.prune_revision_objects(str(world), now=later) == 0
    assert len(_objects(world)) == count


def test_a_crash_before_the_revision_is_named_leaves_only_prunable_objects(tmp_path, monkeypatch):
    world = _world(tmp_path)
    mf.record_revision(str(world), kind="generation")
    (world / "overrides.json").write_text('{"elevation_nudges": [5]}', encoding="utf-8")
    real = mf.atomic_write_json

    def crash(path, data, **kwargs):
        if path.endswith("revision.json"):
            raise OSError("power cut")
        return real(path, data, **kwargs)

    monkeypatch.setattr(mf, "atomic_write_json", crash)
    with pytest.raises(OSError, match="power cut"):
        mf.record_revision(str(world), kind="sculpt")
    monkeypatch.setattr(mf, "atomic_write_json", real)
    assert sorted(os.listdir(world / "revisions")) == ["objects", "r0001"]
    later = time.time() + mf.OBJECT_GRACE_SECONDS + 5
    mf.prune_revision_objects(str(world), now=later)
    assert len(_objects(world)) == 3
    mf.restore_revision_files(str(world), "r0001")
    assert json.loads((world / "overrides.json").read_text()) == {"elevation_nudges": []}


def test_a_snapshot_shares_the_summary_object_and_old_snapshots_still_read(tmp_path):
    world = _world(tmp_path)
    stats = {"names": {"C0": "Ardel"}}
    mf.record_revision(str(world), kind="generation")
    count = len(_objects(world))
    path = diff.snapshot_world(str(world), stats=stats, label="generation")
    assert len(_objects(world)) == count, "the snapshot is the summary's own object"
    assert path == mf.revision_file(str(world), "r0001", "world_summary.json")

    # A snapshot written before the store, with a file of its own.
    folder = world / "snapshots"
    (folder / "summary-20260101-000000.json").write_text(
        json.dumps({"names": {"C0": "Older"}}), encoding="utf-8")
    rows = json.loads((folder / "meta.json").read_text())
    rows.insert(0, {"ts": "20260101-000000", "label": "old",
                    "file": "summary-20260101-000000.json"})
    (folder / "meta.json").write_text(json.dumps(rows), encoding="utf-8")
    assert [diff.snapshot_path(str(world), row) for row in diff._list_snapshots(str(world))] == [
        str(folder / "summary-20260101-000000.json"), path]


def test_a_dropped_snapshot_frees_its_object_once_nothing_names_it(tmp_path, monkeypatch):
    world = _world(tmp_path)
    monkeypatch.setattr(diff, "MAX_SNAPSHOTS", 2)
    paths = [diff.snapshot_world(str(world), stats={"step": step}) for step in range(3)]
    later = time.time() + mf.OBJECT_GRACE_SECONDS + 5
    mf.prune_revision_objects(str(world), now=later)
    assert [os.path.exists(path) for path in paths] == [False, True, True]


def test_a_project_backup_carries_the_objects_its_revisions_need(tmp_path):
    from world.project_backup import export_project_backup, import_project_backup

    library = tmp_path / "worlds"
    library.mkdir()
    world = library / "world_one"
    shutil.copytree(_world(tmp_path), world)
    np.savez_compressed(world / "world_data.npz", elevation=np.zeros((2, 2)))
    mf.ensure_manifest(str(world), world_id="world_one", seed=1)
    mf.record_revision(str(world), kind="generation")
    (world / "overrides.json").write_text('{"elevation_nudges": [9]}', encoding="utf-8")
    mf.record_revision(str(world), kind="sculpt")
    backup = export_project_backup(str(world))
    with zipfile.ZipFile(backup) as archive:
        names = set(archive.namelist())
    for name in _objects(world):
        assert f"project/revisions/objects/{name}" in names
    imported = import_project_backup(backup, str(library))
    copy = library / imported["world_id"]
    mf.restore_revision_files(str(copy), "r0001")
    assert json.loads((copy / "overrides.json").read_text()) == {"elevation_nudges": []}
