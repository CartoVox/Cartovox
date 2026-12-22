"""A settlement as a virtual-tabletop map.

CartoVox knows where every building, wall and gate stands, in metres. A
tabletop wants lines that block sight, doors that open in them, and lights.
These hold the translation: the units, which shapes become which kind of
obstacle, and -- the part it would be easiest to get wrong and nobody would
notice -- that the exporter does not invent lighting the simulation never
claimed.
"""

from __future__ import annotations

import math

import pytest

from world.vtt_export import (
    DEFAULT_PIXELS_PER_GRID, FORGE_LIGHT_RADIUS_M, GRID_PRESETS_METRES,
    filename, foundry_scene, plan, universal_vtt,
)


def _poly(kind, points):
    ring = list(points) + [list(points[0])]
    return {"type": "Feature", "properties": {"kind": kind},
            "geometry": {"type": "Polygon", "coordinates": [ring]}}


def _line(kind, points):
    return {"type": "Feature", "properties": {"kind": kind},
            "geometry": {"type": "LineString", "coordinates": list(points)}}


def _hamlet():
    """A walled yard 60 x 40 metres with a gate, a house, a forge, a fence."""
    return {
        "type": "FeatureCollection",
        "metadata": {"schema_version": 1,
                     "coordinate_system": "local_metres_y_down"},
        "features": [
            _poly("wall", [[0, 0], [60, 0], [60, 40], [0, 40]]),
            _line("gate", [[28, 0], [34, 0]]),
            _poly("house", [[8, 8], [20, 8], [20, 18], [8, 18]]),
            _poly("forge", [[46, 24], [56, 24], [56, 34], [46, 34]]),
            _line("fence", [[8, 26], [26, 26]]),
            _line("road", [[31, 0], [31, 40]]),
        ],
    }


# --- units ------------------------------------------------------------------

def test_metres_become_tabletop_squares_at_five_feet_by_default():
    document = universal_vtt(_hamlet())
    # 60 m across a 1.524 m square is 39.4, and a map is whole squares.
    assert document["resolution"]["map_size"] == {"x": 40, "y": 27}
    assert document["resolution"]["pixels_per_grid"] == DEFAULT_PIXELS_PER_GRID


@pytest.mark.parametrize("grid,expected", [("5ft", 40), ("10ft", 20),
                                           ("1m", 60), ("2m", 30)])
def test_a_table_that_plays_in_other_units_gets_them(grid, expected):
    assert universal_vtt(_hamlet(), grid=grid)["resolution"]["map_size"]["x"] == expected


def test_an_unknown_grid_is_refused_by_name():
    with pytest.raises(ValueError, match="Choose a grid of"):
        universal_vtt(_hamlet(), grid="furlong")


def test_a_custom_square_is_allowed_but_not_an_absurd_one():
    assert universal_vtt(_hamlet(), grid=3.0)["resolution"]["map_size"]["x"] == 20
    for bad in (0.01, 1000.0):
        with pytest.raises(ValueError, match="between 0.1 and 100"):
            universal_vtt(_hamlet(), grid=bad)


def test_the_map_starts_at_its_own_origin():
    """A settlement is drawn around zero, and half of it off the top-left of a
    tabletop would be a map nobody can use."""
    shifted = _hamlet()
    for feature in shifted["features"]:
        geometry = feature["geometry"]
        rings = (geometry["coordinates"] if geometry["type"] == "LineString"
                 else geometry["coordinates"][0])
        for point in rings:
            point[0] -= 500
            point[1] -= 300

    document = universal_vtt(shifted)
    points = [point for ring in document["line_of_sight"] for point in ring]
    assert min(p["x"] for p in points) == 0
    assert min(p["y"] for p in points) == 0
    assert document["resolution"]["map_size"] == {"x": 40, "y": 27}


# --- what becomes what ------------------------------------------------------

def test_buildings_and_walls_block_sight_and_fences_only_block_bodies():
    document = universal_vtt(_hamlet())
    # Town wall, house and forge; the gate is a door, not a wall.
    assert len(document["line_of_sight"]) == 3
    # A waist-high fence stops a cart, not a line of sight.
    assert len(document["objects_line_of_sight"]) == 1


def test_a_road_is_not_an_obstacle():
    document = universal_vtt(_hamlet())
    walls = len(document["line_of_sight"]) + len(document["objects_line_of_sight"])
    assert walls == 4, "the road must not have become a wall"


def test_a_gate_becomes_a_door_that_can_be_opened():
    document = universal_vtt(_hamlet())
    assert len(document["portals"]) == 1
    portal = document["portals"][0]
    assert portal["closed"] is True
    assert portal["freestanding"] is False
    # A gate drawn along the south wall lies flat.
    assert abs(portal["rotation"]) < 1e-9
    first, second = portal["bounds"]
    assert portal["position"]["x"] == pytest.approx(
        (first["x"] + second["x"]) / 2)


def test_a_gate_drawn_as_a_footprint_is_spanned_across_its_opening():
    """Its longest side is the way through, not the thickness of the arch."""
    gate = _poly("gate", [[0, 0], [12, 0], [12, 2], [0, 2]])
    document = universal_vtt({
        "type": "FeatureCollection",
        "features": [_poly("wall", [[0, 0], [40, 0], [40, 40], [0, 40]]), gate],
    })
    first, second = document["portals"][0]["bounds"]
    span = math.hypot(second["x"] - first["x"], second["y"] - first["y"])
    thickness = 2 / GRID_PRESETS_METRES["5ft"]
    assert span > thickness * 2


