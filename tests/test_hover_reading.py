"""A hover reading is a lookup in saved fields, with the cause attached."""
from __future__ import annotations

import math

from studio_routes.world_read import dispatch_world_read_route
from tests.professionalization_world import build_professionalization_world
from world import hover_reading as hr
from world.koppen import KOPPEN_CLASSES


def test_wind_belts_and_compass_points_read_as_a_sailor_would():
    assert hr.wind_belt(3.0)[0] == "doldrums"
    assert hr.wind_belt(-20.0)[0] == "trade easterlies"
    assert hr.wind_belt(48.0)[0] == "westerlies"
    assert hr.wind_belt(75.0)[0] == "polar easterlies"
    # A wind blowing toward the west comes from the east.
    assert hr.compass_from(-5.0, 0.0) == "E"
    assert hr.compass_from(0.0, 5.0) == "S"
    assert hr.compass_from(3.0, 3.0) == "SW"
    assert hr.compass_from(0.0, 0.0) is None
    assert hr.compass_from(math.nan, 1.0) is None


def test_every_koppen_class_has_a_cause():
    for code, _name, _colour in KOPPEN_CLASSES:
        assert hr.koppen_why(code), code
    assert "convergence" in hr.koppen_why("Af")
    assert hr.koppen_why("BWh") == hr.koppen_why("BWk")
    assert hr.koppen_why("Dfc") != hr.koppen_why("Dfb")


def test_a_reading_is_a_cached_lookup_with_class_wind_and_biome(tmp_path):
    world = build_professionalization_world(tmp_path)
    hr._FIELDS.clear()
    reading = hr.read_point(str(world), 10.0, -20.0)
    assert reading["schema_version"] == 1
    assert set(reading) >= {"cell", "land", "elevation_m"}
    assert reading["cell"]["row"] >= 0 and reading["cell"]["col"] >= 0
    if reading["land"] and "koppen" in reading:
        assert reading["koppen"]["code"] and reading["koppen"]["why"]
    assert "wind" in reading and reading["wind"]["belt"] == "trade easterlies"
    assert reading["wind"]["season"] == "annual"
    assert len(hr._FIELDS) == 1
    again = hr.read_point(str(world), 10.0, -20.0, "midwinter")
    assert len(hr._FIELDS) == 1, "the world's fields stay loaded between readings"
    assert again["wind"]["season"] in ("midwinter", "annual")
    # Longitude wraps, latitude clamps, and a nonsense season reads as annual.
    wrapped = hr.read_point(str(world), 95.0, 200.0, "monsoon")
    assert wrapped["cell"]["row"] == 0 and wrapped["wind"]["season"] == "annual"


def test_the_reading_route_answers_quickly_and_validates_its_query(tmp_path):
    build_professionalization_world(tmp_path)
    world_id = "world_professionalization"
    ok = dispatch_world_read_route(
        f"/api/worlds/{world_id}/reading",
        query={"lat": ["10"], "lon": ["-20"], "season": ["spring"]},
        worlds_root=str(tmp_path))
    assert ok.status == 200 and "cell" in ok.body
    bad = dispatch_world_read_route(
        f"/api/worlds/{world_id}/reading", query={"lat": ["north"]},
        worlds_root=str(tmp_path))
    assert bad.status == 400 and "lat" in bad.body["error"]


def test_browser_hover_cache_follows_refreshed_map_source():
    import json
    import shutil
    import subprocess
    from pathlib import Path
    import pytest
    node=shutil.which('node')
    if not node:pytest.skip('Node is required')
    module=Path(__file__).resolve().parents[1]/'web/map-hover-reading.js'
    script=r"""
      global.state={activeWorldId:'one',activeLayer:'uv_exposure',mapCatalog:[
        {id:'uv_exposure',layout:'world-map',dynamic:{mode:'variants'},url:'/map?rev=one'}]};
      const api=require(MODULE),listeners={};
      let calls=0,time=1000;Date.now=()=>time;
      const image={naturalWidth:360,getBoundingClientRect:()=>({left:0,top:0,width:360,height:180}),
        addEventListener:(name,fn)=>listeners[name]=fn,removeEventListener:()=>{}};
      const reading={style:{},textContent:'',hidden:true};
      const nodes={'active-map-img':image,'map-mouse-coords':{},'map-hover-reading':reading};
      const doc={getElementById:id=>nodes[id],addEventListener:()=>{},removeEventListener:()=>{}};
      const win={setTimeout,fetch:async()=>({ok:true,json:async()=>({layer_reading:{line:'UV '+(++calls)}})})};
      const controller=api.create(doc,win);controller.init();
      (async()=>{
        const move=async()=>{time+=100;listeners.mousemove({clientX:180,clientY:90});await new Promise(setImmediate);};
        await move();await move();
        const before=calls;
        state.mapCatalog[0].url='/map?rev=two';await move();
        process.stdout.write(JSON.stringify({before,after:calls,line:reading.textContent}));
        controller.dispose();
      })().catch(error=>{console.error(error);process.exit(1);});
    """.replace('MODULE',json.dumps(str(module)))
    result=subprocess.run([node,'-e',script],text=True,capture_output=True,timeout=30)
    assert result.returncode==0,result.stderr
    assert json.loads(result.stdout)=={'before':1,'after':2,'line':'UV 2'}
