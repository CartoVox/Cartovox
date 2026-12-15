"""Bounded reads of a saved archive (world/field_blocks.py;
docs/design/es1-geometry-reader.md, part 1)."""

import io
import os
import tracemalloc
import zipfile

import numpy as np
import pytest

import es1_big_world as big
import es1_worlds
from world import field_blocks as fb
from world.field_source import WorldFieldSource


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    root = tmp_path_factory.mktemp("es1-blocks")
    return es1_worlds.globe(root / "globe")


def _equal(a, b):
    return a.dtype == b.dtype and a.shape == b.shape and np.array_equal(
        a, b, equal_nan=a.dtype.kind == "f")


def test_whole_and_cropped_reads_equal_the_ordinary_source(world):
    source = WorldFieldSource(world)
    reader = source.block_reader()
    assert reader.grid == (32, 64)
    grid_names = [n for n, m in reader.members.items() if m.shape[:2] == (32, 64)]
    whole = source.fields(grid_names)
    for rows in (1, 5, 32, 100):
        got = reader.read_window(grid_names, block_rows=rows)
        for name in grid_names:
            assert _equal(got[name], np.asarray(whole[name])), name
    window = (slice(7, 23), slice(10, 41))
    cut = source.fields(grid_names, window=window)
    got = reader.read_window(grid_names, (7, 23), (10, 41), block_rows=3)
    for name in grid_names:
        assert _equal(got[name], np.asarray(cut[name])), name
    # Across the date line: the window comes back joined.
    seam = reader.read_window(["realm"], (8, 24), (56, 72))["realm"]
    full = np.asarray(whole["realm"])
    assert _equal(seam, np.concatenate([full[8:24, 56:], full[8:24, :8]], axis=1))


def test_blocks_come_in_storage_order_and_never_hold_more_than_a_block(world):
    reader = fb.open_world(world)
    seen = [(b.r0, b.r1, b.arrays["land"].shape) for b in reader.blocks(["land", "realm"],
                                                                         (3, 20), None, 4)]
    assert seen == [(3, 7, (4, 64)), (7, 11, (4, 64)), (11, 15, (4, 64)), (15, 19, (4, 64)),
                    (19, 20, (1, 64))]
    assert reader.stats.members_opened == 2 and reader.stats.passes == 1
    # Rows above the window are inflated and dropped; none below are read.
    assert reader.stats.bytes_inflated < 2 * (20 * 64 * 3 + 256)
    assert reader.stats.peak_block_bytes == 4 * 64 * 3
    with pytest.raises(fb.ArchiveRefused):
        list(reader.blocks(["land", "season_spring_temperature"]))


def test_a_seasonal_frame_is_read_on_its_own(world):
    reader = fb.open_world(world)
    groups = reader.groups(["land", "realm", "season_spring_temperature"])
    assert groups == {(32, 64): ("land", "realm"), (16, 32): ("season_spring_temperature",)}
    rows, cols = reader.window_for("season_spring_temperature", (7, 23), (10, 41))
    assert (rows, cols) == ((3, 12), (5, 21))
    source = WorldFieldSource(world)
    frame = reader.frame_for("season_spring_temperature", source.frame)
    assert frame.shape == (16, 32) and frame.radius_km == source.frame.radius_km
    assert reader.frame_for("land", source.frame) is source.frame
    season = np.asarray(source.fields(["season_spring_temperature"])["season_spring_temperature"])
    got = reader.read_window(["season_spring_temperature"], rows, cols)
    assert _equal(got["season_spring_temperature"], season[3:12, 5:21])