# --- lighting, and the restraint around it ----------------------------------

def test_a_forge_is_a_light_because_a_forge_is_a_fire():
    document = universal_vtt(_hamlet())
    assert len(document["lights"]) == 1
    light = document["lights"][0]
    assert light["range"] == pytest.approx(
        FORGE_LIGHT_RADIUS_M / GRID_PRESETS_METRES["5ft"])
    assert light["shadows"] is True
    # Placed in the middle of the forge, not at a corner of it.
    assert 30 < light["position"]["x"] < 36


def test_nothing_else_is_given_a_light_it_never_had():
    """The exporter must not hang a lantern on every door. A referee who finds
    invented lighting cannot trust the walls either."""
    lit = {"type": "FeatureCollection", "features": [
        _poly(kind, [[0, 0], [10, 0], [10, 10], [0, 10]])
        for kind in ("house", "temple", "market", "chapel", "shrine",
                     "gatehouse", "tower", "hall")
    ]}
    assert universal_vtt(lit)["lights"] == []


def test_the_plan_says_out_loud_that_lighting_is_not_modelled():
    note = plan(_hamlet())["lighting_note"]
    assert "forges" in note.lower()
    assert "yours to place" in note


def test_the_plan_counts_what_the_export_will_contain():
    counted = plan(_hamlet())["counts"]
    document = universal_vtt(_hamlet())
    assert counted["walls"] == len(document["line_of_sight"])
    assert counted["objects"] == len(document["objects_line_of_sight"])
    assert counted["doors"] == len(document["portals"])
    assert counted["lights"] == len(document["lights"])


# --- the documents themselves -----------------------------------------------

def test_the_universal_document_is_the_shape_importers_read():
    document = universal_vtt(_hamlet())
    assert document["format"] == 0.3
    assert set(document) == {
        "format", "resolution", "line_of_sight", "objects_line_of_sight",
        "portals", "environment", "lights"}
    assert document["resolution"]["map_origin"] == {"x": 0, "y": 0}
    assert document["environment"] == {"baked_lighting": True,
                                       "ambient_light": "ffffffff"}


def _png(width, height):
    import io

    from PIL import Image
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), (90, 110, 90)).save(buffer, format="PNG")
    return buffer.getvalue()


def test_a_map_image_travels_with_the_geometry_when_one_is_supplied():
    import base64
    png = _png(400, 270)
    document = universal_vtt(_hamlet(), image_png=png)
    assert base64.b64decode(document["image"]) == png
    # And is simply absent otherwise, rather than an empty string a reader
    # would try to decode.
    assert "image" not in universal_vtt(_hamlet())


def test_the_declared_density_is_the_image_it_was_given_not_a_wish():
    """Declaring 100 pixels a square over a 2,048-pixel render of a 436-square
    village misplaces nothing -- both are in grid units -- but it describes a
    sharpness the file does not contain, and every importer upscales to it."""
    # 40 squares wide; a 400-pixel image is ten pixels a square.
    document = universal_vtt(_hamlet(), image_png=_png(400, 270),
                             pixels_per_grid=100)
    assert document["resolution"]["map_size"]["x"] == 40
    assert document["resolution"]["pixels_per_grid"] == 10


def test_without_an_image_the_caller_chooses_the_density():
    document = universal_vtt(_hamlet(), pixels_per_grid=140)
    assert document["resolution"]["pixels_per_grid"] == 140


def test_a_map_too_large_for_a_tabletop_says_so_rather_than_surprising_anyone():
    wide = {"type": "FeatureCollection", "features": [
        _poly("wall", [[0, 0], [800, 0], [800, 600], [0, 600]])]}
    notes = plan(wide)["notes"]
    assert notes and "squares" in notes[0]
    assert "ten-foot grid" in notes[0]
    # A village-sized map passes without a lecture.
    assert plan(_hamlet())["notes"] == []


def test_foundry_measures_in_pixels_and_marks_its_doors():
    scene = foundry_scene(_hamlet(), name="Ashford")
    assert scene["name"] == "Ashford"
    assert scene["width"] == 40 * DEFAULT_PIXELS_PER_GRID
    assert scene["height"] == 27 * DEFAULT_PIXELS_PER_GRID
    assert scene["grid"]["size"] == DEFAULT_PIXELS_PER_GRID
    assert scene["grid"]["units"] == "ft"
    assert scene["grid"]["distance"] == pytest.approx(5.0, abs=0.01)
    doors = [wall for wall in scene["walls"] if wall["door"] == 1]
    assert len(doors) == 1
    # Closed rings become segments, so there are more walls than there were
    # shapes; every one carries four coordinates.
    assert len(scene["walls"]) > 4
    assert all(len(wall["c"]) == 4 for wall in scene["walls"])


def test_a_metric_table_is_told_it_is_metric_rather_than_given_feet():
    scene = foundry_scene(_hamlet(), grid="1m")
    assert scene["grid"]["units"] == "m"
    assert scene["grid"]["distance"] == pytest.approx(1.0)


