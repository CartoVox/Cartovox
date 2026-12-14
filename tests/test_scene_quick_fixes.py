"""Scene Studio quick fixes (CS-3) that live on the server: a blank layer
says why it is blank, and the room key knows a forge and a mine gallery."""
import pytest

from test_room_key import _floor, _stamp


def test_a_blank_scene_layer_always_says_why():
    # The preview read "Titles and captions will be blank — ." with nothing
    # after the dash.
    from world import render_studio
    plan = render_studio.plan(None, resolution=1000, layers=['scene', 'objects', 'captions', 'lighting', 'scene_grid'],
                              appearance={'scene': {'space': 'local', 'canvas': 'square'}})
    blank = {layer['id']: layer['reason'] for layer in plan['layers'] if not layer['available']}
    assert set(blank) == {'objects', 'captions', 'lighting'}
    assert all(reason.strip() for reason in blank.values())
    assert blank['captions'] == 'no titles or captions are on the sheet yet'


@pytest.fixture
def workings(tmp_path, monkeypatch):
    from world import map_documents as docs, scene_projects as scenes
    monkeypatch.setattr(scenes, "data_root", lambda: tmp_path)
    scene = scenes.create("Deep Delving", "wide")
    folder = scenes.resolve(scene["id"])
    value = docs.read_document(folder, "composition")
    appearance = value["settings"]["appearance"]
    appearance["scene"] = {**appearance["scene"], "columns": 20, "cell_size": 5, "unit": "ft"}
    appearance["objects"] = [
        _floor("a", 0, 1, 1, 4, 4), _floor("b", 0, 10, 1, 4, 3), _floor("c", 0, 2, 6, 3, 3),
        # A fire with braziers by it, a fire alone, and a gallery with its ore cart.
        _stamp("f1", "fireplace", 2, 2), _stamp("f2", "brazier", 3, 2), _stamp("f3", "barrel", 3, 3),
        _stamp("k1", "fireplace", 11, 2), _stamp("k2", "barrel", 12, 2),
        _stamp("m1", "wagon", 3, 7), _stamp("m2", "crate", 2, 7), _stamp("m3", "pillar", 3, 8),
    ]
    docs.save_document(folder, value)
    return scene["id"]


def test_the_room_key_knows_a_forge_from_a_kitchen_and_a_mine_gallery(workings):
    from world import room_key
    uses = {room["id"]: room["use"] for room in room_key.read(workings)["rooms"]}
    assert uses == {"a": "Forge", "b": "Kitchen", "c": "Mine gallery"}
