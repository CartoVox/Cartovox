"""Story canvases (world/story_canvas.py, world/story_canvas_render.py,
studio_routes/story_canvas.py): saved boards with revisions and 409s,
live gazetteer cards, player-safe views and every export."""
import base64
import io
import json

import pytest
from PIL import Image

from studio_routes.story_canvas import get_story_canvas_export, get_story_canvases, post_story_canvases
from world import story_canvas, story_canvas_render


@pytest.fixture()
def world(tmp_path):
    (tmp_path / "world_summary.json").write_text(json.dumps({"names": {"realms": {"C1": "Frostmark", "C2": "Greenvale"}}}))
    Image.new("RGB", (400, 200), (40, 90, 140)).save(tmp_path / "01_relief.png")
    return str(tmp_path)


def board_value():
    return {"title": "The missing envoy", "cards": [
        {"id": "note1", "type": "note", "x": 0, "y": 0, "text": "# Who?\n- the **butler**", "color": "rose"},
        {"id": "realm1", "type": "entity", "ref": "realms:C1", "label": "Frostmark", "x": 300, "y": 0, "hidden": True},
        {"id": "gone1", "type": "entity", "ref": "realms:C9", "label": "Lostland", "x": 300, "y": 220},
        {"id": "hand1", "type": "faction", "title": "The Silver Hand", "x": 0, "y": 240, "ref": "realms:C2"},
        {"id": "crop1", "type": "map", "map": "01_relief.png", "crop": [0.1, 0.1, 0.6, 0.5], "x": 600, "y": 0},
        {"id": "frame1", "type": "frame", "title": "Act one", "x": -40, "y": -60, "w": 600, "h": 500},
    ], "links": [
        {"id": "l1", "from": "note1", "to": "realm1", "label": "suspects"},
        {"id": "l2", "from": "hand1", "to": "crop1", "style": "straight"},
        {"id": "l3", "from": "note1", "to": "hand1", "hidden": True},
        {"id": "l4", "from": "note1", "to": "nowhere"},
    ]}


def saved(world):
    made = story_canvas.create(world, "The missing envoy")
    return story_canvas.save(world, made["id"], made["revision"], board_value())


def test_a_board_is_cleaned_saved_and_refused_when_stale(world):
    made = story_canvas.create(world, "  Plot  ")
    assert (made["title"], made["revision"], made["cards"]) == ("Plot", 1, [])
    board = story_canvas.save(world, made["id"], 1, board_value())
    assert board["revision"] == 2
    assert [card["id"] for card in board["cards"]] == ["note1", "realm1", "gone1", "hand1", "crop1", "frame1"]
    # A string to a card the board does not have is dropped.
    assert [link["id"] for link in board["links"]] == ["l1", "l2", "l3"]
    assert board["links"][0]["style"] == "curved"
    with pytest.raises(story_canvas.CanvasConflict) as caught:
        story_canvas.save(world, made["id"], 1, board_value())
    assert caught.value.board["revision"] == 2
    # Saving what is already saved keeps the revision.
    assert story_canvas.save(world, made["id"], 2, board_value())["revision"] == 2
    with pytest.raises(ValueError):
        story_canvas.save(world, made["id"], "2", board_value())


def test_cards_are_bounded(world):
    board = story_canvas.clean({"cards": [
        {"id": "a", "type": "note", "x": 9e9, "y": "nan", "w": 1, "h": 99999, "color": "neon"},
        {"id": "b", "type": "entity"},
        {"id": "c", "type": "map", "map": "../../etc/passwd"},
        {"id": "d", "type": "image", "image": "01_relief.png"},
        {"id": "e", "type": "map", "map": "01_relief.png", "crop": [0.9, 0.9, 0.1, 0.1]},
        {"id": "f", "type": "map", "map": "01_relief.png", "crop": [0.5, 0.5, 0.5, 0.5]},
        {"id": "g", "type": "spaceship"},
    ]})
    note, crop, empty = board["cards"]
    assert (note["x"], note["y"], note["w"], note["h"], note["color"]) == (
        story_canvas.EXTENT, 0.0, story_canvas.MIN_SIZE, story_canvas.MAX_SIZE, "yellow")
    assert crop["crop"] == [0.1, 0.1, 0.9, 0.9]
    assert empty["crop"] == [0.0, 0.0, 1.0, 1.0]