def test_foundry_scenes_announce_where_they_came_from():
    scene = foundry_scene(_hamlet())
    assert scene["flags"]["cartovox"]["generator"] == "cartovox-vtt"
    assert scene["tokenVision"] is True and scene["globalLight"] is False


def test_a_scenes_hotspots_become_foundry_map_notes():
    scene = foundry_scene(_hamlet(), pins=[dict(id="h1", label="Old well", x=50, y=100, text="The cellar")])
    note, = scene["notes"]
    assert note["text"] == "Old well" and note["entryId"] is None
    # Placed on the sheet (the map's extent), which can stop short of the
    # last whole square; never off the scene.
    from world.vtt_export import _extent
    x0, _y0, x1, _y1 = _extent(_hamlet()["features"])
    assert note["x"] == pytest.approx((x1 - x0) / 1.524 * 100 / 2, abs=.01)
    assert note["y"] <= scene["height"] - 1
    assert note["flags"]["cartovox"] == {"hotspot": "h1", "leads_to": "The cellar"}
    assert foundry_scene(_hamlet())["notes"] == []


# --- refusals ---------------------------------------------------------------

def test_geometry_that_is_not_a_feature_collection_is_refused():
    for bad in ({}, {"type": "Feature"}, {"type": "FeatureCollection"},
                None, []):
        with pytest.raises((ValueError, TypeError)):
            universal_vtt(bad)


def test_a_settlement_with_no_shapes_says_so():
    with pytest.raises(ValueError, match="no geometry"):
        universal_vtt({"type": "FeatureCollection", "features": []})


def test_an_unusable_pixel_density_is_refused():
    for bad in (2, 4096):
        with pytest.raises(ValueError, match="between 20 and 512"):
            universal_vtt(_hamlet(), pixels_per_grid=bad)


def test_a_download_is_named_for_the_place_and_the_format():
    assert filename("Ashford by the Sea", "dd2vtt") == "ashford-by-the-sea.dd2vtt"
    assert filename("Ashford", "foundry") == "ashford.json"
    assert filename("", "dd2vtt") == "settlement.dd2vtt"
    assert filename("???", "dd2vtt") == "settlement.dd2vtt"
    # Two scenes named in another alphabet were one file name.
    assert filename("Стара вежа", "foundry") == "стара-вежа.json"


def test_the_route_offers_all_tabletop_formats_and_a_plan():
    from pathlib import Path
    source = (Path(__file__).resolve().parents[1] / "studio_routes"
              / "actions.py").read_text(encoding="utf-8")
    assert '"/api/vtt-export", post_vtt_export' in source
    # 1.0.2 adds Fantasy Grounds Unity, Owlbear Rodeo and Roll20 (e9934035a).
    assert '{"dd2vtt", "foundry", "atlas", "plan", "fgu", "owlbear", "roll20", "picture"}' in source


def _foundry_json(result):
    """The scene.json of a Foundry module the route answered."""
    import base64
    import io
    import json as jsonlib
    import zipfile
    assert result.status == 200, result.body
    archive = zipfile.ZipFile(io.BytesIO(base64.b64decode(result.body["data_url"].split(",", 1)[1])))
    return jsonlib.loads(archive.read(next(n for n in archive.namelist() if n.endswith("/scene.json"))))


def _scene_appearance(objects, lights=(), lighting=False, **scene):
    from world.cartography import DEFAULTS
    from world.map_scene import clean
    appearance = {**DEFAULTS, "objects": list(objects)}
    appearance["scene"] = clean({"columns": 20, "cell_size": 5, "unit": "ft", "canvas": "wide", **scene})
    appearance["lighting"] = {**DEFAULTS["lighting"], "enabled": lighting, "lights": list(lights)}
    return appearance


def _shape(**values):
    from world.map_objects import DEFAULT
    return {**DEFAULT, "id": values.pop("id", "shape"), **values}


def test_a_scene_exports_its_tall_shapes_as_walls_low_ones_as_objects_and_its_lamps():
    from world.vtt_export import scene_features, scene_plan
    wall = _shape(id="wall", kind="path", points=[[-1, 0], [1, 0]], x=50, y=50, size=20, height=10)   # 10 ft
    table = _shape(id="table", kind="rectangle", x=25, y=25, size=4, height=3)                          # 3 ft
    rug = _shape(id="rug", kind="rectangle", x=75, y=75, size=6, height=0)
    lamp = {"id": "lamp", "name": "Brazier", "x": 50, "y": 25, "radius": 10, "intensity": .8,
            "softness": .7, "color": "#ffaa33"}
    appearance = _scene_appearance([wall, table, rug], [lamp], lighting=True)
    geojson, extent, square, lights = scene_features(appearance)
    kinds = sorted(feature["properties"]["kind"] for feature in geojson["features"])
    assert kinds == ["fence", "wall"]
    # 20 squares of 5 ft across a 2:1 sheet.
    assert square == pytest.approx(1.524) and extent == pytest.approx((0, 0, 20 * 1.524, 10 * 1.524))
    document = universal_vtt(geojson, grid=square, extent=extent, lights_m=lights)
    assert document["resolution"]["map_size"] == {"x": 20, "y": 10}
    # The wall runs across the middle of the sheet, a tenth of its width each way.
    (line,) = document["line_of_sight"]
    assert [round(point["x"], 3) for point in line] == [8.0, 12.0]
    assert all(point["y"] == pytest.approx(5.0) for point in line)
    assert len(document["objects_line_of_sight"]) == 1
    (light,) = document["lights"]
    assert light["position"] == pytest.approx({"x": 10.0, "y": 2.5})
    assert light["range"] == pytest.approx(2.0) and light["color"] == "ffffaa33"
    foundry = foundry_scene(geojson, name="Hall", grid=square, extent=extent, lights_m=lights)
    assert foundry["grid"]["units"] == "ft" and foundry["grid"]["distance"] == pytest.approx(5.0)
    assert foundry["lights"][0]["config"]["color"] == "#ffaa33"
    assert scene_plan(appearance)["counts"] == {"walls": 1, "objects": 1, "doors": 0, "lights": 1,
                                                "difficult": 0, "areas": 0}


