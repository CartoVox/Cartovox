"""Behavior contracts for the extracted Render Studio frontend domain."""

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
    module = (WEB / "render-studio.js").as_posix()
    source = textwrap.dedent(f"""
        const renderStudio = require({json.dumps(module)});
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
def test_render_studio_lifecycle_owns_delegated_listeners_and_timer():
    result = _run("""
      const changes = [], cleared = [];
      const control = id => ({id, value:'0', open:false, textContent:'',
        classList:{add(){},remove(){}}, focus(){},
        addEventListener(type, handler, options) {
          changes.push(['add', id, type]); this.handlers ??= {};
          this.handlers[type] = handler;
        },
        removeEventListener(type, handler, options) {
          changes.push(['remove', id, type, this.handlers?.[type] === handler]);
        }});
      const ids = ['render-studio', 'render-resolution', 'render-base',
        'render-detail', 'btn-render-preview', 'btn-render-bundle',
        'btn-render-map-detail', 'render-layers', 'render-textures',
        'render-list', 'render-progress'];
      const controls = Object.fromEntries(ids.map(id => [id, control(id)]));
      const controller = renderStudio.create({
        document:{getElementById:id => controls[id]}, state:{activeWorldId:'w1'},
        fetch:async () => ({ok:true, async json(){return {};}}),
        setInterval(handler, delay){return {handler, delay};},
        clearInterval(timer){cleared.push(timer.delay);},
      });
      const first = controller.init(), second = controller.init();
      controller.poll();
      const added = changes.filter(row => row[0] === 'add');
      controller.dispose(); controller.dispose();
      return {same:first === controller && second === controller,
        initialized:controller.isInitialized(), added,
        removed:changes.filter(row => row[0] === 'remove'), cleared};
    """)
    assert result["same"] is True
    assert result["initialized"] is False
    assert len(result["added"]) == 13
    assert len(result["removed"]) == 13
    assert all(row[3] is True for row in result["removed"])
    assert result["cleared"] == [700]
    assert [row[2] for row in result["added"]].count("toggle") == 1


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_open_loads_catalog_plan_and_render_list_without_html_injection():
    result = _run("""
      const calls = [];
      const element = (tag, id='') => ({tag, id, type:'', value:'',
        textContent:'', innerHTML:'', title:'', href:'', checked:false,
        dataset:{}, children:[], options:[], classList:{add(){},remove(){}},
        addEventListener(){}, removeEventListener(){}, focus(){},
        append(...nodes){nodes.forEach(node => this.appendChild(node));},
        appendChild(node){this.children.push(node);
          if (node.tag === 'option') this.options.push(node); return node;},
        querySelectorAll(selector){
          const key = selector.includes('slot') ? 'renderTextureSlot'
            : selector.includes('strength') ? 'renderTextureStrength'
            : 'renderTextureReadout';
          return this.children.flatMap(row => row.children || [])
            .filter(node => node.dataset?.[key] !== undefined);
        }});
      const ids = ['render-studio', 'render-resolution', 'render-base',
        'render-base-note', 'render-detail', 'render-detail-val',
        'btn-render-preview', 'btn-render-bundle', 'btn-render-map-detail',
        'render-layers', 'render-textures', 'render-list', 'render-progress',
        'render-honesty', 'render-warnings', 'render-estimate',
        'render-output-summary', 'render-studio-badge'];
      const controls = Object.fromEntries(ids.map(id => [id, element('div', id)]));
      controls['render-studio'].open = true;
      const document = {getElementById:id => controls[id] || null,
        createElement:tag => element(tag),
        createTextNode:text => ({tag:'#text', textContent:text})};
      const catalog = {resolutions:[{id:'4k',label:'4K'}],
        bases:[{id:'full',label:'Full colour',note:'All measured fills.',
          layers:['ocean','land']}],
        layers:[{id:'ocean',label:'Ocean',note:'Measured.'},
          {id:'land',label:'Land',note:'Measured.'}],
        textures:[], texture_slots:['land'], textures_dir:'/local/textures'};
      const plan = {honesty:{statement:'8192 drawing pixels; 1440 simulation cells.'},
        uncompressed_bytes:12000000, tiles:2, writes_single_images:true,
        resolution:{width:8192,height:4096}, single_image_note:'A composite is included.',
        layers:[{id:'ocean',label:'Ocean',available:true,source:'saved ocean mask'},
          {id:'land',label:'Land',available:true,source:'saved land mask'}]};
      const renders = [{name:'<img src=x>', layers:['ocean','land'],
        bytes:2400000,tiled:false,viewable:true,base:'full',
        resolution:{width:4096,height:2048}}];
      const controller = renderStudio.create({document,
        state:{activeWorldId:'world 1',mapCatalog:[]},
        async fetch(url, options={}) {
          calls.push([url, options.method || 'GET',
            options.body ? JSON.parse(options.body) : null]);
          if (url === '/api/render-studio') return {ok:true,
            async json(){return catalog;}};
          if (url.endsWith('/plan')) return {ok:true,
            async json(){return plan;}};
          return {ok:true, async json(){return {renders};}};
        }});
      controller.init();
      return controller.open().then(() => {
        const firstRow = controls['render-list'].children[0];
        const strong = firstRow.children[0].children[0];
        const p = controller.payload(); p.layers.push('labels');
        return {calls, payload:controller.payload(),
          defaults:controller.baseDefaults('full'),
          honesty:controls['render-honesty'].textContent,
          summary:controls['render-output-summary'].textContent,
          badge:controls['render-studio-badge'].textContent,
          safeName:strong.textContent, safeInner:strong.innerHTML, fileName:strong.title,
          layers:controls['render-layers'].children.length,
          textureNote:controls['render-textures'].children[0].textContent};
      });
    """)
    assert result["calls"] == [
        ["/api/render-studio", "GET", None],
        ["/api/worlds/world%201/render-studio/plan", "POST", {
            "resolution": "4k", "base": "full",
            "layers": ["ocean", "land"], "detail": 0, "textures": {},
            # The sheet's own words are lettered in the reader's language.
            "language": "en",
        }],
        ["/api/worlds/world%201/render-studio/renders", "GET", None],
    ]
    assert result["payload"]["layers"] == ["ocean", "land"]
    assert result["defaults"] == ["ocean", "land"]
    assert result["honesty"].startswith("8192 drawing pixels")
    assert "one viewable 8192 × 4096" in result["summary"]
    assert result["badge"] == "8192×4096"
    # A bundle reads by its style and size; its file name stays as text.
    assert result["safeName"] == "Full colour · 4K"
    assert result["fileName"] == "<img src=x>"
    assert result["safeInner"] == ""
    assert result["layers"] == 2
    assert result["textureNote"].startswith("No textures yet")


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_preview_replaces_and_disposes_object_urls():
    result = _run("""
      const calls = [], revoked = [], urls = [];
      const control = id => ({id, value:'', textContent:'Preview', disabled:false,
        dataset:{}, src:'', classList:{remove(){}},
        addEventListener(){}, removeEventListener(){}});
      const ids = ['render-studio','render-resolution','render-base',
        'render-detail','btn-render-preview','btn-render-bundle',
        'btn-render-map-detail','render-layers','render-textures','render-list',
        'render-progress','render-preview-img'];
      const controls = Object.fromEntries(ids.map(id => [id, control(id)]));
      const URL = {createObjectURL(blob){const value=`blob:${blob.id}`;
          urls.push(value); return value;},
        revokeObjectURL(value){revoked.push(value);}};
      let blobId = 0;
      const controller = renderStudio.create({URL,
        document:{getElementById:id => controls[id]}, state:{activeWorldId:'w1'},
        async fetch(url, options) {calls.push([url, JSON.parse(options.body)]);
          const blob = {id:++blobId}; return {ok:true, async blob(){return blob;}};}});
      controller.init();
      return controller.preview().then(() => controller.preview()).then(() => {
        const beforeDispose = {src:controls['render-preview-img'].src,
          objectUrl:controls['render-preview-img'].dataset.objectUrl,
          disabled:controls['btn-render-preview'].disabled};
        controller.dispose();
        return {calls, urls, revoked, beforeDispose};
      });
    """)
    assert result["calls"] == [
        ["/api/worlds/w1/render-studio/preview", {
            "resolution": "4k", "base": "full", "layers": None,
            "detail": 0, "textures": {}, "language": "en",
        }],
        ["/api/worlds/w1/render-studio/preview", {
            "resolution": "4k", "base": "full", "layers": None,
            "detail": 0, "textures": {}, "language": "en",
        }],
    ]
    assert result["urls"] == ["blob:1", "blob:2"]
    assert result["revoked"] == ["blob:1", "blob:2"]
    assert result["beforeDispose"] == {
        "src": "blob:2", "objectUrl": "blob:2", "disabled": False,
    }


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_bundle_button_sends_current_settings_instead_of_click_event():
    result = _run("""
      const calls = [];
      const control = id => ({id, value:'', textContent:'', handlers:{},
        addEventListener(type, handler){this.handlers[type]=handler;},
        removeEventListener(){}});
      const ids = ['render-studio','render-resolution','render-base',
        'render-detail','btn-render-preview','btn-render-bundle',
        'btn-render-map-detail','render-layers','render-textures','render-list',
        'render-progress'];
      const controls = Object.fromEntries(ids.map(id => [id, control(id)]));
      const controller = renderStudio.create({
        document:{getElementById:id => controls[id]},
        state:{activeWorldId:'w1'},
        setInterval(){return 1;}, clearInterval(){},
        async fetch(url, options={}) {
          calls.push([url, options.body ? JSON.parse(options.body) : null]);
          return {ok:true, async json(){return {};}};
        }});
      controller.init();
      return controls['btn-render-bundle'].handlers.click({isTrusted:true})
        .then(() => calls[0]);
    """)
    assert result == ["/api/worlds/w1/render-studio/render", {
        "resolution": "4k", "base": "full", "layers": None,
        "detail": 0, "textures": {}, "language": "en",
    }]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_finished_render_becomes_a_map_catalog_view_without_losing_resolution_truth():
    result = _run("""
      const selected = [], workbench = [];
      const state = {activeWorldId:'w/1', mapCatalog:[]};
      const controller = renderStudio.create({state,
        setWorkbenchOpen:(id,open) => workbench.push([id,open]),
        selectMapView:id => selected.push(id)});
      const entry = {name:'plate one', viewable:true, base:'full',
        statement:'8192 drawing pixels from 1440 simulation cells.',
        resolution:{width:8192,height:4096},
        simulation:{columns:1440,rows:720,km_per_cell:26.6}};
      controller.viewOutput(entry);
      controller.viewOutput({...entry, statement:'Updated statement.'});
      return {catalog:state.mapCatalog, selected, workbench,
        title:controller.viewTitle(entry)};
    """)
    assert len(result["catalog"]) == 1
    view = result["catalog"][0]
    assert view["id"] == "render_studio:plate one"
    assert view["url"] == (
        "/api/worlds/w%2F1/render-studio/view?name=plate%20one"
    )
    assert view["description"] == "Updated statement."
    assert view["resolution"]["simulation_dimensions"] == {
        "width": 1440, "height": 720,
    }
    assert view["resolution"]["source_dimensions"] == {
        "width": 8192, "height": 4096,
    }
    assert result["selected"] == ["render_studio:plate one"] * 2
    assert result["workbench"] == [[None, False], [None, False]]
    assert result["title"] == "Render Studio · full · 8K"


@pytest.mark.skipif(not NODE, reason="node is required")
def test_finished_scene_uses_local_view_and_long_edge_title():
    result = _run("""
      const state={activeWorldId:'world',mapCatalog:[]};
      const controller=renderStudio.create({state});
      const entry={name:'tower',viewable:true,base:'full',layers:['scene','objects'],
        resolution:{width:512,height:1024},simulation:null,
        coordinates:{space:'local',unit:'ft',width:200,height:400}};
      controller.viewOutput(entry);
      return {view:state.mapCatalog[0],title:controller.viewTitle(entry)};
    """)
    assert result['view']['layout'] == 'scene-sheet'
    assert result['view']['coordinates']['space'] == 'local'
    assert result['title'].endswith('1K')


def test_app_commands_use_injected_controllers():
    from app_composition_probe import assert_app_commands
    assert_app_commands('labs', 'renderStudioDomain', [
        ('renderStudioPayload', 'payload', []),
        ('loadRenderStudioCatalog', 'load', []),
        ('renderStudioBaseDefaults', 'baseDefaults', ['sample-baseId']),
        ('renderStudioControls', 'renderControls', []),
        ('renderStudioTextures', 'renderTextures', []),
        ('refreshRenderPlan', 'refreshPlan', []),
        ('runRenderPreview', 'preview', []),
        ('startRenderBundle', 'start', []),
        ('pollRenderJob', 'poll', []),
        ('loadRenderList', 'loadList', []),
        ('renderStudioViewTitle', 'viewTitle', ['sample-entry']),
        ('viewRenderStudioOutput', 'viewOutput', ['sample-entry']),
        ('openRenderStudio', 'open', []),
    ])


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_bundle_button_is_held_until_the_render_finishes():
    result = _run("""
      const calls = [];
      const control = id => ({id, value:'', textContent:'', disabled:false, attrs:{}, handlers:{},
        addEventListener(type, handler){this.handlers[type]=handler;},
        removeEventListener(){}, setAttribute(k,v){this.attrs[k]=v;},
        removeAttribute(k){delete this.attrs[k];}});
      const ids = ['render-studio','render-resolution','render-base',
        'render-detail','btn-render-preview','btn-render-bundle',
        'btn-render-map-detail','render-layers','render-textures','render-list',
        'render-progress'];
      const controls = Object.fromEntries(ids.map(id => [id, control(id)]));
      let tick = null, jobStatus = 'running';
      const controller = renderStudio.create({
        document:{getElementById:id => controls[id]},
        state:{activeWorldId:'w1'},
        setInterval(fn){tick = fn; return 1;}, clearInterval(){},
        async fetch(url, options={}) {
          calls.push(url);
          if (url.endsWith('/render-studio/job')) return {ok:true, async json(){
            return {status:jobStatus, progress:40, current_step:'Drawing', name:'bundle-1'};}};
          return {ok:true, async json(){return url.endsWith('/renders') ? {renders:[]} : {};}};
        }});
      controller.init();
      const button = controls['btn-render-bundle'];
      return button.handlers.click({isTrusted:true}).then(async () => {
        const whileRunning = {disabled: button.disabled, busy: button.attrs['aria-busy']};
        await tick();
        const afterTick = button.disabled;
        jobStatus = 'completed';
        await tick();
        return {whileRunning, afterTick, afterDone: button.disabled,
                busyAfter: button.attrs['aria-busy'] || null,
                starts: calls.filter(url => url.endsWith('/render-studio/render')).length};
      });
    """)
    assert result["whileRunning"] == {"disabled": True, "busy": "true"}
    assert result["afterTick"] is True, "still running, still held"
    assert result["afterDone"] is False and result["busyAfter"] is None
    assert result["starts"] == 1


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_an_empty_render_list_says_so_instead_of_staying_blank():
    result = _run("""
      const make = tag => ({tag, id:tag, value:'', className:'', textContent:'', children:[],
        dataset:{}, handlers:{}, addEventListener(type, h){this.handlers[type]=h;},
        removeEventListener(){}, appendChild(child){this.children.push(child); return child;},
        append(...kids){this.children.push(...kids);}, setAttribute(){}, getAttribute(){return '';}});
      const ids = ['render-studio','render-resolution','render-base',
        'render-detail','btn-render-preview','btn-render-bundle',
        'btn-render-map-detail','render-layers','render-textures','render-list',
        'render-progress'];
      const controls = Object.fromEntries(ids.map(id => [id, make(id)]));
      const list = controls['render-list'];
      const controller = renderStudio.create({
        document:{getElementById:id => controls[id], createElement:make},
        state:{activeWorldId:'w1'},
        setInterval(){return 1;}, clearInterval(){},
        async fetch() { return {ok:true, async json(){return {renders:[]};}}; }});
      controller.init();
      return controller.loadList('w1').then(rows => ({rows,
        classes: list.children.map(child => child.className),
        text: list.children[0]?.children[0]?.textContent}));
    """)
    assert result["rows"] == []
    assert result["classes"] == ["empty-state"]
    assert result["text"].startswith("No render bundles for this world yet.")


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_explicit_direction_preview_supersedes_pending_opening_draw():
    result = _run("""
      const calls = [];
      const controls = {};
      for (const id of ['render-studio', 'render-preview-img', 'btn-render-preview']) {
        controls[id] = {id, open:true, textContent:'', dataset:{},
          addEventListener(){}, removeEventListener(){},
          classList:{remove(){}, add(){}}};
      }
      let reachPlan, releasePlan, releasePreview;
      const atPlan = new Promise(resolve => { reachPlan = resolve; });
      const plan = new Promise(resolve => { releasePlan = resolve; });
      const preview = new Promise(resolve => { releasePreview = resolve; });
      const controller = renderStudio.create({
        URL:{createObjectURL:blob => 'blob:' + blob.direction},
        document:{getElementById:id => controls[id] || null},
        state:{activeWorldId:'w1'},
        async fetch(url, options={}) {
          if (url === '/api/render-studio') return {ok:true, async json(){
            return {resolutions:[], bases:[], layers:[], textures:[], texture_slots:[]};
          }};
          if (url.endsWith('/plan')) {
            reachPlan();
            await plan;
            return {ok:true, async json(){return {};}};
          }
          if (url.endsWith('/preview')) {
            const direction = JSON.parse(options.body).appearance?.art_direction || 'editor';
            calls.push(direction);
            if (direction === 'adventure') await preview;
            return {ok:true, async blob(){return {direction};}};
          }
          return {ok:true, async json(){return {renders:[]};}};
        },
      });
      controller.init();
      return (async () => {
        const opening = controller.open();
        await atPlan;
        const chosen = controller.preview({appearance:{art_direction:'adventure'}});
        releasePlan();
        await opening;
        releasePreview();
        return {shown:await chosen, calls, src:controls['render-preview-img'].src};
      })();
    """)
    assert result == {
        "shown": True, "calls": ["adventure"], "src": "blob:adventure",
    }
