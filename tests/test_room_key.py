"""The room key: numbered rooms read from a scene's room-tool floors."""
import base64
import io
import json
import zipfile

import pytest


def _floor(room, index, left, top, columns, rows, height=500.0):
    """A room-tool floor covering whole cells of a 20-column wide sheet."""
    from world.map_objects import DEFAULT
    cell = 1000 / 20
    w, h = columns * cell, rows * cell
    return {**DEFAULT, "id": f"roomfloor-{room}_{index}", "kind": "rectangle", "name": "Room floor",
            "x": (left * cell + w / 2) / 10, "y": (top * cell + h / 2) / height * 100,
            "size": h / 10, "aspect": w / h}


def _stamp(identifier, kind, column, row, height=500.0):
    from world.map_objects import DEFAULT, SYMBOLS
    cell = 1000 / 20
    return {**DEFAULT, "id": identifier, "kind": kind, "name": SYMBOLS[kind]["label"],
            "x": (column + .5) * cell / 10, "y": (row + .5) * cell / height * 100, "size": 1}


@pytest.fixture
def dungeon(tmp_path, monkeypatch):
    from world import map_documents as docs, scene_projects as scenes
    monkeypatch.setattr(scenes, "data_root", lambda: tmp_path)
    scene = scenes.create("Crypt of Ash", "wide")
    folder = scenes.resolve(scene["id"])
    value = docs.read_document(folder, "composition")
    appearance = value["settings"]["appearance"]
    appearance["scene"] = {**appearance["scene"], "columns": 20, "cell_size": 5, "unit": "ft"}
    appearance["objects"] = [
        _floor("b", 0, 10, 1, 4, 3),                       # top right: the shrine
        _floor("a", 0, 1, 1, 4, 4),                        # top left: the crypt
        _floor("hall", 0, 5, 2, 4, 1),                     # a corridor between them
        _floor("c", 0, 2, 6, 3, 3),                        # below: the storeroom
        _stamp("s1", "sarcophagus", 2, 2), _stamp("s2", "sarcophagus", 3, 3),
        _stamp("al", "altar", 11, 2), _stamp("c1", "crate", 3, 7), _stamp("b1", "barrel", 2, 7),
    ]
    docs.save_document(folder, value)
    return scene["id"]


def test_rooms_are_numbered_from_the_top_left_and_read_from_what_stands_in_them(dungeon):
    from world import room_key
    key = room_key.read(dungeon)
    rows = [(room["number"], room["id"], room["use"]) for room in key["rooms"]]
    # The one-cell corridor is not a room.
    assert rows == [(1, "a", "Crypt"), (2, "b", "Shrine"), (3, "c", "Storeroom")]
    crypt = key["rooms"][0]
    assert crypt["size"] == [20, 20] and "Here: 2 sarcophagi." in crypt["text"]
    # Inside the room's own box, in percent of the sheet.
    left, top, right, bottom = crypt["box"]
    assert left < crypt["centre"][0] < right and top < crypt["centre"][1] < bottom


def test_the_key_draws_the_same_lines_until_rerolled_and_keeps_the_authors_words(dungeon):
    from world import room_key
    first = room_key.read(dungeon)
    assert room_key.read(dungeon)["rooms"] == first["rooms"]
    # A crypt always has something waiting in it.
    assert "Encounter" in first["rooms"][0]["gm"]
    edited = room_key.save(dungeon, {"action": "save", "revision": first["revision"], "room": "a",
                                     "entry": {"title": "Tomb of the Ash King", "gm": "The king wakes at dusk."}})
    crypt = edited["rooms"][0]
    assert crypt["title"] == "Tomb of the Ash King" and crypt["gm"] == "The king wakes at dusk."
    assert crypt["edited"] == ["gm", "title"] and crypt["draft"]["title"] == "Crypt"
    rerolled = room_key.save(dungeon, {"action": "reroll", "revision": edited["revision"], "seed": 99})
    assert rerolled["rooms"][0]["gm"] == "The king wakes at dusk."
    with pytest.raises(ValueError):
        room_key.save(dungeon, {"action": "reroll", "revision": 0})


def test_the_players_copy_leaves_the_game_masters_lines_out(dungeon):
    from world import room_key
    key = room_key.read(dungeon)
    room_key.save(dungeon, {"action": "save", "revision": key["revision"], "room": "b",
                            "entry": {"gm": "The altar is hollow."}})
    full = room_key.markdown(dungeon)
    players = room_key.markdown(dungeon, players=True)
    assert "## 1. Crypt" in full and "## 1. Crypt" in players
    assert "The altar is hollow." in full and "*GM:*" in full
    assert "The altar is hollow." not in players and "*GM:*" not in players
    assert room_key.pdf(dungeon).startswith(b"%PDF")


def test_numbers_go_on_the_map_as_captions_and_come_off_again(dungeon):
    from world import map_documents as docs, room_key, scene_projects as scenes
    key = room_key.read(dungeon)
    shown = room_key.save(dungeon, {"action": "numbers", "revision": key["revision"], "show": True})
    assert shown["numbers_shown"]
    labels = docs.read_document(scenes.resolve(dungeon), "composition")["settings"]["appearance"]["page_labels"]
    assert [row["text"] for row in labels] == ["1", "2", "3"]
    assert labels[0]["x"] == pytest.approx(key["rooms"][0]["centre"][0])
    hidden = room_key.save(dungeon, {"action": "numbers", "revision": shown["revision"], "show": False})
    assert not hidden["numbers_shown"]


