"""Executable lifecycle and request contracts for the Director controller."""

import json
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")


def _run(script):
    module = (WEB / "tectonic-director.js").as_posix()
    source = textwrap.dedent(f"""
        const tectonicDirector = require({json.dumps(module)});
        function node(id = '') {{
          const listeners = new Map();
          return {{id, value:'', open:false, disabled:false, innerHTML:'',
            textContent:'', dataset:{{}}, children:[], attributes:{{}},
            classList:{{add(){{}},remove(){{}},toggle(){{}}}},
            addEventListener(type, handler) {{
              const rows = listeners.get(type) || [];
              rows.push(handler); listeners.set(type, rows);
              globalThis.added += 1;
            }},
            removeEventListener(type, handler) {{
              const rows = listeners.get(type) || [];
              const index = rows.indexOf(handler);
              if (index >= 0) {{ rows.splice(index, 1); globalThis.removed += 1; }}
            }},
            setAttribute(key, value) {{this.attributes[key] = String(value);}},
            appendChild(child) {{this.children.push(child); return child;}},
            append(...children) {{this.children.push(...children);}},
            closest() {{return null;}},
          }};
        }}
        globalThis.added = 0;
        globalThis.removed = 0;
        const ids = ['director-panel','director-stages','director-problems',
          'director-note','director-count','director-map-status',
          'director-apply-state','btn-director-check','btn-director-undo',
          'btn-director-reset','btn-director-clear','btn-director-apply',
          'director-map-margin-kind','btn-director-audit',
          'btn-close-director-audit','director-audit-panel',
          'director-audit-summary','director-audit-findings',
          'cfg-n_plates','cfg-n_cratons','cfg-n_hotspots','director-guide'];
        const controls = Object.fromEntries(ids.map(id => [id, node(id)]));
        controls['cfg-n_plates'].value = '7';
        controls['cfg-n_cratons'].value = '3';
        controls['cfg-n_hotspots'].value = '2';
        const tools = ['select','plate','craton','motion','margin','delete']
          .map(value => {{const item=node(); item.dataset.directorMapTool=value; return item;}});
        const document = {{
          getElementById:id => controls[id] || null,
          querySelectorAll:selector => selector === '[data-director-map-tool]' ? tools : [],
          createElement:tag => node(tag),
        }};
        {script}
    """)
    result = subprocess.run(
        [NODE, "-e", source], capture_output=True, text=True, timeout=60)
    if result.returncode != 0:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_applied_document_requests_and_listener_lifecycle_are_owned_together():
    result = _run("""
      const stored = {
        'cartovox.tectonicIntent': JSON.stringify({name:'Applied', plates:[
          {id:'p-old',name:'Old',lat:0,lon:0}], cratons:[],margins:[],hotspots:[]}),
      };
      const writes = [], calls = [];
      const storage = {getItem:key => stored[key] || null,
        setItem(key,value){stored[key]=value; writes.push([key,JSON.parse(value)]);}};
      async function fetch(url, options = {}) {
        calls.push([url, options.method || 'GET',
          options.body ? JSON.parse(options.body) : null]);
        if (url === '/api/tectonic-director') return {ok:true,
          async json(){return {stages:[],margin_kinds:[],note:'Director note'};}};
        if (url === '/api/tectonic-director/preflight') return {ok:true,
          async json(){return {empty:false,problems:[],intent:{plates:[]}};}};
        return {ok:true, async json(){return {summary:'Audit ready',findings:[]};}};
      }
      const state = {activeWorldId:'world one'};
      const controller = tectonicDirector.create({document,state,storage,fetch,
        now:()=>1000,random:()=>0.25,escapeHtml:String});
      controller.init();
      const listenersAfterFirstInit = globalThis.added;
      controller.init();
      const before = controller.payload();
      controller.addMapSeed('plate', {lat:20,lon:30});
      const whileDraft = controller.payload();
      Promise.resolve().then(() => controller.apply()).then(() => controller.audit())
        .then(() => {
          const after = controller.payload();
          controller.dispose();
          process.stdout.write(JSON.stringify({before,whileDraft,after,calls,writes,
            listenersAfterFirstInit,listenersAfterSecondInit:globalThis.added,
            removed:globalThis.removed,summary:controls['director-audit-summary'].textContent}));
        });
    """)
    assert result["before"]["plates"] == [
        {"id": "p-old", "name": "Old", "lat": 0, "lon": 0}
    ]
    assert result["whileDraft"] == result["before"]
    assert len(result["after"]["plates"]) == 2
    assert result["calls"] == [
        ["/api/tectonic-director", "GET", None],
        ["/api/tectonic-director/preflight", "POST", {
            "tectonic_intent": result["after"],
            "n_plates": 7,
            "n_cratons": 3,
            "n_hotspots": 2,
        }],
        ["/api/worlds/world%20one/tectonic-director/audit", "GET", None],
    ]
    assert [row[0] for row in result["writes"]][-2:] == [
        "cartovox.tectonicIntent", "cartovox.tectonicIntentDraft"
    ]
    assert result["listenersAfterSecondInit"] == result["listenersAfterFirstInit"]
    assert result["removed"] == result["listenersAfterFirstInit"]
    assert result["summary"] == "Audit ready"


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_late_audit_response_cannot_replace_the_current_world():
    result = _run("""
      const pending = {};
      function fetch(url) {
        if (url === '/api/tectonic-director') return Promise.resolve({ok:true,
          async json(){return {stages:[],margin_kinds:[],note:''};}});
        return new Promise(resolve => {pending[url] = resolve;});
      }
      const state = {activeWorldId:'old'};
      const controller = tectonicDirector.create({document,state,fetch});
      controller.init();
      const oldAudit = controller.audit();
      state.activeWorldId = 'new';
      const newAudit = controller.audit();
      pending['/api/worlds/new/tectonic-director/audit']({ok:true,
        async json(){return {summary:'New world',findings:[]};}});
      Promise.resolve().then(() => newAudit).then(() => {
        pending['/api/worlds/old/tectonic-director/audit']({ok:true,
          async json(){return {summary:'Old world',findings:[]};}});
        return oldAudit;
      }).then(() => process.stdout.write(JSON.stringify({
        summary:controls['director-audit-summary'].textContent})));
    """)
    assert result == {"summary": "New world"}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_global_create_reset_clears_draft_and_applied_tectonic_intent():
    result = _run("""
      const stored={'cartovox.tectonicIntent':JSON.stringify({name:'Applied',
        plates:[{id:'p1',lat:0,lon:0}],cratons:[],margins:[],hotspots:[]})};
      const storage={getItem:key=>stored[key]||null,
        setItem:(key,value)=>stored[key]=value};
      const controller=tectonicDirector.create({document,storage,
        fetch:async()=>({ok:true,async json(){return {stages:[],margin_kinds:[]};}})});
      controller.init();const before=controller.payload();
      const cleared=controller.clearAll();
      process.stdout.write(JSON.stringify({before,cleared,after:controller.payload(),
        applied:JSON.parse(stored['cartovox.tectonicIntent']),
        draft:JSON.parse(stored['cartovox.tectonicIntentDraft'])}));
    """)
    assert result["before"]["plates"][0]["id"] == "p1"
    assert result["cleared"] is True
    assert result["after"] is None
    assert result["applied"]["plates"] == []
    assert result["draft"]["plates"] == []


