"""Executable ownership contracts for saved-cell inspection and explanation."""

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
    module = (WEB / "cell-inspector.js").as_posix()
    source = textwrap.dedent(f"""
        const cellInspector = require({json.dumps(module)});
        globalThis.AtlasMapGeometry = require({json.dumps((WEB / "map-geometry.js").as_posix())});
        function control(id) {{
          const listeners=new Map(),classes=new Set();
          return {{id,listeners,classes,textContent:'',innerHTML:'',
            scrollTop:0,top:0,
            classList:{{add:name=>classes.add(name),remove:name=>classes.delete(name),
              contains:name=>classes.has(name)}},
            // A laid-out box the reveal can measure. `top` is the viewport
            // position the harness pretends this element occupies.
            getBoundingClientRect(){{return {{top:this.top-this.scrollTop,
              bottom:this.top-this.scrollTop+100,left:0,right:0,height:100,width:100}};}},
            addEventListener(name,handler){{
              if(!listeners.has(name)) listeners.set(name,new Set());
              listeners.get(name).add(handler);
            }},
            removeEventListener(name,handler){{listeners.get(name)?.delete(handler);}},
          }};
        }}
        const document=control('document');
        const inspector=control('cell-inspector'),title=control('title');
        const body=control('body'),why=control('cell-why');
        const extra=control('cell-why-extra');
        const whyHereContent=control('cell-why-here-content');
        const whyHereStatus=control('cell-why-here-status');
        const canonLink=control('cell-why-canon-link');
        const storySection=control('cell-section-story');
        // The body sits below the panel head; the story reading is 500px
        // further down inside it.
        body.top=160;storySection.top=660;
        // `scrollIntoView` is the call that used to scroll every ancestor,
        // including the panel shell nothing can scroll back. If the module
        // reaches for it again the test says so.
        storySection.scrollIntoView=()=>{{storySection.scrolled=true;}};
        storySection.focus=()=>{{storySection.focused=true;}};
        document.getElementById=id=>id==='cell-why'?why:
          id==='cell-why-extra'?extra:
          id==='cell-why-here-content'?whyHereContent:
          id==='cell-why-here-status'?whyHereStatus:
          id==='cell-why-canon-link'?canonLink:
          id==='cell-inspector'?inspector:
          id==='cell-inspector-body'?body:
          id==='cell-section-story'?storySection:null;
        const elements={{cellInspector:inspector,cellInspectorTitle:title,
          cellInspectorBody:body}};
        const state={{activeWorldId:'world-a',activeLayer:'relief'}};
        const baseContext={{document,state,elements,cellResponseSchemaVersion:16,
          escapeHtml:value=>String(value).replaceAll('<','&lt;'),
          displayUnit:(kind,value)=>`${{kind}}:${{value}}`,
          displayUnitRange:(kind,values)=>`${{kind}}:${{values.join('/')}}`,
          displayMetricUnit:(value,unit)=>`${{value}} ${{unit}}`,
          currentUnits:()=> 'metric'}};
        (async()=>{{{script}}})().catch(error=>{{console.error(error);process.exit(1);}});
    """)
    result = subprocess.run(
        [NODE, "-e", source], capture_output=True, text=True, timeout=60)
    if result.returncode != 0:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


def _cell(region_name="Second Vale"):
    return {
        "schema_version": 16,
        "coordinates": {
            "row": 2,
            "column": 3,
            "cell_center_latitude": 4.5,
            "cell_center_longitude": -6.5,
        },
        "surface": {"kind": "land", "elevation_m": 120},
        "natural_region": {
            "id": "phys_2",
            "name": region_name,
            "label": "temperate hills",
        },
        "climate": {},
        "hydrology": {},
        "surface_geology": {},
        "glacial_history": {},
        "geological_resources": {},
        "ecology": {"biome": "Woodland"},
        "civilization": {},
        "fantasy": {},
    }


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_grassland_interpretation_is_visible_and_kept_distinct_from_wetlands():
    from world.biomes import explain_grassland
    cell = _cell()
    cell['ecology'] = {'biome': 'Flooded grassland', 'biome_id': 29,
        'grassland': {'kind': 'flooded_grassland',
                      'why': explain_grassland('flooded_grassland')}}
    result = _run(f"""
      const controller=cellInspector.create({{...baseContext,
        fetch:async()=>({{ok:true,json:async()=>({json.dumps(cell)})}})}});
      await controller.inspect(0,0);
      process.stdout.write(JSON.stringify({{body:body.innerHTML}}));
    """)
    assert 'data-cell-grassland="flooded_grassland"' in result['body']
    assert 'flood duration is not measured' in result['body']
    assert 'data-cell-wetland=' not in result['body']


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
@pytest.mark.parametrize('farmed,nearest', [
    (False, None), (True, {'name': 'Ankhara', 'tier': 'Town', 'distance_km': 18})])
