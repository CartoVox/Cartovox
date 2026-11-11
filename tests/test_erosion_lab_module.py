"""Behavior contracts for the extracted Erosion Lab frontend domain."""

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
    module = (WEB / "erosion-lab.js").as_posix()
    source = textwrap.dedent(f"""
        const erosionLab = require({json.dumps(module)});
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
def test_erosion_lab_lifecycle_owns_static_and_delegated_listeners():
    result = _run("""
      const changes = [];
      const control = id => ({id, value:'', textContent:'',
        classList:{contains(){return true;}, add(){}, toggle(){}},
        setAttribute(){},
        addEventListener(type, handler, options) {
          changes.push(['add', id, type]); this.handlers ??= {};
          this.handlers[type] = handler;
        },
        removeEventListener(type, handler, options) {
          changes.push(['remove', id, type, this.handlers?.[type] === handler]);
        }});
      const ids = ['btn-erosion-lab', 'erosion-lab-panel',
        'btn-close-erosion-lab', 'erosion-divisor', 'btn-erosion-run',
        'btn-erosion-accept', 'erosion-controls', 'erosion-overlays'];
      const controls = Object.fromEntries(ids.map(id => [id, control(id)]));
      const controller = erosionLab.create({
        document:{getElementById:id => controls[id], querySelectorAll(){return [];}},
        state:{activeWorldId:'w1'}, fetch:async () => ({ok:true,
          async json(){return {};}}), escapeHtml:String,
      });
      const first = controller.init(), second = controller.init();
      const added = changes.filter(row => row[0] === 'add');
      controller.dispose(); controller.dispose();
      return {same:first === controller && second === controller,
        initialized:controller.isInitialized(), added,
        removed:changes.filter(row => row[0] === 'remove')};
    """)
    assert result["same"] is True
    assert result["initialized"] is False
    assert len(result["added"]) == 7
    assert len(result["removed"]) == 7
    assert all(row[3] is True for row in result["removed"])
    assert [row[2] for row in result["added"]].count("input") == 1
    assert [row[2] for row in result["added"]].count("click") == 5


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_catalog_defaults_preview_and_accept_keep_the_server_contract():
    result = _run("""
      const calls = [], cleared = [];
      const element = id => ({id, type:'', value:'', textContent:'', innerHTML:'',
        disabled:false, title:'', dataset:{}, children:[], options:[],
        classList:{contains(){return true;}, add(){}, remove(){}, toggle(){}},
        setAttribute(){}, addEventListener(){}, removeEventListener(){},
        append(...nodes){this.children.push(...nodes);},
        appendChild(node){this.children.push(node); return node;},
        closest(){return null;}});
      const ids = ['btn-erosion-lab', 'erosion-lab-panel',
        'btn-close-erosion-lab', 'erosion-divisor', 'btn-erosion-run',
        'btn-erosion-accept', 'erosion-controls', 'erosion-overlays',
        'erosion-status', 'erosion-resolution', 'erosion-compare',
        'erosion-moved', 'erosion-balance', 'erosion-approximation'];
      const controls = Object.fromEntries(ids.map(id => [id, element(id)]));
      controls['btn-erosion-run'].textContent = 'Run the bench';
      const document = {getElementById:id => controls[id] || null,
        querySelector(){return null;}, querySelectorAll(){return [];},
        createElement:tag => element(tag)};
      const preview = {resolution:{note:'Coarser, measured preview.'},
        before:{mean_elevation_m:800, local_relief_m:450, channel_share:0.12},
        after:{mean_elevation_m:790, local_relief_m:420, channel_share:0.15},
        moved:{incision:{mean_m:2,max_m:20},
          hillslope:{mean_m:1,max_m:8}, deposition:{mean_m:0.5,max_m:4}},
        mass_balance:{statement:'Measured imbalance.', caveat:'Order of magnitude.'},
        approximation:{headline:'2 rounds — not time.', reasons:['Bounded.'],
          fair_use:'Compare settings.'}};
      const controller = erosionLab.create({document,
        state:{activeWorldId:'world 1'}, escapeHtml:String,
        displayUnit:(kind,value,digits) => `${Number(value).toFixed(digits)} m`,
        setInterval(handler, delay){return {handler, delay};},
        clearInterval(timer){cleared.push(timer.delay);},
        async fetch(url, options={}) {
          calls.push([url, options.method || 'GET',
            options.body ? JSON.parse(options.body) : null]);
          if (url === '/api/erosion-lab') return {ok:true, async json(){return {
            default_divisor:4, divisors:[2,4,8], note:'Writes nothing until accepted.',
            controls:[{id:'passes',label:'Rounds',min:0,max:8,step:1,
              default:2,plain:'Repeat the kernel.',honest_limit:'Not time.',preview:true}],
            overlays:[]};}};
          if (url.endsWith('/preview')) return {ok:true, async json(){return preview;}};
          return {ok:true, async json(){return {label:'Erosion settings changed'};}};
        }});
      controller.init();
      return controller.load().then(() => controller.run())
        .then(() => controller.accept()).then(() => {
          const settings = controller.settings(); settings.passes = 99;
          const status = controls['erosion-status'].textContent;
          controller.dispose();
          return {calls, status, cleared, settings:controller.settings(),
            resolution:controls['erosion-resolution'].textContent,
            figures:controls['erosion-compare'].children.length,
            hasPreview:controller.hasPreview()};
        });
    """)
    assert result["calls"][:3] == [
        ["/api/erosion-lab", "GET", None],
        ["/api/worlds/world%201/erosion-lab/preview", "POST",
         {"settings": {"passes": 2}, "divisor": 4}],
        ["/api/worlds/world%201/erosion-lab/accept", "POST",
         {"settings": {"passes": 2}}],
    ]
    assert result["status"].startswith("Rebuilding: Erosion settings changed.")
    assert "climate, rivers, biomes, settlements, names" in result["status"]
    assert result["cleared"] == [1200]
    assert result["settings"] == {"passes": 2}
    assert result["resolution"] == "Coarser, measured preview."
    assert result["figures"] == 3
    assert result["hasPreview"] is True


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_overlay_url_uses_current_settings_and_clear_restores_the_map():
    result = _run("""
      const buttons = [{textContent:'River incision', dataset:{erosionOverlay:'incision'},
        classList:{values:[],toggle(name,on){this.values.push([name,on]);},remove(){}}}];
      const layer = {src:'', className:'', alt:'',
        classList:{hidden:true,add(){this.hidden=true;},remove(){this.hidden=false;}}};
      const scale = {textContent:''};
      const container = {appendChild(node){this.child=node;}};
      const controls = {
        'btn-erosion-lab':{addEventListener(){},removeEventListener(){},
          classList:{contains(){return true;}},setAttribute(){}},
        'erosion-lab-panel':{classList:{contains(){return true;},add(){},toggle(){}}},
        'erosion-overlay-scale':scale, 'map-container':container,
      };
      const document = {getElementById(id){
        if (id === 'erosion-overlay-img' && container.child) return container.child;
        return controls[id] || null;
      }, createElement(){return layer;}, querySelectorAll(){return buttons;}};
      const controller = erosionLab.create({document, state:{activeWorldId:'w/1'},
        fetch:async () => ({ok:true, async json(){return {
          default_divisor:4, divisors:[4], note:'Local.',
          controls:[{id:'passes',default:3}], overlays:[]};}})});
      controller.init();
      return controller.load().then(() => {
        controller.showOverlay({id:'incision', label:'River incision',
          note:'Full colour at the 99th percentile.'});
        const shown = {src:layer.src, hidden:layer.classList.hidden,
          scale:scale.textContent, toggles:buttons[0].classList.values};
        controller.clearOverlay();
        return {shown, cleared:{hidden:layer.classList.hidden,
          scale:scale.textContent}};
      });
    """)
    assert result["shown"]["src"] == (
        "/api/worlds/w%2F1/erosion-lab/overlay?key=incision&divisor=4&passes=3&projection=equirectangular&centre=0"
    )
    assert result["shown"]["hidden"] is True  # Revealed only after this image loads.
    assert result["shown"]["scale"] == "Full colour at the 99th percentile."
    assert result["shown"]["toggles"] == [["active", True]]
    assert result["cleared"] == {"hidden": True, "scale": ""}


def test_app_commands_use_injected_controllers():
    from app_composition_probe import assert_app_commands
    assert_app_commands('labs', 'erosionLabDomain', [
        ('setupErosionLab', 'init', []),
        ('loadErosionCatalog', 'load', []),
        ('renderErosionControls', 'renderControls', []),
        ('runErosionBench', 'run', []),
        ('renderErosionOverlayButtons', 'renderOverlayButtons', []),
        ('clearErosionOverlay', 'clearOverlay', []),
        ('showErosionOverlay', 'showOverlay', ['sample-overlay']),
        ('acceptErosion', 'accept', []),
        ('pollErosionJob', 'poll', []),
    ])


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_sliders_start_from_the_world_and_apply_asks_then_hands_over_the_build():
    result = _run("""
      const calls = [], asked = [], started = [];
      const element = id => ({id, type:'', value:'', textContent:'', innerHTML:'',
        disabled:false, title:'', dataset:{}, children:[], options:[], style:{},
        classList:{contains(){return true;}, add(){}, remove(){}, toggle(){}},
        setAttribute(){}, removeEventListener(){},
        addEventListener(type, handler){this.handlers ??= {}; this.handlers[type] = handler;},
        append(...nodes){this.children.push(...nodes);},
        appendChild(node){this.children.push(node); return node;},
        closest(){return null;}});
      const ids = ['btn-erosion-lab', 'erosion-lab-panel', 'erosion-controls',
        'erosion-status', 'btn-erosion-accept', 'erosion-note', 'erosion-divisor'];
      const controls = Object.fromEntries(ids.map(id => [id, element(id)]));
      let panelHidden = true;
      controls['erosion-lab-panel'].classList = {contains(){return panelHidden;},
        toggle(_name, on){panelHidden = on;}, add(){}, remove(){}};
      const document = {getElementById:id => controls[id] || null,
        querySelector(){return null;}, querySelectorAll(){return [];},
        createElement:tag => element(tag)};
      const controller = erosionLab.create({document,
        state:{activeWorldId:'w1'}, escapeHtml:String,
        async requestConfirmation(options){asked.push(options); return true;},
        startJob(worldId, options){started.push([worldId, options.kind]); return true;},
        async fetch(url, options={}) {
          calls.push([url, options.body ? JSON.parse(options.body) : null]);
          if (url === '/api/erosion-lab') return {ok:true, async json(){return {
            default_divisor:4, divisors:[4], note:'', overlays:[],
            controls:[{id:'passes',label:'Rounds',min:0,max:8,step:1,default:2,plain:'',preview:true}]};}};
          if (url.endsWith('/settings')) return {ok:true, async json(){return {settings:{passes:3}};}};
          return {ok:true, async json(){return {label:'Erosion: rounds of erosion 3 → 5',
            estimate:{text:'About a minute.'}};}};
        }});
      controller.init();
      return controls['btn-erosion-lab'].handlers.click().then(() => {
        const slider = controls['erosion-controls'].children[0].children[1];
        const atWorld = {value:slider.value, disabled:controls['btn-erosion-accept'].disabled};
        slider.value = '5';
        controls['erosion-controls'].handlers.input({target:{closest:() => slider}});
        const moved = controls['btn-erosion-accept'].disabled;
        return controller.accept().then(() => ({atWorld, moved, calls, asked:asked.length,
          description:asked[0]?.description, started,
          status:controls['erosion-status'].textContent}));
      });
    """)
    assert result["atWorld"] == {"value": "3", "disabled": True}
    assert result["moved"] is False
    accepts = [body for url, body in result["calls"] if url.endswith("/accept")]
    assert accepts == [{"settings": {"passes": 5}, "preview": True}, {"settings": {"passes": 5}}]
    assert result["asked"] == 1 and "About a minute." in result["description"]
    assert result["started"] == [["w1", "erosion"]]
    assert result["status"].startswith("Rebuilding: Erosion: rounds of erosion 3 → 5.")
