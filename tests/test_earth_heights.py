"""Real Earth height packs: optional downloads (RD51, world/earth_heights.py)."""
import functools
import hashlib
import http.server
import io
import json
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from world import earth_heights as eh

PORT_RANGE = range(8340, 8360)
#: The synthetic pack's blocks: 44-52 N, 2 W-10 E (France and the Alps' foot).
BLOCKS = [(row, column) for row in range(90 - 52, 90 - 44) for column in range(178, 190)]


def synthetic_pack(path: Path, samples: int = 30, value=None) -> None:
    blocks = {}
    for row, column in BLOCKS:
        if value is None:
            yy, xx = np.mgrid[:samples, :samples]
            block = 200 + 150 * np.sin(xx / 3.0) + 120 * np.cos(yy / 4.0) + row * 7 - column
        else:
            block = np.full((samples, samples), value)
        blocks[(row, column)] = eh.encode_block(np.asarray(block, dtype=np.int16))
    eh.write_pack(path, {"pack": f"earth-heights-test-{samples}", "samples_per_degree": samples}, blocks)


@pytest.fixture
def served(tmp_path, monkeypatch):
    """A loopback server holding one synthetic pack, a test catalogue that
    points at it, and an empty app data folder."""
    files = tmp_path / "served"
    files.mkdir()
    synthetic_pack(files / "test-2m.cvxh")
    data = (files / "test-2m.cvxh").read_bytes()
    handler = functools.partial(_QuietHandler, directory=str(files))
    server = None
    for port in PORT_RANGE:
        try:
            server = http.server.ThreadingHTTPServer(("127.0.0.1", port), handler)
            break
        except OSError:
            continue
    assert server is not None, "a spare port in 8340-8359"
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}/"
    row = {"id": "earth-heights-test", "quality": "2m", "samples_per_degree": 30,
           "filename": "test-2m.cvxh", "size": len(data), "sha256": hashlib.sha256(data).hexdigest(),
           "url": base + "test-2m.cvxh"}
    catalogue = tmp_path / "catalogue.json"
    catalogue.write_text(json.dumps([row]))
    monkeypatch.setenv("CARTOVOX_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv(eh.TEST_CATALOGUE_ENV, str(catalogue))
    eh._STATE.clear()
    eh._PACKS.clear()
    yield SimpleNamespace(row=row, base=base, catalogue=catalogue, files=files, data=data)
    server.shutdown()
    server.server_close()
    eh._STATE.clear()
    eh._PACKS.clear()


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def wait(pack_id, timeout=20.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        row = next(r for r in eh.status() if r["id"] == pack_id)
        if row["phase"] != "downloading":
            return row
        time.sleep(0.02)
    raise AssertionError("the download did not finish")


def leftovers():
    folder = eh.folder()
    return sorted(p.name for p in folder.iterdir()) if folder.exists() else []


def test_blocks_round_trip_through_the_delta_coding():
    block = np.random.default_rng(3).integers(-11000, 8800, (30, 30)).astype(np.int16)
    assert np.array_equal(eh.decode_block(eh.encode_block(block), 30), block)


def test_a_pack_reads_its_blocks_and_says_where_it_has_none(tmp_path):
    synthetic_pack(tmp_path / "p.cvxh", value=1234)
    pack = eh.Pack(tmp_path / "p.cvxh")
    heights, covered = pack.sample(np.array([5.0, 5.0, -60.0]), np.array([48.0, 30.0, 48.0]))
    assert covered.tolist() == [True, False, False]
    assert heights[0] == pytest.approx(1234)


def test_the_shipped_catalogue_points_only_at_the_release(monkeypatch):
    monkeypatch.delenv(eh.TEST_CATALOGUE_ENV, raising=False)
    rows = eh.catalogue()
    assert [r["quality"] for r in rows] == ["2m", "1m", "30s"]
    for row in rows:
        assert row["url"].startswith(
            "https://github.com/harsit14/cartovox-releases/releases/download/real-earth-heights-v1/")
        eh._check_url(row["url"])


def test_a_test_catalogue_must_stay_on_loopback(tmp_path, monkeypatch):
    for url in ("https://example.com/x.cvxh", "http://127.0.0.1:8080/x.cvxh", "http://10.0.0.1:8301/x"):
        path = tmp_path / "c.json"
        path.write_text(json.dumps([{"id": "x", "url": url}]))
        monkeypatch.setenv(eh.TEST_CATALOGUE_ENV, str(path))
        with pytest.raises(ValueError):
            eh.catalogue()


def test_nothing_is_installed_or_fetched_until_asked(served):
    assert eh.finest() is None and eh.identity() is None
    row = eh.status()[0]
    assert (row["installed"], row["phase"], row["published"]) == (False, "idle", True)
    assert leftovers() == []


def test_download_verifies_installs_and_removes(served):
    eh.start_download("earth-heights-test")
    row = wait("earth-heights-test")
    assert row["installed"] and row["in_use"] and row["error"] is None
    assert leftovers() == ["test-2m.cvxh"]
    assert (eh.folder() / "test-2m.cvxh").read_bytes() == served.data
    assert eh.finest().identity == eh.identity() == f"earth-heights-test:{served.row['sha256'][:16]}"
    eh.remove("earth-heights-test")
    assert leftovers() == [] and eh.finest() is None


def test_a_sha_mismatch_is_refused_and_leaves_nothing(served):
    served.row["sha256"] = "0" * 64
    served.catalogue.write_text(json.dumps([served.row]))
    eh.start_download("earth-heights-test")
    row = wait("earth-heights-test")
    assert row["phase"] == "error" and not row["installed"]
    assert str(row["error"]) == str(eh.DAMAGED)
    assert leftovers() == []


def test_a_short_download_is_refused(served):
    (served.files / "test-2m.cvxh").write_bytes(served.data[:-100])
    eh.start_download("earth-heights-test")
    row = wait("earth-heights-test")
    assert row["phase"] == "error" and not row["installed"] and leftovers() == []


def test_a_missing_file_is_a_failed_download(served):
    (served.files / "test-2m.cvxh").unlink()
    eh.start_download("earth-heights-test")
    row = wait("earth-heights-test")
    assert row["phase"] == "error" and not row["installed"] and leftovers() == []


def test_cancel_leaves_nothing(served, monkeypatch):
    monkeypatch.setattr(eh, "CHUNK", 1024)
    gate = threading.Event()
    real_set = eh._set

    def slow(pack_id, **changes):
        real_set(pack_id, **changes)
        if changes.get("received"):
            gate.set()
            time.sleep(0.01)

    monkeypatch.setattr(eh, "_set", slow)
    eh.start_download("earth-heights-test")
    assert gate.wait(10)
    eh.cancel_download("earth-heights-test")
    row = wait("earth-heights-test")
    assert row["phase"] == "idle" and not row["installed"] and row["error"] is None
    assert leftovers() == []


def test_an_unpublished_pack_is_never_fetched(served):
    served.row["sha256"] = ""
    served.catalogue.write_text(json.dumps([served.row]))
    with pytest.raises(ValueError):
        eh.start_download("earth-heights-test")
    assert eh.status()[0]["published"] is False


def test_the_routes_list_and_act(served):
    from studio_routes import earth
    listed = earth.get_heights().body
    assert listed["packs"][0]["id"] == "earth-heights-test"
    bad = earth.post_heights({"action": "explode", "pack": "earth-heights-test"})
    assert bad.status == 400
    missing = earth.post_heights({"action": "download", "pack": "nope"})
    assert missing.status == 400
    assert earth.post_heights({"action": "download", "pack": "earth-heights-test"}).status == 200
    assert wait("earth-heights-test")["installed"]
    assert earth.post_heights({"action": "remove", "pack": "earth-heights-test"}).status == 200
    assert leftovers() == []


# ---------------------------------------------------------------------------
# The map tiles and the measured coast read the pack
# ---------------------------------------------------------------------------

@pytest.fixture
def earth_world(tmp_path):
    """A Real Earth world on 2-degree cells, its land Earth's own."""
    from world import earth_coast as ec
    root = tmp_path / "world_earth"
    root.mkdir()
    rows, columns = 90, 180
    land = ec.cell_land_share(ec.bitmap(), rows, columns) >= .5
    elevation = np.where(land, 300.0, -2000.0).astype(np.float32)
    np.savez_compressed(root / "world_data.npz", elevation=elevation, land=land,
                        lake=np.zeros_like(land), salt_pan=np.zeros_like(land),
                        is_river=np.zeros_like(land), biome_id=np.where(land, 12, 0),
                        canopy=np.zeros_like(elevation))
    (root / "world_config.json").write_text(json.dumps({
        "width": columns, "height": rows, "real_earth": "named", "radius_km": 6371.0,
        "lake_display_profile": "scientific"}))
    (root / "world_summary.json").write_text("{}")
    return root


def tile(world, z, x, y):
    from world import map_tiles
    stamp = map_tiles.revision(str(world))
    path = map_tiles.render_tile(str(world), "relief", z, x, y, expected_revision=stamp)
    with Image.open(path) as image:
        return stamp, np.asarray(image.convert("RGB")).copy()


def install(served):
    eh.start_download("earth-heights-test")
    assert wait("earth-heights-test")["installed"]


def test_tiles_are_unchanged_without_a_pack_and_redraw_with_one(served, earth_world):
    from world import map_tiles
    # z=4 on 2-degree cells: tile (16, 3) is about 2-13 E, 43-54 N,
    # largely inside the synthetic pack.
    before_stamp, before = tile(earth_world, 4, 16, 3)
    install(served)
    with_stamp, with_pack = tile(earth_world, 4, 16, 3)
    assert with_stamp != before_stamp
    assert not np.array_equal(before, with_pack)
    eh.remove("earth-heights-test")
    after_stamp, after = tile(earth_world, 4, 16, 3)
    assert after_stamp == before_stamp and np.array_equal(after, before)
    assert map_tiles.VERSION  # no global version bump needed: the stamp carries the pack


def test_a_tile_off_the_pack_or_off_earth_is_unchanged(served, earth_world, tmp_path):
    # Tiles (1, 12) and (8, 15): the South Pacific and Antarctica, where
    # the pack has no blocks.
    far = [tile(earth_world, 4, 1, 12)[1], tile(earth_world, 4, 8, 15)[1]]
    config = json.loads((earth_world / "world_config.json").read_text())
    imagined = tmp_path / "world_imagined"
    imagined.mkdir()
    for path in earth_world.iterdir():
        if path.is_file():
            (imagined / path.name).write_bytes(path.read_bytes())
    (imagined / "world_config.json").write_text(json.dumps({**config, "real_earth": ""}))
    plain_stamp, plain = tile(imagined, 4, 16, 3)
    install(served)
    assert np.array_equal(tile(earth_world, 4, 1, 12)[1], far[0])
    assert np.array_equal(tile(earth_world, 4, 8, 15)[1], far[1])
    # A world that is not Real Earth never reads a pack.
    stamp, again = tile(imagined, 4, 16, 3)
    assert stamp == plain_stamp and np.array_equal(again, plain)


def test_the_pack_changes_only_trusted_cells(served, earth_world):
    from world import map_tiles
    install(served)
    pack = eh.finest()
    rows, columns = 90, 180
    trusted = np.zeros((rows, columns), bool)
    trusted[:, 91:] = True   # east of 2 E only
    source = SimpleNamespace(earth_heights=pack, earth_coast=trusted, rows=rows, columns=columns)
    sy, sx = np.meshgrid(np.linspace(19.0, 22.0, 40), np.linspace(88.0, 94.0, 80), indexing="ij")
    valid = np.ones(sx.shape, bool)
    use, heights = map_tiles._measured_heights(source, sx, sy, 8.0, valid)
    assert use.any()
    assert not use[np.rint(sx) < 91].any()
    assert map_tiles._measured_heights(source, sx, sy, 1.0, valid) is None
    assert map_tiles._measured_heights(
        SimpleNamespace(earth_heights=None, earth_coast=trusted, rows=rows, columns=columns),
        sx, sy, 8.0, valid) is None


def test_measured_sides_read_the_pack_where_it_has_the_cell(served):
    from world import earth_coast as ec
    rows, columns = 360, 720
    land = ec.cell_land_share(ec.bitmap(), rows, columns) >= .5
    trusted = np.ones_like(land)
    before = ec.measured_sides(land, trusted)
    synthetic_pack(served.files / "test-2m.cvxh", value=777)
    data = (served.files / "test-2m.cvxh").read_bytes()
    served.row.update(size=len(data), sha256=hashlib.sha256(data).hexdigest())
    served.catalogue.write_text(json.dumps([served.row]))
    install(served)
    after = ec.measured_sides(land, trusted)
    water, depths, ground, heights = after
    assert np.array_equal(water, before[0]) and np.array_equal(ground, before[2])
    inside = np.zeros_like(land)
    inside[(90 - 52) * 2:(90 - 44) * 2, (178) * 2:(190) * 2] = True
    changed = ground & inside
    assert changed.any() and np.allclose(heights[changed], 777)
    outside = ground & ~inside
    assert np.array_equal(heights[outside], before[3][outside])


# ---------------------------------------------------------------------------
# Rings read the pack when it is finer than they need
# ---------------------------------------------------------------------------

def test_a_ring_reads_the_pack_only_when_finer(served):
    from world import ring_globe_detail as rgd
    install(served)
    pack = eh.finest()
    assert not rgd.pack_wanted((720, 1440), pack)       # the shipped quarter degree
    assert rgd.pack_wanted((1440, 2880), pack)          # an eighth of a degree
    assert not rgd.pack_wanted((1440, 2880), None)
    heights = np.zeros((1440, 2880), np.float32)
    belt = np.zeros_like(heights, dtype=bool)
    belt[(90 - 50) * 8:(90 - 46) * 8, :] = True
    rgd._read_pack(heights, belt, pack)
    inside = np.zeros_like(belt)
    inside[(90 - 52) * 8:(90 - 44) * 8, 178 * 8:190 * 8] = True
    assert (heights[belt & inside] != 0).all()
    assert (heights[~(belt & inside)] == 0).all()
