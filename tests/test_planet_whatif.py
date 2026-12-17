"""The planet what-if (PW-1): another tilt, day, star or orbit, previewed on
a built world's own ground, writing nothing (world/planet_whatif.py)."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import numpy as np
import pytest

from world import planet_whatif as pw
from world import quick_look as ql
from world.config import LIMITS, PlanetConfig

ROOT = Path(__file__).resolve().parents[1]


def _world(tmp_path, **config):
    height, width = 72, 144
    rows, cols = np.mgrid[0:height, 0:width]
    elevation = np.full((height, width), -3500.0)
    # A continent from the tropics to the high north, so tilt moves climates.
    continent = ((rows - 26) / 22.0) ** 2 + ((cols - 72) / 40.0) ** 2 < 1.0
    elevation[continent] = 300.0
    np.savez_compressed(os.path.join(tmp_path, "world_data.npz"),
                        elevation=elevation.astype(np.float32))
    with open(os.path.join(tmp_path, "world_config.json"), "w") as handle:
        json.dump({"radius_km": 6100.0, "width": width, "height": height, **config}, handle)
    return str(tmp_path)


def _hashes(folder):
    out = {}
    for base, _dirs, files in os.walk(folder):
        for name in files:
            path = os.path.join(base, name)
            with open(path, "rb") as handle:
                out[os.path.relpath(path, folder)] = hashlib.sha256(handle.read()).hexdigest()
    return out


def test_describe_starts_from_the_world_and_the_config_bounds(tmp_path):
    world = _world(tmp_path, axial_tilt_deg=30.0)
    answer = pw.describe(world)
    assert answer["available"] is True
    assert answer["settings"]["axial_tilt_deg"] == 30.0
    for name in pw.FIELDS:
        assert answer["limits"][name] == list(LIMITS[name])
    assert [row["id"] for row in answer["star_types"]] == ["M", "K", "G", "F", "A"]
    assert answer["star_types"][2]["luminosity_solar"] == 1.0


def test_resolve_bounds_every_setting_by_the_config_limits():
    cfg = PlanetConfig()
    fields, clamped, rejected = pw.resolve(cfg, {
        "axial_tilt_deg": 400, "orbital_eccentricity": 0.99, "gravity": 3,
        "day_length_hours": "soon"})
    assert fields["axial_tilt_deg"] == LIMITS["axial_tilt_deg"][1]
    assert fields["orbital_eccentricity"] == LIMITS["orbital_eccentricity"][1]
    assert clamped["axial_tilt_deg"] == {"asked": 400.0, "used": 180.0}
    assert set(rejected) == {"gravity", "day_length_hours"}
    # A value equal to the world's is no change.
    assert pw.resolve(cfg, {"axial_tilt_deg": cfg.axial_tilt_deg})[0] == {}


def test_the_year_follows_keplers_law_when_asked():
    cfg = PlanetConfig()
    fields, _clamped, _rejected = pw.resolve(
        cfg, {"orbital_distance_au": 4 ** (1 / 3) * cfg.orbital_distance_au},
        year_follows_orbit=True)
    # a^3 four times as large: the year twice as long, in the same days.
    assert fields["year_length_days"] == pytest.approx(cfg.year_length_days * 2, rel=1e-4)
    doubled_day = pw.resolve(cfg, {"day_length_hours": cfg.day_length_hours * 2},
                             year_follows_orbit=True)[0]
    assert doubled_day["year_length_days"] == pytest.approx(cfg.year_length_days / 2, rel=1e-4)
    assert "year_length_days" not in pw.resolve(
        cfg, {"orbital_distance_au": 2.0})[0]


def test_a_flat_world_or_a_moon_is_not_previewed(tmp_path):
    flat = _world(tmp_path, world_shape="flat")
    assert pw.describe(flat)["available"] is False
    with pytest.raises(pw.Unavailable):
        pw.preview(flat, "w", {"axial_tilt_deg": 40})


def test_the_preview_writes_nothing_and_its_summary_quotes_its_measures(tmp_path):
    world = _world(tmp_path)
    before = _hashes(world)
    ql._BEFORE_CACHE.clear()
    pw._AFTER_CACHE.clear()
    result = pw.preview(world, "w", {"axial_tilt_deg": 60}, width=72)
    assert _hashes(world) == before, "a what-if writes nothing"
    assert result["width"] == 72 and result["height"] == 36
    assert result["fields"] == {"axial_tilt_deg": 60.0}
    for view in ("koppen", "biomes"):
        assert result["maps"][view]["before"].startswith("data:image/png;base64,")
        assert result["maps"][view]["after"] != result["maps"][view]["before"]
    for view in ("temperature", "rain"):
        assert result["maps"][view]["available"] is True
    assert result["summary"], "a 60 degree tilt changes something worth saying"
    assert "Nothing is saved" in result["statement"]
    found = result["measures"]
    for row in result["summary"]:
        if row["kind"] == "class_share":
            source = (found["groups"] if len(row["code"]) == 1 else found["classes"])[row["code"]]
            assert row["before"] == round(source["before"] * 100, 1)
            assert row["after"] == round(source["after"] * 100, 1)
        elif row["kind"] == "land_temperature":
            assert row["after"] == round(found["land_temperature_c"]["after"], 1)
        elif row["kind"] == "seasonal_swing":
            swing = found["land_seasonal_swing_c"]
            assert row["change"] == round(swing["after"] - swing["before"], 1)
        elif row["kind"] == "belt":
            belt = found["belts"][row["belt"]]
            suffix = "abs_lat" if row["way"] in ("poleward", "equatorward") else "lat"
            assert row["degrees"] == round(abs(belt[f"after_{suffix}"] - belt[f"before_{suffix}"]), 1)
        elif row["kind"] == "polar_edge":
            assert (row["before"], row["after"]) == (found["polar_edge_lat"]["before"],
                                                    found["polar_edge_lat"]["after"])
        elif row["kind"] == "land_rain":
            assert row["change_pct"] == found["land_rain_mm"]["change_pct"]
        assert row["text"] and "{" not in row["text"]
        assert "text" in row.get("i18n", {}), "each line is said in the reader's language"
    # The Köppen key lists every class on either map, its shares measured.
    legend = result["maps"]["koppen"]["legend"]
    assert abs(sum(row["after_share"] for row in legend) - 1.0) < 0.02
    # Nothing changed means nothing to preview.
    with pytest.raises(ValueError):
        pw.preview(world, "w", {"axial_tilt_deg": PlanetConfig().axial_tilt_deg})


def test_a_request_overtaken_by_a_newer_one_gives_way(tmp_path, monkeypatch):
    world = _world(tmp_path)
    place = os.path.realpath(world)
    pw._LATEST[place] = 0
    real = pw._LATEST

    class Ahead(dict):
        """Another request arrives while this one waits for the solver."""
        def get(self, key, default=None):
            return dict.get(self, key, default) + (1 if key == place else 0)

    monkeypatch.setattr(pw, "_LATEST", Ahead(real))
    with pytest.raises(pw.Superseded):
        pw.solve(world, "legacy", {"axial_tilt_deg": 40.0}, width=72)


def test_warming_solves_the_saved_look_once_in_memory(tmp_path):
    import time
    world = _world(tmp_path)
    before = _hashes(world)
    ql._BEFORE_CACHE.clear()
    assert pw.warm(world, width=72) is True
    for _ in range(300):
        if ql.cached_look(world, "legacy", 72):
            break
        time.sleep(0.1)
    assert ql.cached_look(world, "legacy", 72)
    assert pw.warm(world, width=72) is False, "a warm look is not solved again"
    assert _hashes(world) == before


def test_the_route_answers_and_refuses_unknown_keys(tmp_path):
    from studio_routes.world_actions import post_planet_whatif
    world = _world(tmp_path)
    refused = post_planet_whatif("w", world, {"settings": {}}, None)
    assert refused.status == 400
    empty = post_planet_whatif("w", world, {"changes": {}}, None)
    assert empty.status == 400
    pw._AFTER_CACHE.clear()


def test_the_climate_panel_offers_it_and_rebuilds_through_climate_apply():
    page = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    script = (ROOT / "web" / "planet-whatif.js").read_text(encoding="utf-8")
    lab = (ROOT / "web" / "climate-lab.js").read_text(encoding="utf-8")
    assert 'id="planet-whatif"' in page and 'src="planet-whatif.js"' in page
    assert "/planet-whatif" in script and "/climate-apply" in script
    assert "require('./planet-whatif.js')" in lab
    # Every setting the what-if changes can be applied by the rebuild.
    from world.climate_lab import COMPARABLE
    assert set(pw.FIELDS) <= set(COMPARABLE)


NODE_SCRIPT = r"""
const whatif = require(process.argv[1]);
const nodes = {};
const element = id => (nodes[id] ??= {id, value:'', innerHTML:'', textContent:'', hidden:false,
  checked: id === 'planet-whatif-keep-light' || id === 'planet-whatif-kepler', disabled:false,
  dataset:{}, style:{}, classList:{contains(){return false;}},
  setAttribute(name, value){this[name] = value;}, removeAttribute(name){delete this[name];},
  addEventListener(type, handler){(this.handlers ??= {})[type] = handler;},
  removeEventListener(){}, querySelector(){return null;}});
