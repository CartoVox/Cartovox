"""Render Studio on a continent, region or disc map (world/closer_sheet.py,
web/closer-sheet.js): the sheet's art direction, painting and artwork drawn on
its own ground at its own size, the same in the browser's preview and in the
export, and the tilted camera over the finished sheet."""

import io
import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from world import closer_sheet as cs
from world import large_maps as lm
from world import map_painting
from world.cartography import ART_DIRECTIONS

from test_continent_labels import _hashes
from test_large_maps import continent  # noqa: F401  (the module's generated continent)

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")


def _brush(identifier, points, **extra):
    return {"id": identifier, "layer": "base", "tool": "brush", "points": points, "size": 2.0,
            "opacity": .8, "pressure": "both", "hardness": .6, "grain": .3, "color": "#aa2200", **extra}


def _stamp(identifier, points, kind="range", **extra):
    return {"id": identifier, "layer": "base", "tool": "stamp", "stamp": kind, "points": points,
            "size": 3.0, "opacity": 1.0, "pressure": "none", "seed": 7, "spacing": .38,
            "jitter": .2, "scale_jitter": .3, "snow": 1, **extra}


SHEET = {"art_direction": "engraved", "assets": [], "painting": [
    _brush("b1", [[10, 10, 1], [60, 40, 1], [80, 85, .5]]),
    {**_brush("e1", [[40, 20, 1], [45, 35, 1]], size=1.0), "tool": "erase"},
    _stamp("s1", [[20, 60, 1], [70, 64, 1]]),
]}
# The browser keeps no colour on an eraser.
del SHEET["painting"][1]["color"]


def test_a_sheet_is_checked_and_kept_per_map(tmp_path):
    """A map's sheet is its art direction, painting and artwork, checked as the
    World map's are; a region's levels share one file and a bad direction is
    refused."""
    kept = cs.save(str(tmp_path), {"kind": "continent", "number": 3}, SHEET)
    assert kept["art_direction"] == "engraved" and len(kept["painting"]) == 3
    assert (tmp_path / "render_sheets" / "continent-3.json").is_file()
    assert cs.load(str(tmp_path), {"kind": "continent", "number": 3}) == kept
    assert cs.load(str(tmp_path), {"kind": "continent", "number": 4})["painting"] == []
    assert cs.key({"kind": "region", "id": "r0123456789", "level": "high"}) == \
        cs.key({"kind": "region", "id": "r0123456789", "level": "ultra"})
    with pytest.raises(ValueError):
        cs.clean({**SHEET, "art_direction": "neon"})
    with pytest.raises(ValueError):
        cs.clean({**SHEET, "painting": [_stamp("a1", [[1, 1, 1]], kind="art", asset="missing")]})
    # Kept with the author's own files, so it travels in the world's backup.
    from world.storage import AUTHORED_DIRS
    assert cs.FOLDER in AUTHORED_DIRS


def test_an_art_direction_gives_the_sheet_its_look_and_inks():
    """Each World art direction draws a closer sheet in its own look, with its
    coast, river, border and road inks and its lettering."""
    for direction in ART_DIRECTIONS:
        styles = direction["world"]["appearance"]["layer_styles"]
        assert cs.direction_look(direction["id"]) == direction["world"]["appearance"]["map_style"]
        inks = cs.direction_inks(direction["id"])
        assert lm.rgba(inks["river"])[:3] == lm.rgba(styles["rivers"]["color"])[:3]
        assert inks["lettering"]["ink"] == styles["labels"]["color"]
    assert cs.direction_inks("") == {} and cs.direction_look("") is None
    name = {"id": "t1", "kind": "town", "class": "town", "group": "place", "priority": 10,
            "glyphs": [("A", 10.0, 10.0, 0.0, 8.0)], "face": "sans", "size": 12.0,
            "bold": False, "mark": None}
    _marks, (plain,) = lm._lettering_items([name], 1.0, False, "paper")
    _marks, (directed,) = lm._lettering_items([name], 1.0, False, "paper",
                                              cs.direction_inks("engraved")["lettering"])
    assert directed.ink[:3] == lm.rgba(ART_DIRECTIONS[1]["world"]["appearance"]["layer_styles"]["labels"]["color"])[:3]
    assert directed.ink != plain.ink


