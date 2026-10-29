"""Realm outlines for tinting the map by relations (F-3 follow-on)."""
import numpy as np
from PIL import Image, ImageDraw

from world import realm_shapes


def filled(rings, shape, scale=4):
    h, w = shape
    out = np.zeros((h * scale, w * scale), bool)
    for ring in rings:
        layer = Image.new("1", (w * scale, h * scale), 0)
        ImageDraw.Draw(layer).polygon([((lon + 180) / 360 * w * scale, (90 - lat) / 180 * h * scale)
                                       for lon, lat in ring], fill=1)
        out ^= np.array(layer)      # even-odd: a hole is a ring inside a ring
    return out


def test_every_realm_is_traced_into_rings_that_cover_its_ground():
    realm = np.full((40, 80), -1, np.int16)
    realm[5:30, 5:35] = 0
    realm[12:18, 15:25] = -1               # a lake inside the first realm: a hole
    realm[5:20, 40:80] = 1                 # the second reaches the eastern edge of the map
    realm[20:30, 35:40] = 1
    realm[30, 35] = 1                      # touching the first only at a corner
    owners = {0: {"id": "realm_a", "key": "C1", "name": "A"}, 1: {"id": "realm_b", "key": "C2", "name": "B"}}
    traced = realm_shapes.trace(realm, owners)
    assert [row["id"] for row in traced["realms"]] == ["realm_a", "realm_b"] and traced["shape"] == [40, 80]
    first = traced["realms"][0]
    assert len(first["rings"]) == 2                    # the outer edge and the lake
    for row, value in zip(traced["realms"], (0, 1)):
        drawn = filled(row["rings"], realm.shape)
        truth = np.kron(realm == value, np.ones((4, 4), bool))
        assert (drawn & truth).sum() / (drawn | truth).sum() > 0.9, row["id"]
        for ring in row["rings"]:
            assert all(-180 <= lon <= 180 and -90 <= lat <= 90 for lon, lat in ring)


def test_a_big_world_is_traced_coarser_and_a_speck_is_left_out():
    realm = np.full((720, 1440), -1, np.int16)
    realm[100:400, 200:900] = 0
    realm[500, 500] = 1
    traced = realm_shapes.trace(realm, {0: {"id": "a", "key": "C1", "name": "A"}, 1: {"id": "b", "key": "C2", "name": "B"}})
    assert traced["shape"] == [360, 720] and [row["id"] for row in traced["realms"]] == ["a"]
    assert sum(len(ring) for ring in traced["realms"][0]["rings"]) < 40     # a rectangle stays a few corners


def test_the_route_reads_the_saved_world(tmp_path):
    from tests.professionalization_world import build_professionalization_world
    from studio_routes.world_read import dispatch_world_read_route
    build_professionalization_world(tmp_path)
    response = dispatch_world_read_route("/api/worlds/world_professionalization/realm-shapes", query={},
                                         worlds_root=str(tmp_path))
    body = response.payload if hasattr(response, "payload") else response.body
    import json
    data = json.loads(body) if isinstance(body, (str, bytes)) else body
    assert [row["id"] for row in data["realms"]] == ["realm_0", "realm_1"]
    assert all(row["rings"] for row in data["realms"])


def test_a_rebuilt_data_file_is_traced_again_even_with_its_size_and_time_kept(tmp_path):
    """The outlines are remembered per data file. A rebuild replaces that
    file; one that keeps its size and modification time (a copy that keeps
    its times, a coarse clock) is still a new file, and its realms are read
    again rather than answered from before the rebuild."""
    import json
    import os
    lore = {"realms": [{"id": "realm_1", "name": "Ashmark"}, {"id": "realm_2", "name": "Emberhold"}]}
    (tmp_path / "world_lore.json").write_text(json.dumps(lore))
    before = np.full((20, 40), -1, np.int16)
    before[2:18, 2:30] = 0
    np.savez(tmp_path / "world_data.npz", realm=before)
    first = realm_shapes.realm_shapes(str(tmp_path))
    assert [row["id"] for row in first["realms"]] == ["realm_1"]

    after = before.copy()
    after[2:18, 20:30] = 1                 # a new nation takes the east
    stat = os.stat(tmp_path / "world_data.npz")
    np.savez(tmp_path / "rebuilt.npz", realm=after)
    assert os.path.getsize(tmp_path / "rebuilt.npz") == stat.st_size
    os.utime(tmp_path / "rebuilt.npz", ns=(stat.st_atime_ns, stat.st_mtime_ns))
    os.replace(tmp_path / "rebuilt.npz", tmp_path / "world_data.npz")
    second = realm_shapes.realm_shapes(str(tmp_path))
    assert [row["id"] for row in second["realms"]] == ["realm_1", "realm_2"]