def test_the_place_summary_leads_and_the_readings_fold_into_task_groups(farmed, nearest):
    """The audit: the inspector ran to many long sections. A short summary
    leads (name, height, climate class, biome, water, nearest place); the
    readings sit in Terrain, Climate, Water, Life and Story groups."""
    cell = _cell()
    cell['hydrology'] = {**cell.get('hydrology', {}), 'irrigation': {
        'kind': 'perennial', 'farmed': farmed, 'text': 'x'}}
    cell['civilization'] = {'nearest_settlement': nearest}
    result = _run(f"""
      const controller=cellInspector.create({{...baseContext,
        fetch:async()=>({{ok:true,json:async()=>({json.dumps(cell)})}})}});
      await controller.inspect(0,0);
      process.stdout.write(JSON.stringify({{body:body.innerHTML}}));
    """)
    html = result['body']
    summary = html[html.index('id="cell-section-summary"'):html.index('</section>', html.index('id="cell-section-summary"'))]
    for label in ('Place', 'Climate', 'Biome', 'Water', 'Nearest place'):
        assert f'<span>{label}</span>' in summary
    assert ('Irrigated from water nearby' if farmed else 'Could be irrigated from water nearby') in summary
    assert ('Ankhara · Town · distance-km:18' if nearest else 'No settlement yet') in summary
    assert html.index('id="cell-section-summary"') < html.index('data-cell-group="terrain"')
    order = [html.index(f'data-cell-group="{key}"') for key in ('terrain', 'climate', 'water', 'life', 'story')]
    assert order == sorted(order)
    for key, section in (('terrain', 'cell-section-ground'), ('climate', 'cell-section-climate'),
                         ('water', 'cell-section-water'), ('life', 'cell-section-life'),
                         ('story', 'cell-section-story')):
        group = html[html.index(f'data-cell-group="{key}"'):]
        assert group.index(f'id="{section}"') < group.index('</details>')
    # Explain this cell is outside every group.
    assert html.rindex('</details>') < html.index('id="cell-why-run"')


