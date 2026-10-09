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
        'btn-climate-compare', 'btn-climate-review', 'climate-lab-parameter'];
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
    assert len(result["added"]) == 6
    assert len(result["removed"]) == 6
    assert all(row[3] is True for row in result["removed"])
    assert "Axial tilt" in result["options"]
    assert result["firstParameter"] == ["axial_tilt_deg", "Axial tilt"]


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
        'climate-lab-season-readout'];
      const controls = Object.fromEntries(ids.map(id => [id, control(id)]));
      controls['climate-lab-layer'].value = 'temperature';
      controls['climate-lab-season'].value = '1';
      const controller = climateLab.create({
        document:{getElementById:id => controls[id]}, state:{activeWorldId:'world 1'},
        escapeHtml:String,
        displayMetricUnit:(value, unit, digits) => `${Number(value).toFixed(digits)} ${unit}`,
        async fetch(url) {calls.push(url); return {ok:true, async json(){return {
          available:true, unit:'c', resolution_note:'Seasonal diagnostic.',
          layers:[{id:'temperature', label:'Temperature'}],
          frames:[{season:'Winter', min:-4, max:20, mean:8},
            {season:'Summer', min:3, max:30, mean:16.5}],
        };}};},
      });
      controller.init();
      return controller.load().then(() => ({calls,
        readout:controls['climate-lab-season-readout'].innerHTML,
        max:controls['climate-lab-season'].max,
        disabled:controls['climate-lab-season'].disabled,
        layers:controls['climate-lab-layer'].innerHTML,
        hasFrames:controller.hasFrames()}));
    """)
    assert result["calls"] == [
        "/api/worlds/world%201/climate-seasons?layer=temperature"
    ]
    assert "<strong>Summer</strong>" in result["readout"]
    assert "mean 16.50 c" in result["readout"]
    assert "Seasonal diagnostic." in result["readout"]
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
