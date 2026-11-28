"""Painting in Render Studio: the browser and the server agree stroke for stroke.

The editor draws a stroke while it is being painted and the renderer draws it
again at the output size, so the two must turn one record into the same dabs,
the same scattered stamps and, for brushes and erasers, the same pixels.
"""
import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from world import cartography, map_objects, map_painting as painting, render_studio as rs
from test_render_studio import world
from test_map_objects import png_asset

MODULE = Path(__file__).resolve().parents[1] / "web" / "render-painting.js"
NODE = shutil.which("node")
needs_node = pytest.mark.skipif(NODE is None, reason="node is not installed")


def path(x0, y0, x1, y1, n=24, pressure=lambda t: 1.0, wobble=0.0):
    return [[round(x0 + (x1 - x0) * i / (n - 1), 3),
             round(y0 + (y1 - y0) * i / (n - 1) + (wobble if i % 3 == 1 else 0), 3),
             round(pressure(i / (n - 1)), 2)] for i in range(n)]


def brush(**extra):
    return {"id": "b1", "layer": "base", "tool": "brush", "points": path(12, 20, 70, 42, pressure=lambda t: .2 + .8 * t, wobble=2),
            "size": 3, "opacity": .85, "pressure": "both", "hardness": .4, "grain": 0, "color": "#a83c22", **extra}


def eraser(**extra):
    return {"id": "e1", "layer": "base", "tool": "erase", "points": path(40, 5, 44, 60, n=9),
            "size": 2, "opacity": .9, "pressure": "none", "hardness": 1, "grain": 0, **extra}


def stamp(kind="range", **extra):
    return {"id": f"s-{kind}", "layer": "base", "tool": "stamp", "points": path(10, 50, 80, 70, pressure=lambda t: .5 + .5 * t, wobble=1.5),
            "size": 1.5, "opacity": 1, "pressure": "size", "stamp": kind, "seed": 4242, "spacing": .4, "jitter": .6,
            "scale_jitter": .3, "snow": 2, **({"asset": "art-1"} if kind == "art" else {}), **extra}


def node(script, *args, stdin=None):
    result = subprocess.run([NODE, "-e", script, str(MODULE), *args], input=stdin,
                            check=True, capture_output=True, text=True)
    return json.loads(result.stdout)


STROKES = [
    brush(),
    brush(id="b2", pressure="size", points=[[5, 5, .3]]),
    brush(id="b3", pressure="opacity", points=[[10, 10, .5], [10, 10, .7], [30, 80, .1], [30.001, 80, 1]]),
    eraser(),
    eraser(id="e2", pressure="both", size=.05),
]


@needs_node
@pytest.mark.parametrize("ratio", [.5, 2 / 3, 1.0])
def test_browser_and_server_lay_the_same_dabs(ratio):
    theirs = node("const p=require(process.argv[1]);const s=JSON.parse(process.argv[2]);"
                  "process.stdout.write(JSON.stringify(s.map(x=>p.dabs(x,Number(process.argv[3])))))",
                  json.dumps(STROKES), repr(ratio))
    ours = [[list(dab) for dab in painting.dabs(stroke, ratio)] for stroke in STROKES]
    assert theirs == ours
    assert len(ours[1]) == 1 and len(ours[0]) > 100


@needs_node
@pytest.mark.parametrize("kind", painting.STAMPS)
def test_browser_and_server_scatter_the_same_stamps(kind):
    strokes = [stamp(kind), stamp(kind, id="t2", pressure="both", points=[[50, 50, .6]]),
               stamp(kind, id="t3", jitter=0, scale_jitter=0, seed=0, points=path(90, 10, 5, 95, n=40))]
    theirs = node("const p=require(process.argv[1]);const s=JSON.parse(process.argv[2]);"
                  "process.stdout.write(JSON.stringify(s.map(x=>p.scatter(x,.5))))", json.dumps(strokes))
    ours = [painting.scatter(stroke, .5) for stroke in strokes]
    assert theirs == ours
    assert len(ours[0]) > 10


