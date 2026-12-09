"""Tree unfolding, seam optimisation, persistence and the browser projection."""
import json
from pathlib import Path
import subprocess

import numpy as np
import pytest

from world import dymaxion as dy, icosahedral as ico, presentation as pr


def test_strip_is_the_existing_sheet_and_fuller_is_a_distinct_foldable_net():
    strip = ico.Icosahedron(layout=dy.unfold(dy.STRIP))
    for old, new in zip(ico.pole_up().faces, strip.faces):
        np.testing.assert_allclose(old.net, new.net, atol=1e-14)
    fuller = dy.solid("dymaxion")
    assert not np.array_equal(strip.joined, fuller.joined)
    assert len(fuller.cells) == 20
    assert sum(e["joined"] for e in fuller.edges()) == 19
    assert len(ico.fold_tabs(fuller)) == 11
    for e in fuller.edges():
        (a, p, q), (b, r, s) = e["sides"]
        if e["joined"]:
            np.testing.assert_allclose([p, q], [s, r], atol=1e-14)
            assert fuller.joined[a, b]


def test_invalid_tree_and_rotation_cannot_enter_world(tmp_path):
    saved = pr.save_presentation(str(tmp_path), {"projection": "icosahedron"})
    assert "dymaxion_net" not in saved
    before = (tmp_path / "presentation.json").read_bytes()
    for mask in [0, 2**19-1, -1, 2**31]:
        with pytest.raises(ValueError):
            dy.unfold(mask)
    for bad in [[], "../bad", "dymaxion-00000000-" + "p1000000-"*3 + "p1000000",
                "dymaxion-145ffd47-" + "-".join(["p0000000"]*4)]:
        with pytest.raises(ValueError):
            pr.save_presentation(str(tmp_path), {"dymaxion_net": bad})
    assert (tmp_path / "presentation.json").read_bytes() == before


def test_assist_keeps_at_least_as_much_land_as_before(tmp_path):
    rng = np.random.default_rng(84)
    land = rng.random((90,180)) < .38
    np.savez(tmp_path / "world_data.npz", land=land)
    key = dy.token(dy.FULLER, ico._axis_turn(1, .44))
    for mode in ["auto", "rotate"]:
        result = dy.editor_data(tmp_path, mode, key)["projection"]
        assert dy.valid(result)
        assert ico.land_on_cuts(dy.solid(result), land, 96) <= ico.land_on_cuts(dy.solid(key), land, 96)
        if mode == "rotate":
            assert dy.decode(result)[0] == dy.FULLER
        else:
            assert dy.decode(result)[0] != dy.FULLER
    uniform = np.ones_like(land)
    np.testing.assert_array_equal(ico.fewest_cuts_rotation(uniform, solid=dy.solid(key)), dy.solid(key).rotation)
    pr.save_presentation(str(tmp_path), {"projection": "dymaxion", "dymaxion_net": result})
    assert pr.viewing_projection(str(tmp_path)) == result
    pr.save_presentation(str(tmp_path), {"projection": "equal-earth"})
    assert pr.with_world_meridian(str(tmp_path), "dymaxion") == result
    assert dy.editor_data(tmp_path)["projection"] == result


def test_switching_classic_projections_preserves_meridian_and_authored_net(tmp_path):
    world = str(tmp_path)
    net = dy.token(dy.STRIP, ico._axis_turn(1, .37))
    pr.save_presentation(world, {"projection": "dymaxion", "dymaxion_net": net, "central_meridian": 75})
    for classic in ("orthographic", "winkel-tripel", "sinusoidal", "goode-homolosine"):
        pr.save_presentation(world, {"projection": classic})
        assert pr.split_meridian(pr.viewing_projection(world)) == (classic, 75)
        assert pr.with_world_meridian(world, "dymaxion") == net
        pr.save_presentation(world, {"projection": "dymaxion"})
        assert pr.viewing_projection(world) == net
        assert pr.split_meridian(pr.with_world_meridian(world, classic)) == (classic, 75)


def test_browser_and_python_unfold_the_same_faces_and_seams():
    rng = np.random.default_rng(61)
    lon, lat = rng.uniform(-180,180,160), rng.uniform(-85,85,160)
    rotation = ico._axis_turn(1,.49) @ ico._axis_turn(0,-1.2)
    mask = dy.auto_mask(rng.random((64,128)) < .4, rotation)
    for key in ["dymaxion", dy.token(mask, rotation)]:
        script = """
const p = require('./web/map-projection.js');
const [id, lons, lats] = JSON.parse(require('fs').readFileSync(0,'utf8'));
const xy = lons.map((x,i) => p.toFraction(id,x,lats[i]));
console.log(JSON.stringify({xy: xy.map(q=>[q.x,q.y]), back: xy.map(q=>p.fromFraction(id,q.x,q.y)),
 outlines: p.outlines(id), aspect: p.describe(id).aspect,
 cuts: lons.slice(1).map((x,i)=>p.tears(id,lons[i],lats[i],x,lats[i+1]))}));
"""
        result = json.loads(subprocess.check_output(["node","-e",script], cwd=Path(__file__).resolve().parents[1],
                            input=json.dumps([key,lon.tolist(),lat.tolist()]), text=True))
        fx, fy = pr.forward_fraction(key, lon, lat)
        np.testing.assert_allclose(result["xy"], np.column_stack([fx,fy]), atol=1e-9)
        np.testing.assert_allclose([[q["lon"],q["lat"]] for q in result["back"]], np.column_stack([lon,lat]),atol=1e-8)
        np.testing.assert_allclose(result["outlines"],dy.solid(key).outlines(),atol=1e-12)
        assert result["aspect"] == pytest.approx(pr.sheet_aspect(key))
        np.testing.assert_array_equal(result["cuts"], pr.crosses_cut(key,lon[:-1],lat[:-1],lon[1:],lat[1:]))
        back_lon, back_lat, valid = pr.inverse_fraction(key, fx,fy)
        assert valid.all()
        np.testing.assert_allclose(back_lon,lon,atol=1e-8)
        np.testing.assert_allclose(back_lat,lat,atol=1e-8)


def test_labels_and_optional_print_marks_use_authored_faces(tmp_path):
    from test_vector_map import _fields
    from world import polyhedral_map as pm

    fields = _fields()
    np.savez(tmp_path / "world_data.npz", **fields)
    rotation = ico._axis_turn(1, 1.1)
    mask = dy.auto_mask(fields["elevation"] > 0, rotation)
    key = dy.token(mask, rotation)
    pr.save_presentation(str(tmp_path), {"projection": "dymaxion", "dymaxion_net": key})
    options = pm.clean_options(fmt="svg", land="bands", orientation="dymaxion", folds=False)
    builder = pm._Builder(str(tmp_path), options)
    assert builder.lens.projection == key
    assert builder.tabs_layer() is None
    assert len(builder.faces_layer().items) == 1
    assert len(builder.faces_layer().items[0].lines) == 22
    builder.poly.update(folds=True, tabs=True)
    assert len(builder.faces_layer().items[0].lines) == 11
    assert len(builder.faces_layer().items[1].lines) == 19 + 11
    assert len(builder.tabs_layer().items[0].rings) == 11
    row = next(e for e in builder.solid.edges() if e["joined"])
    i, p, q = row["sides"][0]
    edges = builder.net_to_sheet(np.array([(p+q)/2, builder.solid.faces[i].net.mean(axis=0)]))
    def box(point):
        x,y = point
        return x-1, y-1, x+1, y+1
    assert not builder.lens.whole(box(edges[0]))
    assert builder.lens.whole(box(edges[1]))
