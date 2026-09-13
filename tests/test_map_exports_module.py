"""Executable lifecycle and route contracts for World export/import actions."""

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
    module = (WEB / "map-exports.js").as_posix()
    source = textwrap.dedent(f"""
      const exportsModule=require({json.dumps(module)});
      function control(id){{const listeners=new Map(),classes=new Set(['hidden']);
        const attributes=new Map();
        return {{id,listeners,classes,attributes,files:[],value:'',disabled:false,textContent:'',
          classList:{{add:n=>classes.add(n),remove:n=>classes.delete(n),contains:n=>classes.has(n),toggle:n=>classes.has(n)?classes.delete(n):classes.add(n)}},
          setAttribute(name,value){{attributes.set(name,String(value));}},
          getAttribute(name){{return attributes.get(name)??null;}},
          addEventListener(name,handler){{if(!listeners.has(name))listeners.set(name,new Set());listeners.get(name).add(handler);}},
          removeEventListener(name,handler){{listeners.get(name)?.delete(handler);}},
          click(){{this.clicked=true;}}}};}}
      const ids=['btn-export-dropdown','export-dropdown-menu','btn-dl-mercator',
        'btn-dl-equal-earth','btn-dl-mollweide','btn-dl-robinson','btn-dl-gott',
        'btn-dl-tectonics','btn-dl-orbit','btn-dl-health','btn-dl-svg',
        'btn-download-map-provenance',
        'btn-dl-geojson','btn-dl-stl','btn-dl-obj','btn-dl-vector-zip','btn-dl-scientific-zip',
        'btn-dl-project-backup','btn-import-project','project-backup-file'];
      const nodes=new Map(ids.map(id=>[id,control(id)]));
      const created=[];let lastBlob=null;
      const document=control('document');document.getElementById=id=>nodes.get(id)||null;
      document.createElement=()=>{{const value=control('download');created.push(value);return value;}};
      const state={{activeWorldId:'world-a',activeLayer:'relief'}};
      const calls=[],base={{document,state,fetch:async()=>({{ok:true,blob:async()=>({{}}),json:async()=>({{world_id:'imported'}})}}),
        openExternal:(...args)=>calls.push(['open',...args]),URL:{{createObjectURL:value=>{{lastBlob=value;return 'blob:x';}},revokeObjectURL:url=>calls.push(['revoke',url])}},
        announce:(...args)=>calls.push(['announce',...args]),setupMapCatalog:()=>calls.push(['catalog']),
        loadArchive:()=>calls.push(['archive']),loadWorld:id=>calls.push(['world',id])}};
      (async()=>{{{script}}})().catch(error=>{{console.error(error);process.exit(1);}});
    """)
    result = subprocess.run([NODE, "-e", source], capture_output=True,
                            text=True, timeout=60)
    if result.returncode:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_init_is_idempotent_and_dispose_removes_all_listeners():
    result = _run("""
      const controller=exportsModule.create(base);controller.init();controller.init();
      const owned=[document,...ids.map(id=>nodes.get(id))];
      const before=owned.reduce((n,node)=>n+[...node.listeners.values()].reduce((s,set)=>s+set.size,0),0);
      const importButton=nodes.get('btn-import-project');
      importButton.disabled=true;importButton.textContent='Importing project…';
      controller.dispose();controller.dispose();
      const after=owned.reduce((n,node)=>n+[...node.listeners.values()].reduce((s,set)=>s+set.size,0),0);
      process.stdout.write(JSON.stringify({before,after,calls,initialized:controller.isInitialized(),
        importDisabled:importButton.disabled,importLabel:importButton.textContent}));
    """)
    assert result == {
        "before": 20, "after": 0, "calls": [["catalog"]],
        "initialized": False, "importDisabled": False,
        "importLabel": "Import project backup",
    }


