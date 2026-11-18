"""The author's own stars and constellations (world/sky_constellations.py)."""
import json
import os

import numpy as np
import pytest

from world import sky_constellations as sc


def _generated(count=6):
    """A small generated sky: stars along the equator a few degrees apart,
    one figure through the first three."""
    ra = np.arange(count) * 5.0
    vectors = np.stack([np.cos(np.radians(ra)), np.sin(np.radians(ra)), np.zeros(count)], -1)
    return {"vectors": vectors, "magnitudes": np.linspace(1.0, 4.0, count),
            "named": {0: {"name": "Lamp", "meaning": "lamp"}},
            "figures": [{"index": 0, "name": "Hunter", "anchor": 0, "edges": [[0, 1], [0, 2]]},
                        {"index": 1, "name": "Boat", "anchor": 3, "edges": [[3, 4]]}]}


def _sky(merged):
    """The editor's whole sky, as the client sends it back."""
    return {"stars": sc.sky_rows(merged),
            "figures": [{"id": f["id"], **({"from": f["from"]} if "from" in f else {}),
                         "name": f["name"], **({"colour": f["colour"]} if f.get("colour") else {}),
                         "edges": f["edges"]} for f in merged["figures"]]}


def test_no_edits_is_the_generated_sky():
    generated = _generated()
    merged = sc.merge(generated, None)
    assert merged["ids"] == list(range(6))
    assert np.allclose(merged["vectors"], generated["vectors"])
    assert [f["edges"] for f in merged["figures"]] == [[[0, 1], [0, 2]], [[3, 4]]]
    # An untouched sky sent back keeps nothing.
    assert sc.is_empty(sc.edits_from_sky(generated, _sky(merged)))


def test_a_moved_star_keeps_its_figure_and_brightness():
    generated = _generated()
    sky = _sky(sc.merge(generated, None))
    sky["stars"][1].update(ra_deg=40.0, dec_deg=12.0)
    edits = sc.edits_from_sky(generated, sky)
    assert list(edits["stars"]["moved"]) == ["1"]
    assert edits["stars"]["moved"]["1"]["magnitude"] == pytest.approx(generated["magnitudes"][1])
    assert edits["figures"] == []
    assert "1" in edits["anchors"]
    merged = sc.merge(generated, edits)
    ra, dec = sc.radec(merged["vectors"][1])
    assert (round(float(ra[0]), 4), round(float(dec[0]), 4)) == (40.0, 12.0)
    assert merged["figures"][0]["edges"] == [[0, 1], [0, 2]]


def test_added_and_removed_stars_and_drawn_lines():
    generated = _generated()
    sky = _sky(sc.merge(generated, None))
    sky["stars"] = [row for row in sky["stars"] if row["id"] != 2]
    sky["stars"].append({"id": "s1", "ra_deg": 10.0, "dec_deg": 20.0, "magnitude": 2.5, "colour": "#FFAA00"})
    sky["figures"][0]["edges"] = [[0, 1], [1, "s1"]]
    sky["figures"][0]["name"] = "The Hunter"
    sky["figures"] = sky["figures"][:1] + [
        {"id": "c1", "name": "Crown", "colour": "#88ccff", "edges": [["s1", 5]]}]
    edits = sc.edits_from_sky(generated, sky)
    assert edits["stars"]["removed"] == [2]
    assert edits["stars"]["added"][0]["colour"] == "#ffaa00"
    deleted = [f for f in edits["figures"] if f.get("deleted")]
    assert [f["from"]["index"] for f in deleted] == [1]
    merged = sc.merge(generated, edits)
    assert 2 not in merged["ids"] and "s1" in merged["ids"]
    names = [f["name"] for f in merged["figures"]]
    assert names == ["The Hunter", "Crown"]
    assert merged["figures"][0]["edges"] == [[0, 1], [1, "s1"]]
    assert merged["figures"][1]["colour"] == "#88ccff"
    # The round trip is stable: the merged sky sent back keeps the same edits.
    assert sc.edits_from_sky(generated, _sky(merged)) == edits


