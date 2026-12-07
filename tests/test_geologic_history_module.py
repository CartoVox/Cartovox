"""Behavior contracts for the extracted Deep Time workflow."""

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
    module = (WEB / "geologic-history.js").as_posix()
    source = textwrap.dedent(f"""
        const geologic = require({json.dumps(module)});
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
def test_deep_time_lifecycle_registers_each_owned_listener_once_and_disposes():
    result = _run("""
      const changes = [];
      const control = id => ({
        id, value:id === 'history-brush-size' ? '32' : '', checked:false,
        disabled:false, textContent:'', style:{setProperty(){}},
        classList:{add(){}, remove(){}, toggle(){}},
        setAttribute(){}, scrollIntoView(){}, click(){},
        addEventListener(type, handler, options) {
          changes.push(['add', id, type]); this.handlers ??= {};
          this.handlers[type] = handler;
        },
        removeEventListener(type, handler, options) {
          changes.push(['remove', id, type, this.handlers?.[type] === handler]);
        },
      });
      const ids = [
        'history-brush', 'history-outline', 'history-fill', 'history-eraser',
        'history-brush-size', 'history-brush-size-value',
        'history-brush-cursor', 'history-undo', 'history-redo',
        'history-start-summary', 'history-land-share', 'history-landmasses',
        'history-mask-guidance', 'btn-close-history-editor', 'history-clear',
        'history-generated', 'history-seed', 'history-resolution',
        'history-land-fraction', 'btn-open-history-editor',
        'btn-open-history-editor-stage',
      ];
      const controls = Object.fromEntries(ids.map(id => [id, control(id)]));
      controls['history-seed'].value = '60613';
      controls['history-resolution'].value = '180';
      controls['history-land-fraction'].value = '0.36';
      const canvas = control('canvas');
      canvas.width = 1200; canvas.height = 600;
      canvas.getContext = () => ({fillStyle:'', fillRect(){}});
      canvas.getBoundingClientRect = () => ({left:0, top:0, width:600, height:300});
      canvas.closest = () => ({
        style:{setProperty(){}}, classList:{toggle(){}},
      });
      canvas.focus = () => {};
      const document = control('document');
      document.getElementById = id => controls[id];
      const window = control('window');
      const elements = {
        historyMaskCanvas:canvas,
        historyMaskState:control('mask-state'),
        btnRunHistory:control('run'),
        historyTimeline:control('timeline'),
        historyPlayToggle:control('play'),
        historyPlaySpeed:control('speed'),
        btnEditHistoryFoundation:control('edit-foundation'),
        btnSelectEra:control('select-era'),
        btnPromoteEra:control('promote-era'),
      };
      class ImageStub { set src(value) { this.url = value; } }
      const controller = geologic.create({
        document, window, elements, state:{}, Image:ImageStub,
      });
      const first = controller.init(), second = controller.init();
      const startingLabel = controls['history-start-summary'].textContent;
      const added = changes.filter(row => row[0] === 'add');
      controller.dispose(); controller.dispose();
      const removed = changes.filter(row => row[0] === 'remove');
      return {same:first === controller && second === controller,
        lifecycle:['init','render','dispose'].every(
          name => typeof controller[name] === 'function'),
        initialized:controller.isInitialized(), startingLabel, added, removed};
    """)
    assert result["same"] is True
    assert result["lifecycle"] is True
    assert result["initialized"] is False
    # Deep Time opens on an empty canvas for the author to draw (7e88f250).
    assert result["startingLabel"] == "No drawing yet"
    # The run's own line follows its seed and timeline detail as they are
    # set (one listener on each of the two this stub has).
    assert len(result["added"]) == 31
    assert len(result["removed"]) == 31
    assert all(row[3] is True for row in result["removed"])


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_snapshot_rendering_preserves_metrics_events_and_foundation_state():
    result = _run("""
      const nodes = {};
      const node = id => nodes[id] ??= {
        id, textContent:'', innerHTML:'',
        classList:{toggle(name, value){this.hidden = value;}},
      };
      const document = {getElementById:node};
      const elements = {
        historyTimeline:{value:''}, historyFrame:{src:''},
        historyPlayPosition:{textContent:''},
        historyPlayNarration:{textContent:''},
        btnSelectEra:{textContent:''}, btnPromoteEra:{disabled:true},
      };
      const state = {activeGeologicSnapshot:0, activeGeologicHistory:{
        selected_foundation:{selected_age_myr:80}, snapshots:[{
          age_myr:80, phase:'Rifting age', frame_url:'/frame.png',
          metrics:{continental_components:3,
            largest_continental_component_share:0.55,
            dry_land_fraction:0.36, mean_land_temperature_c:18.25,
            orbital_state:{obliquity_deg:23.44, eccentricity:0.0167}},
          events_since_previous_snapshot:{continental_rifting:12,
            terrane_suture:4},
        }],
      }};
      const controller = geologic.create({document, elements, state,
        displayUnit:(kind, value) => `${value.toFixed(1)} C`,
        fixed:(value, digits, suffix='') =>
          `${Number(value).toFixed(digits)}${suffix}`,
      });
      controller.render(0);
      return {frame:elements.historyFrame.src,
        age:nodes['history-age'].textContent,
        metrics:nodes['history-metrics'].innerHTML,
        events:nodes['history-events'].innerHTML,
        narration:elements.historyPlayNarration.textContent,
        position:elements.historyPlayPosition.textContent,
        button:elements.btnSelectEra.textContent,
        promoteDisabled:elements.btnPromoteEra.disabled,
        selectedHidden:nodes['history-selected-badge'].classList.hidden,
        percent:controller.formatMetric(0.55, 'percent')};
    """)
    assert result["frame"] == "/frame.png"
    assert result["age"] == "80 million years"
    assert "Largest landmass" in result["metrics"]
    assert "55%" in result["metrics"]
    assert "18.3 C" in result["metrics"]
    assert "Continental rifting · 12" in result["events"]
    assert "continental rifting at 12 cells" in result["narration"]
    assert result["narration"].startswith("Rifting age: continental rifting at 12 cells, terrane sutures at 4 cells.")
    assert result["position"] == "Era 1 of 1"
    assert result["button"] == "This era is the foundation"
    assert result["promoteDisabled"] is False
    assert result["selectedHidden"] is False
    assert result["percent"] == "55%"


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_restore_queries_the_history_index_without_inventing_a_world():
    result = _run("""
      const calls = [];
      const controller = geologic.create({elements:{historyResult:{}},
        async fetch(url) {
          calls.push(url);
          return {ok:true, async json(){return {histories:[]};}};
        }});
      return controller.restore().then(() => calls);
    """)
    assert result == ["/api/geologic-histories"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_saved_history_list_reads_in_the_readers_language():
    # "Seed 60613 · 300 millions d'années · 16 eras": the seed, the era
    # count and painted plates were English in every interface.
    result = _run("""
      const select = {innerHTML: '', disabled: true, closest: () => null};
      const said = [];
      const controller = geologic.create({elements:{historyResult:{}},
        document: {getElementById: id => id === 'history-saved' ? select : null},
        window: {AtlasInterfaceLanguage: {t(key, values = {}) {
          said.push(key);
          return '«' + key.replace(/\\{(\\w+)\\}/g, (m, name) => String(values[name])) + '»';
        }}},
        async fetch() {
          return {ok: true, async json() { return {histories: [
            {id: 'h1', seed: 7, duration_myr: 300, snapshot_count: 16, painted_plates: true}]}; }};
        }});
      return controller.refreshSaved('h1', () => true).then(() => ({said, html: select.innerHTML}));
    """)
    assert {"Seed {seed}", "{count} eras", "painted plates"} <= set(result["said"])
    assert "«Seed 7»" in result["html"] and "«16 eras»" in result["html"]
    assert "«painted plates»" in result["html"]


def test_history_composition_carries_editor_and_forwards_commands():
    from app_composition_probe import run_app_section
    result = run_app_section("history", """
      const calls=[];let context;
      window.AtlasDeepTimeEditor={name:'mask-math'};
      window.AtlasGeologicHistory={create:config=>{context=config;return {
        init:()=>calls.push(['init']),render:index=>calls.push(['render',index]),
        restore:async()=>calls.push(['restore']),show:history=>calls.push(['show',history])
      };}};
      services.geologicHistoryDomain=section.composeGeologicHistoryDomain();
      section.setupGeologicHistory();section.renderGeologicSnapshot(2);
      await section.restoreLatestGeologicHistory();section.showGeologicHistory({id:'history'});
      return {editor:context.editor,calls};
    """)
    assert result == {'editor':{'name':'mask-math'},
                      'calls':[['init'],['render',2],['restore'],['show',{'id':'history'}]]}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_continuation_control_explains_limits_and_interval_alignment():
    result = _run("""
      const nodes = {};
      const node = id => nodes[id] ??= {id, dataset:{}, textContent:'',
        disabled:false, classList:{remove(){},add(){},toggle(){}},setAttribute(){}};
      const elements = {historyTimeline:{}, historyEditorClosed:node('closed'),
        historyEmpty:node('empty'), historyResult:node('result')};
      const controller = geologic.create({document:{getElementById:node}, elements});
      const show = (terminal, step, interval, available=true) => {
        controller.show({config:{duration_myr:terminal,step_myr:step,snapshot_interval_myr:interval},
          continuation:{available,terminal_age_myr:terminal},snapshots:[]});
        return {disabled:node('btn-continue-history').disabled,
          reason:node('btn-continue-history').dataset.disabledReason || '',
          note:node('history-continuation-note').textContent,
          jumps:[200,400].map(extra => !node('btn-continue-history-' + extra).disabled)};
      };
      return {ordinary:show(420,5,20),lastAllowed:show(1900,5,50),
        steps:show(2000,5,50),eras:show(1520,5,20),unaligned:show(300,5,30),
        longerOnly:show(400,5,40), visibleAt1500:show(1500,5,20),
        legacy:show(420,5,20,false),reenabled:show(420,5,20)};
    """)
    for name in ('ordinary', 'lastAllowed', 'reenabled'):
        assert result[name]['disabled'] is False
        assert result[name]['reason'] == ''
        assert 'original stays saved' in result[name]['note']
    for name in ('steps', 'eras'):
        assert result[name]['disabled'] is True
        assert '400 steps or 80 timeline intervals' in result[name]['reason']
        assert result[name]['note'] == result[name]['reason']
    assert result['unaligned']['disabled'] is True
    assert 'whole step and snapshot intervals' in result['unaligned']['reason']
    assert result['legacy']['disabled'] is True
    assert 'no continuation checkpoint' in result['legacy']['reason']


    assert result['ordinary']['jumps'] == [True, True]
    assert result['lastAllowed']['jumps'] == [False, False]
    assert result['longerOnly']['disabled'] is True
    assert result['longerOnly']['jumps'] == [True, True]
    assert 'original stays saved' in result['longerOnly']['note']
    assert result['visibleAt1500']['jumps'] == [False, False]