@pytest.mark.skipif(not NODE, reason="node is required")
def test_backup_waits_for_document_save_and_keeps_original_requested_world():
    result = _run("""
      let release;const pending=new Promise(resolve=>release=resolve);
      const controller=exportsModule.create({...base,flushDocuments:()=>pending});
      const exporting=controller.exportProjectBackup();
      const before=calls.length;state.activeWorldId='world-b';release(true);await exporting;
      process.stdout.write(JSON.stringify({before,calls}));
    """)
    assert result == {'before': 0, 'calls': [
        ['open', '/api/worlds/world-a/export/project_backup', '_self']]}


@pytest.mark.skipif(not NODE, reason="node is required")
def test_backup_failure_preserves_edits_and_does_not_start_download():
    result = _run("""
      const controller=exportsModule.create({...base,flushDocuments:async()=>false});
      await controller.exportProjectBackup();process.stdout.write(JSON.stringify(calls));
    """)
    assert result[0][:3] == ['announce', 'unavailable', 'Map changes could not be saved']
    assert all(row[0] != 'open' for row in result)


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_mercator_rejects_unsupported_layers_and_opens_supported_source():
    result = _run("""
      const controller=exportsModule.create(base);const event={preventDefault(){}};
      state.activeLayer='settlement';controller.exportMercator(event);
      state.activeLayer='style_atlas';controller.exportMercator(event);
      process.stdout.write(JSON.stringify(calls));
    """)
    assert result[0][0:3] == [
        "announce", "unavailable", "This map cannot be exported to Mercator"]
    assert result[1] == [
        "open", "/api/worlds/world-a/export/mercator?source=style_atlas",
        "_blank"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_named_projection_exports_keep_the_selected_supported_map():
    result = _run("""
      const controller=exportsModule.create(base);controller.init();
      const event={preventDefault(){}};
      for (const id of ['btn-dl-equal-earth','btn-dl-mollweide','btn-dl-robinson','btn-dl-gott']) {
        [...nodes.get(id).listeners.get('click')][0](event);
      }
      process.stdout.write(JSON.stringify(calls.filter(row=>row[0]==='open')));
    """)
    assert result == [
        ["open", "/api/worlds/world-a/export/projection?projection=equal-earth&source=relief", "_blank"],
        ["open", "/api/worlds/world-a/export/projection?projection=mollweide&source=relief", "_blank"],
        ["open", "/api/worlds/world-a/export/projection?projection=robinson&source=relief", "_blank"],
        ["open", "/api/worlds/world-a/export/projection?projection=gott&source=relief", "_blank"],
    ]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_project_import_preserves_existing_world_until_archive_refresh_succeeds():
    result = _run("""
      const input=nodes.get('project-backup-file');input.files=[{name:'world.atlas'}];
      const controller=exportsModule.create(base);controller.init();
      await controller.importProjectBackup();
      process.stdout.write(JSON.stringify({calls,value:input.value,
        disabled:nodes.get('btn-import-project').disabled,
        label:nodes.get('btn-import-project').textContent}));
    """)
    assert result["calls"] == [["catalog"], ["archive"], ["world", "imported"]]
    assert result["value"] == ""
    assert result["disabled"] is False
    assert result["label"] == "Import project backup"


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_current_map_provenance_exports_class_scale_sources_and_limitations():
    result = _run("""
      state.mapDetailActiveUrl='/scaled-map?view=relief&scale=2';
      state.mapCatalog=[{id:'relief',title:'Physical relief',
        description:'Saved elevation',url:'/file/01_relief.png',contract:{
          evidence:{primary_class:'simulated_field',primary_label:'Simulated field',
            known_limitations:['Grid scale'],scale:{statement:'8×4 · 10 km/cell'}},
          source:{fields:[{id:'elevation',unit:'m'}]},
          resolution:{simulation:{width:8,height:4}},
          visual_encoding:{palette:{id:'relief'}},
          export:{provenance_sidecar:true}}}];
      const controller=exportsModule.create(base);
      controller.downloadMapProvenance({preventDefault(){}});
      const payload=JSON.parse(await lastBlob.text());
      process.stdout.write(JSON.stringify({payload,
        filename:created[0].download,clicked:created[0].clicked,calls}));
    """)
    assert result["payload"]["kind"] == "atlas-map-provenance"
    assert result["payload"]["map"]["active_url"].endswith("scale=2")
    assert result["payload"]["evidence"]["primary_class"] == "simulated_field"
    assert result["payload"]["source"]["fields"][0] == {
        "id": "elevation", "unit": "m"}
    assert result["filename"] == "world-a_relief_provenance.json"
    assert result["clicked"] is True
    assert result["calls"][-1][0:3] == [
        "announce", "completed", "Map provenance downloaded"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_scenario_provenance_includes_selected_delta_metrics_and_nonmutation():
    result = _run("""
      state.activeLayer='sea_level_scenario';
      state.dynamicMapFilters={'world-a:sea_level_scenario':{
        parameters:{sea_level_delta:'100'}}};
      state.mapCatalog=[{id:'sea_level_scenario',title:'Sea-level scenario',
        description:'Preview only',url:'/dynamic-map',dynamic:{
          scenario_contract:{canonical_world_changed:false,revisions_changed:false,
            downstream_systems_resimulated:false},
          parameters:[{key:'sea_level_delta',default:'0',options:[
            {key:'0',label:'Canonical (0 m)',metrics:[]},
            {key:'100',label:'100 m higher',metrics:[
              {label:'Submerged',value:1234,unit:'km²'}]}]}]},contract:{
          evidence:{primary_class:'scenario',known_limitations:['Preview only'],
            scale:{statement:'4×2 simulation'}},source:{fields:[]},resolution:{},
          visual_encoding:{},export:{provenance_sidecar:true}}}];
      const controller=exportsModule.create(base);
      controller.downloadMapProvenance({preventDefault(){}});
      const payload=JSON.parse(await lastBlob.text());
      process.stdout.write(JSON.stringify(payload.scenario));
    """)
    assert result["canonical_world_changed"] is False
    assert result["revisions_changed"] is False
    assert result["downstream_systems_resimulated"] is False
    assert result["selected_parameters"]["sea_level_delta"] == {
        "value": "100", "label": "100 m higher",
        "metrics": [{"label": "Submerged", "value": 1234, "unit": "km²"}],
    }


def test_module_loads_before_app_and_keeps_the_setup_shim_and_literal_routes():
    index = (WEB / "index.html").read_text(encoding="utf-8")
    app = (WEB / "app.js").read_text(encoding="utf-8")
    source = (WEB / "map-exports.js").read_text(encoding="utf-8")
    assert index.index('src="map-exports.js"') < index.index('src="app.js"')
    assert "const mapExportsDomain = window.AtlasMapExports.create({" in app
    assert "return mapExportsDomain.init();" in app[
        app.index("function setupLayerSwitcher"):][:120]
    for route in (
        "/export/mercator", "/file/tectonic_provenance.json",
        "/file/orbital_forcing.json", "/health", "/export/svg",
        "/export/geojson", "/export/vector_zip", "/export/scientific_zip",
        "/export/project_backup", "/api/project-backup/import",
    ):
        assert route in source
    assert "atlas-map-provenance" in source
    assert "btn-download-map-provenance" in index
    assert "removeEventListener?.(" in source
    assert 'aria-controls="export-dropdown-menu"' in index


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_terrain_export_controls_use_the_active_world_and_require_one():
    result = _run("""
      const controller=exportsModule.create(base);controller.init();
      const event={preventDefault(){}};
      for (const id of ['btn-dl-geojson','btn-dl-stl','btn-dl-obj']) {
        [...nodes.get(id).listeners.get('click')][0](event);
      }
      state.activeWorldId=null;
      for (const id of ['btn-dl-stl','btn-dl-obj']) {
        [...nodes.get(id).listeners.get('click')][0](event);
      }
      process.stdout.write(JSON.stringify(calls.filter(row=>row[0]==='open')));
    """)
    assert result == [
        ["open", "/api/worlds/world-a/export/geojson", "_blank"],
        ["open", "/api/worlds/world-a/export/stl", "_blank"],
        ["open", "/api/worlds/world-a/export/obj", "_blank"],
    ]
