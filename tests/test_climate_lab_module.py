"""Behavior contracts for the extracted Climate Lab frontend domain."""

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
    module = (WEB / "climate-lab.js").as_posix()
    source = textwrap.dedent(f"""
        const climateLab = require({json.dumps(module)});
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
def test_climate_lab_lifecycle_owns_each_listener_once_and_disposes():
    result = _run("""
      const changes = [];
      const control = id => ({id, value:'', innerHTML:'', textContent:'',
        classList:{contains(){return true;}, add(){}, toggle(){}},
        setAttribute(){},
        addEventListener(type, handler, options) {
          changes.push(['add', id, type]); this.handlers ??= {};
          this.handlers[type] = handler;
        },
        removeEventListener(type, handler, options) {
          changes.push(['remove', id, type, this.handlers?.[type] === handler]);
        }});
          const ids = ['climate-lab-panel', 'btn-climate-lab',
            'btn-close-climate-lab', 'climate-lab-layer', 'climate-lab-season',
            'btn-climate-compare', 'btn-climate-review', 'climate-lab-parameter',
            'btn-climate-adjust-apply'];
      const controls = Object.fromEntries(ids.map(id => [id, control(id)]));
      const controller = climateLab.create({
        document:{getElementById:id => controls[id]}, state:{activeWorldId:'w1'},
        fetch:async () => ({ok:true, async json(){return {};}}),
        escapeHtml:String,
      });
      const first = controller.init(), second = controller.init();
      const added = changes.filter(row => row[0] === 'add');
      const parameters = controller.parameters(); parameters[0][1] = 'Changed';
      controller.dispose(); controller.dispose();
      return {same:first === controller && second === controller,
        initialized:controller.isInitialized(), added,
        removed:changes.filter(row => row[0] === 'remove'),
        options:controls['climate-lab-parameter'].innerHTML,
        firstParameter:controller.parameters()[0]};
    """)
    assert result["same"] is True
    assert result["initialized"] is False
    assert len(result["added"]) == 10
    assert len(result["removed"]) == 10
    assert all(row[3] is True for row in result["removed"])
    assert "Axial tilt" in result["options"]
    # What a tester looking for a warmer or colder planet asks for leads.
    assert result["firstParameter"] == ["global_temperature_change_c",
                                        "Global temperature change"]
    assert "Greenhouse warming" not in result["options"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_season_loading_preserves_layer_route_and_metric_rendering():
    result = _run("""
      const calls = [];
      const control = id => ({id, value:'', innerHTML:'', textContent:'',
        disabled:false, max:'', options:[],
        classList:{contains(){return true;}, add(){}, toggle(){}},
        setAttribute(){}, addEventListener(){}, removeEventListener(){}});
      const ids = ['climate-lab-panel', 'btn-climate-lab',
        'btn-close-climate-lab', 'climate-lab-layer', 'climate-lab-season',
        'btn-climate-compare', 'btn-climate-review', 'climate-lab-parameter',
        'climate-lab-season-readout', 'climate-season-summary',
        'climate-lab-resolution-help'];
      const controls = Object.fromEntries(ids.map(id => [id, control(id)]));
      controls['climate-lab-layer'].value = 'temperature';
      controls['climate-lab-season'].value = '1';
      const controller = climateLab.create({
        document:{getElementById:id => controls[id]}, state:{activeWorldId:'world 1'},
        escapeHtml:String,
        displayMetricUnit:(value, unit, digits) => `${Number(value).toFixed(digits)} ${unit}`,
        async fetch(url) {calls.push(url); return {ok:true, async json(){return {
          available:true, unit:'c', resolution_note:'Seasonal diagnostic.',
          evidence:{frame_grid_shape:[12, 24], simulation_grid_shape:[24, 48]},
          layers:[{id:'temperature', label:'Temperature'}],
          frames:[{season:'Winter', min:-4, max:20, mean:8},
            {season:'Summer', min:3, max:30, mean:16.5}],
        };}};},
      });
      controller.init();
      return controller.load().then(() => ({calls,
        readout:controls['climate-lab-season-readout'].innerHTML,
        summary:controls['climate-season-summary'].textContent,
        help:controls['climate-lab-resolution-help'].textContent,
        max:controls['climate-lab-season'].max,
        disabled:controls['climate-lab-season'].disabled,
        layers:controls['climate-lab-layer'].innerHTML,
        hasFrames:controller.hasFrames()}));
    """)
    assert result["calls"] == [
        "/api/worlds/world%201/climate-seasons?layer=temperature"
    ]
    assert "<strong>Summer</strong>" in result["readout"]
    assert "mean 16.5 c" in result["readout"]
    assert "Seasonal diagnostic." not in result["readout"]
    assert result["summary"] == "Four seasons at half the map’s detail (24 × 12 cells)."
    assert result["help"] == "Seasonal diagnostic."
    assert result["max"] == "1"
    assert result["disabled"] is False
    assert "Temperature" in result["layers"]
    assert result["hasFrames"] is True


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_compare_and_review_keep_payloads_local_and_present_results():
    result = _run("""
      const calls = [];
      const control = id => ({id, value:'', innerHTML:'', textContent:'',
        classList:{contains(){return true;}, add(){}, toggle(){}},
        setAttribute(){}, addEventListener(){}, removeEventListener(){}});
      const ids = ['climate-lab-panel', 'btn-climate-lab',
        'btn-close-climate-lab', 'climate-lab-layer', 'climate-lab-season',
        'btn-climate-compare', 'btn-climate-review', 'climate-lab-parameter',
        'climate-lab-value', 'climate-lab-compare', 'climate-lab-review'];
      const controls = Object.fromEntries(ids.map(id => [id, control(id)]));
      controls['climate-lab-parameter'].value = 'axial_tilt_deg';
      controls['climate-lab-value'].value = '30';
      const controller = climateLab.create({
        document:{getElementById:id => controls[id]}, state:{activeWorldId:'w1'},
        escapeHtml:value => String(value).replaceAll('<', '&lt;'),
        displayMetricUnit:(value, unit) => `${value} ${unit}`,
        async fetch(url, options={}) {
          calls.push([url, options.method || 'GET',
            options.body ? JSON.parse(options.body) : null]);
          if (url.endsWith('/climate-compare')) return {ok:true,
            async json(){return {changed:{tilt:{label:'Axial <tilt>', from:23.4, to:30}},
              comparisons:[{label:'Mean temperature', before_mean:14,
                after_mean:13.5, unit:'c'}], note:'Bounded comparison.'};}};
          return {ok:true, async json(){return {written:'climate-review.json',
            review:{plausibility:{checks:[{}, {}]}}};}};
        },
      });
      controller.init();
      return controller.compare().then(() => controller.writeReview()).then(() => ({
        calls, comparison:controls['climate-lab-compare'].innerHTML,
        review:controls['climate-lab-review'].textContent,
      }));
    """)
    assert result["calls"] == [
        ["/api/worlds/w1/climate-compare", "POST",
         {"changes": {"axial_tilt_deg": 30}}],
        ["/api/worlds/w1/climate-review", "POST",
         {"locations": [], "note": ""}],
    ]
    assert "Axial &lt;tilt>" in result["comparison"]
    assert "14 c → 13.5 c" in result["comparison"]
    assert result["review"] == (
        "Written as climate-review.json beside this world — "
        "2 checks and the fitted response. It stays on this machine."
    )


def test_app_commands_use_injected_controllers():
    from app_composition_probe import assert_app_commands
    assert_app_commands('labs', 'climateLabDomain', [
        ('setupClimateLab', 'init', []),
        ('loadClimateLabSeasons', 'load', []),
        ('renderClimateLabSeason', 'render', []),
        ('runClimateComparison', 'compare', []),
        ('writeClimateReview', 'writeReview', []),
    ])


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_failed_season_read_cannot_resurrect_previous_layer_values():
    result = _run("""
      const controls = {};
      const get = id => controls[id] ??= {value:'0', textContent:'', innerHTML:'',
        options:[], addEventListener(){}, removeEventListener(){}, setAttribute(){},
        classList:{contains(){return true;}, add(){}, toggle(){}}};
      get('climate-lab-layer').value = 'temperature';
      let fail = false;
      const controller = climateLab.create({document:{getElementById:get},
        state:{activeWorldId:'world'}, escapeHtml:String,
        async fetch(){return {ok:!fail, async json(){return fail ?
          {error:'Saved seasonal field is invalid'} : {available:true,unit:'C',
           frames:[{season:'winter',min:0,max:10,mean:5}]};}};}});
      controller.init();
      return controller.load().then(async () => {
        fail = true; await controller.load(); controller.render();
        return {hasFrames:controller.hasFrames(), disabled:get('climate-lab-season').disabled,
          error:get('climate-lab-season-readout').textContent};
      });
    """)
    assert result == {"hasFrames": False, "disabled": True,
                      "error": "Saved seasonal field is invalid"}


@pytest.mark.parametrize('visible', [False, True])
def test_world_reload_invalidates_old_frames_comparisons_and_pending_requests(visible):
    result = _run("""
      const nodes={},get=id=>nodes[id]??={value:'0',textContent:'',innerHTML:'',options:[],
        addEventListener(){},removeEventListener(){},setAttribute(){},
        classList:{contains(){return !VISIBLE;},toggle(){},add(){}}};
      get('climate-lab-layer').value='temperature';
      get('climate-lab-parameter').value='global_temperature_change_c';
      get('climate-lab-value').value='3';
      let release,hold=false,mean=8,calls=0;
      const controller=climateLab.create({document:{getElementById:get},state:{activeWorldId:'w'},
        displayMetricUnit:v=>String(v),fetch:async url=>{
          if(url.includes('climate-compare'))return await new Promise(resolve=>release=()=>resolve({
            ok:true,json:async()=>({changed:{},comparisons:[]})}));
          calls++;const savedMean=mean;
          if(hold)await new Promise(resolve=>release=resolve);
          return {ok:true,json:async()=>({available:true,frames:[{season:'Winter',min:0,max:20,mean:savedMean}]})};
        }});
      controller.init();return (async()=>{
        await controller.load();get('climate-lab-apply-status').textContent='Rebuilding';
        const pending=controller.compare();while(!release)await Promise.resolve();
        mean=11;await controller.worldChanged('w');release();await pending;
        const staleCompared=controller.compared(),status=get('climate-lab-apply-status').textContent;
        if(!VISIBLE)await controller.load();
        // A seasonal response begun before a later reload must not replace it.
        release=null;hold=true;const old=controller.load();
        while(!release)await Promise.resolve();hold=false;mean=14;
        await controller.worldChanged('w');release();await old;
        if(!VISIBLE)await controller.load();
        controller.render();return {staleCompared,status,mean:get('climate-lab-season-readout').innerHTML,
          hasFrames:controller.hasFrames(),calls};
      })();
    """.replace('VISIBLE', json.dumps(visible)))
    assert result['staleCompared'] is None and result['status'] == ''
    assert 'global mean 14' in result['mean'] and result['hasFrames']


@pytest.mark.parametrize('outcome', ['onFailure', 'onCancel'])
def test_failed_or_cancelled_climate_apply_stops_showing_rebuilding(outcome):
    result = _run('const CONFIRM=true;' + APPLY_HARNESS + """
      return (async()=>{await controller.compare();await controller.apply();
        jobs[0][1].OUTCOME({error:'The simulation failed.'});
        return controls['climate-lab-apply-status'].textContent;})();
    """.replace('OUTCOME', outcome))
    assert result == ('The simulation failed.' if outcome == 'onFailure' else 'The rebuild was cancelled.')


APPLY_HARNESS = """
  const calls = [], confirmations = [], jobs = [];
  const control = id => ({id, value:'', innerHTML:'', textContent:'', placeholder:'',
    hidden:true,
    classList:{contains(){return true;}, add(){}, toggle(name, on){
      if (name === 'hidden') this.owner.hidden = on; }},
    setAttribute(){}, addEventListener(type, handler){
      this.handlers ??= {}; this.handlers[type] = handler; },
    removeEventListener(){}});
  const ids = ['climate-lab-panel', 'btn-climate-lab', 'btn-close-climate-lab',
    'climate-lab-layer', 'climate-lab-season', 'btn-climate-compare',
    'btn-climate-review', 'climate-lab-parameter', 'climate-lab-value',
    'climate-lab-compare', 'btn-climate-apply', 'climate-lab-apply-status'];
  const controls = Object.fromEntries(ids.map(id => {
    const made = control(id); made.classList.owner = made; return [id, made]; }));
  const controller = climateLab.create({
    document:{getElementById:id => controls[id]}, state:{activeWorldId:'w1'},
    escapeHtml:String, displayMetricUnit:(value, unit) => `${value} ${unit}`,
    async requestConfirmation(options) { confirmations.push(options); return CONFIRM; },
    startJob(worldId, options) { jobs.push([worldId, options]); return true; },
    async fetch(url, options={}) {
      const body = options.body ? JSON.parse(options.body) : null;
      calls.push([url, body]);
      if (url.endsWith('/climate-compare')) return {ok:true, async json(){return {
        changed:{global_temperature_change_c:{label:'Global temperature',
          field:'atmospheric_greenhouse_c', from:0, to:5, change:5}},
        comparisons:[{label:'Annual mean temperature', before_mean:9, after_mean:14, unit:'C'}],
        note:'Coarse.'};}};
      return {ok:true, async json(){return {label:'Climate: global temperature +5 °C',
        changed:{}, estimate:{text:'About 2–4 min on this machine, from its own rebuilds.'}};}};
    },
  });
  controller.init();
  controls['climate-lab-parameter'].value = 'global_temperature_change_c';
  controls['climate-lab-value'].value = '5';
"""


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_compared_change_is_confirmed_with_its_estimate_then_rebuilt():
    result = _run("const CONFIRM = true;" + APPLY_HARNESS + """
      const hiddenBefore = controls['btn-climate-apply'].hidden;
      return controller.compare().then(async () => {
        const shown = !controls['btn-climate-apply'].hidden;
        const comparison = controls['climate-lab-compare'].innerHTML;
        await controller.apply();
        return {hiddenBefore, shown, comparison, calls, confirmations, jobs,
          placeholder: controls['climate-lab-value'].placeholder,
          hiddenAfter: controls['btn-climate-apply'].hidden,
          status: controls['climate-lab-apply-status'].textContent};
      });
    """)
    assert result["hiddenBefore"] is True and result["shown"] is True
    assert "Global temperature +5 °C (greenhouse warming 0 → 5)" in result["comparison"]
    change = {"global_temperature_change_c": 5}
    assert [call[1] for call in result["calls"]] == [
        {"changes": change}, {"changes": change, "preview": True}, {"changes": change}]
    assert result["calls"][1][0] == "/api/worlds/w1/climate-apply"
    [asked] = result["confirmations"]
    assert asked["confirmLabel"] == "Apply and rebuild"
    assert "Climate: global temperature +5 °C." in asked["description"]
    assert "About 2–4 min" in asked["description"]
    assert "restore point" in asked["description"]
    [[world, options]] = result["jobs"]
    assert world == "w1" and options["kind"] == "climate"
    assert result["hiddenAfter"] is True
    assert result["status"] == "Rebuilding: Climate: global temperature +5 °C."


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_declined_or_edited_comparison_never_starts_a_rebuild():
    result = _run("const CONFIRM = false;" + APPLY_HARNESS + """
      return controller.compare().then(async () => {
        await controller.apply();
        const declined = calls.length;
        // A new value is not what was compared: nothing is offered to apply.
        controls['climate-lab-value'].handlers.input();
        const forgotten = controller.compared();
        await controller.apply();
        return {declined, after: calls.length, forgotten, jobs,
          hidden: controls['btn-climate-apply'].hidden};
      });
    """)
    assert result["declined"] == 2 and result["after"] == 2
    assert result["forgotten"] is None and result["jobs"] == []
    assert result["hidden"] is True


@pytest.mark.parametrize("field,event", [("value", "input"), ("parameter", "change")])
@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_editing_during_a_comparison_discards_its_reading_and_rebuild(field, event):
    result = _run("const CONFIRM = true;" + APPLY_HARNESS + """
      return (async () => {
        const pending = controller.compare();
        const field = controls['climate-lab-' + FIELD];
        field.value = FIELD === 'value' ? '8' : 'axial_tilt_deg';
        field.handlers[EVENT]();
        await pending;
        await controller.apply();
        return {compared: controller.compared(), hidden: controls['btn-climate-apply'].hidden,
          reading: controls['climate-lab-compare'].innerHTML, calls: calls.length};
      })();
    """.replace("FIELD", json.dumps(field)).replace("EVENT", json.dumps(event)))
    assert result == {"compared": None, "hidden": True, "reading": "", "calls": 1}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_each_field_starts_from_the_worlds_value_and_temperature_is_a_change():
    result = _run("""
      const controls = {};
      const get = id => controls[id] ??= {id, value:'', textContent:'', innerHTML:'',
        placeholder:'', options:[], attributes:{}, handlers:{},
        addEventListener(type, handler){this.handlers[type] = handler;}, removeEventListener(){},
        setAttribute(name, value){this.attributes[name] = value;},
        classList:{contains(){return true;}, add(){}, toggle(){}}};
      ['climate-lab-panel', 'btn-climate-lab', 'climate-lab-parameter', 'climate-lab-value',
       'climate-lab-current', 'climate-lab-season-readout', 'climate-lab-compare'].forEach(get);
      get('climate-lab-layer').value = 'temperature';
      const calls = [];
      const controller = climateLab.create({document:{getElementById:get},
        state:{activeWorldId:'world'}, escapeHtml:String,
        async fetch(url){calls.push(url); return {ok:true, async json(){return {available:true, unit:'C',
          frames:[{season:'winter', min:0, max:10, mean:5}],
          settings:{axial_tilt_deg:23.4400001, day_length_hours:24, atmospheric_greenhouse_c:3}};}};}});
      controller.init();
      const parameter = get('climate-lab-parameter'), input = get('climate-lab-value');
      const note = get('climate-lab-current');
      const read = () => ({value:input.value, placeholder:input.placeholder,
        label:input.attributes['aria-label'], note:note.textContent});
      parameter.value = 'global_temperature_change_c';
      return controller.load().then(async () => {
        const temperature = read();
        parameter.value = 'axial_tilt_deg'; parameter.handlers.change();
        const tilt = read();
        await controller.compare();
        const same = get('climate-lab-compare').innerHTML;
        input.value = '30'; parameter.handlers.change();
        const switched = read();
        parameter.value = 'day_length_hours'; parameter.handlers.change();
        const day = read();
        input.value = '30';
        await controller.load();
        return {temperature, tilt, same, switched, day, kept:input.value, calls:calls.length};
      });
    """)
    assert result["temperature"] == {
        "value": "", "placeholder": "e.g. +5 or −5", "label": "Change in global temperature, °C",
        "note": "A change from this world as built: +5 is warmer, −5 colder. "
                "Warms or cools every place by about this much before the winds, rain and ice settle again."}
    assert result["tilt"]["value"] == "23.44"
    assert result["tilt"]["label"] == "New climate value"
    # Earth's value stands beside the world's, with what the setting does.
    assert result["tilt"]["note"].startswith("Now 23.44° · Earth 23.4°. How strong the seasons are")
    # Comparing the world's own value would change nothing, and is not run.
    assert "That is this world’s value now" in result["same"] and result["calls"] == 2
    assert result["switched"]["value"] == "23.44"
    assert result["day"]["value"] == "24"
    assert result["day"]["note"].startswith("Now 24 h · Earth 24 h. How fast the planet spins")
    # Reading another layer keeps what the author typed.
    assert result["kept"] == "30"


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_region_worlds_year_is_said_of_the_region():
    result = _run("""
      const nodes={},get=id=>nodes[id]??={value:'0',textContent:'',innerHTML:'',options:[],
        addEventListener(){},removeEventListener(){},setAttribute(){},
        classList:{contains(){return true;},toggle(){},add(){}}};
      const controller=climateLab.create({document:{getElementById:get},state:{activeWorldId:'w'},
        displayMetricUnit:v=>String(v),fetch:async()=>({ok:true,json:async()=>({available:true,region:true,
          evidence:{frame_grid_shape:[90,180],simulation_grid_shape:[180,360]},
          frames:[{season:'midwinter',min:-3,max:4,mean:1}]})})});
      controller.init();return controller.load().then(()=>({read:get('climate-lab-season-readout').innerHTML,
        line:get('climate-season-summary').textContent}));
    """)
    assert "mean over the region 1" in result["read"] and "global" not in result["read"]
    assert result["line"] == "Four seasons across the region."
