"""Saved clipping masks cut objects and groups alike in the raster, the SVG and the editor."""
import json
import shutil
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw

from world import cartography as cart, map_clips, map_objects as objects, render_studio as rs
from test_render_studio import world  # noqa: F401  (fixture)

NODE = shutil.which("node")
WEB = Path(__file__).resolve().parents[1] / "web"
SVG = "{http://www.w3.org/2000/svg}"
TRIANGLE = {"id": "tri", "name": "Triangle", "points": [[20, 20], [80, 20], [50, 90]]}


def item(**values):
    return {**objects.DEFAULT, "id": "stamp-1", **values}


def square(**values):
    return item(**{"kind": "rectangle", "x": 50, "y": 50, "size": 90, "stroke": "#000000", "fill": "#000000",
                   "width": .25, **values})


def clean(appearance):
    return cart.clean_appearance(appearance, [layer["id"] for layer in rs.LAYERS])


def alpha(world, appearance, tile=512):  # noqa: F811
    plan = rs.plan(world, resolution=512, layers=["objects"], appearance=appearance)
    source, cache = rs.Source(world), {}
    height = plan["resolution"]["height"]
    out = np.zeros((height, 512), dtype=np.uint8)
    for part in rs.tile_grid(512, tile, height=height):
        pixels = rs.render_tile(source, plan, "objects", part, cache=cache)
        out[part["y"]:part["y"] + part["height"], part["x"]:part["x"] + part["width"]] = pixels[..., 3]
    return out


def polygon_mask(points, size):
    mask = Image.new("L", size)
    ImageDraw.Draw(mask).polygon([tuple(p) for p in points], fill=255)
    return np.asarray(mask) > 127


def test_masks_are_validated_and_every_use_must_name_one():
    good = clean({"clip_masks": [TRIANGLE], "objects": [square(clip="tri")]})
    assert good["clip_masks"] == [TRIANGLE] and good["objects"][0]["clip"] == "tri"
    assert clean({})["clip_masks"] == []
    for bad in ([{**TRIANGLE, "points": [[0, 0], [1, 1]]}], [TRIANGLE, TRIANGLE],
                [{**TRIANGLE, "points": [[0, 0], [300, 0], [0, 10]]}], [{**TRIANGLE, "extra": 1}],
                [{**TRIANGLE, "name": " "}], [TRIANGLE] * 33):
        with pytest.raises(ValueError):
            clean({"clip_masks": bad})
    with pytest.raises(ValueError, match="missing clipping mask"):
        clean({"objects": [square(clip="gone")]})
    with pytest.raises(ValueError, match="missing clipping mask"):
        clean({"objects": [square(group="g")], "object_groups": {"g": {"clip": "gone"}}})
    kept = clean({"clip_masks": [TRIANGLE], "objects": [square(group="g")],
                  "object_groups": {"g": {"clip": "tri"}}})
    assert kept["object_groups"] == {"g": {"visible": True, "locked": False, "clip": "tri"}}


def test_a_clipped_object_keeps_only_what_lies_inside_its_mask_and_tiles_agree(world):  # noqa: F811
    appearance = {"clip_masks": [TRIANGLE], "objects": [square(clip="tri")]}
    whole, tiled = alpha(world, appearance), alpha(world, appearance, tile=128)
    assert np.array_equal(whole, tiled)
    height = whole.shape[0]
    expected = polygon_mask(map_clips.outline(TRIANGLE, 512, height), (512, height))
    drawn = whole > 127
    assert (drawn & expected).sum() / (drawn | expected).sum() > .98
    # The same square unclipped covers far more.
    assert (alpha(world, {"objects": [square()]}) > 127).sum() > drawn.sum() * 1.5


def test_a_clipped_group_is_cut_as_one_picture(world):  # noqa: F811
    members = [square(id="a", x=35, size=30, group="g"), square(id="b", x=65, size=30, group="g"),
               square(id="c", x=50, y=85, size=8)]
    appearance = {"clip_masks": [TRIANGLE], "objects": members, "object_groups": {"g": {"clip": "tri"}}}
    drawn = alpha(world, appearance) > 127
    height = drawn.shape[0]
    inside = polygon_mask(map_clips.outline(TRIANGLE, 512, height), (512, height))
    free = alpha(world, {"objects": [members[2]]}) > 127
    # Group members appear only inside the mask; the ungrouped square is untouched.
    assert not (drawn & ~inside & ~free).any()
    assert (drawn & free).sum() == free.sum()
    assert np.array_equal(alpha(world, appearance), alpha(world, appearance, tile=128))