def test_hidden_shapes_and_lights_that_are_off_are_left_out():
    from world.vtt_export import scene_features
    hidden = _shape(id="gone", kind="rectangle", height=12, visible=False)
    grouped = _shape(id="grouped", kind="rectangle", height=12, group="annex")
    lamp = {"id": "lamp", "name": "Lamp", "x": 10, "y": 10, "radius": 5, "intensity": 1,
            "softness": .5, "color": "#ffffff"}
    appearance = _scene_appearance([hidden, grouped], [lamp], lighting=False)
    appearance["object_groups"] = {"annex": {"visible": False, "locked": False}}
    geojson, _extent, _square, lights = scene_features(appearance)
    assert geojson["features"] == [] and lights == []


def test_the_route_reads_a_saved_scene(tmp_path, monkeypatch):
    import base64
    import json as jsonlib
    from studio_routes.actions import post_vtt_export
    from world import map_documents as docs, scene_projects as scenes
    monkeypatch.setattr(scenes, "data_root", lambda: tmp_path)
    scene = scenes.create("Guard room")
    folder = scenes.resolve(scene["id"])
    value = docs.read_document(folder, "composition")
    value["settings"]["appearance"]["objects"] = [
        _shape(id="wall", kind="path", points=[[-1, 0], [1, 0]], x=50, y=50, size=20, height=10)]
    docs.save_document(folder, value)
    planned = post_vtt_export({"format": "plan", "scene_id": scene["id"]}, {}, {})
    assert planned.status == 200 and planned.body["counts"]["walls"] == 1
    result = post_vtt_export({"format": "dd2vtt", "scene_id": scene["id"]}, {}, {})
    assert result.status == 200 and result.body["name"] == "guard-room.dd2vtt"
    document = jsonlib.loads(base64.b64decode(result.body["data_url"].split(",", 1)[1]))
    assert len(document["line_of_sight"]) == 1
    missing = post_vtt_export({"format": "dd2vtt", "scene_id": "scene_" + "0" * 32}, {}, {})
    assert missing.status in (400, 404)


def test_a_foundry_scene_carries_the_tables_tokens_and_areas(tmp_path, monkeypatch):
    import base64
    import json as jsonlib
    from studio_routes.actions import post_vtt_export
    from world import scene_projects as scenes, tabletop
    from test_tabletop import act
    monkeypatch.setattr(scenes, "data_root", lambda: tmp_path)
    identifier = scenes.create("Ambush")["id"]
    act(identifier, "options", snap=False)
    act(identifier, "token", token=dict(name="Hidden ogre", label="Ogre", kind="npc", x=50, y=50, size=2))
    act(identifier, "token", token=dict(name="Aldra", label="Aldra", kind="party", x=25, y=25, visible=True))
    act(identifier, "template", template=dict(shape="circle", x=50, y=50, to_x=60, to_y=50))
    act(identifier, "template", template=dict(shape="cone", x=25, y=25, to_x=25, to_y=45))
    result = post_vtt_export({"format": "foundry", "scene_id": identifier, "table_drawings": True, "table_notes": True,
                              "pixels_per_grid": 20}, {}, {})
    scene = _foundry_json(result)
    ogre, aldra = scene["tokens"]
    size = scene["grid"]["size"]
    assert ogre["hidden"] is True and ogre["disposition"] == -1 and aldra["disposition"] == 1
    # Token positions are their top-left corner; the ogre stands two squares wide in the middle.
    assert ogre["x"] + size == pytest.approx(scene["width"] / 2) and ogre["width"] == 2
    circle, cone = scene["templates"]
    assert circle["t"] == "circle" and circle["distance"] == pytest.approx(scene["width"] / 10 / size * scene["grid"]["distance"])
    assert cone["t"] == "cone" and cone["direction"] == pytest.approx(90)
    assert not any(tabletop.foundry_pieces(scenes.create("Empty")["id"], 100, 100, 10, 5).values())


