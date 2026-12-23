"""Scene Studio's tabletop exports put every wall on the wall the picture draws
(CS-1, audit 13 Dec 2026).

A tabletop lays a Universal VTT wall at its square times the declared pixels a
square. The export used to declare round(width / squares) over the editor's
1K preview and never resize it (1,024 px over 40 squares declared 26: 1,040),
so walls drifted up to half a square off the picture, and Foundry got a
4,000 px scene over a 1,024 px background. And every chair, stool and table
became a sight-blocking wall: a four-room tavern was 1,327 Foundry walls.

Now the picture is drawn on the server from the saved scene at exactly its
whole squares times the chosen pixels a square, so the proof is the drawing
itself: every wall segment, rasterised onto the exported picture, lands on
the dark of a drawn wall.
"""
from __future__ import annotations

import base64
import io
import json
import math
import zipfile
from pathlib import Path

import pytest
from PIL import Image

FIXTURE = Path(__file__).with_name("fixtures") / "scene_audit_rooms.json"


@pytest.fixture
def library(tmp_path, monkeypatch):
    monkeypatch.setenv("CARTOVOX_DATA_DIR", str(tmp_path / "data"))
    from world import scene_projects
    return scene_projects


def _room_set(library, **scene):
    """The audit's hand-drawn room set as a saved scene: a tavern of six round
    tables and 24 stools, a kitchen, a corridor and a bedroom from the room
    tool, four doors, a drawn wall, barrels, beds, chests and two fireplaces."""
    from world import map_documents
    from world.map_objects import DEFAULT
    recorded = json.loads(FIXTURE.read_text(encoding="utf-8"))
    made = library.create("Audit rooms")
    folder = library.resolve(made["id"])
    value = map_documents.read_document(folder, "composition")
    appearance = value["settings"]["appearance"]
    appearance["scene"] = {**recorded["scene"], **scene}
    appearance["lighting"] = recorded["lighting"]
    appearance["objects"] = [{**DEFAULT, **row} for row in recorded["objects"]]
    map_documents.save_document(folder, value)
    return made["id"]


def _dungeon(library):
    """A generated dungeon: the first level of a catacombs site."""
    from world import site_builder
    proposal = site_builder.preview({"kind": "catacombs", "variant": 1})
    made = site_builder.create({"kind": "catacombs", "variant": 1, "token": proposal["token"]})
    return made["levels"][0]["id"]


def _export(identifier, kind="dd2vtt", **extra):
    from studio_routes.actions import post_vtt_export
    result = post_vtt_export({"format": kind, "scene_id": identifier, **extra}, {}, {})
    assert result.status == 200, result.body
    if kind == "plan":
        return result.body, b""
    return result.body, base64.b64decode(result.body["data_url"].split(",", 1)[1])


def _size(data):
    with Image.open(io.BytesIO(data)) as picture:
        return picture.size


def _on_walls(document, dark=90, reach=1):
    """The share of every line-of-sight wall, sampled a pixel at a time at
    square x pixels a square, that falls on a dark (drawn wall) pixel of the
    exported picture, within a pixel for anti-aliasing."""
    import numpy as np
    with Image.open(io.BytesIO(base64.b64decode(document["image"]))) as picture:
        grey = np.asarray(picture.convert("L"))
    ppg = document["resolution"]["pixels_per_grid"]
    hits = total = 0
    for line in document["line_of_sight"]:
        for start, end in zip(line, line[1:]):
            x0, y0, x1, y1 = start["x"] * ppg, start["y"] * ppg, end["x"] * ppg, end["y"] * ppg
            steps = max(1, int(math.hypot(x1 - x0, y1 - y0)))
            for step in range(steps + 1):
                x, y = round(x0 + (x1 - x0) * step / steps), round(y0 + (y1 - y0) * step / steps)
                total += 1
                if 0 <= x < grey.shape[1] and 0 <= y < grey.shape[0]:
                    window = grey[max(0, y - reach):y + reach + 1, max(0, x - reach):x + reach + 1]
                    hits += int((window < dark).any())
    assert total > 500, "too few wall pixels to judge"
    return hits / total