def test_lines_to_a_generated_star_that_is_gone_keep_it_as_the_authors():
    generated = _generated()
    sky = _sky(sc.merge(generated, None))
    sky["figures"].append({"id": "c1", "name": "Bridge", "edges": [[4, 5]]})
    edits = sc.edits_from_sky(generated, sky)
    # Another sky seed: star 4 now stands elsewhere and is fainter.
    changed = _generated()
    changed["vectors"] = changed["vectors"].copy()
    changed["vectors"][4] = [0.0, 0.0, 1.0]
    changed["magnitudes"] = changed["magnitudes"].copy()
    changed["magnitudes"][4] = 5.9
    merged = sc.merge(changed, edits)
    assert merged["kept"] == ["k4"]
    i = merged["ids"].index("k4")
    ra, dec = sc.radec(merged["vectors"][i])
    assert round(float(ra[0]), 4) == 20.0 and abs(float(dec[0])) < 1e-6
    assert merged["magnitudes"][i] == pytest.approx(generated["magnitudes"][4], abs=1e-3)
    bridge = next(f for f in merged["figures"] if f["name"] == "Bridge")
    assert bridge["edges"] == [["k4", 5]]
    # The new star 4 is the generated sky's own, and its generated figure
    # still reaches it.
    assert 4 in merged["ids"]
    assert [3, 4] in next(f for f in merged["figures"] if f["name"] == "Boat")["edges"]


def test_a_deleted_generated_figure_stays_deleted_only_while_it_is_the_same_one():
    generated = _generated()
    sky = _sky(sc.merge(generated, None))
    sky["figures"] = sky["figures"][1:]
    edits = sc.edits_from_sky(generated, sky)
    assert [f["name"] for f in sc.merge(generated, edits)["figures"]] == ["Boat"]
    # Another catalogue whose first figure hangs from another star: it shows.
    changed = _generated()
    changed["figures"] = [{**changed["figures"][0], "anchor": 5}] + changed["figures"][1:]
    assert [f["name"] for f in sc.merge(changed, edits)["figures"]] == ["Hunter", "Boat"]


def test_damaged_edits_are_refused(tmp_path):
    (tmp_path / sc.FILE).write_text(json.dumps({"stars": {"added": [{"id": "s1", "ra_deg": 1}]}}))
    with pytest.raises(ValueError):
        sc.read(str(tmp_path))
    with pytest.raises(ValueError):
        sc.edits_from_sky(_generated(), {"stars": [{"id": 0, "ra_deg": 0, "dec_deg": 0, "magnitude": 1}],
                                         "figures": [{"id": "c1", "name": "X", "edges": [[0, 3]]}]})
    with pytest.raises(ValueError):
        sc.edits_from_sky(_generated(), {"stars": [], "figures": [{"id": "c1", "name": " ", "edges": []}]})


def test_reset_to_generated_leaves_no_file(tmp_path):
    generated = _generated()
    sky = _sky(sc.merge(generated, None))
    sky["stars"][0]["magnitude"] = -1.0
    sc.write(str(tmp_path), sc.edits_from_sky(generated, sky))
    assert os.path.isfile(tmp_path / sc.FILE)
    assert sc.read(str(tmp_path))["stars"]["moved"]["0"]["magnitude"] == -1.0
    sc.write(str(tmp_path), sc.edits_from_sky(generated, _sky(sc.merge(generated, None))))
    assert not os.path.exists(tmp_path / sc.FILE)


def test_the_file_travels_with_the_world():
    from world.manifest import AUTHORITATIVE_FILES
    from world.precommit_hold import NOT_RESTORED
    from world.storage import AUTHORED_FILES
    assert sc.FILE in AUTHORITATIVE_FILES and sc.FILE in NOT_RESTORED and sc.FILE in AUTHORED_FILES


@pytest.fixture
def world(tmp_path):
    from test_weather_year import build_world
    return build_world(str(tmp_path))


def test_every_reader_sees_the_edited_sky(world):
    from studio_routes.observatory import get_constellations, patch_constellations
    from world import sky_observatory as sky, star_chart
    opened = sc.editor(world)
    assert opened["stars"] == opened["generated"]["stars"]
    stars = [dict(row) for row in opened["stars"]]
    brightest = min(stars, key=lambda row: row["magnitude"])
    brightest.update(ra_deg=(brightest["ra_deg"] + 7.0) % 360.0, colour="#ff8800")
    stars.append({"id": "s1", "ra_deg": 12.0, "dec_deg": 30.0, "magnitude": 0.5})
    figures = opened["figures"] + [{"id": "c1", "name": "The Lantern", "colour": "#aaccee",
                                   "edges": [[brightest["id"], "s1"]]}]
    stale = patch_constellations("w", world, {"revision": "old", "sky": {"stars": stars, "figures": figures}}, {})
    assert stale.status == 409
    saved = patch_constellations("w", world, {"revision": opened["revision"],
                                              "sky": {"stars": stars, "figures": figures}}, {})
    assert saved.status == 200
    again = get_constellations("w", world, {}, {}).body
    assert again["revision"] != opened["revision"]
    assert any(row["id"] == "s1" for row in again["stars"])
    # The observatory, its catalogue and the printed charts all draw it.
    seen = sky.view(world, layer="stars")
    assert seen["constellations"][-1]["name"] == "The Lantern"
    assert seen["constellations"][-1]["edges"] == [[brightest["id"], "s1"]]
    assert any(row["id"] == "s1" and row.get("author") for row in seen["catalogue"])
    moved = next(row for row in seen["catalogue"] if row["id"] == brightest["id"])
    assert moved["colour"] == "#ff8800"
    data = star_chart.catalogue(world)
    assert data["stars"] == seen["catalogue"]
    assert star_chart.draw(world, "north", "svg")[:4] == b"<?xm"


