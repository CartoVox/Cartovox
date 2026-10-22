"""What the Advanced settings do, beside them (web/advanced-preview.js).

While Describe's Advanced section is open, "Your world so far" draws a quick
map of one seed with the author's settings or the preset's. It must never
flood the server while a slider moves, never draw a map older than the last
change, and never redraw for a change the quick map cannot show.
"""

import json
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")


@pytest.mark.skipif(not NODE,reason='Node exercises preview request ownership')
def test_invalid_plate_motion_pauses_automatic_preview_and_a_fix_resumes_it():
    result=_run("""
      state.settingsValues={plate_speed_min:5,plate_speed_max:1};
      controller.setActive(true);const paused=requests.length;
      const note=nodes['advanced-preview-state'].textContent;
      state.settingsValues.plate_speed_min=.5;controller.settingsChanged();fire();
      pending.shift()();await flush();
      process.stdout.write(JSON.stringify({paused,note,sent:requests.length,src:nodes['advanced-preview-image'].getAttribute('src')}));
    """)
    assert result['paused']==0 and 'Minimum plate motion' in result['note']
    assert result['sent']==1 and result['src']=='data:image/jpeg;base64,1'


def _run(script):
    module = (WEB / "advanced-preview.js").as_posix()
    workflow = (WEB / "create-workflow.js").as_posix()
    source = textwrap.dedent(f"""
      const previewModule=require({json.dumps(module)});
      const workflow=require({json.dumps(workflow)});
      function node(id){{return {{id,hidden:true,textContent:'',innerHTML:'',value:'',
        dataset:{{}},attrs:{{}},setAttribute(name,value){{this.attrs[name]=String(value);}},
        getAttribute(name){{return this.attrs[name]??null;}},addEventListener(){{}},
        focus(){{}}}};}}
      const ids=['advanced-consequence','advanced-preview-image','advanced-preview-state',
        'advanced-preview-seed','advanced-preview-seed-label','advanced-preview-reach',
        'advanced-changes','advanced-changes-count','header-seed-input'];
      const nodes=Object.fromEntries(ids.map(id=>[id,node(id)]));
      nodes['header-seed-input'].value='60613';
      const document={{getElementById:id=>nodes[id]||null,querySelector:()=>null,
        activeElement:null}};
      const requests=[];const pending=[];
      const fetch=(url,init)=>new Promise(resolve=>{{
        const body=JSON.parse(init.body);requests.push(body);
        pending.push(()=>resolve({{ok:true,json:async()=>({{
          thumbnail:'data:image/jpeg;base64,'+requests.length}})}}));
      }});
      const timers=[];const flush=async()=>{{for(let i=0;i<5;i+=1)await Promise.resolve();}};
      const state={{settingsPreset:'balanced',candidateSelected:null,
        settingsBaseline:{{radius_km:6100,axial_tilt_deg:24.5}},
        settingsHelp:{{radius_km:{{affects:[{{name:'Plate tectonics'}}]}},
          axial_tilt_deg:{{affects:[{{name:'Orbit and insolation'}}]}}}}}};
      let overrides={{}};let changes=[];const reverted=[];let costs=0;
      const controller=previewModule.create({{document,state,fetch,
        escapeHtml:value=>String(value),
        generationInputs:options=>workflow.generationInputs({{brief:{{thesis:'x'}},
          settingsOverrides:options.settingsOverrides}}),
        collectSettingsOverrides:()=>overrides,refreshCost:()=>{{costs+=1;}},
        settings:{{changes:()=>changes,revertSetting:name=>reverted.push(name)}},
        setTimeout:(callback,delay)=>{{const id=timers.length+1;timers.push({{id,callback,delay}});return id;}},
        clearTimeout:id=>{{const at=timers.findIndex(t=>t.id===id);if(at>=0)timers.splice(at,1);}}}}).init();
      const fire=()=>{{const due=timers.splice(0);due.forEach(t=>t.callback());return due.map(t=>t.delay);}};
      (async()=>{{
        {script}
      }})().catch(error=>{{console.error(error);process.exitCode=1;}});
    """)
    result = subprocess.run([NODE, "-e", source], capture_output=True,
                            text=True, timeout=60)
    if result.returncode != 0:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_one_request_at_a_time_and_only_the_latest_change_is_drawn():
    result = _run("""
      controller.setActive(true);
      const shownOnOpen=!nodes['advanced-consequence'].hidden;
      // Three changes while the first map is still being drawn.
      overrides={radius_km:7000}; controller.settingsChanged();
      overrides={radius_km:8000}; controller.settingsChanged();
      overrides={radius_km:9000}; controller.settingsChanged();
      const delays=fire();
      pending.shift()(); await flush();
      const afterFirst=nodes['advanced-preview-image'].getAttribute('src');
      pending.shift()(); await flush();
      process.stdout.write(JSON.stringify({shownOnOpen,delays,afterFirst,
        sent:requests.map(body=>body.overrides.radius_km ?? null),
        src:nodes['advanced-preview-image'].getAttribute('src'),
        state:nodes['advanced-preview-state'].textContent,costs}));
    """)
    assert result["shownOnOpen"] is True
    # Each change waits for the settings to settle; only the last timer counts.
    assert result["delays"] == [1500]
    # The map of the preset's settings, then straight to the latest change:
    # 7000 and 8000 were never asked for.
    assert result["sent"] == [None, 9000]
    # The first map lands while a newer change is pending: it is the map of
    # what was on the sheet when it was asked for, so it is still drawn
    # rather than leaving the box empty -- but never after the newer one.
    assert result["src"] == "data:image/jpeg;base64,2"
    assert result["state"] == ""
    assert result["costs"] == 4


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_preset_and_yours_and_changes_the_map_cannot_show():
    result = _run("""
      overrides={radius_km:7000,axial_tilt_deg:60,use_domestication_hearths:true};
      controller.setActive(true); pending.shift()(); await flush();
      controller.setMode('preset'); pending.shift()(); await flush();
      controller.setMode('yours'); await flush();
      const cached=requests.length;
      // Only a change the map cannot show: no request, and the line says why.
      overrides={axial_tilt_deg:60};
      changes=[{name:'axial_tilt_deg',label:'Axial tilt',groupTitle:'The planet',
        preset:24.5,value:60,unit:'°',choices:null}];
      controller.settingsChanged(); fire(); await flush();
      process.stdout.write(JSON.stringify({yours:requests[0].overrides,
        preset:requests[1].overrides,cached,after:requests.length,
        reach:nodes['advanced-preview-reach'].textContent,
        list:nodes['advanced-changes'].innerHTML,
        count:nodes['advanced-changes-count'].textContent,
        label:nodes['advanced-preview-seed-label'].textContent}));
    """)
    # Yours keeps what reaches the map and what the sheet does not hold;
    # the preset's keeps only the latter.
    assert result["yours"] == {"radius_km": 7000, "use_domestication_hearths": True}
    assert result["preset"] == {"use_domestication_hearths": True}
    # Back to Yours is the map already drawn.
    assert result["cached"] == 2
    assert result["after"] == 3  # the preset's map with no sheet changes
    assert result["reach"] == "This map shows land and relief only"
    assert "24.5° → " in result["list"].replace("</span><span aria-hidden=\"true\">", "")
    assert 'data-revert-setting="axial_tilt_deg"' in result["list"]
    assert "is-off-map" in result["list"]
    assert result["count"] == "1"
    assert result["label"] == "Search seed"