def test_many_boards_and_delete(world):
    first = story_canvas.create(world, "One")
    second = story_canvas.create(world, "Two", from_board=None)
    copy = story_canvas.create(world, "Copy", from_board=saved(world)["id"])
    assert len(copy["cards"]) == 6
    assert [row["title"] for row in story_canvas.boards(world)] == ["One", "Two", "The missing envoy", "Copy"]
    with pytest.raises(story_canvas.CanvasConflict):
        story_canvas.delete(world, first["id"], 7)
    rows = story_canvas.delete(world, first["id"], 1)
    assert [row["id"] for row in rows][0] == second["id"]
    with pytest.raises(KeyError):
        story_canvas.board(world, first["id"])


def test_cards_read_the_gazetteer_again_and_report_what_is_gone(world):
    board = saved(world)
    resolved = story_canvas.resolve(world, board)
    assert resolved["refs"]["realms:C1"]["name"] == "Frostmark"
    assert resolved["refs"]["realms:C9"] == {"missing": True}
    assert resolved["files"] == {"01_relief.png": resolved["files"]["01_relief.png"]}
    # A rename follows: the card keeps only the id.
    (story_canvas.Path(world) / "world_summary.json").write_text(
        json.dumps({"names": {"realms": {"C1": "Frostmere", "C2": "Greenvale"}}}))
    assert story_canvas.resolve(world, board)["refs"]["realms:C1"]["name"] == "Frostmere"


def test_the_player_view_drops_hidden_cards_and_their_strings(world):
    shown = story_canvas.player_view(saved(world))
    assert "realm1" not in {card["id"] for card in shown["cards"]}
    assert [link["id"] for link in shown["links"]] == ["l2"]


def test_pictures_are_kept_once(world):
    picture = io.BytesIO()
    Image.new("RGB", (3000, 1500), (200, 10, 10)).save(picture, format="PNG")
    data = "data:image/png;base64," + base64.b64encode(picture.getvalue()).decode()
    first = story_canvas.add_image(world, data)
    assert first["image"].startswith("story_canvas_images/") and first["image"].endswith(".jpg")
    assert (first["width"], first["height"]) == (2048, 1024)
    assert story_canvas.add_image(world, data) == first
    with pytest.raises(ValueError):
        story_canvas.add_image(world, base64.b64encode(b"not a picture").decode())


def test_map_sources_name_saved_map_pictures(world):
    assert [row["file"] for row in story_canvas.map_sources(world)] == ["01_relief.png"]


def test_every_export(world):
    board = saved(world)
    png, kind = story_canvas_render.export(world, board["id"], "png")
    assert kind == "image/png" and Image.open(io.BytesIO(png)).width > 100
    svg, _ = story_canvas_render.export(world, board["id"], "svg")
    assert b"Frostmark" in svg and b"GM only" in svg and b"data:image/jpeg;base64," in svg
    player_svg, _ = story_canvas_render.export(world, board["id"], "svg", player=True)
    assert b"Frostmark" not in player_svg and b"GM only" not in player_svg
    pdf, kind = story_canvas_render.export(world, board["id"], "pdf")
    assert kind == "application/pdf" and pdf.startswith(b"%PDF")
    data = json.loads(story_canvas_render.export(world, board["id"], "json", player=True)[0])
    assert data["player_safe"] is True and len(data["board"]["cards"]) == 5
    canvas = json.loads(story_canvas_render.export(world, board["id"], "canvas")[0])
    assert {node["type"] for node in canvas["nodes"]} == {"text", "group"}
    assert canvas["edges"][0] == {"id": "l1", "fromNode": "note1", "toNode": "realm1", "toEnd": "arrow",
                                  "color": "1", "label": "suspects"}
    with pytest.raises(ValueError):
        story_canvas_render.export(world, board["id"], "docx")


