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
        'btn-dl-tectonics','btn-dl-orbit','btn-dl-health','btn-dl-svg',
        'btn-dl-geojson','btn-dl-vector-zip','btn-dl-scientific-zip',
        'btn-dl-project-backup','btn-import-project','project-backup-file'];
      const nodes=new Map(ids.map(id=>[id,control(id)]));
      const document=control('document');document.getElementById=id=>nodes.get(id)||null;
      document.createElement=()=>control('download');
      const state={{activeWorldId:'world-a',activeLayer:'relief'}};
      const calls=[],base={{document,state,fetch:async()=>({{ok:true,blob:async()=>({{}}),json:async()=>({{world_id:'imported'}})}}),
        openExternal:(...args)=>calls.push(['open',...args]),URL:{{createObjectURL:()=> 'blob:x',revokeObjectURL:url=>calls.push(['revoke',url])}},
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
def test_init_is_idempotent_and_dispose_removes_all_thirteen_listeners():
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
        "before": 13, "after": 0, "calls": [["catalog"]],
        "initialized": False, "importDisabled": False,
        "importLabel": "Import project backup",
    }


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
    assert "removeEventListener?.(" in source
    assert 'aria-controls="export-dropdown-menu"' in index