def test_scatter_is_reproducible_and_depends_only_on_the_record():
    first = painting.scatter(stamp("forest"), .5)
    assert painting.scatter(json.loads(json.dumps(stamp("forest"))), .5) == first
    assert painting.scatter(stamp("forest", seed=4243), .5) != first
    # Positions are sheet fractions: the same stamps land in the same places
    # on a 1K preview and a 16K export.
    kinds = {item["kind"] for item in first}
    assert kinds == {"pine", "broadleaf"}
    rng = painting.scatter(stamp("range"), .5)
    assert {item["kind"] for item in rng} == {"mountain", "hill"}
    assert max(item["snow"] for item in rng) == 2 and all(item["snow"] == 0 for item in rng if item["kind"] == "hill")
    # Drawn top to bottom, as the Illustrated recipe draws its own.
    assert [item["y"] for item in rng] == sorted(item["y"] for item in rng)


@needs_node
@pytest.mark.parametrize("ratio,size", [(.5, (257, 129)), (2 / 3, (240, 160))])
def test_browser_and_server_paint_the_same_pixels(ratio, size):
    width, height = size
    rng = np.random.default_rng(3)
    start = rng.integers(0, 256, (height, width, 4), dtype=np.uint8)
    start[: height // 3, :, 3] = 0  # some untouched transparent ground
    strokes = [brush(), brush(id="g", grain=.6, hardness=0, color="#1f5f8b", points=path(5, 70, 95, 30, n=30)),
               eraser(), brush(id="dot", points=[[80, 80, 1]], size=6, hardness=1)]
    theirs = node(
        "const p=require(process.argv[1]);const s=JSON.parse(process.argv[2]);const [w,h,r]=JSON.parse(process.argv[3]);"
        "const px=Uint8ClampedArray.from(JSON.parse(require('node:fs').readFileSync(0,'utf8')));"
        "for(const x of s)p.paintStroke(px,w,h,x,w,h,r);process.stdout.write(JSON.stringify(Array.from(px)))",
        json.dumps(strokes), json.dumps([width, height, ratio]), stdin=json.dumps(start.ravel().tolist()))
    ours = start.copy()
    for stroke in strokes:
        painting.paint_stroke(ours, stroke, width, height, ratio)
    theirs = np.asarray(theirs, dtype=np.uint8).reshape(height, width, 4)
    assert np.array_equal(theirs, ours)
    assert not np.array_equal(ours, start)


class _Window:
    def __init__(self, plan, origin, size):
        self.plan, self.origin, self.size = plan, origin, size


def test_tiles_agree_with_the_whole_sheet():
    appearance = cartography.clean_appearance(
        {"painting": [brush(grain=.3), stamp("range"), eraser(), stamp("forest", id="f", snow=0)]}, rs.LAYER_IDS)
    plan = {"appearance": appearance, "resolution": {"width": 1200, "height": 600}, "layer_ids": ["objects"]}
    whole = np.asarray(painting.draw_layer(Image.new("RGBA", (1200, 600)), _Window(plan, (0, 0), (1200, 600)), "base", {}))
    stitched = np.zeros_like(whole)
    for x in (0, 500):
        for y in (0, 300):
            w, h = (500 if x == 0 else 700), 300
            # A halo past the tile, like the renderer's, then cropped back.
            window = _Window(plan, (x - 16, y - 16), (w + 32, h + 32))
            tile = np.asarray(painting.draw_layer(Image.new("RGBA", window.size), window, "base", {}))
            stitched[y:y + h, x:x + w] = tile[16:16 + h, 16:16 + w]
    assert np.array_equal(whole, stitched)
    assert whole[..., 3].any()


def test_layers_without_paint_are_left_exactly_as_they_were():
    appearance = cartography.clean_appearance({}, rs.LAYER_IDS)
    assert appearance["painting"] == []
    image = Image.new("RGBA", (64, 32))
    plan = {"appearance": appearance, "resolution": {"width": 64, "height": 32}, "layer_ids": []}
    assert painting.draw_layer(image, _Window(plan, (0, 0), (64, 32)), "base", {}) is image
    assert not painting.has_paint(appearance)


@pytest.mark.parametrize("bad", [
    [dict(brush(), extra=1)], [dict(brush(), color="red")], [dict(brush(), layer="missing")],
    [dict(brush(), size=0)], [dict(brush(), points=[])], [dict(brush(), points=[[1, 2]])],
    [dict(brush(), points=[[1, 2, 3]])], [dict(brush(), points=[[1, 2, 1]] * 257)],
    [dict(stamp(), stamp="dragon")], [dict(stamp(), seed=-1)], [dict(stamp(), seed=True)], [dict(stamp(), snow=4)],
    [dict(eraser(), color="#ffffff")], [brush(), brush()], [dict(brush(), pressure="tilt")],
    [dict(stamp("art"), asset="missing")], [dict(stamp("forest"), asset="art-1")], [{k: v for k, v in stamp("art").items() if k != "asset"}],
    [dict(brush(), id=f"x{i}", points=[[1, 1, 1]] * 250) for i in range(241)],
])
def test_bad_painting_is_refused_by_both_sides(bad):
    with pytest.raises(ValueError):
        cartography.clean_appearance({"painting": bad, "assets": [png_asset()]}, rs.LAYER_IDS)
    if NODE:
        subprocess.run([NODE, "-e", "try{require(process.argv[1]).validate(JSON.parse(require('node:fs').readFileSync(0,'utf8')),['base'],['art-1']);process.exit(1)}catch(e){}",
                        str(MODULE)], input=json.dumps(bad), text=True, check=True)


@needs_node
def test_browser_accepts_what_the_server_keeps():
    value = [brush(), eraser(), stamp()]
    kept = cartography.clean_appearance({"painting": value}, rs.LAYER_IDS)["painting"]
    theirs = node("const p=require(process.argv[1]);process.stdout.write(JSON.stringify(p.validate(JSON.parse(process.argv[2]))))",
                  json.dumps(value))
    assert theirs == kept


def test_catalogue_carries_every_stamp_for_the_editor():
    tools = rs.catalog()["painting"]
    assert tools["stamps"] == list(painting.STAMPS)
    assert "art" in tools["stamps"]  # the author's own artwork: drawn from the sheet's assets, not the sheet
    assert set(tools["defaults"]) == set(painting.STAMPS)
    # The pictures are the look's sheet, asked for when a stamp is first
    # shown: painting them all held up Render Studio's opening by seconds.
    assert "sprites" not in tools
    sheet = painting.stamp_sheet()
    assert {key: sheet[key] for key in tools} == tools
    for key in ["hill", "volcano", *painting.TREE_STAMPS, *(f"mountain-{snow}" for snow in range(4))]:
        assert len(sheet["sprites"][key]) == 4
        assert sheet["sprites"][key][0]["src"].startswith("data:image/png;base64,")


def test_painted_sheet_renders_through_the_objects_layer(world, tmp_path):
    appearance = {"painting": [brush(), stamp("range")]}
    plan = rs.plan(world, resolution=512, layers=["ocean", "objects"], appearance=appearance)
    objects = next(layer for layer in plan["layers"] if layer["id"] == "objects")
    assert objects["available"]
    manifest = rs.render(world, str(tmp_path / "painted"), resolution=512, layers=["ocean", "objects"], appearance=appearance)
    layer = next(item for item in manifest["layers"] if item["id"] == "objects")
    pixels = np.asarray(Image.open(tmp_path / "painted" / layer["file"]))
    assert pixels[..., 3].any()
    # Hidden layers keep their paint but do not draw it.
    hidden = map_objects.LAYER_DEFAULT | {"visible": False}
    manifest = rs.render(world, str(tmp_path / "hidden"), resolution=512, layers=["ocean", "objects"],
                         appearance={**appearance, "object_layers": [hidden]})
    layer = next(item for item in manifest["layers"] if item["id"] == "objects")
    assert not np.asarray(Image.open(tmp_path / "hidden" / layer["file"]))[..., 3].any()


# ---------------------------------------------------------------------------
# Painted stamps under the map's look, the author's artwork as a stamp, and
# paint in the objects SVG (Delta V3 C-1 leftovers)
# ---------------------------------------------------------------------------

def _draw(appearance, width=600, height=300, **plan):
    appearance = cartography.clean_appearance(appearance, rs.LAYER_IDS)
    plan = {"appearance": appearance, "resolution": {"width": width, "height": height}, "layer_ids": ["objects"], **plan}
    return np.asarray(painting.draw_layer(Image.new("RGBA", (width, height)), _Window(plan, (0, 0), (width, height)), "base", {}))


def test_painted_stamps_take_the_colours_of_the_map_look():
    appearance = {"painting": [stamp("range"), stamp("forest", id="f", snow=0)]}
    native = _draw(appearance, map_style="illustrated")
    # The Illustrated look is the stamps' own: exactly what they always drew.
    from world import map_illustration
    assert painting.stamp_art({"map_style": "illustrated", "appearance": {}}).colours is map_illustration.DEFAULT_COLOURS
    assert painting.stamp_art().colours is map_illustration.DEFAULT_COLOURS
    ember = _draw(appearance, map_style="ember")
    assert np.array_equal(native[..., 3] > 0, ember[..., 3] > 0)  # same stamps, same places
    assert not np.array_equal(native, ember)                     # in the look's colours
    # The editor's stamp sheet for a look is drawn the same way.
    sheet = painting.stamp_sheet("ember")
    assert sheet["sprites"]["pine"][0]["src"] != painting.stamp_sheet()["sprites"]["pine"][0]["src"]
    from studio_routes.registry import dispatch_exact_route
    reply = dispatch_exact_route("GET", "/api/render-studio", query={"painting_look": ["ember"]})
    assert reply.status == 200 and reply.body["painting"]["sprites"] == sheet["sprites"]
    assert dispatch_exact_route("GET", "/api/render-studio", query={"painting_look": ["ember"], "ramp": ["[]"]}).status == 400


def test_the_authors_artwork_scatters_like_a_stamp():
    art = stamp("art", id="a", size=4, spacing=1.2, snow=0)
    appearance = {"assets": [png_asset(size=(40, 40))], "painting": [art]}
    placed = painting.scatter(cartography.clean_appearance(appearance, rs.LAYER_IDS)["painting"][0], .5)
    assert placed and {item["kind"] for item in placed} == {"art"} and {item["asset"] for item in placed} == {"art-1"}
    pixels = _draw(appearance)
    assert pixels[..., 3].any()
    # The artwork's own colours (the test asset's orange body) are what is laid down.
    opaque = pixels[pixels[..., 3] > 200]
    assert (np.abs(opaque[:, :3].astype(int) - (220, 80, 20)).sum(axis=1) < 90).any()


@needs_node
def test_browser_scatters_artwork_where_the_server_does():
    strokes = [stamp("art", id="a"), stamp("art", id="b", pressure="both", points=[[50, 50, .6]])]
    theirs = node("const p=require(process.argv[1]);const s=JSON.parse(process.argv[2]);"
                  "p.validate(s,['base'],['art-1']);process.stdout.write(JSON.stringify(s.map(x=>p.scatter(x,.5))))",
                  json.dumps(strokes))
    assert theirs == [painting.scatter(stroke, .5) for stroke in strokes]


def test_paint_is_in_the_objects_svg_and_absent_without_it():
    import base64, io, xml.etree.ElementTree as ET
    appearance = cartography.clean_appearance({"painting": [brush(), stamp("forest", id="f", snow=0)]}, rs.LAYER_IDS)
    document = map_objects.svg_document(appearance, 400, 200)
    images = [el for el in ET.fromstring(document).iter("{http://www.w3.org/2000/svg}image") if el.get("data-painting")]
    assert len(images) == 1 and images[0].get("data-painting") == "base"
    picture = np.asarray(Image.open(io.BytesIO(base64.b64decode(images[0].get("href").split(",", 1)[1]))))
    assert picture.shape == (200, 400, 4)
    plan = {"appearance": appearance, "resolution": {"width": 400, "height": 200}, "layer_ids": []}
    drawn = np.asarray(painting.draw_layer(Image.new("RGBA", (400, 200)), _Window(plan, (0, 0), (400, 200)), "base", {}))
    assert np.array_equal(picture, drawn)
    plain = cartography.clean_appearance({}, rs.LAYER_IDS)
    assert "data-painting" not in map_objects.svg_document(plain, 400, 200)


# Rotation and colour variation for the stamp scatter: the browser and the
# server turn and tint the same stamps by the same amounts.

VARIED = dict(rotate_jitter=40.0, color_jitter=.6)


@needs_node
@pytest.mark.parametrize("kind", painting.STAMPS)
def test_browser_and_server_turn_and_tint_the_same_stamps(kind):
    strokes = [stamp(kind, **VARIED), stamp(kind, id="t2", rotate_jitter=180.0, points=[[50, 50, .6]]),
               stamp(kind, id="t3", color_jitter=1.0, seed=7, points=path(90, 10, 5, 95, n=40))]
    theirs = node("const p=require(process.argv[1]);const s=JSON.parse(process.argv[2]);"
                  "process.stdout.write(JSON.stringify(s.map(x=>p.scatter(x,.5))))", json.dumps(strokes))
    ours = [painting.scatter(stroke, .5) for stroke in strokes]
    assert theirs == ours
    first = ours[0]
    assert all(-40 <= item["angle"] <= 40 for item in first)
    assert len({round(item["angle"]) for item in first}) > 3
    assert all(.82 <= item["shade"] <= 1.18 and abs(item["warmth"]) <= .09 for item in first)
    assert "shade" not in ours[1][0] and "angle" not in ours[2][0]


def test_variation_leaves_positions_and_unvaried_strokes_as_they_were():
    plain = painting.scatter(stamp("forest"), .5)
    varied = painting.scatter(stamp("forest", **VARIED), .5)
    keep = ("x", "y", "kind", "variant", "mirror", "size", "snow", "alpha", "i")
    assert [{key: item[key] for key in keep} for item in varied] == plain
    # A stroke saved before the two settings reads them as none.
    cleaned = painting.clean([stamp("forest")])[0]
    assert cleaned["rotate_jitter"] == 0.0 and cleaned["color_jitter"] == 0.0
    assert painting.scatter(cleaned, .5) == plain
    for bad in (dict(rotate_jitter=181), dict(color_jitter=-.1), dict(rotate_jitter=True)):
        with pytest.raises(ValueError):
            painting.clean([stamp("forest", **bad)])
    with pytest.raises(ValueError):
        painting.clean([dict(brush(), rotate_jitter=10)])


@needs_node
def test_browser_validates_variation_as_the_server_does():
    good = [stamp("forest"), stamp("range", id="v", **VARIED)]
    theirs = node("const p=require(process.argv[1]);process.stdout.write(JSON.stringify(p.validate(JSON.parse(process.argv[2]))))",
                  json.dumps(good))
    assert theirs == painting.clean(good)
    for bad in (dict(stamp("forest"), rotate_jitter=200), dict(brush(), color_jitter=.5)):
        result = subprocess.run([NODE, "-e", "const p=require(process.argv[1]);p.validate(JSON.parse(process.argv[2]))",
                                 str(MODULE), json.dumps([bad])], capture_output=True, text=True)
        assert result.returncode != 0


@needs_node
@pytest.mark.parametrize("key", [(37, 1.0, 0.0), (0, .84, .1), (-122, 1.16, -.08), (90, 1.0, 0.0)])
def test_browser_and_server_turn_and_tint_a_stamp_to_the_same_pixels(key):
    rng = np.random.default_rng(11)
    sprite = rng.integers(0, 256, (13, 17, 4), dtype=np.uint8)
    sprite[:3, :, 3] = 0
    ours, ax, ay = painting.vary_sprite(sprite, 8, 11, key)
    theirs = node("const p=require(process.argv[1]);const [w,h,data,key]=JSON.parse(process.argv[2]);"
                  "const out=p.varySprite({data:Uint8ClampedArray.from(data),width:w,height:h,ax:8,ay:11},key);"
                  "process.stdout.write(JSON.stringify([out.width,out.height,out.ax,out.ay,Array.from(out.data)]))",
                  json.dumps([17, 13, sprite.ravel().tolist(), list(key)]))
    width, height, tax, tay, data = theirs
    assert (width, height, tax, tay) == (ours.shape[1], ours.shape[0], ax, ay)
    data = np.asarray(data, dtype=np.uint8).reshape(height, width, 4)
    # The same pixels, to the last bit where the two sides' cosines agree.
    assert int(np.abs(data.astype(int) - ours.astype(int)).max()) <= 1
    if key[0] == 0:
        assert np.array_equal(data, ours) and (ax, ay) == (8, 11)


def test_turned_and_tinted_stamps_draw_differently_and_tiles_still_agree():
    plain = cartography.clean_appearance({"painting": [stamp("range")]}, rs.LAYER_IDS)
    varied = cartography.clean_appearance({"painting": [stamp("range", **VARIED)]}, rs.LAYER_IDS)

    def drawn(appearance, origin=(0, 0), size=(1200, 600)):
        plan = {"appearance": appearance, "resolution": {"width": 1200, "height": 600}, "layer_ids": ["objects"]}
        return np.asarray(painting.draw_layer(Image.new("RGBA", size), _Window(plan, origin, size), "base", {}))
    whole = drawn(varied)
    assert whole[..., 3].any() and not np.array_equal(whole, drawn(plain))
    stitched = np.zeros_like(whole)
    for x in (0, 600):
        window = drawn(varied, (x - 16, -16), (632, 632))
        stitched[:, x:x + 600] = window[16:616, 16:616]
    assert np.array_equal(whole, stitched)