def test_the_routes_answer_409_with_the_board_as_it_stands(world):
    made = post_story_canvases("w", world, {"action": "create", "title": "Clues"}, {}).body
    board_id = made["board"]["id"]
    ok = post_story_canvases("w", world, {"action": "save", "board_id": board_id, "revision": 1,
                                         "board": board_value()}, {})
    assert ok.status == 200 and ok.body["refs"]["realms:C9"] == {"missing": True}
    stale = post_story_canvases("w", world, {"action": "save", "board_id": board_id, "revision": 1,
                                            "board": board_value()}, {})
    body = stale.body
    assert stale.status == 409 and body["board"]["revision"] == 2 and body["i18n"]["error"]
    listed = get_story_canvases("w", world, {}, {}).body
    assert listed["boards"][0]["cards"] == 6
    player = get_story_canvases("w", world, {"board": [board_id], "player": ["1"]}, {}).body
    assert len(player["board"]["cards"]) == 5
    found = get_story_canvases("w", world, {"search": ["1"], "q": ["frost"]}, {}).body
    assert found["entries"][0]["id"] == "realms:C1"
    assert get_story_canvases("w", world, {"board": ["nope"]}, {}).status == 404
    exported = get_story_canvas_export("w", world, {"board": [board_id], "format": ["svg"], "player": ["1"]}, {})
    assert exported.content_type == "image/svg+xml" and b"Frostmark" not in exported.body


def test_import_board_round_trips_json_export_and_rejects_invalid(world):
    made = story_canvas.create(world, "The Salt Plot")
    saved = story_canvas.save(world, made["id"], 1, board_value())
    exported_bytes, _ctype = story_canvas_render.export(world, saved["id"], "json", player=False)
    payload = json.loads(exported_bytes.decode("utf-8"))

    resp = post_story_canvases("w", world, {"action": "import", "data": payload}, {})
    assert resp.status == 200
    imported = resp.body["board"]
    assert imported["id"] != saved["id"]
    assert imported["revision"] == 1
    assert imported["title"] == saved["title"]
    assert len(imported["cards"]) == len(saved["cards"])
    assert len(imported["links"]) == len(saved["links"])

    bad = post_story_canvases("w", world, {"action": "import", "data": {"format": "other", "board": {"cards": []}}}, {})
    assert bad.status == 400


def test_unused_story_canvas_images_are_pruned_safely(world):
    import os
    import time
    from pathlib import Path
    from PIL import Image
    import io
    import base64

    def _png_b64(colour):
        buf = io.BytesIO()
        Image.new("RGB", (8, 8), colour).save(buf, format="PNG")
        return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")

    img1 = story_canvas.add_image(world, _png_b64((200, 40, 40)))["image"]
    img2 = story_canvas.add_image(world, _png_b64((40, 200, 40)))["image"]
    orphan = story_canvas.add_image(world, _png_b64((40, 40, 200)))["image"]

    p1 = Path(world) / img1
    p2 = Path(world) / img2
    p_orphan = Path(world) / orphan
    assert p1.is_file() and p2.is_file() and p_orphan.is_file()

    # Board A uses img1 & img2; Board B also uses img2.
    a = story_canvas.create(world, "Board A")
    a = story_canvas.save(world, a["id"], 1, {
        "title": "Board A",
        "cards": [
            {"id": "c1", "type": "image", "image": img1, "x": 0, "y": 0, "w": 100, "h": 100},
            {"id": "c2", "type": "image", "image": img2, "x": 120, "y": 0, "w": 100, "h": 100},
        ],
        "links": [],
    })
    b = story_canvas.create(world, "Board B")
    b = story_canvas.save(world, b["id"], 1, {
        "title": "Board B",
        "cards": [{"id": "c3", "type": "image", "image": img2, "x": 0, "y": 0, "w": 100, "h": 100}],
        "links": [],
    })

    # Removing both cards from Board A deletes img1 (unused) but keeps img2 (used by Board B)
    # and does not touch the brand-new uncommitted orphan yet.
    a = story_canvas.save(world, a["id"], a["revision"], {"title": "Board A", "cards": [], "links": []})
    assert not p1.exists()
    assert p2.exists()
    assert p_orphan.exists()

    # A deleted board keeps its picture and revision history until restored.
    story_canvas.delete(world, b["id"], b["revision"])
    assert p2.exists()
    assert story_canvas.trash(world)[0]["id"] == b["id"]
    restored = story_canvas.restore(world, b["id"])
    assert restored["cards"] == b["cards"] and restored["revision"] == b["revision"] + 1
    assert not story_canvas.trash(world)

    # Listing on open skips fresh orphan within grace window, then removes it once aged past grace.
    get_story_canvases("w", world, {}, {})
    assert p_orphan.exists()
    old = time.time() - 600
    os.utime(p_orphan, (old, old))
    get_story_canvases("w", world, {}, {})
    assert not p_orphan.exists()