def test_a_foundry_scene_carries_the_tables_drawings_notes_and_marked_areas(tmp_path, monkeypatch):
    import base64
    import io
    import json as jsonlib
    import zipfile
    from PIL import Image
    from studio_routes.actions import post_vtt_export
    from world import scene_projects as scenes
    from world.vtt_export import for_foundry_v12
    from test_tabletop import act
    monkeypatch.setattr(scenes, "data_root", lambda: tmp_path)
    identifier = scenes.create("Ambush")["id"]
    act(identifier, "options", snap=False)
    act(identifier, "draw", drawing=dict(points=[[10, 10], [20, 30]], color="#ff0000", width=4))
    act(identifier, "pin", pin=dict(title="Carved warning", text="Turn back", x=40, y=60, shown=True))
    act(identifier, "pin", pin=dict(title="Trapdoor", text="The GM's secret", x=70, y=20))
    act(identifier, "template", template=dict(shape="circle", x=50, y=50, to_x=60, to_y=50, label="Difficult terrain"))
    act(identifier, "template", template=dict(shape="line", x=20, y=80, to_x=40, to_y=80, label="Fire"))
    act(identifier, "template", template=dict(shape="cone", x=20, y=20, to_x=30, to_y=20))
    result = post_vtt_export({"format": "foundry", "scene_id": identifier, "table_drawings": True, "table_notes": True,
                              "pixels_per_grid": 20}, {}, {})
    scene = _foundry_json(result)
    width, height = scene["width"], scene["height"]
    (stroke,) = scene["drawings"]
    assert stroke["shape"]["type"] == "p" and stroke["strokeColor"] == "#ff0000"
    assert (stroke["x"], stroke["y"]) == (pytest.approx(width / 10), pytest.approx(height / 10))
    assert stroke["shape"]["points"][:2] == [0, 0] and stroke["shape"]["points"][2] == pytest.approx(width / 10, abs=.01)
    titles = [note["text"] for note in scene["notes"]]
    assert "Carved warning" in titles and "Trapdoor" in titles
    # Every area keeps its measured template; the marked ones are Regions too.
    assert len(scene["templates"]) == 3
    terrain, fire = scene["regions"][-2:]
    assert terrain["name"] == "Difficult terrain" and terrain["shapes"][0]["type"] == "circle"
    assert terrain["shapes"][0]["radius"] == pytest.approx(width / 10)
    assert terrain["behaviors"][0]["type"] == "modifyMovementCost"
    assert fire["name"] == "Fire" and fire["behaviors"] == [] and fire["shapes"][0]["type"] == "polygon"
    assert all(row["behaviors"] == [] for row in for_foundry_v12(scene)["regions"])
    # In the module, a note shown to the players opens a journal they may read.
    archive = zipfile.ZipFile(io.BytesIO(base64.b64decode(result.body["data_url"].split(",", 1)[1])))
    content = jsonlib.loads(archive.read(next(n for n in archive.namelist() if n.endswith("/content.json"))))
    journals = {row["name"]: row for row in content["journals"]}
    assert journals["Carved warning"]["ownership"] == {"default": 2}
    assert "Turn back" in journals["Carved warning"]["pages"][0]["text"]["content"]
    assert journals["Trapdoor"]["ownership"] == {"default": 0}
    assert len(content["scenes"][0]["document"]["drawings"]) == 1


def test_a_scene_door_is_exported_across_its_opening_in_its_state():
    from world.vtt_export import scene_features, scene_plan
    # Two wall runs with a gap between x 45% and 55%, and a door across it.
    left = _shape(id="left", kind="path", points=[[-1, 0], [1, 0]], x=30, y=50, size=30, height=10)
    right = _shape(id="right", kind="path", points=[[-1, 0], [1, 0]], x=70, y=50, size=30, height=10)
    doors = [_shape(id=f"door-{state}", kind="door", x=50, y=50, size=10, door_state=state)
             for state in ("closed", "open", "locked", "secret")]
    appearance = _scene_appearance([left, right, *doors])
    geojson, extent, square, _lights = scene_features(appearance)
    assert sorted(f["properties"]["kind"] for f in geojson["features"]).count("door") == 4
    assert scene_plan(appearance)["counts"]["doors"] == 4
    document = universal_vtt(geojson, grid=square, extent=extent)
    closed = [portal["closed"] for portal in document["portals"]]
    assert closed == [True, False, True, True]
    # The door spans the gap: a tenth of the 20-square sheet, centred on it.
    (first, second) = document["portals"][0]["bounds"]
    assert [round(first["x"], 3), round(second["x"], 3)] == [9.0, 11.0]
    foundry = foundry_scene(geojson, grid=square, extent=extent)
    doors_in_foundry = [(wall["door"], wall["ds"]) for wall in foundry["walls"] if wall["door"]]
    assert doors_in_foundry == [(1, 0), (1, 1), (1, 2), (2, 0)]


def test_a_door_state_is_checked_on_both_sides():
    import json
    import shutil
    import subprocess
    from pathlib import Path
    from world import cartography, render_studio as rs
    from world.map_objects import DEFAULT, clean_objects
    assert DEFAULT["door_state"] == "closed"
    with pytest.raises(ValueError):
        clean_objects([_shape(id="bad", kind="door", door_state="ajar")])
    node = shutil.which("node")
    if not node:
        pytest.skip("node is required")
    script = '''
      const api=require(process.argv[1]),catalog=JSON.parse(process.argv[2]);
      const valid=api.validate([{id:'door',kind:'door',door_state:'locked'}],catalog);
      let rejected=false;try{api.validate([{id:'bad',kind:'door',door_state:'ajar'}],catalog);}catch(_){rejected=true;}
      if(!rejected)throw Error('Accepted an unknown door state');
      process.stdout.write(JSON.stringify(valid));
    '''
    module = Path(__file__).resolve().parents[1] / "web/render-objects.js"
    result = subprocess.run([node, "-e", script, str(module), json.dumps(rs.catalog())],
                            text=True, capture_output=True, check=True)
    assert json.loads(result.stdout) == clean_objects([{"id": "door", "kind": "door",
                                                        "door_state": "locked"}])


