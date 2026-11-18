"""Work a local rebuild runs side by side gives what running it in turn gives.

world/local_rebuild._beside runs the saved world's half of a paired solve on
a worker; world/stage_checkpoint._terrain_buffers reads the saved ground's
arrays on several. Both must answer as the one-at-a-time code answered,
failures included.
"""

from __future__ import annotations

import io
import zipfile

import numpy as np
import pytest

from world import generation_performance, local_rebuild, stage_checkpoint


def _checkpoint(tmp_path, arrays):
    """An in-memory checkpoint holding ``arrays`` and a world archive of the
    same, with specs reading every other one from each."""
    buffer = io.BytesIO()
    archive_arrays = {}
    specs = []
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for number, array in enumerate(arrays):
            spec = {"dtype": array.dtype.str, "shape": list(array.shape)}
            if number % 2:
                name = f"field_{number}"
                archive_arrays[name] = array
                spec.update(archive=name, digest=stage_checkpoint._array_digest(array))
            else:
                member = f"arrays/{number:04d}.npy"
                payload = io.BytesIO()
                np.save(payload, array, allow_pickle=False)
                archive.writestr(member, payload.getvalue())
                spec["member"] = member
            specs.append(spec)
    npz = tmp_path / "world_data.npz"
    np.savez_compressed(npz, **archive_arrays)
    return zipfile.ZipFile(io.BytesIO(buffer.getvalue())), specs, str(npz)


def _arrays():
    rng = np.random.default_rng(7)
    return [rng.normal(size=(9, 17)).astype(np.float32) if index % 3 else
            rng.integers(0, 50, size=(9, 17)).astype(np.int16) for index in range(23)]


@pytest.mark.parametrize("limit", [1, 4])
def test_the_saved_ground_reads_back_in_order_at_any_worker_count(tmp_path, monkeypatch, limit):
    arrays = _arrays()
    archive, specs, npz = _checkpoint(tmp_path, arrays)
    monkeypatch.setattr(generation_performance, "current_limit", lambda: limit)
    buffers = stage_checkpoint._terrain_buffers(archive, specs, npz)
    assert len(buffers) == len(arrays)
    for got, want in zip(buffers, arrays):
        assert got.dtype == want.dtype and np.array_equal(got, want)
        assert got.flags["C_CONTIGUOUS"]


def test_the_first_failure_in_spec_order_decides(tmp_path, monkeypatch):
    """A changed archive member early on is the reason, though a later
    worker's member is missing altogether."""
    archive, specs, npz = _checkpoint(tmp_path, _arrays())
    monkeypatch.setattr(generation_performance, "current_limit", lambda: 4)
    original = specs[1]
    specs[1] = {**specs[1], "digest": "0" * 40}
    specs[-1] = {**specs[-1], "member": "arrays/missing.npy"}
    specs[-1].pop("archive", None)
    assert stage_checkpoint._terrain_buffers(archive, specs, npz) == (
        "the numerical archive changed since the ground was saved")
    specs[1] = original
    with pytest.raises(KeyError):
        stage_checkpoint._terrain_buffers(archive, specs, npz)


@pytest.mark.parametrize("limit", [1, 4])
def test_beside_hands_back_the_result_or_the_error(monkeypatch, limit):
    monkeypatch.setattr(generation_performance, "current_limit", lambda: limit)
    monkeypatch.setattr(generation_performance, "artwork_workers", lambda count, room: count)
    assert local_rebuild._beside(lambda a, b=0: a + b, 2, b=3, room=1).result() == 5

    def fails():
        raise local_rebuild.LocalUnavailable("no")
    job = local_rebuild._beside(fails, room=1)
    with pytest.raises(local_rebuild.LocalUnavailable):
        job.result()