def _why_here():
    return {
        "schema_version": 1,
        "preferred_target": "biome",
        "persistence": "Lore only; simulation fields are unchanged.",
        "targets": [{
            "id": "biome",
            "label": "Biome · Woodland",
            "subject": "Woodland",
            "summary": "Saved climate fields determine this classification.",
            "classification": "deterministic derivative",
            "limitation": "This is not a field survey.",
            "canon_slug": "why-here-biome-3-4-woodland",
            "provenance_markdown": "# Why here? — Woodland\n\n## Measured evidence",
            "evidence": [{
                "label": "Köppen climate", "value": "Cfb",
                "role": "decisive", "note": "Primary input.",
                "source_map": "koppen",
                "source_map_label": "Köppen climate",
                "inspector_section": "cell-section-story",
                "inspector_label": "Story layer",
                "source_field": "koppen",
            }],
        }],
    }


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
@pytest.mark.parametrize("water_body", ["lake", "ocean", None])
def test_inspector_distinguishes_water_surface_from_underlying_geology(water_body):
    cell = _cell()
    cell["surface"].update(kind="water" if water_body else "land", water_body=water_body)
    cell["ecology"] = {"biome": "Freshwater lake" if water_body == "lake" else "Woodland",
                       "canopy_fraction": 1.0}
    cell["surface_geology"] = {"soil": "Brown earth", "bedrock": "Granite",
                               "soil_depth_m": 1.71, "rockiness": 0.39}
    cell["hydrology"]["tidal_scope"] = "lake_unresolved" if water_body == "lake" else "inland"
    result = _run(f"""
      const controller=cellInspector.create({{...baseContext,
        fetch:async()=>({{ok:true,json:async()=>({json.dumps(cell)})}})}});
      await controller.inspect(0,0);
      console.log(JSON.stringify({{body:body.innerHTML,title:title.textContent}}));
    """)
    html = result["body"]
    assert "Granite" in html
    if water_body:
        assert "Underlying geology" in html
        assert "Terrestrial soil readings do not apply" in html
        assert "Brown earth" not in html
        for label in ("Profile depth", "Rockiness", "Köppen climate", ">Canopy<"):
            assert label not in html
        assert ("Lake-bed elevation" if water_body == "lake" else "Seafloor elevation") in html
        if water_body == "lake":
            assert result["title"] == "Freshwater lake"
            assert "Not modelled for lakes" in html
    else:
        for label in ("Soil &", "Profile depth", "Rockiness", "Köppen climate", ">Canopy<"):
            assert label in html
        assert "Brown earth" in html
        assert "Not applicable inland" in html


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
@pytest.mark.parametrize('model_version', [1, 2, None, 999])
def test_supported_drainage_repairs_keep_signed_changes_visible(model_version):
    cell = _cell()
    cell['hydrology'].update(terrain_repair_model=model_version,
                             terrain_repair_m=-12.345,
                             terrain_repair_protected=True)
    result = _run(f"""
      const controller=cellInspector.create({{...baseContext,
        fetch:async()=>({{ok:true,json:async()=>({json.dumps(cell)})}})}});
      await controller.inspect(0,0);
      process.stdout.write(JSON.stringify({{body:body.innerHTML}}));
    """)
    html = result['body']
    assert ('Drainage terrain change' in html) is (model_version in (1, 2))
    if model_version in (1, 2):
        assert 'Lowered' in html and '12.345' in html and 'Protected ground' in html


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
@pytest.mark.parametrize("scope,label", [("ocean", "Ocean tidal estimate"), ("coastal", "Regional coastal tide")])
@pytest.mark.parametrize("tide", [4.11, 0.0, None])
def test_inspector_shows_the_applicable_tide_including_zero_and_missing(scope, label, tide):
    cell = _cell()
    cell["hydrology"].update(tidal_scope=scope, tidal_range_m=tide,
                             coastal_tidal_range_m=0.0)
    result = _run(f"""
      const controller=cellInspector.create({{...baseContext,
        fetch:async()=>({{ok:true,json:async()=>({json.dumps(cell)})}})}});
      await controller.inspect(0,0);
      console.log(JSON.stringify(body.innerHTML));
    """)
    # The coastal field is zero offshore; it must not replace an ocean estimate.
    assert label in result
    reading = result.split(f">{label}</span>")[1].split("</div>")[0]
    assert (f"length-m:{tide:g}" if tide is not None else "not recorded") in reading
    assert "not a local tide table" in result


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_init_is_idempotent_and_dispose_removes_the_delegated_listener():
    result = _run("""
      const controller=cellInspector.create(baseContext);
      controller.init();controller.init();
      const before=document.listeners.get('click').size;
      controller.dispose();controller.dispose();
      process.stdout.write(JSON.stringify({before,
        after:document.listeners.get('click').size,
        changeAfter:document.listeners.get('change').size,
        initialized:controller.isInitialized()}));
    """)
    assert result == {
        "before": 1, "after": 0, "changeAfter": 0, "initialized": False}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_latest_cell_request_wins_and_preserves_report_context():
    first = json.dumps(_cell("First Reach"))
    second = json.dumps(_cell("Second Vale"))
    result = _run(f"""
      const pending=[];
      const fetch=url=>new Promise(resolve=>pending.push({{url,resolve}}));
      const claims=[];
      const controller=cellInspector.create({{...baseContext,fetch,
        claimWorldPanel:zone=>claims.push(zone)}});
      const older=controller.inspect(1,2);
      const newer=controller.inspect(7,8);
      pending[1].resolve({{ok:true,json:async()=>({second})}});await newer;
      pending[0].resolve({{ok:true,json:async()=>({first})}});await older;
      process.stdout.write(JSON.stringify({{title:title.textContent,
        claims,report:state.reportPlace,body:body.innerHTML}}));
    """)
    assert result["title"] == "Second Vale"
    assert result["claims"] == ["cell-inspector", "cell-inspector"]
    assert result["report"] == {
        "latitude": 7, "longitude": 8, "layer": "relief"}
    assert "Second Vale" in result["body"]
    assert "First Reach" not in result["body"]
    assert 'data-land-region="phys_2"' in result["body"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_natural_region_route_uses_the_same_validated_cell_response():
    cell = json.dumps(_cell())
    result = _run(f"""
      const routes=[];
      const fetch=async()=>({{ok:true,json:async()=>({cell})}});
      const controller=cellInspector.create({{...baseContext,fetch,
        showLandRegionPage:id=>routes.push(id)}});
      await controller.inspect(4,5,{{openNaturalRegion:true}});
      process.stdout.write(JSON.stringify({{routes,
        hidden:inspector.classes.has('hidden')}}));
    """)
    assert result == {"routes": ["phys_2"], "hidden": True}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_numbered_map_marker_focuses_the_requested_farming_section():
    """The reading is brought into view by scrolling the panel body alone.

    `scrollIntoView` scrolls every scrollable ancestor, and the inspector
    shell is one of them: it is `overflow: hidden`, so the browser scrolled
    it, drew no scrollbar to scroll it back, and its sticky head then covered
    the heading the author had just asked to see.
    """
    cell = json.dumps(_cell())
    result = _run(f"""
      const fetch=async()=>({{ok:true,json:async()=>({cell})}});
      const controller=cellInspector.create({{...baseContext,fetch}});
      inspector.scrollTop=16;
      await controller.inspect(12.5,-24,{{focusSection:'cell-section-story',
        selectionLabel:'Agricultural cradle #1',
        selectionDetail:'Founder crops: Ember wheat'}});
      process.stdout.write(JSON.stringify({{focused:storySection.focused,
        scrolled:storySection.scrolled,title:title.textContent,
        bodyScroll:body.scrollTop,shellScroll:inspector.scrollTop,
        landed:storySection.classes.has('is-landed'),
        body:body.innerHTML}}));
    """)
    assert result["focused"] is True
    assert "scrolled" not in result, (
        "scrollIntoView drags the shell with it; only the body may scroll")
    assert result["shellScroll"] == 0, (
        "a shell nothing can scroll back must be put back here")
    # 660 (section) − 160 (body) − 6 (gap under the head).
    assert result["bodyScroll"] == 494
    assert result["landed"] is True, "the arrival is marked so it can fade"
    assert result["title"] == "Agricultural cradle #1"
    assert 'class="cell-map-selection"' in result["body"]
    assert "Founder crops: Ember wheat" in result["body"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_cell_names_use_the_canonical_rename_path_and_refresh_the_reading():
    payload = _cell()
    payload["civilization"] = {
        "realm": "Old Realm", "realm_entity_id": "realms:C1",
        "settlement": {
            "name": "Old City", "tier": "Capital",
            "name_entity_id": "cities:C1",
        },
    }
    cell = json.dumps(payload)
    result = _run(f"""
      let reads=0;const renames=[];
      const fetch=async()=>{{reads+=1;return {{ok:true,json:async()=>({cell})}}}};
      const controller=cellInspector.create({{...baseContext,fetch,
        renameCanonicalName:async(id,current)=>{{
          renames.push([id,current]);return 'New City';
        }}}});
      controller.init();await controller.inspect(4,5);
      const before=body.innerHTML;
      const click=[...document.listeners.get('click')][0];
      await click({{target:{{closest:selector=>
        selector==='[data-cell-name-entity]'?{{dataset:{{
          cellNameEntity:'cities:C1',cellCurrentName:'Old City'}}}}:null}}}});
      process.stdout.write(JSON.stringify({{before,renames,reads}}));
    """)
    assert 'data-cell-name-entity="cities:C1"' in result["before"]
    assert "Old City" in result["before"]
    assert result["renames"] == [["cities:C1", "Old City"]]
    assert result["reads"] == 2


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_why_here_links_sources_and_exports_evidence_to_codex_without_simulation_write():
    payload = _cell()
    payload["why_here"] = _why_here()
    cell = json.dumps(payload)
    result = _run(f"""
      const requests=[],maps=[],changed=[],places=[];
      const fetch=async (url,options={{}})=>{{
        requests.push([url,options]);
        if(url.includes('/cell?')) return {{ok:true,json:async()=>({cell})}};
        if(!options.method) return {{ok:true,json:async()=>({{
          overrides:{{notes:{{existing:'keep me'}}}}
        }})}};
        const saved=JSON.parse(options.body).overrides;
        return {{ok:true,json:async()=>({{overrides:saved,lore:{{notes:[]}}}})}};
      }};
      const controller=cellInspector.create({{...baseContext,fetch,
        selectMapView:id=>maps.push(id),
        requestTextInput:async()=> 'A sacred grove protected by local law.',
        openCanon:place=>places.push(place),
        onLoreChanged:value=>changed.push(value)}});
      controller.init();await controller.inspect(7,8);
      const rendered=body.innerHTML;
      const click=[...document.listeners.get('click')][0];
      await click({{target:{{closest:selector=>
        selector==='[data-why-source-map]'?{{dataset:{{whySourceMap:'koppen'}}}}:null}}}});
      await click({{target:{{closest:selector=>
        selector==='[data-why-inspector-section]'?{{dataset:{{whyInspectorSection:'cell-section-story'}}}}:null}}}});
      await controller.persistWhyHere('canon','biome');
      await click({{target:{{closest:selector=>
        selector==='[data-why-open-canon]'?{{dataset:{{whyOpenCanon:'biome'}}}}:null}}}});
      const patch=requests.find(row=>row[1].method==='PATCH');
      const notes=JSON.parse(patch[1].body).overrides.notes;
      process.stdout.write(JSON.stringify({{rendered,maps,notes,
        changed:changed.length,scrolled:storySection.scrolled,
        focused:storySection.focused,status:whyHereStatus.textContent,
        bodyScroll:body.scrollTop,shellScroll:inspector.scrollTop,
        landed:storySection.classes.has('is-landed'),
        link:canonLink.innerHTML,places}}));
    """)
    assert 'id="cell-why-target"' in result["rendered"]
    assert 'data-evidence-role="decisive"' in result["rendered"]
    assert 'data-why-source-map="koppen"' in result["rendered"]
    assert result["maps"] == ["koppen"]
    assert "scrolled" not in result, (
        "following evidence scrolls the body, never every ancestor")
    assert result["shellScroll"] == 0 and result["bodyScroll"] == 494
    assert result["landed"] is True
    assert result["focused"] is True
    assert result["notes"]["existing"] == "keep me"
    exported = result["notes"]["why-here-biome-3-4-woodland"]
    assert "A sacred grove protected by local law." in exported
    assert "## Measured evidence" in exported
    assert result["changed"] == 1
    assert "Simulation fields were not changed" in result["status"]
    assert 'data-why-open-canon="biome"' in result["link"]
    # The place handed to the Codex is the inspected one, with the name of
    # its settlement (none here), as the climate chart titles it.
    assert result["places"] == [{"worldId": "world-a", "latitude": 7,
                                 "longitude": 8, "name": "", "subject": "Woodland"}]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_explain_action_owns_one_listener_and_renders_cause_residual_and_context():
    payload = _cell()
    payload["why_here"] = _why_here()
    payload["climate"] = {"temperature_annual_c": 18,
                          "koppen": {"code": "Dwa", "name": "Hot-summer continental, dry winter"}}
    cell = json.dumps(payload)
    result = _run(f"""
      const urls=[];
      const fetch=async url=>{{
        urls.push(url);
        if(url.includes('/cell?')) return {{ok:true,json:async()=>({cell})}};
        if(url.includes('/climate-why')) return {{ok:true,json:async()=>({{
          method:'Saved-field attribution',temperature:{{label:'Temperature',
            unit:'c',value:10,latitude_average:8,unexplained:0.5,
            attribution:[{{cause:'Elevation',effect:-2,note:'measured'}}],
            fit:{{r_squared:0.8}}}}
        }})}};
        if(url.includes('/climate-moisture-path')) return {{ok:true,json:async()=>({{
          available:true,from_bearing_deg:90,wind_speed_ms:7,
          ocean_fetch_share:0.5,shortfall_mm:4,barrier_above_m:200}})}};
        return {{ok:true,json:async()=>({{by_elevation:{{
          measured_lapse_c_per_km:-5.5,configured_lapse_c_per_km:-6.5,
          lapse_method:'regional fit'}}}})}};
      }};
      const controller=cellInspector.create({{...baseContext,fetch}});
      controller.init();await controller.inspect(7,8);
      const ordinaryHtml=body.innerHTML;
      const click=[...document.listeners.get('click')][0];
      click({{target:{{closest:selector=>selector==='#cell-why-run'?{{id:'cell-why-run'}}:null}}}});
      await new Promise(resolve=>setTimeout(resolve,0));
      why.focus=()=>{{why.focused=true;}};
      await controller.inspect(7,8,{{explainClimate:true}});
      process.stdout.write(JSON.stringify({{ordinaryHtml,shortcutHtml:body.innerHTML,
        climateFocused:why.focused,urls,why:why.innerHTML,
        extra:extra.innerHTML,listeners:document.listeners.get('click').size}}));
    """)
    climate = 'id="cell-why"'
    general = 'id="cell-why-target"'
    assert result["ordinaryHtml"].index(general) < result["ordinaryHtml"].index(climate)
    assert result["shortcutHtml"].index(climate) < result["shortcutHtml"].index(general)
    assert "Annual temperature temperature-c:18" in result["shortcutHtml"]
    assert result["climateFocused"]
    assert result["listeners"] == 1
    assert any("/climate-why?lat=7&lon=8" in url for url in result["urls"])
    assert any("/climate-moisture-path?lat=7&lon=8" in url for url in result["urls"])
    assert any("/climate-profiles?lat=7&lon=8" in url for url in result["urls"])
    assert "Elevation" in result["why"]
    assert "unexplained" in result["why"]
    assert "account for 80%" in result["why"]
    assert "Where the air came from" in result["extra"]
    assert "lapse rate measured here" in result["extra"]


@pytest.mark.parametrize("available", [True, False])
def test_a_recycled_rain_surplus_is_said_and_traced_on_its_own_share(available):
    """The server decides the note (world/climate_explain.py); the inspector
    says it in words and opens the provenance map on that share."""
    result = _run(f"""
      const picked=[],variants=[],announced=[];
      state.mapCatalog=[{{id:'moisture_provenance',title:'Moisture provenance',
        available:{json.dumps(available)}}}];
      const controller=cellInspector.create({{...baseContext,
        selectMapView:id=>{{picked.push(id);return true;}},
        setMapVariant:(id,variant)=>{{variants.push([id,variant]);return true;}},
        announce:(...args)=>announced.push(args)}});
      controller.init();
      const rain=note=>({{precipitation:{{label:'Annual rainfall',unit:'mm',
        value:1916,latitude_average:1065,unexplained:851,attribution:[],
        fit:{{r_squared:0.05}},source_note:note}}}});
      const target={{innerHTML:''}};
      controller.renderClimateWhy(target,rain({{view:'moisture_provenance',
        variant:'recycled',reasons:[{{source:'recycled',share:0.63,mm:1208}}]}}));
      const said=target.innerHTML;
      controller.renderClimateWhy(target,rain(undefined));
      const quiet=target.innerHTML;
      const click=[...document.listeners.get('click')][0];
      const link={{dataset:{{cellTraceMoisture:'moisture_provenance',cellTraceVariant:'recycled'}}}};
      await click({{target:{{closest:selector=>selector==='[data-cell-trace-moisture]'?link:null}}}});
      process.stdout.write(JSON.stringify({{said,quiet,picked,variants}}));
    """)
    assert "Most of this rain is recycled: 63% of it evaporated" in result["said"]
    assert "Why so much is unexplained" in result["said"]
    assert ("Trace where this moisture comes from" in result["said"]) is available
    assert "data-cell-rain-source" not in result["quiet"]
    assert result["variants"] == [["moisture_provenance", "recycled"]]
    assert result["picked"] == ["moisture_provenance"]


def test_rain_both_recycled_and_untraced_opens_each_share():
    result = _run("""
      state.mapCatalog=[{id:'moisture_provenance',title:'Moisture provenance',available:true}];
      const controller=cellInspector.create({...baseContext});
      controller.init();
      const target={innerHTML:''};
      controller.renderClimateWhy(target,{precipitation:{label:'Annual rainfall',unit:'mm',
        value:1916,latitude_average:1065,unexplained:851,attribution:[],fit:{r_squared:0.05},
        source_note:{view:'moisture_provenance',variant:'recycled',reasons:[
          {source:'recycled',share:0.55,mm:1050},{source:'unresolved',share:0.2,mm:380}]}}});
      process.stdout.write(JSON.stringify(target.innerHTML));
    """)
    assert "Trace the recycled moisture" in result and "Trace the untraced moisture" in result
    assert 'data-cell-trace-variant="recycled"' in result
    assert 'data-cell-trace-variant="unresolved"' in result
    assert "Trace where this moisture comes from" not in result


def test_the_explanation_opens_in_plain_words_and_offers_levers():
    result = _run("""
      const controller=cellInspector.create({...baseContext});
      controller.init();
      const target={innerHTML:''};
      controller.renderClimateWhy(target,{
        temperature:{label:'Annual mean temperature',unit:'C',value:4,latitude_average:12,
          unexplained:-1,fit:{r_squared:0.8},attribution:[
            {id:'elevation',cause:'elevation',effect:-6.5,note:''},
            {id:'ocean current',cause:'ocean current',effect:-0.5,note:''}]},
        precipitation:{label:'Annual rainfall',unit:'mm',value:300,latitude_average:900,
          unexplained:-100,fit:{r_squared:0.6},attribution:[
            {id:'rain shadow',cause:'rain shadow',effect:-500,note:''}]},
        levers:{wetter:[{tool:'climate',text:'Raise the rain.'}],drier:[],warmer:[],colder:[]}});
      process.stdout.write(JSON.stringify(target.innerHTML));
    """)
    assert "colder than the average for its latitude, most of all because of its height." in result
    assert "67% less rain than usual for its latitude, most of all because of high ground upwind" in result
    # A cause's share is said as what it does, never as a signed amount.
    assert "500 mm drier" in result and "-500" not in result and "−500" not in result
    assert "What would change this place" in result and "Raise the rain." in result
    assert 'data-lever-tool="btn-climate-lab"' in result


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_cell_place_words_follow_the_world_shape():
    """A globe names a square by latitude; a disc and a flat sheet do not."""
    cell = _cell()
    result = _run(f"""
      const cell = {json.dumps(cell)};
      async function said(world, sheet) {{
        globalThis.AtlasFlatSheet = sheet || null;
        state.activeWorldData = world;
        const controller=cellInspector.create({{...baseContext,
          fetch:async()=>({{ok:true,json:async()=>cell}})}});
        await controller.inspect(4.5,-6.5);
        const extra={{innerHTML:''}};
        controller.renderClimateContext(extra, {{
          available:true, from_bearing_deg:90, wind_speed_ms:4, ocean_fetch_share:0.2,
          wettest_on_path_location:{{latitude_deg:4.5, longitude_deg:-6.5}},
          shortfall_mm:12,
          upwind_evaporation_sites:[{{surface:'ocean', latitude_deg:4.5, longitude_deg:-6.5, evaporation_mm:3}}],
        }}, null);
        return body.innerHTML + extra.innerHTML;
      }}
      process.stdout.write(JSON.stringify({{
        globe: await said({{planet_radius_km:6000}}),
        disc: await said({{region_world:{{disc:{{globe_radius_km:871.723, rim_km:1000}}}}}}),
        flat: await said({{}}, {{width_km:6000, height_km:3000}}),
      }}));
    """)
    globe = result["globe"]
    assert "°N" in globe or "°S" in globe
    for shape in ("disc", "flat"):
        said = result[shape]
        assert "°N" not in said and "°S" not in said
        assert "°E" not in said and "°W" not in said
        assert "latitude" not in said.lower()
        assert "longitude" not in said.lower()
    assert "hub" in result["disc"].lower()
    assert "middle" in result["flat"].lower() or "sheet" in result["flat"].lower()


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_climate_why_on_a_disc_or_flat_sheet_does_not_say_latitude():
    result = _run("""
      const payload = {
        temperature:{label:'Annual mean temperature',unit:'C',value:4,latitude_average:12,
          unexplained:-1,fit:{r_squared:0.8},attribution:[
            {id:'ocean current',cause:'ocean current',effect:-0.5,note:''}]},
        precipitation:{label:'Annual rainfall',unit:'mm',value:300,latitude_average:900,
          unexplained:-100,fit:{r_squared:0.6},attribution:[]}};
      function said(world, sheet, extra) {
        globalThis.AtlasFlatSheet = sheet || null;
        state.activeWorldData = world;
        const controller=cellInspector.create({...baseContext});
        controller.init();
        const target={innerHTML:''};
        controller.renderClimateWhy(target, {...payload, ...extra});
        return target.innerHTML;
      }
      process.stdout.write(JSON.stringify({
        globe: said({planet_radius_km:6000}),
        disc: said({region_world:{disc:{globe_radius_km:871.723}}}, null, {disc:true}),
        flat: said({}, {width_km:6000,height_km:3000}),
      }));
    """)
    assert "latitude" in result["globe"].lower()
    for shape in ("disc", "flat"):
        assert "latitude" not in result[shape].lower()


def test_app_commands_use_injected_controllers():
    from app_composition_probe import assert_app_commands
    assert_app_commands('world-inspection', 'cellInspectorDomain', [
        ('setupCellInspector', 'init', []),
        ('cellValue', 'cellValue', ['sample-value', 'sample-suffix', 2]),
        ('cellMeasurement', 'cellMeasurement', ['sample-kind', 'sample-value', 2]),
        ('cellMeasurementRange', 'cellMeasurementRange', ['sample-kind', 'sample-values', 2]),
        ('cellRows', 'cellRows', ['sample-rows']),
        ('inspectMapCell', 'inspect', [12, -179, {'force': True, 'persist': False}]),
        ('renderClimateWhy', 'renderClimateWhy', ['sample-target', {'id': 'world-a', 'name': 'World A', 'seed': 17}]),
        ('renderClimateContext', 'renderClimateContext', ['sample-target', [[179, 12], [-179, 14]], 'sample-profile']),
        ('explainCellClimate', 'explainClimate', [12, -179]),
    ])


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_failed_canon_save_reopens_the_authors_draft_for_retry():
    payload = _cell()
    payload["why_here"] = _why_here()
    cell = json.dumps(payload)
    result = _run(f"""
      const prompts=[];let writes=0;
      const fetch=async(url,options={{}})=>{{
        if(url.includes('/cell?')) return {{ok:true,json:async()=>({cell})}};
        if(options.method==='PATCH') {{
          writes++;return {{ok:writes>1,json:async()=>({{error:'Disk unavailable',overrides:{{notes:{{}}}}}})}};
        }}
        return {{ok:true,json:async()=>({{overrides:{{notes:{{}}}}}})}};
      }};
      const controller=cellInspector.create({{...baseContext,fetch,
        requestTextInput:async options=>{{prompts.push(options.initial);return prompts.length===1?'Keep the pilgrims safe.':options.initial;}}}});
      await controller.inspect(4,5);
      await controller.persistWhyHere('canon','biome');
      const failure=whyHereStatus.textContent;
      await controller.persistWhyHere('canon','biome');
      process.stdout.write(JSON.stringify({{prompts,failure,writes,body:body.innerHTML}}));
    """)
    assert result['prompts'] == ['', 'Keep the pilgrims safe.']
    assert result['writes'] == 2
    assert 'Your draft is kept' in result['failure']
    assert result['body'].index('cell-section-why-here') < result['body'].index('cell-section-ground')


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_story_layer_offers_the_gazetteer_for_every_name_at_the_cell():
    result = _run("""
        const opened = [];
        const cell = %s;
        cell.civilization = { realm: 'Old Kingdom', realm_entity_id: 'realms:C1',
                              settlement: { name: 'Zhargundbar', tier: 'Capital', name_entity_id: 'cities:C1' } };
        cell.ecology = { biome: 'Woodland', biome_id: 12 };
        const fetch = async () => ({ ok: true, json: async () => cell });
        const withHost = cellInspector.create({ ...baseContext, fetch, openGazetteer: id => opened.push(id) });
        withHost.init();
        await withHost.inspect(4.5, -6.5);
        const html = body.innerHTML;
        const buttons = [...html.matchAll(/data-cell-gazetteer="([^"]+)">([^<]+)</g)].map(m => [m[1], m[2]]);
        await document.listeners.get('click').values().next().value({
          target: { closest: selector => selector === '[data-cell-gazetteer]' ? { dataset: { cellGazetteer: 'lands:phys_2' } } : null } });
        const without = cellInspector.create({ ...baseContext, fetch });
        without.init();
        await without.inspect(4.5, -6.5);
        process.stdout.write(JSON.stringify({ buttons, opened, plain: body.innerHTML.includes('data-cell-gazetteer') }));
    """ % json.dumps(_cell()))
    assert result["buttons"] == [
        ["cities:C1", "Zhargundbar"], ["realms:C1", "Old Kingdom"],
        ["lands:phys_2", "Second Vale"], ["biomes:12", "Woodland"],
    ]
    assert result["opened"] == ["lands:phys_2"]
    assert result["plain"] is False


@pytest.mark.skipif(not NODE, reason="node is required")
@pytest.mark.parametrize('status,shown', [('unavailable',True),('not_applicable',False)])
def test_ground_availability_reason_is_visible_only_for_unavailable_readings(status, shown):
    payload=_cell()
    payload['surface']['kind']='land'
    payload['surface']['water_body']=None
    payload['climate']={'ground':None,'ground_status':{'status':status,
        'reason':'nonconverged','note':'Daily heat cycle did not settle <script>unsafe</script>.'}}
    result=_run(f"""
      const fetch=async()=>({{ok:true,json:async()=>({json.dumps(payload)})}});
      const controller=cellInspector.create({{...baseContext,fetch}});
      await controller.inspect(4,5);
      process.stdout.write(JSON.stringify({{html:body.innerHTML}}));
    """)
    assert ('Daily heat cycle did not settle' in result['html']) is shown
    assert '<script>' not in result['html']


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_settled_lakes_and_closed_hollows_show_their_water_budget():
    lake = _cell()
    lake["surface"].update(kind="water", water_body="lake")
    lake["hydrology"].update(lake=True, lake_id=3, lake_flow_model=2, lake_regime="closed_fresh",
                             lake_budget={"spills": False, "inflow_m3s": 12.5, "direct_rain_m3s": 1.5,
                                          "evaporation_m3s": 13.0, "seepage_m3s": 1.0,
                                          "outflow_m3s": 0.0})
    playa = _cell()
    playa["hydrology"].update(salt_pan=True, closed_hollow={
        "kind": "playa", "inflow_m3s": 0.8, "wet_share": 0.54})
    pages = {}
    for name, cell in (("lake", lake), ("playa", playa)):
        pages[name] = _run(f"""
          const controller=cellInspector.create({{...baseContext,
            fetch:async()=>({{ok:true,json:async()=>({json.dumps(cell)})}})}});
          await controller.inspect(0,0);
          console.log(JSON.stringify({{body:body.innerHTML}}));
        """)["body"]
    assert "Water arriving" in pages["lake"] and "flow-m3s:12.5" in pages["lake"]
    assert "flow-m3s:14" in pages["lake"]                      # evaporation plus seepage
    assert "None: losses use its water" in pages["lake"]
    assert "Settled level" in pages["lake"]
    assert 'data-cell-hollow="playa"' in pages["playa"]
    assert "evaporates all of it" in pages["playa"] and "about 54%" in pages["playa"]
    assert "Water arriving" not in pages["playa"]