def test_raster_and_pdf_draw_the_character_of_markdown(world):
    render = story_canvas_render
    assert list(render._styled_lines("# A heading\nSome **bold** and *lean* type.")) == [
        (1, [("A heading", True, False)]),
        (0, [("Some ", False, False), ("bold", True, False), (" and ", False, False),
             ("lean", False, True), (" type.", False, False)])]
    board = story_canvas.create(world, "Lettering")
    def exports(text, version):
        story_canvas.save(world, board["id"], version, {"title": "Lettering", "cards": [
            {"id": "letter", "type": "note", "text": text, "x": 0, "y": 0, "w": 350, "h": 250}]})
        return [render.export(world, board["id"], fmt)[0] for fmt in ("png", "pdf")]
    plain = exports("A heading\nSome bold and lean type.", 1)
    styled = exports("# A heading\nSome **bold** and *lean* type.", 2)
    assert all(a != b for a, b in zip(plain, styled))


def test_saved_child_atlas_pictures_are_crop_sources(world):
    from pathlib import Path
    root = Path(world)
    for file in ("continents/2/atlas/land-123456789abcd012.png", "regions/my-bay/card.png",
                 "regions/my-bay/high/atlas/spans-123456789abcd012.png",
                 "continents/2/atlas/land-123456789abcd012-thumb.png"):
        dest = root / file
        dest.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (50, 30), "green").save(dest)
    (root / "regions/my-bay/region.json").write_text('{"name":"Alder Bay"}')
    sources = story_canvas.map_sources(world)
    assert len(sources) == 4 and all("-thumb" not in row["file"] for row in sources)
    assert any("Alder Bay" in row["title"] for row in sources)
    assert any("Continent 2" in row["title"] for row in sources)


def test_live_closer_map_crop_resolves_exports_and_goes_missing(world, monkeypatch):
    from pathlib import Path
    from world import closer_sheets
    root = Path(world) / "regions/r0123456789/standard"
    root.mkdir(parents=True)
    (root.parent / "region.json").write_text('{"name":"East Bay"}')
    record = root / "build.json"
    record.write_text('{"status":"partial"}')
    key = "region:r0123456789:standard"
    file = "closer-maps/" + key
    made = story_canvas.create(world, "Coast")
    board = story_canvas.save(world, made["id"], made["revision"], {"cards": [
        {"id": "crop", "type": "map", "map": file, "crop": [0.1, 0.25, 0.5, 0.75]}]})
    assert any(row["file"] == file for row in story_canvas.map_sources(world))
    assert story_canvas.resolve(world, board)["files"][file]
    made_images = []
    def relief(folder, which):
        made_images.append((folder, which))
        return Image.new("RGB", (96, 75), "navy")
    monkeypatch.setattr(closer_sheets, "relief", relief)
    assert story_canvas_render.export(world, board["id"], "png")[0].startswith(b"\x89PNG")
    assert made_images == [(world, key)]
    record.unlink()
    assert story_canvas.resolve(world, board)["files"][file] is None
