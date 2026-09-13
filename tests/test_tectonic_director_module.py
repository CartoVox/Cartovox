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
          'cfg-n_plates','cfg-n_cratons','cfg-n_hotspots'];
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


def test_module_loads_before_app_and_keeps_private_compatibility_shims():
    index = (WEB / "index.html").read_text(encoding="utf-8")
    app = (WEB / "app.js").read_text(encoding="utf-8")
    source = (WEB / "tectonic-director.js").read_text(encoding="utf-8")
    assert index.index('src="tectonic-director.js"') < index.index('src="app.js"')
    assert "const tectonicDirectorDomain = window.AtlasTectonicDirector.create({" in app
    for name, owner in (
        ("setupTectonicDirector", "init"),
        ("directorPayload", "payload"),
        ("loadDirectorCatalog", "load"),
        ("directorDocument", "document"),
        ("checkDirector", "check"),
        ("applyDirector", "apply"),
        ("loadDirectorAudit", "audit"),
    ):
        assert f"function {name}" in app
        assert f"tectonicDirectorDomain.{owner}" in app
    assert "const director =" not in app
    assert source.count("target.addEventListener(") == 2
    assert source.count("listener.target.removeEventListener?.(") == 2
    assert "version !== checkVersion" in source
    assert "state.activeWorldId !== worldId" in source
