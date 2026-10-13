"""Behavior contracts for the extracted planet classification domain."""

import json
from pathlib import Path
import shutil
import subprocess
import textwrap

import pytest


ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")


def _run(script):
    module = (WEB / "planet-classification.js").as_posix()
    source = textwrap.dedent(f"""
        const planets = require({json.dumps(module)});
        const result = (() => {{ {script} }})();
        Promise.resolve(result).then(value =>
          process.stdout.write(JSON.stringify(value)));
    """)
    result = subprocess.run(
        [NODE, "-e", source], capture_output=True, text=True, timeout=60,
    )
    if result.returncode:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_planet_lifecycle_owns_one_delegated_profile_listener():
    result = _run("""
      const changes = [], host = {innerHTML:'',
        addEventListener(type, handler) {
          changes.push(['add', type]); this.handler = handler;
        },
        removeEventListener(type, handler) {
          changes.push(['remove', type, this.handler === handler]);
        }};
      const document = {getElementById(id) {
        return id === 'planet-pills' ? host : null;
      }};
      const controller = planets.create({document, state:{activePreset:'balanced'},
        escapeHtml:String, async fetch(url) {return {ok:true,
          async json(){return {planet_profiles:[{profile_id:'earthlike',
            preset:'earthlike', name:'Earthlike', summary:'Temperate'}],
            geographies:[{id:'balanced'}], classes:[]};}};}});
      const first = controller.init(), second = controller.init();
      return controller.load().then(() => {
        const added = changes.slice();
        controller.dispose(); controller.dispose();
        return {same:first === controller && second === controller,
          initialized:controller.isInitialized(), added,
          removed:changes.slice(added.length), html:host.innerHTML};
      });
    """)
    assert result["same"] is True
    assert result["initialized"] is False
    assert result["added"] == [["add", "click"]]
    assert result["removed"] == [["remove", "click", True]]
    assert "Earthlike" in result["html"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_legacy_planet_preset_maps_to_profile_plus_balanced_geography():
    result = _run("""
      const host = {innerHTML:'', addEventListener(){}, contains(){return true;}};
      const state = {activePreset:'thin_air'};
      const document = {getElementById(id) {
        return id === 'planet-pills' ? host : null;
      }};
      const controller = planets.create({document, state, escapeHtml:String,
        async fetch() {return {ok:true, async json(){return {
          planet_profiles:[{profile_id:'cold_desert', preset:'thin_air',
            name:'Cold desert', summary:'Thin air'}],
          geographies:[{id:'balanced'}], classes:[]};}};}});
      controller.init();
      return controller.load().then(() => new Promise(resolve =>
        setTimeout(() => resolve({preset:state.activePreset,
          profile:controller.currentProfile(),
          geographies:[...controller.geographyIds()]}), 0)));
    """)
    assert result == {
        "preset": "balanced",
        "profile": "cold_desert",
        "geographies": ["balanced"],
    }


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_resolution_uses_profile_and_geography_and_returns_new_overrides_copy():
    result = _run("""
      const calls = [], host = {innerHTML:'', addEventListener(){},
        contains(){return true;}};
      const card = {innerHTML:'', textContent:'', children:[],
        appendChild(node){this.children.push(node);}};
      const element = tag => ({tag, className:'', innerHTML:'', textContent:'',
        children:[], appendChild(node){this.children.push(node);}});
      const document = {getElementById(id) {
        if (id === 'planet-pills') return host;
        if (id === 'planet-class-card') return card;
        return null;
      }, createElement:element};
      const controller = planets.create({document,
        state:{activePreset:'archipelago'}, escapeHtml:String,
        async fetch(url, options) {
          calls.push([url, options?.method || 'GET',
            options?.body ? JSON.parse(options.body) : null]);
          if (url === '/api/planet-classes') return {ok:true,
            async json(){return {planet_profiles:[{profile_id:'earthlike',
              name:'Earthlike', summary:'Temperate'}],
              geographies:[{id:'archipelago'}],
              classes:[{class_id:'wet', name:'Wet world', summary:'Blue'}]};}};
          return {ok:true, async json(){return {class_id:'wet', code:'W1',
            planet_config:{radius_km:7000}, capabilities:{disabled:[]},
            overridden:[], limits:['No atmospheric chemistry'],
            ontology_note:'A bounded surface model.'};}};
        }});
      controller.init();
      return controller.load().then(() => new Promise(resolve =>
        setTimeout(() => {
          const first = controller.overrides(); first.radius_km = 1;
          resolve({calls, overrides:controller.overrides(),
            cardChildren:card.children.length});
        }, 0)));
    """)
    assert [
        "/api/planet-classes/resolve", "POST",
        {"planet_profile": "earthlike", "geography": "archipelago"},
    ] in result["calls"]
    assert result["overrides"] == {"radius_km": 7000}
    assert result["cardChildren"] >= 2


def test_app_commands_use_injected_controllers():
    from app_composition_probe import assert_app_commands
    assert_app_commands('create-brief', 'planetClassificationDomain', [
        ('setupPlanetClassification', 'init', []),
        ('loadPlanetTaxonomy', 'load', []),
        ('renderPlanetPills', 'render', []),
        ('resolvePlanetComposition', 'resolve', []),
        ('planetOverrides', 'overrides', []),
    ])


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_explicit_selection_requests_starters_but_restore_does_not():
    result = _run("""
      const changes=[];
      const controller=planets.create({document:{getElementById(){return null;}},
        onProfileChange:(profile,options)=>changes.push([profile,options]),
        async fetch(){return {json:async()=>({planet_profiles:[
          {profile_id:'earthlike'},{profile_id:'glaciated'}],geographies:[]})};}});
      return (async()=>{
        await controller.load();
        await controller.select('glaciated');
        await controller.select('earthlike',{applyStarter:false});
        await controller.reset();
        return changes;
      })();
    """)
    assert result == [['glaciated', {'applyStarter': True}],
                      ['earthlike', {'applyStarter': False}], ['earthlike', {}]]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_saved_planet_restores_without_requesting_starters_and_reset_persists_earth():
    result = _run("""
      const changes=[], writes=[];
      const host={innerHTML:'',addEventListener(){},removeEventListener(){}};
      const controller=planets.create({document:{getElementById(id){
          return id==='planet-pills'?host:null;}},
        state:{activePreset:'balanced'},
        storage:{getItem:()=> 'glaciated',setItem:(key,value)=>writes.push([key,value])},
        onProfileChange:(profile,options)=>changes.push([profile,options]),
        async fetch(){return {json:async()=>({planet_profiles:[
          {profile_id:'earthlike'},{profile_id:'glaciated'}],geographies:[]})};}});
      controller.init();
      return (async()=>{
        await controller.load();await Promise.resolve();
        const restored=controller.currentProfile();
        await controller.reset();controller.dispose();
        return {restored,changes,writes};
      })();
    """)
    assert result['restored'] == 'glaciated'
    assert result['changes'][0] == ['glaciated', {}]
    assert result['writes'] == [['fantasymap.planetProfile', 'earthlike']]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_blocked_storage_getter_does_not_prevent_planet_selection():
    result = _run("""
      const context={document:{getElementById(){return null;}},
        get storage(){throw new Error('blocked');},
        async fetch(){return {json:async()=>({planet_profiles:[
          {profile_id:'earthlike'},{profile_id:'glaciated'}],geographies:[]})};}};
      const controller=planets.create(context);
      return (async()=>{await controller.load();await controller.select('glaciated');
        await controller.reset();return controller.currentProfile();})();
    """)
    assert result == 'earthlike'