@pytest.mark.parametrize("how", fb.REDUCERS)
def test_reductions_do_not_depend_on_the_block_size(world, how):
    reader = fb.open_world(world)
    source = WorldFieldSource(world)
    name = "elevation" if how in ("sum", "mean", "min", "max") else "land"
    value = np.asarray(source.fields([name])[name])
    got = reader.reduce(name, 5, how)
    assert got.shape == (7, 13)
    pad = np.full((35, 65), np.nan)
    pad[:32, :64] = value
    tiles = pad.reshape(7, 5, 13, 5).swapaxes(1, 2).reshape(7, 13, 25)
    if how == "sum":
        want = np.nansum(tiles, axis=2)
    elif how == "mean":
        want = np.nanmean(tiles, axis=2)
    elif how == "min":
        want = np.nanmin(tiles, axis=2)
    elif how == "max":
        want = np.nanmax(tiles, axis=2)
    elif how == "count":
        want = np.nansum(tiles != 0, axis=2) - np.isnan(tiles).sum(axis=2)
    elif how == "any":
        want = np.nanmax(np.where(np.isnan(tiles), 0, tiles), axis=2) > 0
    else:
        want = np.nanmin(np.where(np.isnan(tiles), 1, tiles), axis=2) > 0
    assert np.allclose(np.asarray(got, dtype=float), np.asarray(want, dtype=float))


def _archive(path, members):
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, body in members.items():
            archive.writestr(name, body)
    return str(path)


def _npy(array):
    out = io.BytesIO()
    np.lib.format.write_array(out, array, allow_pickle=True)
    return out.getvalue()


def test_only_the_plain_numeric_arrays_a_world_saves_are_read(tmp_path):
    good = {"land.npy": _npy(np.zeros((4, 8), bool))}
    fb.BlockReader(_archive(tmp_path / "good.npz", good))
    cases = {
        "objects": {"bad.npy": _npy(np.array([{"a": 1}], dtype=object))},
        "strings": {"bad.npy": _npy(np.array(["a", "b"]))},
        "complex": {"bad.npy": _npy(np.zeros(3, np.complex64))},
        "records": {"bad.npy": _npy(np.zeros(3, [("a", "i4")]))},
        "fortran": {"bad.npy": _npy(np.asfortranarray(np.zeros((3, 4), np.float32)))},
        "big-endian": {"bad.npy": _npy(np.zeros(3, ">f4"))},
        "four-d": {"bad.npy": _npy(np.zeros((1, 1, 1, 1), np.uint8))},
        "not-npy": {"notes.txt": b"hello"},
        "nested": {"a/b.npy": _npy(np.zeros(3))},
        "short": {"bad.npy": _npy(np.zeros((4, 8), np.float32))[:-10]},
        "long": {"bad.npy": _npy(np.zeros((4, 8), np.float32)) + b"0123"},
    }
    for label, members in cases.items():
        with pytest.raises(fb.ArchiveRefused):
            fb.BlockReader(_archive(tmp_path / f"{label}.npz", members))
    huge = np.lib.format.header_data_from_array_1_0(np.zeros((1, 1), np.uint8))
    huge["shape"] = (16385, 2)
    body = io.BytesIO()
    np.lib.format.write_array_header_1_0(body, huge)
    with pytest.raises(fb.ArchiveRefused):
        fb.BlockReader(_archive(tmp_path / "huge.npz", {"bad.npy": body.getvalue()}))
    (tmp_path / "plain.npz").write_bytes(b"not a zip")
    with pytest.raises(fb.ArchiveRefused):
        fb.BlockReader(str(tmp_path / "plain.npz"))
    reader = fb.BlockReader(str(tmp_path / "good.npz"), expected={"land": ("b", (4, 8))})
    assert reader.files == ("land",)
    for expected in ({"land": ("f", None)}, {"land": ("b", (8, 4))}, {"sea": ("b", None)},
                     {"land": (np.uint8, None)}):
        with pytest.raises(fb.ArchiveRefused):
            fb.BlockReader(str(tmp_path / "good.npz"), expected=expected)
    with pytest.raises(fb.ArchiveRefused):
        reader.read_window(["land"], (0, 9), None)
    small = fb.BlockReader(str(tmp_path / "good.npz"), limits=fb.Limits(max_window_bytes=16))
    with pytest.raises(fb.ArchiveRefused):
        small.read_window(["land"])


