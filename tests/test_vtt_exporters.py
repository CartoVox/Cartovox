"""Tests for B13 Native VTT exporters (Fantasy Grounds Unity, Owlbear Rodeo 2.0, Roll20)."""

from __future__ import annotations

import base64
import io
import json
import os
import subprocess
import xml.etree.ElementTree as ET
import zipfile
from PIL import Image
import pytest

from studio_routes.actions import post_vtt_export
from studio_routes.world_exports import get_fgu_module, get_owlbear_pack, get_roll20_pack
from world import vtt_exporters


def _sample_png(width: int = 513, height: int = 387) -> bytes:
    """Create a non-grid-aligned PNG fixture in memory."""
    buf = io.BytesIO()
    Image.new("RGB", (width, height), (36, 58, 72)).save(buf, format="PNG")
    return buf.getvalue()


def _sample_scene_elements():
    walls = [
        {"c": [40, 40, 460, 40], "door": 0, "ds": 0},          # standard wall
        {"c": [460, 40, 460, 340], "door": 1, "ds": 0},        # closed door
        {"c": [460, 340, 40, 340], "door": 1, "ds": 1},        # open door
        {"c": [40, 340, 40, 40], "door": 2, "ds": 0},          # secret door
    ]
    terrain = [
        {"id": "boulder_1", "points": [[180, 120], [260, 120], [240, 210], [170, 200]]},
    ]
    lights = [
        {"x": 200, "y": 180, "bright": 20, "dim": 40, "color": "#ffaa44"},
    ]
    pins = [
        {"id": "room_1", "label": "Watchtower Entry", "body": "Iron portcullis.\n\nTwo guards on duty.", "x": 120, "y": 90},
    ]
    return walls, terrain, lights, pins


def test_fgu_module_xml_occluders_lights_and_story_pins():
    png = _sample_png(500, 400)
    walls, terrain, lights, pins = _sample_scene_elements()
    raw = vtt_exporters.fgu_module(
        png, name="Ironkeep Gatehouse", grid_px=100,
        walls=walls, terrain=terrain, lights=lights, pins=pins,
    )

    with zipfile.ZipFile(io.BytesIO(raw), "r") as zf:
        names = set(zf.namelist())
        assert "definition.xml" in names
        assert "db.xml" in names
        assert "images/Ironkeep_Gatehouse.png" in names

        defn = ET.fromstring(zf.read("definition.xml"))
        assert defn.tag == "root"
        assert defn.findtext("name") == "Ironkeep Gatehouse"
        assert defn.findtext("ruleset") == "Any"

        db = ET.fromstring(zf.read("db.xml"))
        img = db.find("image/id-00001/image")
        assert img is not None
        assert img.findtext("grid") == "on"
        assert img.findtext("gridsize") == "100,100"
        assert img.findtext("los") == "on"
        assert img.findtext("lighting") == "on"

        layer = img.find("layers/layer")
        assert layer.findtext("bitmap") == "images/Ironkeep_Gatehouse.png"
        occs = layer.findall("occluders/occluder")
        # 4 wall/door segments + 1 terrain polygon
        assert len(occs) == 5
        assert any(o.findtext("wall") == "true" for o in occs)
        assert any(o.findtext("door") == "true" and o.findtext("closed") == "true" for o in occs)
        assert any(o.findtext("door") == "true" and o.findtext("closed") == "false" for o in occs)
        assert any(o.findtext("secret") == "true" for o in occs)
        terrain_occ = next(o for o in occs if o.findtext("terrain") == "true")
        assert terrain_occ.findtext("closedpolygon") == "true"

        # Verify FGU center-origin Y-up coordinate transform on light (200, 180) in 500x400 -> (-50, +20)
        lt = layer.find("lights/light")
        assert lt is not None
        assert lt.findtext("position") == "-50.0,20.0"
        assert lt.findtext("color") == "FFFFAA44"
        assert lt.findtext("bright") == "20.0"
        assert lt.findtext("dim") == "40.0"

        # Story pin shortcut links to encounter record
        sc = img.find("shortcuts/shortcut")
        assert sc is not None
        assert sc.findtext("class") == "encounter"
        rec_ref = sc.findtext("recordname")
        assert rec_ref == "encounter.id-00001"
        enc = db.find("encounter/id-00001")
        assert enc.findtext("name") == "Watchtower Entry"
        paras = [p.text for p in enc.findall("text/p")]
        assert paras == ["Iron portcullis.", "Two guards on duty."]


def test_owlbear_rodeo_scene_and_fog_pack():
    png = _sample_png(600, 420)
    walls, terrain, lights, pins = _sample_scene_elements()
    raw = vtt_exporters.owlbear_pack(
        png, name="Crypt of Embers", grid_px=120,
        walls=walls, terrain=terrain, lights=lights, pins=pins,
    )

    with zipfile.ZipFile(io.BytesIO(raw), "r") as zf:
        manifest = json.loads(zf.read("manifest.json"))
        scene = json.loads(zf.read("scene.json"))
        assert manifest["format"] == "owlbear-rodeo-scene-pack"
        assert manifest["schemaVersion"] == 2
        assert manifest["imageFile"] in zf.namelist()
        assert scene["grid"]["dpi"] == 120
        assert scene["grid"]["type"] == "SQUARE"

        items = scene["items"]
        map_items = [it for it in items if it["layer"] == "MAP" and it["type"] == "IMAGE"]
        fog_items = [it for it in items if it["layer"] == "FOG" and it["type"] == "CURVE"]
        prop_items = [it for it in items if it["layer"] == "PROP" and it["type"] == "SHAPE"]
        note_items = [it for it in items if it["layer"] == "NOTE" and it["type"] == "TEXT"]

        assert len(map_items) == 1
        assert map_items[0]["image"]["width"] == 600
        # Open door is omitted from blocking FOG curves -> 4 blocking occluders (wall, closed door, secret, terrain)
        assert len(fog_items) == 4
        assert any(f["style"]["closed"] is True for f in fog_items)
        assert len(prop_items) == 1
        assert len(note_items) == 1
        assert note_items[0]["visible"] is False
        assert "Watchtower Entry" in note_items[0]["text"]["plainText"]