def test_the_browser_knows_the_directions_and_their_looks():
    """web/closer-sheet.js offers the World map's art directions and switches
    the sheet to each one's look, as the export draws it."""
    if not NODE:
        pytest.skip("node is required")
    module = ROOT / "web" / "closer-sheet.js"
    script = (f"const m=require({json.dumps(str(module))});"
              "process.stdout.write(JSON.stringify(m.DIRECTIONS.map(r=>[r.value,m.directionLook(r.value)])));")
    result = subprocess.run([NODE, "-e", script], capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stderr
    pairs = dict(json.loads(result.stdout))
    assert pairs.pop("") == ""
    assert pairs == {item["id"]: item["world"]["appearance"]["map_style"] for item in ART_DIRECTIONS}


def test_painting_laid_band_by_band_is_the_painting_laid_whole():
    """The export paints each band and tile on its own; together they are the
    sheet painted whole, and a block nothing reaches is left as it was."""
    width, height, ratio = 300, 410, 410 / 300
    sheet = cs.clean(SHEET)
    painter = cs.Painter(sheet, width, height, ratio, "paper")
    ground = np.random.default_rng(3).integers(0, 255, (height, width, 3), dtype=np.uint8)
    whole = painter.paint(ground, 0, 0)
    banded = np.concatenate([painter.paint(ground[y:y + 64], 0, y) for y in range(0, height, 64)])
    assert np.array_equal(banded, whole)
    tile = painter.paint(ground[100:228, 150:278], 150, 100)
    assert np.array_equal(tile, whole[100:228, 150:278])
    assert not np.array_equal(whole, ground)
    assert cs.Painter(cs.clean(None), width, height, ratio, "paper").paint(ground, 0, 0) is ground


def test_the_browser_paints_the_closer_sheet_as_the_export_does():
    """Brushes and erasers at a closer sheet's own proportions: the preview's
    canvas (render-painting.js) and the export (closer_sheet.Painter) lay the
    same pixels, byte for byte."""
    if not NODE:
        pytest.skip("node is required")
    width, height = 260, 337
    ratio = 337 / 260
    strokes = [stroke for stroke in cs.clean(SHEET)["painting"] if stroke["tool"] != "stamp"]
    layer = np.asarray(cs.Painter({"painting": strokes}, width, height, ratio, "paper")
                       .layer(0, 0, width, height))
    module = ROOT / "web" / "render-painting.js"
    script = (f"const p=require({json.dumps(str(module))});let raw='';"
              "process.stdin.on('data',c=>raw+=c);process.stdin.on('end',()=>{"
              "const j=JSON.parse(raw);const px=new Uint8ClampedArray(j.w*j.h*4);"
              "for(const s of j.strokes)p.paintStroke(px,j.w,j.h,s,j.w,j.h,j.ratio);"
              "process.stdout.write(Buffer.from(px).toString('base64'));});")
    result = subprocess.run([NODE, "-e", script], capture_output=True, text=True, timeout=30,
                            input=json.dumps({"w": width, "h": height, "ratio": ratio, "strokes": strokes}))
    assert result.returncode == 0, result.stderr
    import base64
    browser = np.frombuffer(base64.b64decode(result.stdout), dtype=np.uint8).reshape(height, width, 4)
    assert np.array_equal(browser, layer)
    assert layer[..., 3].any()


def test_a_continent_sheet_exports_its_direction_and_painting(continent, tmp_path):  # noqa: F811
    """The export draws the direction's look and inks and lays the painting
    over the finished bands; the preview leaves the painting to the browser;
    nothing of the world is written."""
    before = _hashes(continent)
    body = {"subject": {"kind": "continent", "number": 1}, "size": 1024, "format": "png",
            "view": "relief", "layers": ["coast", "rivers"]}
    plain, painted, directed = (tmp_path / name for name in ("plain.png", "painted.png", "directed.png"))
    lm.export(str(continent), lm.clean_request(body), str(plain))
    request = lm.clean_request({**body, "sheet": {**SHEET, "art_direction": ""}})
    lm.export(str(continent), request, str(painted))
    lm.export(str(continent), lm.clean_request({**body, "sheet": {"art_direction": "engraved"}}), str(directed))
    a, b, c = (np.asarray(Image.open(path).convert("RGB")) for path in (plain, painted, directed))
    subject = lm.subject_for(str(continent), request["subject"])
    painter = cs.Painter(request["sheet"], a.shape[1], a.shape[0], cs.sheet_ratio(subject.frame),
                         subject.map_style)
    assert np.array_equal(b, painter.paint(a, 0, 0))
    assert not np.array_equal(c, a)
    assert _hashes(continent) == before


def test_a_finished_continent_sheet_tilts_on_its_own_ground(continent, tmp_path, monkeypatch):  # noqa: F811
    """The tilted camera stands a finished sheet up on the continent's own
    ground: furniture left flat, the picture written beside the export."""
    request = lm.clean_request({"subject": {"kind": "continent", "number": 1}, "size": 1024,
                                "format": "png", "view": "relief", "sheet": SHEET})
    meta = lm.run_export(str(continent), request, lm.new_export_id())
    report = cs.oblique(str(continent), meta["id"], pitch_deg=50, relief_share=.2,
                        face_shade=.6, sky="day")
    picture = Image.open(cs.oblique_file(str(continent), meta["id"]))
    assert picture.size == (report["size"]["width"], report["size"]["height"])
    assert report["relief_metres"] > 0 and report["exaggeration"] > 0
    assert any("title, scale bar" in note for note in report["notes"])
    with pytest.raises(FileNotFoundError):
        cs.oblique_file(str(continent), lm.new_export_id())


def test_a_tilted_sheet_is_drawn_no_larger_than_the_worlds():
    assert cs.oblique_long_px(4096, 4096, 4096) == 2896
    assert cs.oblique_long_px(4096, 2048, 4096) == 4096
    assert cs.oblique_long_px(16384, 12000, 16384) < 4096


def test_the_routes_keep_a_sheet_and_tilt_a_finished_one(continent):  # noqa: F811
    """GET/POST …/large-map/sheet keep the map's sheet; POST …/large-map/oblique
    tilts a finished export and GET serves the picture."""
    from studio_routes.world_actions import dispatch_world_action_route
    from studio_routes.world_read import dispatch_world_read_route
    folder, world_id = str(continent.parent), continent.name
    saved = dispatch_world_action_route(
        f"/api/worlds/{world_id}/large-map/sheet",
        body={"subject": {"kind": "continent", "number": 1}, "sheet": SHEET}, worlds_root=folder)
    assert saved.status == 200, saved.body
    read = dispatch_world_read_route(f"/api/worlds/{world_id}/large-map/sheet",
                                     query={"number": ["1"]}, worlds_root=folder)
    assert read.status == 200 and read.body["sheet"]["art_direction"] == "engraved"
    refused = dispatch_world_action_route(
        f"/api/worlds/{world_id}/large-map/sheet",
        body={"subject": {"kind": "continent", "number": 1}, "sheet": {"art_direction": "neon"}},
        worlds_root=folder)
    assert refused.status == 400
    missing = dispatch_world_read_route(f"/api/worlds/{world_id}/large-map/oblique",
                                        query={"id": [lm.new_export_id()]}, worlds_root=folder)
    assert missing.status == 409
    (Path(continent) / cs.FOLDER / "continent-1.json").unlink()


def test_a_sheet_s_painting_stays_on_its_ground_when_the_map_is_reframed(continent):  # noqa: F811
    """A stroke is a place on the ground: kept with the plane it was drawn
    on, and read onto the map's frame as it is now, so a rebuild that moves
    or resizes a continent's frame carries the painting with the land."""
    from world.frames import LAEAFrame
    world, subject = str(continent), {"kind": "continent", "number": 1}
    frame = cs.frame_of(world, subject)
    assert frame is not None
    cs.save(world, subject, SHEET)
    stored = json.loads((Path(world) / cs.FOLDER / "continent-1.json").read_text())
    assert stored["ground"] == cs.plane(frame)
    assert cs.load(world, subject)["painting"] == cs.clean(SHEET)["painting"]
    # The sheet was painted on an older framing: centred 2 degrees away and
    # a fifth wider.
    old = LAEAFrame(frame.lat0 + 2.0, frame.lon0 - 2.0, frame.cell_km * 1.2, frame.w, frame.h,
                    frame.radius_km)
    stored["ground"] = cs.plane(old)
    (Path(world) / cs.FOLDER / "continent-1.json").write_text(json.dumps(stored))
    moved = {stroke["id"]: stroke for stroke in cs.load(world, subject)["painting"]}
    for stroke in cs.clean(SHEET)["painting"]:
        here = moved.get(stroke["id"])
        points = np.asarray(stroke["points"], dtype=float)
        x = old.x_min_km + points[:, 0] / 100 * old.w * old.cell_km
        y = old.y_max_km - points[:, 1] / 100 * old.h * old.cell_km
        lat, lon = old.inverse_km(x, y)
        nx, ny = frame.forward_km(lat, lon)
        px = (nx - frame.x_min_km) / (frame.w * frame.cell_km) * 100
        py = (frame.y_max_km - ny) / (frame.h * frame.cell_km) * 100
        on = (px >= 0) & (px <= 100) & (py >= 0) & (py <= 100)
        if not on.any():
            assert here is None
            continue
        assert np.allclose(np.asarray(here["points"])[:, :2], np.c_[px[on], py[on]], atol=1e-6)
        assert here["size"] == pytest.approx(min(stroke["size"] * 1.2, 25.0))
    assert moved, "some of the painting lies on the reframed sheet"
    # Out there and back again is where it started.
    there = cs.reproject(cs.clean(SHEET)["painting"], cs.plane(old), cs.plane(frame))
    back = cs.reproject(there, cs.plane(frame), cs.plane(old))
    first = {stroke["id"]: stroke for stroke in cs.clean(SHEET)["painting"]}
    for stroke in back:
        if len(stroke["points"]) == len(first[stroke["id"]]["points"]):
            assert np.allclose(stroke["points"], first[stroke["id"]]["points"], atol=1e-6)
    (Path(world) / cs.FOLDER / "continent-1.json").unlink()
