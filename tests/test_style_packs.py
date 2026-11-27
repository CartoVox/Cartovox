"""Style packs (world/style_packs.py): one file for a world's whole style."""
import base64
import io
import json
import zipfile

import pytest
from PIL import Image

from world import colour_ramps, furniture_designs, style_packs, symbol_packs
from world.presentation import load_presentation, save_presentation


def _world(tmp_path, name="world"):
    folder = tmp_path / name
    folder.mkdir()
    save_presentation(str(folder), {"map_style": "natural", "shallows": "glow"})
    return str(folder)


def _png(colour=(40, 30, 20, 255), size=(12, 16)):
    out = io.BytesIO()
    Image.new("RGBA", size, colour).save(out, "PNG")
    return out.getvalue()


def _pack(base, name="Peaks"):
    files = [{"path": f"mountains/peak{index}_tint.png",
              "data": base64.b64encode(_png((40 + index, 30, 20, 255))).decode()} for index in range(3)]
    return symbol_packs.import_pack({"files": files, "name": name}, base)["pack"]["id"]


def _files(world_dir):
    import os
    out = {}
    for name in ("presentation.json", "colour_ramps.json", "furniture_designs.json", style_packs.STATE_FILE):
        path = os.path.join(world_dir, name)
        out[name] = open(path, "rb").read() if os.path.exists(path) else None
    return out


def test_every_preset_is_clean_and_made_of_existing_ingredients():
    from world.cartography import ART_DIRECTIONS
    from world.map_appearance import MAP_STYLES
    directions = {row["id"] for row in ART_DIRECTIONS}
    looks = set()
    for key in style_packs.PRESETS:
        manifest = style_packs.preset(key)
        assert manifest["map_look"]["map_style"] in MAP_STYLES
        assert manifest["studio"]["art_direction"] in directions
        assert manifest["colour_ramps"] and len(manifest["furniture_designs"]) == 2
        designs = {row["name"] for row in manifest["furniture_designs"]}
        assert {manifest["studio"]["compass"], manifest["studio"]["border"]} <= designs
        assert "tolkien" not in json.dumps(manifest).lower()
        looks.add(manifest["map_look"]["map_style"])
    assert len(looks) == len(style_packs.PRESETS)
    names = [row["name"] for row in style_packs.presets()]
    assert names == ["Portolan chart", "Pen and ink", "Victorian survey", "Orbital telemetry", "Woodcut", "Night atlas",
                     "Illustrated adventure atlas", "Admiralty chart"]


def test_preview_changes_nothing_and_names_each_part(tmp_path):
    world = _world(tmp_path)
    before = _files(world)
    answer = style_packs.preview(world, {"preset": "portolan", "drawing": ""}, base=str(tmp_path))
    assert _files(world) == before
    parts = {row["part"]: row for row in answer["changes"]}
    assert parts["map_style"] == {"part": "map_style", "from": "natural", "to": "portolan"}
    assert parts["shallows"]["to"] == "ripples"
    assert parts["colour_ramps"]["added"] == ["Portolan inks"]
    assert parts["furniture_designs"]["added"] == ["Portolan rose", "Portolan rope"]
    assert parts["symbol_drawing"] == {"part": "symbol_drawing", "from": "", "to": "line_art"}
    assert parts["art_direction"]["to"] == "portolan"


def test_apply_writes_the_style_and_one_undo_puts_every_file_back(tmp_path):
    world = _world(tmp_path)
    colour_ramps.save(world, [{"name": "Mine", "kind": "realms", "colours": ["#112233", "#445566"]}])
    before = _files(world)
    result = style_packs.apply(world, {"preset": "woodcut", "drawing": ""}, base=str(tmp_path))
    assert load_presentation(world)["map_style"] == "woodcut"
    assert [row["name"] for row in colour_ramps.load(world)] == ["Mine", "Woodblock inks"]
    assert {row["name"] for row in furniture_designs.load(world)} == {"Woodcut rose", "Woodcut vine"}
    assert result["symbol_drawing"] == "line_art" and result["undo"] is True
    state = style_packs.load_state(world)
    assert state["studio"]["art_direction"] == "woodcut" and state["source"] == "preset:woodcut"
    undone = style_packs.undo(world)
    assert _files(world) == before
    assert undone["symbol_drawing"] == "" and undone["undo"] is False
    with pytest.raises(ValueError):
        style_packs.undo(world)


