"""Orrery proposals stay off disk, even when its home-world panel is used."""
from dataclasses import asdict
import hashlib
import json
import math

import pytest

from studio_routes import jobs, observatory
from world import orrery_editor as editor, planetary_system as ps, sky_observatory as sky
from world.config import PlanetConfig
from world.orbit import EARTH_ORBIT_DAYS
from test_weather_year import build_world


def test_proposals_are_deterministic_and_an_authored_empty_system_stays_empty():
    source = sky.clean({})
    first = editor.proposed_setup(PlanetConfig(seed=3),source)
    assert first == editor.proposed_setup(PlanetConfig(seed=3),source)
    assert first != editor.proposed_setup(PlanetConfig(seed=4),source)
    assert sky.clean(first) == first
    assert not source["planets"] and "system" not in source
    assert {row["type"] for row in first["planets"]} == {"rocky","gas","ice"}
    empty = sky.clean({**first,"planets":[]})
    assert editor.proposed_setup(PlanetConfig(seed=3),empty) == empty
    legacy = sky.clean({"planets":[{"name":"Ember","radius_earth":1.3,"colour":"#aabbcc"}]})
    assert "system" not in legacy
    proposed = editor.proposed_setup(PlanetConfig(),legacy)
    assert len(proposed["planets"]) == 1
    assert proposed["planets"][0]["name"] == "Ember"


def test_kepler_and_flux_edges_use_the_visual_stars_without_changing_the_home_orbit():
    cfg=PlanetConfig(seed=7,day_length_hours=12,year_length_days=500)
    unchanged = asdict(cfg)
    setup = editor.proposed_setup(cfg,sky.clean({}))
    row = setup["planets"][0]
    row["distance_au"] = 2
    setup["system"]["companion"] = dict(setup["system"]["primary"],name="Other",mode="circumbinary",separation_au=.2)
    setup = sky.clean(setup)
    result = ps.orrery(cfg,setup)
    assert asdict(cfg) == unchanged
    assert result["year_local_days"] == 500
    assert result["home"] == ps.orrery(cfg,sky.clean({}))["home"]
    assert result["stars"][0]["orbit_au"] == .1
    assert result["stars"][1]["period_local_days"] == pytest.approx(2*EARTH_ORBIT_DAYS*math.sqrt(.2**3/2),abs=.0001)
    assert result["planets"][0]["period_local_days"] == pytest.approx(4*EARTH_ORBIT_DAYS,rel=1e-5)
    assert result["habitable_zone"]["inner_au"] == pytest.approx(math.sqrt(2/1.1))
    assert result["habitable_zone"]["outer_au"] == pytest.approx(math.sqrt(2/.36))
    assert editor.moon_period(dict(mass_lunar=1,distance_km=384400),1,24) == pytest.approx(27.3,abs=.1)


@pytest.mark.parametrize("bad", [{"mass_earth":-1}, {"type":"binary"}, {"rings":1},
                                  {"satellites":[{"name":"Inside","distance_km":400}]},
                                  {"satellites":[{"name":"Many"}]*9}])
def test_invalid_system_rejected(bad):
    with pytest.raises(ValueError):
        sky.clean({"planets":[dict(bad,name="Test")]})


def test_save_round_trip_conflict_and_rebuild_handoff(tmp_path,monkeypatch):
    root = str(tmp_path)
    build_world(root)
    config = tmp_path/"world_config.json"
    config.write_text(json.dumps({**json.loads(config.read_text()),"seed":42}))
    def hashes():
        return [hashlib.sha256((tmp_path/f).read_bytes()).digest()
                for f in ("world_config.json","world_data.npz")]
    before = hashes()
    body = observatory.get_orrery("w",root,{},{}).body
    draft = body["editor"]
    assert draft["generated"] and not (tmp_path/sky.FILE).exists()
    draft["system"]["primary"]["name"]="Cairn"
    draft["system"]["primary"]["luminosity_solar"]=4
    draft["planets"][0].update(name="Fleet",rings=True,mass_earth=2.5)
    patch = {"setup":{k:draft[k] for k in ("system","planets")},"revision":draft["revision"]}
    saved = observatory.patch_observatory("w",root,patch,{})
    assert saved.status == 200 and sky.load(root)["system"] == draft["system"]
    assert observatory.patch_observatory("w",root,patch,{}).status == 409
    again = observatory.get_orrery("w",root,{},{}).body
    assert not again["editor"]["generated"]
    assert again["stars"][0]["display_name"] == "Cairn"
    assert again["planets"][0]["rings"] and again["planets"][0]["mass_earth"] == 2.5
    changes = {"year_length_days":447,"orbital_distance_au":1.2,"axial_tilt_deg":33,"moon_mass_lunar":0}
    preview = {"changes":changes,"preview":True,"orrery_revision":draft["revision"]}
    assert jobs.post_climate_apply("w",root,preview,{}).status == 409
    preview["orrery_revision"] = sky.revision(root)
    plan = jobs.post_climate_apply("w",root,preview,{})
    assert plan.status == 200 and set(plan.body["changed"]) == set(changes)
    assert jobs.post_climate_apply("w",root,{**preview,"changes":{"seed":5}},{}).status == 400
    assert hashes() == before
    captured = []
    monkeypatch.setattr(jobs,"_launch",lambda ctx,job: captured.append(job))
    jobs.post_climate_apply("w",root,{**preview,"preview":False},{})
    assert captured[0].kind == "climate" and hashes() == before


