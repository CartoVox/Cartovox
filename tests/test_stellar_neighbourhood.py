"""The neighbourhood can borrow sky identities without rewriting that sky."""
from collections import Counter
import math
import pytest

from studio_routes import observatory
from test_weather_year import build_world
from world import sky_constellations as figures, sky_observatory as sky, stellar_neighbourhood as n


@pytest.fixture
def root(tmp_path):
    build_world(str(tmp_path))
    return tmp_path


def test_stellar_class_shares_uniform_volume_and_scaled_number_density():
    sample = [list(n.population(i)) for i in range(512)]
    assert sample[42] == list(n.population(42)) != sample[43]
    assert all(20 <= len(rows) <= 60 for rows in sample)
    rows = [r for stars in sample for r in stars]
    counts = Counter(r["kind"] for r in rows)
    shares = {k:v/len(rows) for k,v in counts.items()}
    assert .65 < shares["M"] < .78 and .1 < shares["K"] < .16 and .05 < shares["G"] < .09
    assert .02 < shares["F"] < .05 and .02 < shares["D"] < .07
    assert .004 < shares["A"] < .02 and .004 < shares["L"] < .02
    pairs = sum(bool(r["companion"]) for r in rows)
    assert .2 < pairs/len(rows) < .32
    assert all(0 < r["ly"] <= 50 for r in rows)
    assert sum(r["ly"] <= 25 for r in rows)/len(rows) == pytest.approx(.125, abs=.01)
    density = (len(rows)+pairs) / (512 * (4*math.pi/3) * 50**3 * n.SAMPLE)
    assert density == pytest.approx(.1, abs=.003)


def test_distance_modulus_and_combined_light():
    assert n.apparent(4.8, 10*n.PARSEC_LY) == pytest.approx(4.8)
    assert n.apparent(4.8, n.PARSEC_LY) == pytest.approx(-.2)
    assert n.combined(4, 4) == pytest.approx(3.247425, abs=1e-6)
    assert n.combined(3, 12) == pytest.approx(n.combined(12, 3))


def test_sky_neutrality_undo_and_round_trip(root):
    def night(**options):
        return sky.view(str(root), layer="stars", **options)
    original = night()
    first = observatory.get_neighbourhood("id", str(root), {}, {}).body
    assert first == n.read(root)
    assert not (root/n.FILE).exists() and not (root/sky.FILE).exists()
    visible = [r for r in first["systems"] if r["visible"]]
    assert visible and all(not r["name"].startswith("NS ") for r in visible)
    by_id = {s["id"]:s for s in original["catalogue"]}
    for r in visible:
        if "catalogue_id" in r:
            star = by_id[r["catalogue_id"]]
            assert star["magnitude"] == r["magnitude"]
            if "name" in star:
                assert r["name"] == star["name"]
    overlay = night(neighbours=True)
    assert {r["name"] for r in overlay["catalogue"] if r.get("nearby")} == {r["name"] for r in visible}
    removed = next(r["id"] for r in first["systems"] if not r["visible"])
    edited = visible[0]["id"]
    edits = {removed:None, edited:{"name":"Cairn", "inhabited":True, "note":"Landfall"},
             "a1":{"name":"Twin", "kind":"G", "companion":"K", "ly":11, "ra":90, "dec":-32}}
    def patch(data, rev):
        return observatory.patch_neighbourhood("id", str(root), {"edits":data,"revision":rev}, {})
    saved = patch(edits, first["revision"])
    assert saved.status == 200 and saved.body == n.read(root)
    rows = {r["id"]:r for r in saved.body["systems"]}
    assert removed not in rows and rows[edited]["inhabited"] and rows[edited]["note"] == "Landfall"
    assert rows["a1"]["visible"]
    assert patch({}, first["revision"]).status == 409
    assert night() == original
    overlay = night(neighbours=True)
    assert {"Cairn", "Twin"} <= {r["name"] for r in overlay["catalogue"] if r.get("nearby")}
    assert patch({}, saved.body["revision"]).body["systems"] == first["systems"]
    assert not (root/n.FILE).exists() and night() == original


def test_home_follows_the_orrery_and_visible_points_follow_constellation_edits(root):
    first = n.read(root)
    home = observatory.get_orrery("id", str(root), {}, {}).body["editor"]["system"]
    assert first["home"]["name"] == home["primary"]["name"]
    home["primary"]["name"] = "Hearth"
    sky.save(root, {"revision":sky.revision(root), "setup":{"system":home}})
    assert n.read(root)["home"]["name"] == "Hearth"
    with pytest.raises(sky.StaleSky):
        n.save(root, {"revision":first["revision"],"edits":{}})
    target = next(r for r in first["systems"] if "catalogue_id" in r)
    editor = figures.editor(str(root))
    star = next(s for s in editor["stars"] if s["id"] == target["catalogue_id"])
    star.update(ra_deg=141, dec_deg=-27, magnitude=2)
    figures.save(str(root), {"revision":editor["revision"],"sky":editor})
    now = next(r for r in n.read(root)["systems"] if r["id"] == target["id"])
    assert now["magnitude"] == 2 and now["name"] == target["name"]
    assert now["ra"] == pytest.approx(141) and now["dec"] == pytest.approx(-27)


@pytest.mark.parametrize("data", [
    {"home":None}, {"a1":None}, {"s1":{"name":""}}, {"s2":{"name":"x","ra":23}},
    {"a2":{"name":"X","kind":"M","ra":0,"dec":0,"ly":0}},
    {"a2":{"name":"X","kind":"A","ra":0,"dec":0,"ly":math.inf}},
    {"s2":{"name":"y","note":"x"*1001}}, {"s1":{"name":"x","inhabited":"yes"}}])
def test_invalid_edits_rejected(data):
    with pytest.raises(ValueError):
        n.clean(data)


def test_oblique_rotation_preserves_length_and_print_projection_keeps_the_distance():
    import json
    import subprocess
    from pathlib import Path
    rows = list(n.population(17))
    script = """
    const {position} = require('./web/stellar-neighbourhood.js');
    const stars = JSON.parse(require('fs').readFileSync(0,'utf8'));
    console.log(JSON.stringify(stars.map(r=>[position(r,true,0,0),position(r,false,.4,.55),
                                             position(r,false,1.5,-.5)])));
    """
    values = json.loads(subprocess.check_output(
        ['node', '-e', script], cwd=Path(__file__).parents[1], text=True, input=json.dumps(rows)))
    for row,(flat,a,b) in zip(rows,values,strict=True):
        assert flat[2] == 0 and a != b
        assert all(math.hypot(*v) == pytest.approx(row["ly"]) for v in (flat,a,b))