def test_a_ramp_of_the_same_name_is_replaced_not_doubled(tmp_path):
    world = _world(tmp_path)
    colour_ramps.save(world, [{"name": "night glow", "kind": "relative",
                               "stops": [[0, "#000000"], [100, "#ffffff"]]}])
    rows = {row["part"]: row for row in style_packs.preview(world, {"preset": "night_atlas"}, str(tmp_path))["changes"]}
    assert rows["colour_ramps"] == {"part": "colour_ramps", "added": [], "replaced": ["Night glow"]}
    style_packs.apply(world, {"preset": "night_atlas"}, base=str(tmp_path))
    ramps = colour_ramps.load(world)
    assert len(ramps) == 1 and ramps[0]["stops"][-1][1] == "#f2c86d"


def test_a_file_carries_its_symbol_pack_and_is_known_on_the_way_home(tmp_path):
    base = str(tmp_path / "home")
    pack = _pack(base)
    source = _world(tmp_path, "source")
    style_packs.apply(source, {"preset": "victorian_survey"}, base=base)
    style_packs.save_studio(source, {"art_direction": "engraved", "symbol_pack": f"pack:{pack}",
                                     "fonts": {"labels": "italic"}})
    data, summary = style_packs.export_bytes(source, "Survey", drawing=f"pack:{pack}", base=base)
    assert summary["packs"] == ["Peaks"]
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        names = sorted(archive.namelist())
    assert "style.json" in names and len([n for n in names if n.startswith("symbol-packs/p1/")]) == 3
    encoded = base64.b64encode(data).decode()

    # Home again: the pack on this computer is the same pack.
    target = _world(tmp_path, "target")
    answer = style_packs.preview(target, {"file": encoded}, base=base)
    assert [row["status"] for row in answer["packs"]] == ["have"]
    result = style_packs.apply(target, {"file": encoded}, base=base)
    assert result["symbol_drawing"] == f"pack:{pack}"
    assert len(symbol_packs.listing(base)["packs"]) == 1

    # Another computer: the pack is added with its records.
    away = str(tmp_path / "away")
    other = _world(tmp_path, "other")
    result = style_packs.apply(other, {"file": encoded}, base=away)
    added = symbol_packs.listing(away)["packs"]
    assert len(added) == 1 and added[0]["name"] == "Peaks" and added[0]["count"] == 3
    assert result["symbol_drawing"] == f"pack:{added[0]['id']}"
    assert style_packs.load_state(other)["studio"]["symbol_pack"] == f"pack:{added[0]['id']}"
    kept = symbol_packs.symbols(added[0]["id"], away)["symbols"]
    assert all(record["tint"] for record in kept)


def _style_zip(members):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        for name, raw in members.items():
            archive.writestr(name, raw)
    return out.getvalue()


def test_a_file_that_is_not_a_style_or_climbs_out_is_refused(tmp_path):
    good = json.dumps(style_packs.preset("woodcut"))
    with pytest.raises(ValueError):
        style_packs.read_pack(b"not a zip")
    with pytest.raises(ValueError):
        style_packs.read_pack(_style_zip({"style.json": json.dumps({"format": "other"})}))
    with pytest.raises(ValueError):
        style_packs.read_pack(_style_zip({"style.json": good, "../escape.png": b"x"}))
    manifest, pictures, fonts = style_packs.read_pack(_style_zip({"style.json": good}))
    assert manifest["name"] == "Woodcut" and pictures == {} and fonts == {}
    broken = dict(style_packs.preset("woodcut"), symbol_drawing="ref:p9")
    with pytest.raises(ValueError):
        style_packs.clean_manifest(broken)


def test_a_font_travels_only_when_its_licence_lets_it_be_installed():
    assert style_packs._font_carriable({"fs_type": 0})
    assert not style_packs._font_carriable({"fs_type": 0x0002})
    assert not style_packs._font_carriable({"fs_type": 0x0004})
    assert not style_packs._font_carriable({"fs_type": 0x0200})


def test_studio_choices_are_checked(tmp_path):
    world = _world(tmp_path)
    with pytest.raises(ValueError):
        style_packs.save_studio(world, {"art_direction": "tolkien"})
    with pytest.raises(ValueError):
        style_packs.save_studio(world, {"paper": {"design": "grain", "opacity": 2, "color": "#000000"}})
    kept = style_packs.save_studio(world, {"paper": {"design": "grain", "opacity": 0.25, "color": "#ABCDEF"}})
    assert kept["style"]["studio"]["paper"] == {"design": "grain", "opacity": 0.25, "color": "#abcdef"}