NODE = __import__("shutil").which("node")


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_the_editors_chart_is_the_printed_planisphere_and_turns_back():
    """A star dragged on the editor's chart lands where the chart shows it:
    its projection is world/star_chart.py's, and the wobble's frame turns
    back exactly."""
    import json as _json
    import subprocess
    import textwrap
    from pathlib import Path
    from world import sky_observatory as sky, star_chart
    module = (Path(__file__).resolve().parents[1] / "web" / "sky-constellation-editor.js").as_posix()
    axis = {"precession_deg": 40.0, "tilt_deg": 23.4, "epoch_tilt_deg": 25.0}
    frame = sky.precessed_stars(np.eye(3), axis).tolist()
    script = textwrap.dedent(f"""
        const ed = require({_json.dumps(module)});
        const frame = {_json.dumps(frame)};
        const out = [];
        for (const [ra, dec, north] of [[10, 50, true], [200, -40, false], [300, 5, true]]) {{
          const now = ed.toRaDec(ed.forward(frame, ed.toVector(ra, dec)));
          const p = ed.project(now[0], now[1], north);
          const back = ed.toRaDec(ed.backward(frame, ed.toVector(...ed.unproject(p.x, p.y, north))));
          out.push({{now, p, back}});
        }}
        process.stdout.write(JSON.stringify(out));
    """)
    result = subprocess.run([NODE, "-e", script], capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    rows = _json.loads(result.stdout)
    for (ra, dec, north), row in zip([(10, 50, True), (200, -40, False), (300, 5, True)], rows):
        turned = sky.precessed_stars(sc.vector(ra, dec)[None, :], axis)
        now_ra, now_dec = sc.radec(turned)
        assert row["now"] == pytest.approx([float(now_ra[0]), float(now_dec[0])], abs=1e-6)
        x, y, _ = star_chart._project([row["now"][0]], [row["now"][1]], north)
        assert (row["p"]["x"], row["p"]["y"]) == pytest.approx((float(x[0]), float(y[0])), abs=1e-6)
        assert row["back"] == pytest.approx([ra, dec], abs=1e-6)


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_the_editors_names_keep_clear_of_each_other():
    """Figure names on the editor's chart never overlap: each is moved to a
    free side of its figure (with a leader line when pushed away), the
    chosen figure's name is always drawn, and a name with no room near its
    figure is left off, the faintest first."""
    import json as _json
    import subprocess
    from pathlib import Path
    module = (Path(__file__).resolve().parents[1] / "web" / "sky-constellation-editor.js").as_posix()
    script = f"""
        const ed = require({_json.dumps(module)});
        const bounds = {{x0: 0, y0: 0, x1: 400, y1: 400}};
        // Six figures whose middles all but coincide.
        const crowd = [0, 1, 2, 3, 4, 5].map(i => ({{id: 'f' + i, name: 'Name' + i, x: 200 + i, y: 200,
          width: 60, rank: i, keep: false}}));
        crowd[5].keep = true; crowd[5].rank = -Infinity;
        const placed = ed.placeLabels(crowd, 12, bounds, [{{x0: 180, x1: 220, y0: 150, y1: 160}}]);
        // A hundred in a small box: most are dropped, the brightest kept.
        const many = Array.from({{length: 100}}, (_, i) => ({{id: 'm' + i, name: 'M', x: 50, y: 50,
          width: 30, rank: i}}));
        const kept = ed.placeLabels(many, 12, {{x0: 0, y0: 0, x1: 100, y1: 100}});
        process.stdout.write(JSON.stringify({{placed, kept: kept.map(row => row.id)}}));
    """
    result = subprocess.run([NODE, "-e", script], capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    out = _json.loads(result.stdout)
    boxes = [(row["x"] - 32, row["x"] + 32, row["y"] - 7, row["y"] + 7) for row in out["placed"]]
    for i, a in enumerate(boxes):
        for b in boxes[i + 1:]:
            assert not (a[0] < b[1] and b[0] < a[1] and a[2] < b[3] and b[2] < a[3])
    assert out["placed"][0]["id"] == "f5"
    assert len(out["placed"]) == 6
    assert any(row["leader"] for row in out["placed"])
    assert 0 < len(out["kept"]) < 100 and out["kept"][0] == "m0"
    assert out["kept"] == sorted(out["kept"], key=lambda name: int(name[1:]))