def test_every_dd2vtt_wall_lands_on_a_drawn_wall(library):
    for identifier in (_room_set(library), _dungeon(library)):
        body, data = _export(identifier, pixels_per_grid=50)
        document = json.loads(data)
        squares = document["resolution"]["map_size"]
        assert document["resolution"]["pixels_per_grid"] == body["pixels_per_grid"] == 50
        assert _size(base64.b64decode(document["image"])) == (squares["x"] * 50, squares["y"] * 50)
        assert _on_walls(document) >= 0.9


def test_the_measure_catches_the_old_drift(library):
    """The 1K preview with round(1024 / 40) = 26 pixels declared put a third of
    the room set's walls off the drawn walls (audit overlay 0.67)."""
    body, data = _export(_room_set(library), pixels_per_grid=50)
    document = json.loads(data)
    squares = document["resolution"]["map_size"]["x"]
    with Image.open(io.BytesIO(base64.b64decode(document["image"]))) as picture:
        preview = picture.resize((1024, 1024 * picture.height // picture.width))
    out = io.BytesIO()
    preview.save(out, format="PNG")
    old = {**document, "image": base64.b64encode(out.getvalue()).decode(),
           "resolution": {**document["resolution"], "pixels_per_grid": round(1024 / squares)}}
    assert _on_walls(old) < 0.9 <= _on_walls(document)


@pytest.mark.parametrize("canvas", ["square", "landscape"])
def test_every_exporter_declares_the_grid_its_picture_has(library, canvas):
    """Universal VTT (one floor and every floor), Foundry, Fantasy Grounds,
    Owlbear, Roll20, Atlas and the battle map picture: each picture is its
    squares times its declared pixels a square. A 3:2 sheet of 40 squares is
    26 2/3 squares down, so its picture is padded to 27."""
    identifier = _room_set(library, canvas=canvas)
    ppg = 30
    plan = _export(identifier, "plan", pixels_per_grid=ppg)[0]
    columns, rows = plan["squares"]
    assert (columns, rows) == ((40, 40) if canvas == "square" else (40, 27))
    assert plan["picture"] == {"pixels_per_grid": ppg, "asked": ppg, "width": columns * ppg, "height": rows * ppg}
    whole = (columns * ppg, rows * ppg)

    document = json.loads(_export(identifier, pixels_per_grid=ppg)[1])
    assert document["resolution"]["map_size"] == {"x": columns, "y": rows}
    assert document["resolution"]["pixels_per_grid"] == ppg
    assert _size(base64.b64decode(document["image"])) == whole

    with zipfile.ZipFile(io.BytesIO(_export(identifier, every_floor=True, pixels_per_grid=ppg)[1])) as archive:
        for name in archive.namelist():
            if name.endswith(".dd2vtt"):
                floor = json.loads(archive.read(name))
                assert floor["resolution"]["pixels_per_grid"] == ppg
                assert _size(base64.b64decode(floor["image"])) == whole

    with zipfile.ZipFile(io.BytesIO(_export(identifier, "foundry", pixels_per_grid=ppg)[1])) as archive:
        scene = json.loads(archive.read(next(n for n in archive.namelist() if n.endswith("/scene.json"))))
        background = archive.read(scene["background"]["src"].removeprefix("modules/"))
    assert scene["grid"]["size"] == ppg and (scene["width"], scene["height"]) == whole == _size(background)

    with zipfile.ZipFile(io.BytesIO(_export(identifier, "fgu", pixels_per_grid=ppg)[1])) as archive:
        db = archive.read("db.xml").decode()
        [picture] = [archive.read(n) for n in archive.namelist() if n.endswith(".png")]
    assert f"<gridsize>{ppg},{ppg}</gridsize>" in db and _size(picture) == whole

    with zipfile.ZipFile(io.BytesIO(_export(identifier, "owlbear", pixels_per_grid=ppg)[1])) as archive:
        owlbear = json.loads(archive.read("scene.json"))
        [picture] = [archive.read(n) for n in archive.namelist() if n.endswith(".png")]
    assert owlbear["grid"]["dpi"] == ppg and _size(picture) == whole

    with zipfile.ZipFile(io.BytesIO(_export(identifier, "roll20", pixels_per_grid=ppg)[1])) as archive:
        [picture] = [archive.read(n) for n in archive.namelist() if n.endswith(".webp")]
    assert _size(picture) == (columns * 70, rows * 70)

    with zipfile.ZipFile(io.BytesIO(_export(identifier, "atlas", pixels_per_grid=ppg)[1])) as archive:
        names = archive.namelist()
        state = json.loads(next(archive.read(n) for n in names if n.endswith(".atlasmap")))["state"]
        [picture] = [archive.read(n) for n in names if n.endswith(".png")]
    # Atlas calibrates its grid on the sheet itself, not padded: 40 columns
    # of 30 pixels, 800 down on the 3:2 sheet.
    assert _size(picture) == (1200, 1200 if canvas == "square" else 800)
    assert state["grid"]["size"] == ppg

    body, data = _export(identifier, "picture", pixels_per_grid=ppg)
    assert body["name"].endswith(".png") and _size(data) == whole


def test_a_picture_past_16k_is_drawn_at_fewer_pixels_a_square(library):
    from world import map_documents
    from world.cartography import DEFAULTS
    from world.map_scene import clean
    from world.vtt_export import MAX_PICTURE_SIDE, scene_pixels
    identifier = _room_set(library)
    appearance = {**DEFAULTS, **map_documents.read_document(library.resolve(identifier), "composition")
                  ["settings"]["appearance"]}
    appearance["scene"] = clean({**appearance["scene"], "columns": 100, "canvas": "tall"})
    # 100 x 200 squares: 256 asked, 80 drawn (16,000 px), an even number.
    assert scene_pixels(appearance, 256) == 80 and 200 * 80 <= MAX_PICTURE_SIDE
    assert scene_pixels(appearance, 70) == 70
    # Atlas's own limit, 8K a side and 32 million pixels.
    assert scene_pixels(appearance, 256, side=8192, area=32_000_000) == 40
    for bad in (0, 10, 600, "many"):
        with pytest.raises(ValueError):
            scene_pixels(appearance, bad)


def test_the_room_set_is_a_few_dozen_foundry_walls_and_furniture_blocks_no_sight(library):
    """1,327 walls before, 1,212 of them shorter than 20 px."""
    from world import map_documents
    from world.cartography import DEFAULTS
    from world.map_scene import clean
    from world.vtt_export import foundry_scene, scene_features, universal_vtt
    identifier = _room_set(library)
    with zipfile.ZipFile(io.BytesIO(_export(identifier, "foundry", pixels_per_grid=20)[1])) as archive:
        names = archive.namelist()
        scene = json.loads(archive.read(next(n for n in names if n.endswith("/scene.json"))))
        older = json.loads(archive.read(next(n for n in names if n.endswith("/scene-v12.json"))))
    walls = scene["walls"]
    assert 20 < len(walls) < 60
    # Foundry V11+ (and so the V12 copy) read `sight`; `sense` is gone.
    for row in walls + older["walls"]:
        assert "sense" not in row and {"move", "sight", "light", "sound"} <= set(row)
    # Low obstacles (the barrels) block movement only.
    low = [row for row in walls if row["sight"] == 0]
    assert low and all(row["move"] == 20 and row["light"] == 0 and row["sound"] == 0 for row in low)

    # Stools, tables, beds, chests and the crate are not walls at all; the
    # fireplaces (6 ft) block sight, the barrels (4 ft) only movement.
    appearance = {**DEFAULTS, **map_documents.read_document(library.resolve(identifier), "composition")
                  ["settings"]["appearance"]}
    appearance["scene"] = clean(appearance["scene"])
    geojson, extent, square, lights = scene_features(appearance)
    named = {(row["properties"]["name"], row["properties"]["kind"]) for row in geojson["features"]}
    assert {"Stool", "Round table", "Long table", "Bed", "Chest", "Crate"}.isdisjoint(name for name, _ in named)
    assert ("Fireplace", "wall") in named and ("Barrel", "fence") in named
    # Each barrel is the box it stands in: four movement walls.
    document = universal_vtt(geojson, grid=square, extent=extent)
    assert all(len(line) == 5 for line in document["objects_line_of_sight"])
    assert len(foundry_scene(geojson, grid=square, extent=extent)["walls"]) == len(walls)


def test_a_chair_raised_above_the_furniture_line_is_an_obstacle_again(library):
    from world.cartography import DEFAULTS
    from world.map_objects import DEFAULT
    from world.map_scene import clean
    from world.vtt_export import scene_features
    appearance = {**DEFAULTS, "scene": clean({"columns": 20, "cell_size": 5, "unit": "ft", "canvas": "wide"})}
    chair = {**DEFAULT, "id": "chair", "kind": "chair", "x": 30, "y": 30, "size": 4, "height": 3}
    statue = {**DEFAULT, "id": "throne", "kind": "chair", "x": 60, "y": 30, "size": 4, "height": 4}
    altar = {**DEFAULT, "id": "altar", "kind": "altar", "x": 50, "y": 60, "size": 8, "height": 3}
    appearance["objects"] = [chair, statue, altar]
    geojson, *_ = scene_features(appearance)
    kinds = sorted((row["properties"]["name"] or row["properties"]["kind"], row["properties"]["kind"])
                   for row in geojson["features"])
    # The 3 ft chair is furniture in the picture; one 4 ft tall blocks
    # movement; a 3 ft altar is not loose furniture and blocks movement.
    assert [kind for _name, kind in kinds] == ["fence", "fence"]


def test_movement_only_walls_do_not_blind_the_other_tabletops():
    from world.vtt_exporters import _norm_wall_segments
    rows = _norm_wall_segments([
        {"c": [0, 0, 10, 0], "move": 20, "sight": 20, "light": 20, "sound": 20, "door": 0, "ds": 0},
        {"c": [0, 5, 10, 5], "move": 20, "sight": 0, "light": 0, "sound": 0, "door": 0, "ds": 0},
        {"c": [0, 9, 10, 9], "move": 20, "sight": 20, "light": 20, "sound": 20, "door": 1, "ds": 0},
    ])
    assert [row["kind"] for row in rows] == ["wall", "door"]


def test_a_round_wall_with_a_door_and_rock_rim_exports_its_spine(library):
    from world import map_documents
    from world.map_objects import DEFAULT
    from world.scene_walls import arc_points

    folder = library.create("Round tower")
    root = library.resolve(folder["id"])
    doc = map_documents.read_document(root, "composition")
    face = doc["settings"]["appearance"]
    face["scene"].update(unit="ft", columns=24, cell_size=5, canvas="square", background="#ffffff")
    points = arc_points(dict(centre=[0, 0], radius=1, sweep_deg=360))
    face["objects"] = [dict(DEFAULT, kind="path", name="Tower", id="tower", points=points, size=72, height=10,
                            stroke="#211c17", fill="#362c21", wall=dict(thickness_ft=2, material="wall.cave-rock",
                            rim=191, openings=[dict(kind="door", start=.22, end=.28)]))]
    map_documents.save_document(root, doc)
    _, data = _export(folder["id"], pixels_per_grid=50)
    document = json.loads(data)
    assert _on_walls(document) >= .9
    # No segment bridges the doorway at the bottom of the tower.
    assert all(abs(p['x']-12) > .8 or p['y'] < 18 for line in document['line_of_sight'] for p in line)


def test_city_street_keeps_the_front_door_and_clips_without_a_false_edge_wall(library):
    from world import scene_street

    def feature(kind, points, **properties):
        polygon = kind != 'road'
        return {'type': 'Feature', 'properties': {'kind': kind, **properties},
                'geometry': {'type': 'Polygon' if polygon else 'LineString',
                             'coordinates': [points + points[:1]] if polygon else points}}

    geo = {'type': 'FeatureCollection', 'features': [
        feature('lot', [[-20, -18], [20, -18], [20, 12], [-20, 12]]),
        feature('building', [[-10, -6], [10, -6], [10, 6], [-10, 6]], use='inn'),
        feature('building', [[21, -6], [42, -6], [42, 6], [21, 6]], use='workshop'),
        feature('road', [[-100, 10], [100, 10]], width=4),
        feature('well', [[4, 15], [6, 15], [6, 17], [4, 17]]),
        feature('tree', [[12, 14], [16, 14], [16, 18], [12, 18]])]}
    plan = scene_street.layout(geo, [0, 0], 'old-map')
    objects = plan['objects']
    assert {'Plot', 'Street', 'inn', 'workshop', 'Wall', 'Door'} <= {o['name'] for o in objects}
    assert {'tree_canopy', 'well'} <= {o['kind'] for o in objects}
    assert all(0 <= o['x'] <= 100 and 0 <= o['y'] <= 100 for o in objects)
    doors = [o for o in objects if o['kind'] == 'door']
    assert len(doors) == 1 and doors[0]['y'] > 50 and doors[0]['door_state'] == 'closed'
    assert sum(o['name'] == 'Wall' for o in objects) == 8
    made = scene_street.create({'city': {'city_id': 'city_' + '0'*32, 'viewport': {'centre': [0, 0], 'mpp': .1}},
                                'name': 'The inn', 'geojson': geo, 'look': 'old-map'})
    _, data = _export(made['id'], pixels_per_grid=50)
    document = json.loads(data)
    assert document['resolution']['map_size'] == {'x': 40, 'y': 40}
    assert len(document['portals']) == 1
    assert _on_walls(document) >= .9


@pytest.mark.parametrize('way', [1, -1])
def test_a_street_that_bends_leaves_no_wedge_of_bare_ground(way):
    from world import scene_street
    from world.scene_interiors import _inside
    line = [[-20, 0], [0, 0], [15, 9 * way]]
    geo = {'type': 'FeatureCollection', 'features': [{
        'type': 'Feature', 'properties': {'kind': 'road', 'width': 8},
        'geometry': {'type': 'LineString', 'coordinates': line}}]}
    span, legs = scene_street.SPAN, []
    for o in scene_street.layout(geo, [0, 0], 'old-map')['objects']:
        half = o['size'] * span / 200
        legs.append([[o['x'] * span / 100 + u * half, o['y'] * span / 100 + v * half] for u, v in o['points']])
    # Just inside the outer edge, half way through the bend.
    at = [span / 2 + 3.6 * .267, span / 2 - way * 3.6 * .964]
    assert any(_inside(at, leg) for leg in legs)


def test_street_refuses_a_missing_view_or_non_finite_geometry(library):
    from world import scene_street
    with pytest.raises(ValueError):
        scene_street.create({'city': {'city_id': 'city_' + '0'*32}})
    bad = {'type': 'FeatureCollection', 'features': [
        {'geometry': {'type': 'LineString', 'coordinates': [[1, 1], [float('nan'), 1]]},
         'properties': {'kind': 'road'}}]}
    with pytest.raises(ValueError):
        scene_street.layout(bad, [0, 0], 'old-map')
