"""Object shear: one slant, the same in the renderer, the SVG export and the editor.

A shear touches every place an object's frame is computed: `transform_points`,
`art_transform` and `_svg_transform` (and the paint masks that go through
them) in Python; the editor's draw transform, vertex hit-testing, bounds,
handles, masks, line of sight and caption paths in the browser. These tests
drive random transforms through both languages and compare the points.
"""
import json
import math
import re
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from world import editable_terrain, map_objects as objects, map_paint, render_studio as rs
from test_render_studio import world  # noqa: F401  (fixture)

NODE = shutil.which("node")
WEB = Path(__file__).resolve().parents[1] / "web"


def item(**values):
    return {**objects.DEFAULT, "id": "stamp-1", **values}


def random_items(count, seed=7):
    rng = np.random.default_rng(seed)
    result = []
    for index in range(count):
        result.append(item(
            id=f"o{index}", x=float(rng.uniform(0, 100)), y=float(rng.uniform(0, 100)),
            size=float(rng.uniform(.25, 40)), aspect=float(rng.uniform(.25, 4)),
            angle=float(rng.uniform(-180, 180)), flip=bool(rng.integers(0, 2)),
            # A quarter of them unslanted, so the old arithmetic is compared too.
            shear_x=0.0 if index % 4 == 0 else float(rng.uniform(-60, 60)),
            shear_y=0.0 if index % 4 in (0, 1) else float(rng.uniform(-60, 60))))
    return result


def svg_matrix(text):
    """Evaluate an SVG transform list the way a browser does, as a 3x3 matrix."""
    matrix = np.eye(3)
    for name, args in re.findall(r"(\w+)\(([^)]*)\)", text):
        values = [float(v) for v in args.replace(",", " ").split()]
        if name == "translate":
            step = np.array([[1, 0, values[0]], [0, 1, values[1]], [0, 0, 1]])
        elif name == "rotate":
            a = math.radians(values[0])
            step = np.array([[math.cos(a), -math.sin(a), 0], [math.sin(a), math.cos(a), 0], [0, 0, 1]])
        elif name == "skewX":
            step = np.array([[1, math.tan(math.radians(values[0])), 0], [0, 1, 0], [0, 0, 1]])
        elif name == "skewY":
            step = np.array([[1, 0, 0], [math.tan(math.radians(values[0])), 1, 0], [0, 0, 1]])
        elif name == "scale":
            step = np.diag([values[0], values[1], 1])
        else:
            raise AssertionError(name)
        matrix = matrix @ step
    return matrix


def apply(matrix, points):
    points = np.asarray(points, dtype=float)
    return points @ matrix[:2, :2].T + matrix[:2, 2]


def node(script, payload):
    result = subprocess.run([NODE, "-e", script, str(WEB), json.dumps(payload)],
                            capture_output=True, text=True, check=True)
    return json.loads(result.stdout)


LOCAL = [[-1, -1], [1, -1], [1, 1], [-1, 1], [0, 0], [.3, -.7], [-.45, .9]]


def test_unslanted_objects_keep_the_old_arithmetic_exactly():
    for value in random_items(40):
        value = {**value, "shear_x": 0, "shear_y": 0}
        angle = math.radians(value["angle"])
        rotate = np.array([[math.cos(angle), -math.sin(angle)], [math.sin(angle), math.cos(angle)]])
        scale = 1000 * value["size"] / 200
        factors = [scale * value["aspect"] * (-1 if value["flip"] else 1), scale]
        old = np.asarray(LOCAL) * factors @ rotate.T + [1000 * value["x"] / 100, 500 * value["y"] / 100]
        assert np.array_equal(objects.transform_points(value, LOCAL, 1000, 500), old)
        assert "skew" not in objects._svg_transform(value, 1000, 500)


def test_python_svg_transform_places_points_where_transform_points_does():
    for value in random_items(80):
        for height in (500, 1500):
            expected = objects.transform_points(value, LOCAL, 1000, height)
            drawn = apply(svg_matrix(objects._svg_transform(value, 1000, height)), LOCAL)
            assert np.allclose(drawn, expected, atol=1e-9)


def test_shear_matrix_inverts_and_art_sampling_uses_the_same_frame():
    for value in random_items(20):
        forward, backward = objects.shear_matrix(value), objects.shear_matrix(value, inverse=True)
        assert np.allclose(forward @ backward, np.eye(2), atol=1e-12)
    # A solid picture lands exactly inside the slanted square transform_points draws.
    value = item(kind="art", x=50, y=50, size=30, aspect=1.4, angle=25, shear_x=35, shear_y=-20)
    art = Image.new("RGBA", (64, 64), (200, 40, 40, 255))
    sampled = np.asarray(objects.art_transform(value, art, (1000, 1000), (0, 0), 1000, 1000))[..., 3] > 127
    outline = objects.transform_points(value, [[-1, -1], [1, -1], [1, 1], [-1, 1]], 1000, 1000)
    mask = Image.new("L", (1000, 1000))
    from PIL import ImageDraw
    ImageDraw.Draw(mask).polygon([tuple(p) for p in outline], fill=255)
    expected = np.asarray(mask) > 127
    overlap = (sampled & expected).sum() / (sampled | expected).sum()
    assert overlap > .98