def test_app_commands_use_injected_controllers():
    from app_composition_probe import assert_app_commands
    assert_app_commands('labs', 'tectonicDirectorDomain', [
        ('setupTectonicDirector', 'init', []),
        ('directorPayload', 'payload', []),
        ('loadDirectorCatalog', 'load', []),
        ('directorDocument', 'document', ['sample-source']),
        ('checkDirector', 'check', ['sample-source']),
        ('applyDirector', 'apply', []),
        ('loadDirectorAudit', 'audit', []),
    ])


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_an_imported_plate_map_becomes_the_plans_plates_and_asks_nothing_until_moved():
    """The audit's nine-region map left the Director empty. Its regions are
    the plates now, kept in their places; a plan that gives none of them a
    motion is no plan, and a motion given reaches the server."""
    result = _run("""
      const stored = {'cartovox.tectonicIntent': JSON.stringify({name:'', plates:[
        {id:'free', name:'Free', lat:10, lon:10}], cratons:[{id:'shield', lat:5, lon:5}],
        margins:[], hotspots:[]})};
      const storage = {getItem:key => stored[key] || null, setItem(key, value){stored[key] = value;}};
      const sent = [];
      async function fetch(url, options = {}) {
        if (url === '/api/tectonic-director') return {ok:true,
          async json(){return {stages:[],margin_kinds:[],note:''};}};
        sent.push(JSON.parse(options.body));
        return {ok:true, async json(){return {empty:false, problems:[], intent:{plates:[]}};}};
      }
      const controller = tectonicDirector.create({document, state:{}, storage, fetch,
        escapeHtml:String});
      controller.init();
      const guide = {key:'sha-one', filename:'plates.png', picture:'',
        regions:[{id:0, colour:[200,60,60], lat:0, lon:-120},
                 {id:1, colour:[60,160,90], lat:0, lon:0},
                 {id:2, colour:[70,90,200], lat:0, lon:120}],
        edges:[{between:[0,1], length_km:5000, points:[[0,-60,90],[20,-60,90]]}]};
      const adopted = controller.setGuide(guide);
      const plates = controller.state().plates.map(p => [p.id, p.guide_region ?? null, p.lat, p.lon]);
      controller.removeMapEntry('plates', 'plate-map-1');
      const kept = controller.state().plates.length;
      controller.selectPlate('plate-map-1');
      controller.batchEditPlates({drift_bearing_deg: 90});
      controller.selectPlate('plate-map-1', false);
      controller.selectPlate('plate-map-2');
      controller.batchEditPlates({drift_bearing_deg: 270});
      controller.renderMap();
      const words = controls['director-guide'].innerHTML;
      Promise.resolve().then(() => controller.apply()).then(() => {
        const moved = controller.payload();
        controller.setGuide({...guide});
        const same = controller.payload();
        controller.setGuide({...guide, key:'sha-two'});
        const other = controller.payload();
        // A name alone is carried, for the saved world's plate legend, but
        // moves nothing.
        controller.replace({plates:[{id:'plate-map-3', name:'Eastern', lat:0, lon:0, guide_region:2}]});
        const named = controller.payload();
        const namedMoving = controller.guideMotionCount();
        controller.setGuide(null);
        const gone = controller.state().plates.map(p => p.id);
        process.stdout.write(JSON.stringify({adopted, plates, kept, words, moved, same,
          other, gone, sent, named, namedMoving}));
      });
    """)
    assert result["adopted"] is None, "regions with no motion ask nothing"
    assert result["plates"][:3] == [["plate-map-1", 0, 0, -120], ["plate-map-2", 1, 0, 0],
                                    ["plate-map-3", 2, 0, 120]]
    assert result["plates"][3][0] == "free"
    assert result["kept"] == 4, "a region of the map cannot be deleted"
    assert "converge along 100% of their 5,000 km edge" in result["words"]
    assert "free plate seeds and ancient shields are set aside" in result["words"]
    moved = result["moved"]
    assert [plate["guide_region"] for plate in moved["plates"]] == [0, 1]
    assert [plate["drift_bearing_deg"] for plate in moved["plates"]] == [90, 270]
    assert moved["cratons"] == []
    assert result["sent"][-1]["n_plates"] == 3
    assert result["same"] == moved, "the same map keeps its motions"
    assert result["other"] is None, "another map starts afresh"
    assert [(plate["guide_region"], plate["name"]) for plate in result["named"]["plates"]] \
        == [(2, "Eastern")]
    assert "drift_bearing_deg" not in result["named"]["plates"][0]
    assert result["namedMoving"] == 0
    # The map's regions leave with the map (the recipe above held no free seed).
    assert result["gone"] == []