for (const id of ['planet-whatif','planet-whatif-body','planet-whatif-unavailable','planet-whatif-tilt',
  'planet-whatif-day','planet-whatif-light','planet-whatif-orbit','planet-whatif-eccentricity',
  'planet-whatif-star','planet-whatif-keep-light','planet-whatif-kepler','planet-whatif-year',
  'btn-planet-whatif-reset','btn-planet-whatif-rebuild','planet-whatif-status','planet-whatif-result',
  'climate-lab-panel']) element(id);
const described = {available:true, spin_locked:false,
  settings:{axial_tilt_deg:24.5, day_length_hours:26, year_length_days:402, star_luminosity_solar:1,
            star_mass_solar:1, orbital_distance_au:1, orbital_eccentricity:0},
  limits:{axial_tilt_deg:[0,180], day_length_hours:[1,2000], year_length_days:[1,100000],
          star_luminosity_solar:[0.0001,1000], star_mass_solar:[0.01,100], orbital_distance_au:[0.01,1000],
          orbital_eccentricity:[0,0.92]},
  star_types:[{id:'K', name:'Orange dwarf (K)', mass_solar:0.75, luminosity_solar:0.3164}]};
const png = 'data:image/png;base64,AAAA';
const preview = {width:4, height:2, seconds:3.2, fields:{axial_tilt_deg:40}, statement:'Nothing is saved.',
  maps:{koppen:{before:png, after:png, legend:[]}, biomes:{before:png, after:png}},
  summary:[{kind:'land_temperature', before:18, after:16.6, change:-1.4, text:'x'},
           {kind:'class_share', code:'ET', text:'Tundra grows from 1% to 9% of the land.'}]};