def test_a_tabletop_map_is_the_floor_the_scene_shows():
    from world.map_objects import LAYER_DEFAULT
    from world.vtt_export import scene_features, scene_plan
    ground = _shape(id="ground", kind="path", points=[[-1, 0], [1, 0]], x=50, y=30, size=20, height=10)
    upper = _shape(id="upper", kind="path", points=[[-1, 0], [1, 0]], x=50, y=70, size=20, height=10,
                   layer="upper")
    door = _shape(id="trap", kind="door", x=20, y=50, size=4, layer="upper")
    appearance = _scene_appearance([ground, upper, door])
    appearance["object_layers"] = [dict(LAYER_DEFAULT), {**LAYER_DEFAULT, "id": "upper", "name": "Up", "level": 1}]
    names = lambda: sorted(f["properties"]["name"] for f in scene_features(appearance)[0]["features"])
    assert names() == [ground["name"]]
    appearance["scene"]["level"] = 1
    assert names() == sorted([upper["name"], door["name"]])
    assert scene_plan(appearance)["counts"]["doors"] == 1


def test_every_floor_is_its_own_universal_vtt_map_with_its_own_picture():
    import io
    import json
    import zipfile
    from PIL import Image
    from world.map_objects import LAYER_DEFAULT
    from world.vtt_export import every_floor, filename, floors
    ground = _shape(id="ground", kind="path", points=[[-1, 0], [1, 0]], x=50, y=30, size=20, height=10)
    cellar = _shape(id="cellar", kind="door", x=20, y=50, size=4, layer="cellar")
    appearance = _scene_appearance([ground, cellar])
    appearance["object_layers"] = [dict(LAYER_DEFAULT), {**LAYER_DEFAULT, "id": "cellar", "name": "Cellar", "level": -1}]
    assert floors(appearance) == [-1, 0]
    drawn = []

    def picture(level):
        drawn.append(level)
        buffer = io.BytesIO()
        Image.new("RGB", (400, 200), "#202020" if level else "#c0c0c0").save(buffer, "PNG")
        return buffer.getvalue()

    archive = zipfile.ZipFile(io.BytesIO(every_floor(appearance, picture, "Old Mill")))
    assert drawn == [-1, 0]
    assert sorted(archive.namelist()) == ["old-mill-cellar-1.dd2vtt", "old-mill-ground.dd2vtt"]
    cellar_map = json.loads(archive.read("old-mill-cellar-1.dd2vtt"))
    ground_map = json.loads(archive.read("old-mill-ground.dd2vtt"))
    assert len(cellar_map["portals"]) == 1 and not cellar_map["line_of_sight"]
    assert not ground_map["portals"] and len(ground_map["line_of_sight"]) == 1
    assert cellar_map["image"] != ground_map["image"]
    assert filename("Old Mill", "floors_zip") == "old-mill.floors.zip"


def test_a_foundry_scene_with_its_picture_sets_its_own_background(tmp_path, monkeypatch):
    import base64
    import io
    import json as jsonlib
    import zipfile
    from PIL import Image
    from studio_routes.actions import post_vtt_export
    from world import scene_projects as scenes
    monkeypatch.setattr(scenes, "data_root", lambda: tmp_path)
    identifier = scenes.create("Crypt of Ash")["id"]
    # The editor's preview, if a page still sends one, is not the picture:
    # the scene is drawn on the server at its squares times the pixels asked.
    picture = io.BytesIO()
    Image.new("RGB", (64, 32), "#806040").save(picture, "PNG")
    image_url = "data:image/png;base64," + base64.b64encode(picture.getvalue()).decode()
    result = post_vtt_export({"format": "foundry", "scene_id": identifier, "name": "Crypt of Ash",
                              "image_data_url": image_url, "pixels_per_grid": 20}, {}, {})
    assert result.status == 200
    assert result.body["name"] == "crypt-of-ash.foundry.zip"
    archive = zipfile.ZipFile(io.BytesIO(base64.b64decode(result.body["data_url"].split(",", 1)[1])))
    # One folder, the module itself: unzipped into Data/modules it installs.
    roots = {name.split("/", 1)[0] for name in archive.namelist()}
    assert len(roots) == 1
    module_id = roots.pop()
    manifest = jsonlib.loads(archive.read(f"{module_id}/module.json"))
    assert manifest["id"] == module_id and manifest["esmodules"] == ["importer.js"]
    assert manifest["title"] == "CartoVox scene: Crypt of Ash"
    importer = archive.read(f"{module_id}/importer.js").decode()
    assert module_id in importer and "__CARTOVOX_" not in importer
    # The scene module's menu imports a scene; the world module keeps its words.
    assert "IMPORT_TITLE = 'Import CartoVox scene'" in importer
    from world.foundry_module import importer_script
    world_importer = importer_script("cartovox-world", "2 maps").decode()
    assert "IMPORT_TITLE = 'Import CartoVox world'" in world_importer and "__CARTOVOX_" not in world_importer
    content = jsonlib.loads(archive.read(f"{module_id}/content.json"))
    assert content["module"] == module_id and len(content["scenes"]) == 1
    scene = content["scenes"][0]["document"]
    source = scene["background"]["src"]
    assert source.startswith(f"modules/{module_id}/maps/crypt-of-ash-") and source.endswith(".png")
    # The picture is in the module at exactly the path the scene names, and
    # is exactly the scene's size: its squares times its grid.
    with Image.open(io.BytesIO(archive.read(source.removeprefix("modules/")))) as drawn:
        assert drawn.size == (scene["width"], scene["height"]) != (64, 32)
    assert scene["width"] % scene["grid"]["size"] == 0 and scene["grid"]["size"] == 20
    assert result.body["pixels_per_grid"] == 20
    assert scene["_id"].isalnum() and len(scene["_id"]) == 16
    assert jsonlib.loads(archive.read(f"{module_id}/scene.json"))["background"]["src"] == source
    assert "Data/modules" in archive.read(f"{module_id}/README.txt").decode()
    # The same scene exported again is the same module, so it updates in place.
    again = post_vtt_export({"format": "foundry", "scene_id": identifier, "name": "Crypt of Ash",
                             "pixels_per_grid": 20}, {}, {})
    archive = zipfile.ZipFile(io.BytesIO(base64.b64decode(again.body["data_url"].split(",", 1)[1])))
    assert {name.split("/", 1)[0] for name in archive.namelist()} == {module_id}