def test_svg_export_writes_one_clip_path_per_used_mask():
    spare = {"id": "spare", "name": "Unused", "points": [[0, 0], [10, 0], [0, 10]]}
    appearance = clean({"clip_masks": [TRIANGLE, spare],
                        "objects": [square(id="a", clip="tri"), square(id="b", group="g"), square(id="c")],
                        "object_groups": {"g": {"clip": "tri", "opacity": .5}}})
    root = ET.fromstring(objects.svg_document(appearance, 1000, 500))
    clips = root.findall(f".//{SVG}clipPath")
    assert [c.get("id") for c in clips] == ["clip-tri"]
    points = [[float(v) for v in pair.split(",")] for pair in clips[0].find(f"{SVG}polygon").get("points").split()]
    assert np.allclose(points, map_clips.outline(TRIANGLE, 1000, 500))
    assert root.find(f".//*[@id='object-a']").get("clip-path") == "url(#clip-tri)"
    assert root.find(f".//*[@id='object-c']").get("clip-path") is None
    group = root.find(f".//*[@data-composite-group='g']")
    assert group.get("clip-path") == "url(#clip-tri)" and group.get("opacity") == "0.5"
    plain = ET.fromstring(objects.svg_document(clean({"objects": [square()]}), 1000, 500))
    assert plain.find(f".//{SVG}clipPath") is None


@pytest.mark.skipif(not NODE, reason="node is required")
def test_browser_validates_masks_and_draws_shapes_outlines_like_the_server():
    catalog = rs.catalog()
    shape = item(kind="rectangle", x=40, y=45, size=20, aspect=1.5, angle=30, shear_x=20)
    cases = [[TRIANGLE], [{**TRIANGLE, "points": [[0, 0], [1, 1]]}], [TRIANGLE, TRIANGLE],
             [{**TRIANGLE, "points": [[0, 0], [300, 0], [0, 10]]}], [{**TRIANGLE, "extra": 1}]]
    script = r"""
      const web=process.argv[1],{cases,catalog,shape}=JSON.parse(process.argv[2]);
      const clips=require(web+'/render-clips.js'),t=require(web+'/render-transforms.js'),objects=require(web+'/render-objects.js');
      const verdicts=cases.map(c=>{try{clips.validate(c);return 'ok';}catch(e){return 'refused';}});
      const outline=clips.outlineOf(shape,v=>catalog.object_symbols[v.kind].paths,t.toSheet,500);
      let dangling='ok';try{clips.checkUses([{clip:'gone'}],{},[]);}catch(e){dangling='refused';}
      const groups=objects.validateGroups({g:{clip:'tri'}},[{...catalog.object_defaults,id:'a',group:'g'}]);
      const chain=objects.compositeChain({group:'g'},groups);
      process.stdout.write(JSON.stringify({verdicts,outline,dangling,groups,chain}));
    """
    result = json.loads(subprocess.run([NODE, "-e", script, str(WEB), json.dumps(
        {"cases": cases, "catalog": catalog, "shape": shape})], capture_output=True, text=True, check=True).stdout)
    server = []
    for case in cases:
        try:
            map_clips.clean_clip_masks(case)
            server.append("ok")
        except ValueError:
            server.append("refused")
    assert result["verdicts"] == server == ["ok", "refused", "refused", "refused", "refused"]
    corners = objects.transform_points(shape, objects.SYMBOLS["rectangle"]["paths"][0]["points"], 1000, 500)
    assert np.allclose(result["outline"], corners / [10, 5], atol=1e-9)
    assert result["dangling"] == "refused"
    assert result["groups"] == {"g": {"visible": True, "locked": False, "clip": "tri"}}
    assert result["chain"] == ["g"]
    assert objects.composite_chain({"group": "g"}, {"g": {"clip": "tri"}}) == ["g"]


@pytest.mark.skipif(not NODE, reason="node is required")
def test_a_saved_structure_leaves_the_maps_masks_behind():
    catalog = rs.catalog()
    script = r"""
      const web=process.argv[1],{catalog,items}=JSON.parse(process.argv[2]),structures=require(web+'/render-structures.js');
      process.stdout.write(JSON.stringify(structures.capture('Yard',items,[],1000,catalog).objects.map(o=>o.clip)));
    """
    items = [square(id="a", clip="tri"), square(id="b")]
    result = subprocess.run([NODE, "-e", script, str(WEB), json.dumps({"catalog": catalog, "items": items})],
                            capture_output=True, text=True, check=True)
    assert json.loads(result.stdout) == ["", ""]