def test_tiles_spool_once_into_private_scratch_within_a_quota(world, tmp_path):
    reader = fb.open_world(world)
    tiles = [(0, 8, 0, 16), (8, 24, 56, 72), (20, 32, 30, 40)]
    with fb.Scratch(str(tmp_path / "job"), quota_bytes=64 * 1024) as scratch:
        assert oct(os.stat(scratch.path).st_mode & 0o777) == "0o700"
        before = reader.stats.passes
        files = scratch.spool(reader, ["land", "realm"], tiles, block_rows=5)
        assert reader.stats.passes == before + 1
        assert set(files) == set(tiles)
        for tile in tiles:
            want = reader.read_window(["realm"], tile[:2], tile[2:])["realm"]
            got = scratch.load(tile, "realm")
            assert _equal(np.asarray(got), want)
            assert not got.flags.writeable
        used = scratch.used
        assert 0 < used <= scratch.quota_bytes
        with pytest.raises(fb.ScratchFull):
            scratch.spool(reader, ["elevation"], [(0, 32, c, c + 64) for c in range(8)])
        # Refused before anything was written.
        assert scratch.used == used and len(os.listdir(scratch.path)) == 2 * len(tiles)
        path = scratch.path
    assert not os.path.exists(path)


def test_a_changed_archive_or_revision_is_stale(world, tmp_path):
    import shutil
    folder = shutil.copytree(world, tmp_path / "copy")
    reader = fb.open_world(str(folder))
    stamp = reader.stamp()
    reader.check(stamp)
    from world.manifest import atomic_write_json
    atomic_write_json(os.path.join(folder, "world.json"), {"active_revision": "r2"})
    with pytest.raises(fb.StaleSource):
        reader.check(stamp)
    reader = fb.open_world(str(folder))
    stamp = reader.stamp()
    es1_worlds.write_world(str(folder), {"radius_km": 6371.0},
                           es1_worlds.arrays_for(*es1_worlds.globe_land()))
    with pytest.raises(fb.StaleSource):
        reader.check(stamp)


@pytest.fixture(scope="module")
def big_world(tmp_path_factory):
    return big.write(str(tmp_path_factory.mktemp("es1-16k") / "world"))


def _no_whole_reads(monkeypatch):
    def refuse(*_args, **_kwargs):
        raise AssertionError("a whole field was read")
    monkeypatch.setattr(np, "load", refuse)
    monkeypatch.setattr(np.lib.format, "read_array", refuse)
    monkeypatch.setattr(zipfile.ZipFile, "read", refuse)


def test_a_16k_world_is_read_without_ever_holding_a_whole_field(big_world, monkeypatch):
    """The fail-on-full-read proof: ``np.load``, ``read_array`` and
    ``ZipFile.read`` fail, and the memory traced while the whole 16,384 x
    8,192 world is reduced, cut and built into a graph stays far under one
    field (the realms alone are 256 MiB)."""
    from world import trade_geometry as tg
    _no_whole_reads(monkeypatch)
    # The smallest field the graph reads (the land, one byte a cell) is
    # 128 MiB; the realms are 256 MiB.
    smallest = big.H * big.W
    # The answers, from the formulas, before anything is traced.
    want = np.zeros((big.H // 1024, big.W // 1024), dtype=np.int64)
    for r in range(0, big.H, 128):
        land = big.land_rows(r, r + 128)
        want[r // 1024] += land.reshape(128, big.W // 1024, 1024).sum(axis=(0, 2))
    del land
    rows = big.realm_rows(2000, 2100)
    tracemalloc.start()
    try:
        reader = fb.open_world(big_world)
        assert reader.grid == (big.H, big.W)
        counts = reader.reduce("land", 1024, "count")
        assert np.array_equal(counts, want)
        window = reader.read_window(["realm"], (2000, 2100), (16000, 16600))["realm"]
        assert np.array_equal(window, np.concatenate([rows[:, 16000:], rows[:, :216]], axis=1))
        graph = tg.build_trade_graph(big_world)
        _current, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert peak < smallest * 3 // 4, f"{peak / 2**20:.0f} MiB traced"
    # Each field inflated once by the graph: land and realms, never the heights.
    assert graph.stats["members_opened"] == 2 and graph.stats["passes"] == 1
    assert graph.stats["bytes_inflated"] <= big.H * big.W * 3 + 1024
    assert graph.stats["peak_block_bytes"] <= graph.block * big.W * 3
    land = sum(n.cells for n in graph.nodes if n.kind == "land")
    assert land == int(counts.sum())
    seams = {e.seam for e in graph.edges}
    assert {"x", "pole"} <= seams