const calls = [];
const fetch = async (url, options = {}) => {
  calls.push([url, options.method || 'GET', options.body ? JSON.parse(options.body) : null]);
  if (url.includes('/planet-whatif') && !options.method) return {ok:true, status:200, json:async () => described};
  if (url.endsWith('/planet-whatif')) return {ok:true, status:200, json:async () => preview};
  if (url.endsWith('/climate-apply')) return {ok:true, status:200, json:async () => ({label:'Climate: axial tilt 24.5° → 40°'})};
  return {ok:false, status:404, json:async () => ({})};
};
const started = [];
const controller = whatif.create({document:{getElementById:id => nodes[id] || null, defaultView:null},
  state:{activeWorldId:'w1'}, fetch, escapeHtml:String, requestConfirmation:async () => true,
  startJob:(id, options) => started.push([id, options.kind]), setTimeout:fn => {fn(); return 1;}, clearTimeout(){}});
(async () => {
  controller.init();
  await controller.load();
  const tilt = nodes['planet-whatif-tilt'];
  const startedAt = tilt.value;
  tilt.value = '40';
  tilt.handlers.input({target:tilt});
  const asked = controller.changes();
  await controller.run();
  const html = nodes['planet-whatif-result'].innerHTML;
  nodes['planet-whatif-star'].value = 'K';
  nodes['planet-whatif-star'].handlers.change();
  const star = controller.draft();
  await new Promise(resolve => setTimeout(resolve, 0));
  await controller.rebuild();
  process.stdout.write(JSON.stringify({startedAt, asked, html, star, calls, started,
    rebuildShown: !nodes['btn-planet-whatif-rebuild'].hidden,
    year: nodes['planet-whatif-year'].textContent,
    kepler: whatif.keplerYear(described.settings, {...described.settings, orbital_distance_au: 4 ** (1/3)})}));
})().catch(error => { console.error(error); process.exit(1); });
"""


@pytest.mark.skipif(not __import__("shutil").which("node"), reason="node runs the browser module")
def test_the_panel_previews_on_release_and_rebuilds_what_it_previewed():
    import subprocess
    result = subprocess.run(["node", "-e", NODE_SCRIPT, str(ROOT / "web" / "planet-whatif.js")],
                            capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    out = json.loads(result.stdout)
    assert out["startedAt"] == "24.5", "the sliders start from the world"
    assert out["asked"] == {"axial_tilt_deg": 40}
    # The first touch warms the world's own look, once.
    assert [call[0] for call in out["calls"] if call[0].endswith("?warm=1")] == [
        "/api/worlds/w1/planet-whatif?warm=1"]
    posted = [call for call in out["calls"] if call[1] == "POST" and call[0].endswith("/planet-whatif")]
    assert posted[0][2] == {"changes": {"axial_tilt_deg": 40}, "year_follows_orbit": True}
    assert "Tundra grows from 1% to 9% of the land." in out["html"]
    assert "colder than now" in out["html"]
    assert 'class="planet-whatif-swipe"' in out["html"]
    # An orange dwarf keeping the sunlight moves the orbit in: d = sqrt(L).
    assert out["star"]["star_mass_solar"] == 0.75
    assert out["star"]["orbital_distance_au"] == pytest.approx(0.3164 ** 0.5, rel=1e-3)
    # The rebuild sends exactly the previewed fields, reviewed first.
    applies = [call for call in out["calls"] if call[0].endswith("/climate-apply")]
    assert [call[2] for call in applies] == [
        {"changes": {"axial_tilt_deg": 40}, "preview": True}, {"changes": {"axial_tilt_deg": 40}}]
    assert out["started"] == [["w1", "climate"]]
    assert out["kepler"] == pytest.approx(804, rel=1e-6)