def test_a_foundry_scene_modules_notes_open_their_own_journals():
    import io
    import json as jsonlib
    import zipfile
    from world.vtt_export import foundry_bundle, foundry_scene
    geojson = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "geometry": {"type": "LineString", "coordinates": [[0, 0], [10, 0]]},
         "properties": {"kind": "wall"}}]}
    pins = [dict(id="gate", label="Gate", x=10, y=20, text="The Old Road"),
            dict(id="well", label="Well", x=99.9, y=99.9, text="")]
    document = foundry_scene(geojson, name="Yard", extent=(0, 0, 10, 10), pins=pins)
    archive = zipfile.ZipFile(io.BytesIO(foundry_bundle(document, b"picture", "Yard", "scene-1")))
    module_id = archive.namelist()[0].split("/", 1)[0]
    content = jsonlib.loads(archive.read(f"{module_id}/content.json"))
    journals = {row["key"]: row for row in content["journals"]}
    scene = content["scenes"][0]["document"]
    # What the importer checks (assets/foundry/importer.js content()).
    assert [note["key"] for note in scene["notes"]] == ["hotspot:gate", "hotspot:well"]
    for note in scene["notes"]:
        assert note["journal"] in journals and "entryId" not in note
        assert 0 <= note["x"] < scene["width"] and 0 <= note["y"] < scene["height"]
    assert "The Old Road" in journals["hotspot:gate"]["pages"][0]["text"]["content"]
    assert all(row["sceneLinks"] == ["scene"] for row in content["journals"])
    assert scene["walls"] and content["scenes"][0]["journal"] == "scene"


def test_difficult_ground_and_named_areas_become_foundry_regions():
    from world.vtt_export import DIFFICULT_COST, for_foundry_v12, scene_features, scene_plan, scene_regions
    square = [[-1, -1], [1, -1], [1, 1], [-1, 1]]
    water = _shape(id="pool", kind="polygon", name="Shallow water", points=square, x=25, y=50, size=5,
                   fill="#8cb7c2", texture="scene-texture-water")
    snow = _shape(id="snow", kind="polygon", name="Deep snow", points=square, x=50, y=50, size=5)
    shrine = _shape(id="shrine", kind="polygon", name="The Drowned Shrine", points=square, x=75, y=50, size=5)
    floor = _shape(id="floor", kind="polygon", name="Stone floor", points=square, x=50, y=20, size=5)
    rubble = _shape(id="rubble", kind="rubble", name="Rubble", x=10, y=10, size=2, height=0.3)
    room = _shape(id="roomfloor-a_0", kind="rectangle", name="Laundry", x=90, y=90, size=2)
    appearance = _scene_appearance([water, snow, shrine, floor, rubble, room])
    regions = scene_regions(appearance)
    assert [(row["name"], row["terrain"], row["cost"]) for row in regions] == [
        ("Shallow water", "water", DIFFICULT_COST), ("Deep snow", "snow", DIFFICULT_COST),
        ("The Drowned Shrine", "", 1), ("Rubble", "rubble", DIFFICULT_COST)]
    counts = scene_plan(appearance)["counts"]
    assert counts["difficult"] == 3 and counts["areas"] == 1
    geojson, extent, grid, lights = scene_features(appearance)
    scene = foundry_scene(geojson, grid=grid, extent=extent, lights_m=lights, regions_m=regions)
    pool, drift, named, stones = scene["regions"]
    (behaviour,) = pool["behaviors"]
    assert behaviour["type"] == "modifyMovementCost"
    assert behaviour["system"]["difficulties"]["walk"] == DIFFICULT_COST
    assert named["behaviors"] == [] and named["flags"]["cartovox"]["movement_cost"] == 1
    # Shapes are flat pixel lists inside the scene, centred where the area is.
    points = pool["shapes"][0]["points"]
    assert len(points) == 8 and all(0 <= value <= scene["width"] for value in points[::2])
    centre_x = sum(points[::2]) / 4
    assert centre_x == pytest.approx(scene["width"] * .25, rel=.02)
    # Foundry V12 reads the same areas without the cost it does not know.
    older = for_foundry_v12(scene)
    assert [len(row["behaviors"]) for row in older["regions"]] == [0, 0, 0, 0]
    assert older["regions"][0]["flags"]["cartovox"]["movement_cost"] == DIFFICULT_COST
    assert scene["regions"][0]["behaviors"], "the V13 scene keeps its behaviour"