def test_roll20_dynamic_lighting_script_and_grid_aligned_webp(tmp_path):
    # Non-multiple of 70px source image must become an exact multiple of 70px WebP.
    png = _sample_png(513, 387)
    walls, terrain, lights, pins = _sample_scene_elements()
    raw = vtt_exporters.roll20_pack(
        png, name="Sunken Vault", grid_px=140,
        walls=walls, terrain=terrain, lights=lights, pins=pins,
    )

    with zipfile.ZipFile(io.BytesIO(raw), "r") as zf:
        manifest = json.loads(zf.read("manifest.json"))
        assert manifest["grid_px"] == 70
        assert manifest["pixel_width"] % 70 == 0
        assert manifest["pixel_height"] % 70 == 0
        assert manifest["pixel_width"] == manifest["grid_cols"] * 70
        assert manifest["pixel_height"] == manifest["grid_rows"] * 70

        webp_bytes = zf.read(manifest["image_file"])
        assert webp_bytes[:4] == b"RIFF" and webp_bytes[8:12] == b"WEBP"
        with Image.open(io.BytesIO(webp_bytes)) as img:
            assert img.width == manifest["pixel_width"]
            assert img.height == manifest["pixel_height"]
            assert img.width % 70 == 0 and img.height % 70 == 0

        js = zf.read("roll20-dynamic-lighting.js").decode("utf-8")
        assert "createObj('pathv2'" in js
        assert "createObj('door'" in js
        assert "layer: 'walls'" in js
        assert "layer: 'gmlayer'" in js
        assert "!cartovox-import" in js
        # Verify generated JS parses cleanly with node --check.
        js_file = tmp_path / "r20.js"
        js_file.write_text(js, encoding="utf-8")
        proc = subprocess.run(["node", "--check", str(js_file)], capture_output=True, text=True)
        assert proc.returncode == 0, proc.stderr


def test_world_and_scene_vtt_routes(tmp_path):
    world_dir = str(tmp_path / "vtt_world")
    os.makedirs(world_dir, exist_ok=True)
    with open(os.path.join(world_dir, "world_config.json"), "w", encoding="utf-8") as fh:
        json.dump({"name": "Valoria"}, fh)
    with open(os.path.join(world_dir, "world_map.png"), "wb") as fh:
        fh.write(_sample_png(360, 180))
    with open(os.path.join(world_dir, "world_hotspots.json"), "w", encoding="utf-8") as fh:
        json.dump({"pins": [{"id": "p1", "label": "Highwatch", "note": "Capital citadel.", "x": 50, "y": 50}]}, fh)

    for handler, expected_member in (
        (get_fgu_module, "db.xml"),
        (get_owlbear_pack, "scene.json"),
        (get_roll20_pack, "roll20-dynamic-lighting.js"),
    ):
        resp = handler("vtt_world", world_dir, {}, {})
        assert resp.status == 200
        # Saved under the world's own name, not one generic name for every
        # world ("world-fgu.mod" was all a table of three worlds could tell).
        assert resp.download_name.startswith("Valoria_")
        with zipfile.ZipFile(io.BytesIO(resp.body), "r") as zf:
            assert expected_member in zf.namelist()

    # Scene action endpoint (/api/vtt-export) supports fgu, owlbear, roll20 alongside foundry/dd2vtt.
    data_url = "data:image/png;base64," + base64.b64encode(_sample_png(280, 280)).decode("ascii")
    geojson = {
        "type": "FeatureCollection",
        "features": [
            {"type": "Feature", "properties": {"layer": "building"},
             "geometry": {"type": "Polygon", "coordinates": [[[0, 0], [10, 0], [10, 10], [0, 10], [0, 0]]]}},
        ],
    }
    for fmt, suffix in (("fgu", ".fgu.mod"), ("owlbear", ".owlbear.zip"), ("roll20", ".roll20.zip")):
        resp = post_vtt_export({
            "format": fmt, "name": "Keep", "geojson": geojson, "image_data_url": data_url,
        }, {}, None)
        assert resp.status == 200
        assert resp.body["name"].endswith(suffix)
        assert resp.body["bytes"] > 100


def test_a_built_worlds_relief_and_name_are_what_the_vtt_packs_carry(tmp_path):
    """A build writes its plain relief to projection_sources/01_relief.png and
    its name to world.json; the exporters looked only for files no build
    writes, so every FGU, Owlbear and Roll20 export of a real world was
    refused with "Complete and save the world map"."""
    world_dir = tmp_path / "built"
    (world_dir / "projection_sources").mkdir(parents=True)
    (world_dir / "world.json").write_text(json.dumps({"name": "Vellmora"}), encoding="utf-8")
    (world_dir / "world_config.json").write_text(json.dumps({"seed": 4242}), encoding="utf-8")
    (world_dir / "projection_sources" / "01_relief.png").write_bytes(_sample_png(360, 180))

    resp = get_owlbear_pack("built", str(world_dir), {}, {})
    assert resp.status == 200
    assert resp.download_name == "Vellmora_owlbear.zip"
    with zipfile.ZipFile(io.BytesIO(resp.body)) as zf:
        assert json.loads(zf.read("scene.json"))["name"] == "Vellmora"