@pytest.mark.parametrize("had_sky", [True, False])
@pytest.mark.parametrize("outcome", ["complete", "cancel", "fail", "stale"])
def test_home_moons_are_staged_only_during_the_confirmed_job(tmp_path, monkeypatch, had_sky, outcome):
    from dataclasses import replace
    from test_job_resilience import _StubHandle, _erosion_spec, _resimulate_world
    from world import jobs as worker, world_update_job_runners as runners
    from world.tides import added_moons
    _, root = _resimulate_world(tmp_path, "world_erode")
    path = root / sky.FILE
    config = root / "world_config.json"
    config.write_text('{"seed":5,"erosion_passes":2}')
    if had_sky:
        path.write_text('{"planets":[{"name":"Astra"}]}')
    revision = sky.revision(root)
    moons = [{"name":"Tern", "distance_km":345678}]
    plan = editor.home_plan(root, {"moons":moons})
    assert plan["fields"] == {}
    assert not sky.load(root)["moons"]
    assert sky.revision(root) == revision
    if outcome == "stale":
        path.write_text('{"planets":[{"name":"Newer"}]}')
    before = path.read_bytes() if path.exists() else None
    old_config = config.read_bytes()
    seen = []
    def rebuild(*args, **kwargs):
        cfg = PlanetConfig(out_dir=str(root))
        seen.extend(added_moons(cfg))
        if outcome == "cancel":
            raise worker.GenerationCancelled("cancelled")
        if outcome == "fail":
            raise RuntimeError("failed")
        kwargs["commit_callback"]()
        return {}
    monkeypatch.setattr("world.override.resimulate_with_overrides", rebuild)
    spec = replace(_erosion_spec(root), settings={}, updated_config={"seed":5,"erosion_passes":2},
                   sky_moons=plan["sky_moons"], sky_revision=revision)
    handle = _StubHandle()
    runners.run_erosion_accept(handle, spec)
    assert seen == ([] if outcome == "stale" else plan["sky_moons"])
    if outcome == "complete":
        assert handle.failed is None
        assert sky.load(root)["moons"] == plan["sky_moons"]
        assert "moons" not in json.loads(config.read_text())
        if had_sky:
            assert sky.load(root)["planets"][0]["name"] == "Astra"
    else:
        assert (path.read_bytes() if path.exists() else None) == before
        assert config.read_bytes() == old_config


@pytest.mark.parametrize("mode", ["single", "circumbinary", "companion"])
def test_live_orbits_match_the_saved_model(tmp_path, mode):
    """Changing the clock, a moon or a binary cannot make Save jump a track."""
    import subprocess
    from pathlib import Path
    from world.tides import added_moon_month_local_days
    build_world(str(tmp_path))
    cfg = PlanetConfig(seed=7, orbital_eccentricity=.6, longitude_of_periapsis_deg=57,
                       year_length_days=402, day_length_hours=19, star_system=mode)
    setup = editor.proposed_setup(cfg, sky.clean({"moons":[{"name":"Kestrel"}]}))
    body = ps.orrery(cfg, setup)
    body["editor"] = editor.editor_data(tmp_path, cfg, setup, True)
    script = """
    const {preview} = require('./web/orrery-editor.js');
    const body = JSON.parse(require('fs').readFileSync(0,'utf8'));
    console.log(JSON.stringify(preview(body,body.editor,'home')));
    """
    preview = json.loads(subprocess.check_output(
        ["node", "-e", script], cwd=Path(__file__).parents[1], text=True, input=json.dumps(body)))
    assert preview["habitable_zone"] == pytest.approx(body["habitable_zone"])
    for model, live in zip(body["home"]["path"], preview["home"]["path"], strict=True):
        assert live == pytest.approx(model, abs=5.1e-4)
    first = preview["home"]["satellites"][0]
    assert first["period_local_days"] == pytest.approx(added_moon_month_local_days(cfg, first))
    for model, live in zip(body["planets"], preview["planets"], strict=True):
        assert live["period_local_days"] == pytest.approx(model["period_local_days"])
        for moon, rendered in zip(model["satellites"], live["satellites"], strict=True):
            assert rendered["period_local_days"] == pytest.approx(moon["period_local_days"])