def test_the_foundry_module_keeps_its_compatibility_and_ships_a_v12_scene():
    import io
    import json as jsonlib
    import zipfile
    from world.vtt_export import foundry_bundle
    regions = [{"name": "Mud", "terrain": "mud", "cost": 2, "points": [[1, 1], [4, 1], [4, 4]]}]
    geojson = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "geometry": {"type": "LineString", "coordinates": [[0, 0], [10, 0]]},
         "properties": {"kind": "wall"}}]}
    document = foundry_scene(geojson, name="Yard", extent=(0, 0, 10, 10), regions_m=regions)
    archive = zipfile.ZipFile(io.BytesIO(foundry_bundle(document, b"picture", "Yard", "scene-1")))
    module_id = archive.namelist()[0].split("/", 1)[0]
    manifest = jsonlib.loads(archive.read(f"{module_id}/module.json"))
    assert manifest["compatibility"] == {"minimum": "13", "maximum": "14"}
    full = jsonlib.loads(archive.read(f"{module_id}/scene.json"))
    older = jsonlib.loads(archive.read(f"{module_id}/scene-v12.json"))
    assert full["regions"][0]["behaviors"][0]["type"] == "modifyMovementCost"
    assert older["regions"][0]["behaviors"] == [] and older["regions"][0]["shapes"] == full["regions"][0]["shapes"]
    content = jsonlib.loads(archive.read(f"{module_id}/content.json"))
    assert content["scenes"][0]["document"]["regions"][0]["name"] == "Mud"
    # The importer drops a behaviour type the running Foundry does not know.
    importer = archive.read(f"{module_id}/importer.js").decode()
    assert "CONFIG?.RegionBehavior" in importer and "behavior.type in known" in importer
    assert "scene-v12.json" in archive.read(f"{module_id}/README.txt").decode()


@pytest.mark.parametrize("kind, member, wall", [("fgu", "db.xml", "<occluder><id>1</id><points>"),
                                                ("owlbear", "scene.json", '"layer": "FOG"'),
                                                ("roll20", "roll20-dynamic-lighting.js", '"walls": [\n')])
def test_a_saved_scene_exports_for_fantasy_grounds_owlbear_and_roll20(tmp_path, monkeypatch, kind, member, wall):
    # Scene Studio's own walls, doors and pins reach the three newer tabletops
    # (UI audit 2.7), on the scene's picture drawn on the server at its
    # squares times the pixels asked (CS-1): whatever picture a page sends.
    import base64
    import io
    import zipfile
    from PIL import Image
    from studio_routes.actions import post_vtt_export
    from world import map_documents as docs, scene_projects as scenes
    from test_tabletop import act
    monkeypatch.setattr(scenes, "data_root", lambda: tmp_path)
    scene = scenes.create("Guard room")
    folder = scenes.resolve(scene["id"])
    value = docs.read_document(folder, "composition")
    value["settings"]["appearance"]["objects"] = [
        _shape(id="wall", kind="path", points=[[-1, 0], [1, 0]], x=50, y=50, size=20, height=10)]
    docs.save_document(folder, value)
    act(scene["id"], "pin", pin=dict(title="Trapdoor", text="Under the rug", x=70, y=20))
    picture = io.BytesIO()
    Image.new("RGB", (1003, 1003), (40, 40, 40)).save(picture, format="PNG")
    body = {"format": kind, "scene_id": scene["id"], "table_notes": True, "pixels_per_grid": 20,
            "image_data_url": "data:image/png;base64," + base64.b64encode(picture.getvalue()).decode("ascii")}
    result = post_vtt_export(body, {}, {})
    assert result.status == 200, result.body
    assert result.body["format"] == kind and result.body["name"].startswith("guard-room")
    with zipfile.ZipFile(io.BytesIO(base64.b64decode(result.body["data_url"].split(",", 1)[1]))) as archive:
        text = archive.read(member).decode("utf-8")
        pictures = [Image.open(io.BytesIO(archive.read(name))).size for name in archive.namelist()
                    if name.endswith((".png", ".webp"))]
    # The wall and the table's pinned note went with the picture, and the
    # picture is the scene's 40 squares at 20 pixels (Roll20's at its 70).
    assert "Trapdoor" in text and wall in text
    assert pictures == [(2800, 2800) if kind == "roll20" else (800, 800)]