@pytest.mark.skipif(not NODE, reason="node is required")
def test_browser_and_python_place_every_point_alike_over_random_transforms():
    items = random_items(160, seed=11)
    heights = [500, 666.6666666666666, 2000]
    script = r"""
      const web=process.argv[1],{items,local,heights}=JSON.parse(process.argv[2]);
      const t=require(web+'/render-transforms.js'),paint=require(web+'/render-paint.js'),sight=require(web+'/render-sight.js');
      const out=items.map(item=>heights.map(h=>({
        sheet:local.map(p=>{const a=t.toSheet(item,p,h);return [a.x,a.y];}),
        back:local.map(p=>t.toLocal(item,t.toSheet(item,p,h),h)),
        mask:paint.geometry(item,{points:local},h),
        unmask:local.map(p=>{const a=t.toSheet(item,p,h);return paint.local(item,{x:a.x/10,y:a.y*100/h},h);}),
        sight:sight.place?sight.place(item,local,h):null,
        svg:t.svgTransform(item,h),
        bounds:t.bounds([item],h),
      })));
      process.stdout.write(JSON.stringify(out));
    """
    result = node(script, {"items": items, "local": LOCAL, "heights": heights})
    for value, rows in zip(items, result):
        for height, row in zip(heights, rows):
            expected = objects.transform_points(value, LOCAL, 1000, height)
            assert np.allclose(row["sheet"], expected, atol=1e-9), value
            assert np.allclose(row["back"], LOCAL, atol=1e-9)
            assert np.allclose(row["mask"], expected, atol=1e-9)
            assert np.allclose(row["unmask"], LOCAL, atol=1e-9)
            if row["sight"] is not None:
                assert np.allclose(row["sight"], expected, atol=1e-9)
            assert np.allclose(apply(svg_matrix(row["svg"]), LOCAL), expected, atol=1e-9)
            corners = objects.transform_points(value, [[-1, -1], [1, -1], [1, 1], [-1, 1]], 1000, height)
            box = row["bounds"]
            assert math.isclose(box["left"], corners[:, 0].min(), abs_tol=1e-9)
            assert math.isclose(box["right"], corners[:, 0].max(), abs_tol=1e-9)
            assert math.isclose(box["top"], corners[:, 1].min(), abs_tol=1e-9)
            assert math.isclose(box["bottom"], corners[:, 1].max(), abs_tol=1e-9)
            # A stroke's sheet points, as the renderer and the SVG mask read them.
            stroke = {"points": LOCAL, "width": .2, "feather": 0, "opacity": 1, "mode": "erase"}
            points, _, _ = map_paint.mask_geometry(value, stroke, 1000, height)
            flat = objects.transform_points(value, LOCAL, 1000, height)
            assert np.allclose(points, flat, atol=1e-9)


@pytest.mark.skipif(not NODE, reason="node is required")
def test_browser_and_server_accept_the_same_shear_range():
    catalog = rs.catalog()
    script = r"""
      const web=process.argv[1],{catalog}=JSON.parse(process.argv[2]),api=require(web+'/render-objects.js');
      const make=v=>({...catalog.object_defaults,id:'a',...v});
      const out=[0,59.5,60,-60,60.01,-61,'12'].map(v=>{try{return api.validate([make({shear_x:v,shear_y:v})],catalog)[0].shear_x;}catch(e){return 'refused';}});
      process.stdout.write(JSON.stringify(out));
    """
    browser = node(script, {"catalog": catalog})
    server = []
    for v in (0, 59.5, 60, -60, 60.01, -61, "12"):
        try:
            server.append(objects.clean_objects([item(shear_x=v, shear_y=v)])[0]["shear_x"])
        except ValueError:
            server.append("refused")
    assert browser == server == [0, 59.5, 60, -60, "refused", "refused", 12]


@pytest.mark.skipif(not NODE, reason="node is required")
def test_caption_paths_copied_from_a_slanted_drawing_follow_its_slant():
    catalog = rs.catalog()
    drawing = item(kind="polygon", points=[[-1, -1], [1, -1], [0, 1]], x=40, y=50, size=20, angle=15, shear_x=30)
    script = r"""
      const web=process.argv[1],{drawing,catalog}=JSON.parse(process.argv[2]);
      const lettering=require(web+'/render-lettering.js');
      process.stdout.write(JSON.stringify(lettering.copyPath(drawing,catalog)));
    """
    path = np.asarray(node(script, {"drawing": drawing, "catalog": catalog}))
    # A caption path is in percent of the sheet width around the object's centre.
    expected = (objects.transform_points(drawing, drawing["points"] + [drawing["points"][0]], 1000, 1000)
                - [400, 500]) / 10
    assert np.allclose(path, expected, atol=.01)


def test_slanted_shapes_render_where_the_svg_says(world):  # noqa: F811
    value = item(kind="rectangle", x=50, y=50, size=20, angle=10, shear_x=40, shear_y=-15,
                 stroke="#000000", fill="#000000", width=.25)
    plan = rs.plan(world, resolution=512, layers=["objects"], appearance={"objects": [value]})
    alpha = rs.render_tile(rs.Source(world), plan, "objects", rs.tile_grid(512, 512)[0])[..., 3] > 127
    height, width = alpha.shape
    outline = apply(svg_matrix(objects._svg_transform(value, width, height)), [[-1, -1], [1, -1], [1, 1], [-1, 1]])
    mask = Image.new("L", (width, height))
    from PIL import ImageDraw
    ImageDraw.Draw(mask).polygon([tuple(p) for p in outline], fill=255)
    expected = np.asarray(mask) > 127
    assert (alpha & expected).sum() / (alpha | expected).sum() > .95


def test_terrain_vectors_keep_their_fingerprint_until_sheared():
    plain = item(kind="polygon", points=[[-1, -1], [1, -1], [0, 1]])
    before = editable_terrain.shape_fingerprint({k: v for k, v in plain.items()
                                                 if k not in ("shear_x", "shear_y", "clip")})
    assert editable_terrain.shape_fingerprint(plain) == before
    assert editable_terrain.shape_fingerprint({**plain, "shear_x": 12}) != before
