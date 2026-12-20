"""Compressed, shared and bounded intermediate solver state."""
from types import SimpleNamespace

import numpy as np
import pytest

from world import stage_points as steps


def _ctx(tmp_path, monkeypatch):
    monkeypatch.setenv("CARTOVOX_DATA_DIR", str(tmp_path / "data"))
    return SimpleNamespace(out_dir=str(tmp_path / "world"), grid=object(), story_cfg=object(),
                           cfg=SimpleNamespace(terrain_heightmap_path=""), overrides_data={},
                           saved_ground={"code": "test"}, step=pytest.fail)


def test_shared_fields_round_trip_at_original_precision_and_prune(tmp_path, monkeypatch):
    ctx = _ctx(tmp_path, monkeypatch)
    folder = steps._folder(ctx)
    monkeypatch.setattr(steps, "LIMIT", 400_000)
    for revision in range(3):
        a = np.random.default_rng(revision).normal(size=(160, 240))
        a[0, :3] = -0., np.nan, np.inf
        for stage in ("tec", "clim"):
            steps.capture(ctx, stage, SimpleNamespace(field=a.copy(order="F"), revision=revision))
        steps.publish(ctx)
        records = steps._index(ctx)
        assert set(records) == {"tec", "clim"}
        assert records["tec"]["parts"][1] == records["clim"]["parts"][1]
        restored = steps._load(ctx, records["clim"])
        assert restored.field.tobytes() == a.tobytes()
        assert restored.revision == revision
        used = {part[0] for record in records.values() for part in record["parts"]}
        assert {f.name for f in folder.iterdir()} == used | {steps.INDEX}
        assert sum(f.stat().st_size for f in folder.iterdir()) <= steps.LIMIT


def test_oversize_field_leaves_room_for_later_boundaries(tmp_path, monkeypatch):
    ctx = _ctx(tmp_path, monkeypatch)
    monkeypatch.setattr(steps, "LIMIT", 48_000)
    data = np.random.default_rng(17).normal(size=100_000)
    steps.capture(ctx, "clim", SimpleNamespace(field=data))
    ctx.step_batch.wait()
    assert ctx.step_batch.size == 0
    assert not list(ctx.step_batch.folder.iterdir())
    steps.capture(ctx, "hyd", SimpleNamespace(field=data[:4000]))
    steps.publish(ctx)
    assert set(steps._index(ctx)) == {"hyd"}


def test_capture_copies_fields_before_the_writer_thread_runs(tmp_path, monkeypatch):
    # Later stages mutate the captured arrays in place; the background
    # writer must store the values as they were at capture.
    ctx = _ctx(tmp_path, monkeypatch)
    field = np.arange(50_000, dtype=np.float64)
    steps.capture(ctx, "clim", SimpleNamespace(field=field))
    field[:] = -1.0
    steps.publish(ctx)
    restored = steps._load(ctx, steps._index(ctx)["clim"])
    assert np.array_equal(restored.field, np.arange(50_000, dtype=np.float64))
    assert ctx.step_batch is None


def test_abandon_discards_pending_stages(tmp_path, monkeypatch):
    ctx = _ctx(tmp_path, monkeypatch)
    steps.capture(ctx, "clim", SimpleNamespace(field=np.ones(10_000)))
    folder = ctx.step_batch.folder
    steps.abandon(ctx)
    assert ctx.step_batch is None and not folder.exists()


def test_one_bundle_per_boundary_reuses_equal_bytes_and_repairs_corruption(tmp_path, monkeypatch):
    ctx = _ctx(tmp_path, monkeypatch)
    folder = steps._folder(ctx)
    arrays = [np.arange(20000, dtype=np.int32) + k for k in range(12)]

    def save():
        steps.capture(ctx, "tec", SimpleNamespace(fields=arrays))
        steps.capture(ctx, "clim", SimpleNamespace(fields=arrays, mask=arrays[0] > 90))
        steps.publish(ctx)
        return steps._index(ctx)

    records = save()
    assert len(list(folder.iterdir())) == 3  # two bundles and the signed index
    assert records["tec"]["parts"][1:] == records["clim"]["parts"][1:-1]
    before = {p.name: (p.stat().st_mtime_ns, p.stat().st_ino) for p in folder.iterdir()}
    assert save() == records
    assert {p.name: (p.stat().st_mtime_ns, p.stat().st_ino) for p in folder.iterdir()} == before
    damaged = folder / records["tec"]["parts"][0][0]
    damaged.write_bytes(bytes(damaged.stat().st_size))
    with pytest.raises(steps.cp.CheckpointMiss):
        steps._load(ctx, records["clim"])
    save()
    np.testing.assert_array_equal(steps._load(ctx, records["clim"]).fields, arrays)


def test_local_publish_removes_unreachable_bundles_without_touching_other_files(tmp_path, monkeypatch):
    ctx = _ctx(tmp_path, monkeypatch)
    steps.capture(ctx, "tec", SimpleNamespace(field=np.arange(12000)))
    steps.publish(ctx)
    folder = steps._folder(ctx)
    extra = folder / "user-note"
    extra.write_text("keep")
    steps.invalidate(ctx.out_dir)
    steps.publish(ctx)
    assert list(folder.iterdir()) == [extra]


def test_storage_cleanup_evicts_bundles_and_their_index_together(tmp_path, monkeypatch):
    from world import storage
    from world.manifest import ensure_manifest

    worlds = tmp_path / "worlds"
    ctx = _ctx(worlds, monkeypatch)
    world = worlds / "world_store"
    world.mkdir(parents=True)
    ctx.out_dir = str(world)
    ensure_manifest(ctx.out_dir, world_id=world.name, seed=1, project_status="completed")
    archive = world / "world_data.npz"
    archive.write_bytes(b"canonical")
    steps.capture(ctx, "tec", SimpleNamespace(field=np.arange(12000)))
    steps.publish(ctx)
    assert steps._index(ctx)
    plan = storage.plan_cleanup(str(worlds))
    assert {row["path"] for row in plan["entries"]} == {
        f.relative_to(world).as_posix() for f in steps._folder(ctx).iterdir()}
    assert storage.apply_cleanup(plan, str(worlds))["failed_files"] == 0
    assert steps._index(ctx) == {}
    assert archive.read_bytes() == b"canonical"