def test_each_room_is_a_foundry_map_note_opening_its_entry(dungeon):
    from PIL import Image
    from studio_routes.actions import post_vtt_export
    picture = io.BytesIO()
    Image.new("RGB", (64, 32), "#806040").save(picture, "PNG")
    result = post_vtt_export({"format": "foundry", "scene_id": dungeon, "name": "Crypt of Ash",
                              "image_data_url": "data:image/png;base64," + base64.b64encode(picture.getvalue()).decode()},
                             {}, {})
    assert result.status == 200
    archive = zipfile.ZipFile(io.BytesIO(base64.b64decode(result.body["data_url"].split(",", 1)[1])))
    module_id = archive.namelist()[0].split("/", 1)[0]
    content = json.loads(archive.read(f"{module_id}/content.json"))
    notes = content["scenes"][0]["document"]["notes"]
    assert [note["text"] for note in notes] == ["1. Crypt", "2. Shrine", "3. Storeroom"]
    journals = {row["key"]: row for row in content["journals"]}
    assert "Encounter" in journals[notes[0]["journal"]]["pages"][0]["text"]["content"]


def test_the_scene_route_answers_the_key_and_its_downloads(dungeon):
    from studio_routes.scenes import dispatch_scene_route
    response = dispatch_scene_route("GET", f"/api/scenes/{dungeon}/room-key")
    assert response.status == 200 and len(response.body["rooms"]) == 3
    download = dispatch_scene_route("GET", f"/api/scenes/{dungeon}/room-key/export", query={"players": ["1"]})
    assert download.content_type.startswith("text/markdown") and b"room key (players)" in download.body


def test_the_scene_sheet_prints_the_battle_map_with_its_grid_then_the_key(dungeon):
    from pypdf import PdfReader
    from world import map_documents as docs, room_key, scene_projects as scenes
    from world.print_text import picture_frame
    folder = scenes.resolve(dungeon)
    value = docs.read_document(folder, "composition")
    value["settings"]["appearance"]["scene"]["grid"] = "none"
    value["settings"]["appearance"]["objects"].append(
        {**_stamp("hidden", "door", 6, 2), "door_state": "secret"})
    docs.save_document(folder, value)
    key = room_key.read(dungeon)
    settings = docs.read_document(folder, "composition")["settings"]
    drawn = room_key.sheet_settings(settings, key)
    # A gridless scene is printed squared, numbered as the key is.
    assert drawn["appearance"]["scene"]["grid"] == "square"
    assert [row["text"] for row in drawn["appearance"]["page_labels"]] == ["1", "2", "3"]
    # Above the scene paper and the grid, though a saved map lists captions under them.
    order = drawn["layer_order"]
    assert order.index("captions") > max(order.index("scene"), order.index("scene_grid"))
    assert next(row for row in drawn["appearance"]["objects"] if row["id"] == "hidden")["visible"]
    players = room_key.sheet_settings(settings, key, players=True)
    assert not next(row for row in players["appearance"]["objects"] if row["id"] == "hidden")["visible"]
    # A wide map turns its page landscape and fills it across.
    (width, height), (left, top, across, down) = picture_frame((2000, 1000))
    assert width > height and across == pytest.approx(width - 2 * left) and top + down < height
    reader = PdfReader(io.BytesIO(room_key.sheet(dungeon)))
    first, *rest = reader.pages
    assert float(first.mediabox.width) > float(first.mediabox.height)
    assert first.images and "Crypt of Ash" in first.extract_text() and "5 ft per cell" in first.extract_text()
    assert rest and "1. Crypt" in rest[0].extract_text() and "GM:" in rest[0].extract_text()
    gentle = PdfReader(io.BytesIO(room_key.sheet(dungeon, players=True)))
    assert "GM:" not in "".join(page.extract_text() for page in gentle.pages)
    from studio_routes.scenes import dispatch_scene_route
    download = dispatch_scene_route("GET", f"/api/scenes/{dungeon}/room-key/export", query={"format": ["sheet"]})
    assert download.content_type == "application/pdf" and download.body.startswith(b"%PDF")


def test_polygon_key_excludes_missing_corner_and_wide_passage():
    from world import room_key
    # A narrow L. Its centroid and box centre fall outside the actual floor.
    room = {**_floor('r1', 0, 1, 1, 8, 8), 'kind': 'polygon',
            'points': [[-1, -1], [1, -1], [1, -.5], [-.5, -.5], [-.5, 1], [-1, 1]]}
    appearance = dict(scene=dict(columns=20, cell_size=5, canvas='wide'),
                      objects=[room, _floor('hall', 0, 10, 1, 3, 8),
                               _stamp('yes', 'bed', 2, 7), _stamp('no', 'crate', 7, 7)])
    entry, = room_key.rooms(appearance)
    assert entry['contents'] == ['Bed']
    x, y = entry['centre']
    assert x < 15 or y < 30
