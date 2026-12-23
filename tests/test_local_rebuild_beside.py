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


def test_the_first_climate_takes_the_windows_change_and_nothing_else():
    """Rain by the factor the window gives it, temperature and wind by the
    step; a cell the window left alone keeps its value to the byte."""
    from types import SimpleNamespace
    names = local_rebuild.FIRST_CLIMATE_YEAR + local_rebuild.FIRST_CLIMATE_SEASON

    def air(rain, warmth):
        fields = {name: np.array(rain if name.startswith("precip") else warmth, dtype=float)
                  for name in names}
        return SimpleNamespace(**{name: fields[name] for name in local_rebuild.FIRST_CLIMATE_YEAR},
                               seasons={"dry": {name: fields[name]
                                                for name in local_rebuild.FIRST_CLIMATE_SEASON}})

    before = air([100.0, 200.0, 0.0, 1.0], [10.0, 10.0, 10.0, 10.0])
    after = air([100.0, 50.0, 30.0, 100.0], [10.0, 4.0, 10.0, 11.0])
    first = local_rebuild.first_climate(air([0.1, 80.0, 7.0, 2.0], [0.3, 12.0, 5.0, 5.0]))
    carried = local_rebuild.carried_first_climate(first, before, after)
    rain = np.array([0.1, 20.0, 37.0, 10.0], dtype=np.float32)
    warmth = np.array([0.3, 6.0, 5.0, 6.0], dtype=np.float32)
    for name in local_rebuild.FIRST_CLIMATE_YEAR:
        assert np.array_equal(carried[name], rain if name.startswith("precip") else warmth), name
    for name, values in carried["seasons"]["dry"].items():
        assert np.array_equal(values, rain if name.startswith("precip") else warmth), name
        assert values.dtype == np.float32
    # What the saved world holds is not written to.
    assert first["precip_annual"][1] == np.float32(80.0)
    # No climate solved, or none kept: the saved one as it is.
    assert local_rebuild.carried_first_climate(first, before, before) is first
    assert local_rebuild.carried_first_climate(None, before, after) is None
