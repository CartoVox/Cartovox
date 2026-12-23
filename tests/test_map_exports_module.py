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
        return {{id,listeners,classes,attributes,files:[],value:'',disabled:false,textContent:'',dataset:{{}},
          classList:{{add:n=>classes.add(n),remove:n=>classes.delete(n),contains:n=>classes.has(n),toggle:n=>classes.has(n)?classes.delete(n):classes.add(n)}},
          setAttribute(name,value){{attributes.set(name,String(value));}},
          getAttribute(name){{return attributes.get(name)??null;}},
          addEventListener(name,handler){{if(!listeners.has(name))listeners.set(name,new Set());listeners.get(name).add(handler);}},
          removeEventListener(name,handler){{listeners.get(name)?.delete(handler);}},
          click(){{this.clicked=true;}}}};}}
      const ids=['btn-export-dropdown','export-dropdown-menu','btn-dl-mercator',
        'btn-dl-stretched',
        'btn-dl-equal-earth','btn-dl-mollweide','btn-dl-robinson','btn-dl-gott',
        'btn-dl-tectonics','btn-dl-orbit','btn-dl-health','btn-dl-svg',
        'btn-download-map-provenance','hexcrawl-modal','hexcrawl-size','hexcrawl-region',
        'hexcrawl-format','hexcrawl-vtt-map','hexcrawl-vtt-source','hexcrawl-plan',
        'hexcrawl-pixels','hexcrawl-illustrated','btn-hexcrawl-export',
        'btn-dl-geojson','btn-dl-geojson-rivers','btn-dl-geojson-outline','btn-dl-kml','btn-dl-gpkg','btn-dl-stl','btn-dl-obj','btn-dl-glb','btn-dl-atlas-pdf-quick','btn-dl-atlas-pdf',
        'atlas-pdf-modal','atlas-pdf-page','atlas-pdf-labels','atlas-pdf-edges','atlas-pdf-plan-title',
        'atlas-pdf-plan-summary','atlas-pdf-plan-sheets','atlas-pdf-plan-size',
        'atlas-pdf-plan-density','atlas-pdf-limitations','atlas-pdf-status',
        'btn-atlas-pdf-export','btn-atlas-pdf-close','btn-atlas-pdf-cancel',
        'btn-dl-print-stl','print-stl-modal','print-stl-width','print-stl-relief','print-stl-base',
        'print-stl-sea','print-stl-detail','print-stl-plan','btn-print-stl-export','btn-print-stl-close',
        'btn-print-stl-cancel','print-stl-shape','print-stl-format','print-stl-flat-fields',
        'print-stl-globe-fields','print-stl-diameter','print-stl-exaggeration','print-stl-body',
        'print-stl-wall','print-stl-stand','print-stl-drain','print-stl-split',
        'btn-dl-vector-zip','btn-dl-scientific-zip','btn-dl-terrain-kit',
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
      const controller=exportsModule.create(base);controller.init();
      const owned=[document,...ids.map(id=>nodes.get(id))];
      const first=owned.reduce((n,node)=>n+[...node.listeners.values()].reduce((s,set)=>s+set.size,0),0);
      controller.init();
      const before=owned.reduce((n,node)=>n+[...node.listeners.values()].reduce((s,set)=>s+set.size,0),0);
      const importButton=nodes.get('btn-import-project');
      importButton.disabled=true;importButton.textContent='Importing project…';
      controller.dispose();controller.dispose();
      const after=owned.reduce((n,node)=>n+[...node.listeners.values()].reduce((s,set)=>s+set.size,0),0);
      process.stdout.write(JSON.stringify({first,before,after,calls,initialized:controller.isInitialized(),
        importDisabled:importButton.disabled,importLabel:importButton.textContent}));
    """)
    assert result.pop('first') == result.pop('before') > 0
    assert result == {
        "after": 0, "calls": [["catalog"]],
        "initialized": False, "importDisabled": False,
        "importLabel": "Import project backup",
    }


@pytest.mark.skipif(not NODE, reason="node is required")
@pytest.mark.parametrize('change', ['none', 'world', 'revision', 'generating'])
@pytest.mark.parametrize('preserve', [False, True])
def test_preservation_confirmation_stays_bound_to_its_world_and_revision(change, preserve):
    result = _run("""
      const id=PRESERVE?'btn-keep-current-world':'btn-keep-current-terrain';
      nodes.set(id,control(id));state.activeWorldData={active_revision:'r1'};
      const writes=[];
      const controller=exportsModule.create({...base,requestConfirmation:async()=>{
        if(CHANGE==='world')state.activeWorldId='other';
        if(CHANGE==='revision')state.activeWorldData.active_revision='r2';
        if(CHANGE==='generating')state.isGenerating=true;
        return true;
      },fetch:async(url,options)=>{writes.push({url,body:JSON.parse(options.body)});
        return {ok:true,json:async()=>({})};}});
      controller.init();await [...nodes.get(id).listeners.get('click')][0]({preventDefault(){}});
      controller.dispose();process.stdout.write(JSON.stringify(writes));
    """.replace('PRESERVE', json.dumps(preserve)).replace('CHANGE', json.dumps(change)))
    assert result == ([{'url': '/api/worlds/world-a/terrain-foundation', 'body': {
        'action': 'keep', 'active_revision': 'r1', 'preserve_world': preserve,
    }}] if change == 'none' else [])


@pytest.mark.skipif(not NODE, reason="node is required")
def test_application_owned_project_import_does_not_install_duplicate_library_listeners():
    # app-startup.js owns the Library import control; this module only
    # provides importProjectBackup for it to call.
    result = _run("""
      const controller=exportsModule.create(base);
      controller.init();
      process.stdout.write(JSON.stringify({
        chooser:nodes.get('btn-import-project').listeners.get('click')?.size||0,
        upload:nodes.get('project-backup-file').listeners.get('change')?.size||0,
        directImport:typeof controller.importProjectBackup
      }));
    """)
    assert result == {'chooser': 0, 'upload': 0, 'directImport': 'function'}


@pytest.mark.skipif(not NODE, reason="node is required")
def test_project_import_busy_and_reset_follow_the_current_interface_language():
    result = _run("""
      globalThis.AtlasInterfaceLanguage={t:key=>'translated:'+key};
      let during='';
      nodes.get('project-backup-file').files=[{name:'kept.cartovox'}];
      const controller=exportsModule.create({...base,fetch:async()=>{
        during=nodes.get('btn-import-project').textContent;
        return {ok:true,json:async()=>({world_id:'imported'})};
      }});
      controller.init();await controller.importProjectBackup();
      process.stdout.write(JSON.stringify({during,after:nodes.get('btn-import-project').textContent}));
    """)
    assert result == {'during': 'translated:Importing project…',
                      'after': 'translated:Import project backup'}


@pytest.mark.skipif(not NODE, reason="node is required")
def test_foundry_export_control_has_one_owned_listener_and_requires_a_world():
    result = _run("""
      const button=control('btn-dl-foundry-module');nodes.set(button.id,button);
      const fetching=[];const controller=exportsModule.create({...base,
        fetch:async url=>{fetching.push(url);return base.fetch(url);}});controller.init();controller.init();
      const listener=[...button.listeners.get('click')][0];
      await listener({preventDefault(){}});
      state.activeWorldId=null;await listener({preventDefault(){}});
      const count=button.listeners.get('click').size;controller.dispose();
      process.stdout.write(JSON.stringify({fetching,count,after:button.listeners.get('click').size,
        downloaded:created[0].download,clicked:created[0].clicked}));
    """)
    assert result == {'fetching': ['/api/worlds/world-a/export/foundry-module'],
                      'count': 1, 'after': 0, 'downloaded': 'world-a_foundry_module.zip', 'clicked': True}


@pytest.mark.skipif(not NODE, reason="node is required")
def test_a_fetched_export_keeps_the_name_the_server_gave_it():
    """The Foundry module fetched here is named as the server names it (the
    world's export stem), as the same file opened from its address is."""
    result = _run("""
      const button=control('btn-dl-foundry-module');nodes.set(button.id,button);
      const disposition='attachment; filename="Ashen Reach_foundry_module.zip"; '
        +"filename*=UTF-8''Ashen%20Reach%C3%A9_foundry_module.zip";
      const controller=exportsModule.create({...base,fetch:async()=>({ok:true,
        headers:{get:name=>name==='Content-Disposition'?disposition:null},blob:async()=>({})})});
      controller.init();
      await [...button.listeners.get('click')][0]({preventDefault(){}});
      controller.dispose();
      process.stdout.write(JSON.stringify({download:created[0].download}));
    """)
    assert result == {"download": "Ashen Reaché_foundry_module.zip"}


@pytest.mark.skipif(not NODE, reason="node is required")
def test_foundry_export_waits_for_saved_map_and_captures_requested_world():
    result = _run("""
      const button=control('btn-dl-foundry-module');nodes.set(button.id,button);
      let release;const pending=new Promise(resolve=>release=resolve);
      const fetching=[];const controller=exportsModule.create({...base,flushDocuments:()=>pending,
        fetch:async url=>{fetching.push(url);return base.fetch(url);}});controller.init();
      const listener=[...button.listeners.get('click')][0];
      const downloading=listener({preventDefault(){}});const before=calls.length;
      state.activeWorldId='world-b';release(true);await downloading;
      controller.dispose();
      process.stdout.write(JSON.stringify({before,fetching,download:created[0].download}));
    """)
    assert result == {'before': 1, 'fetching': ['/api/worlds/world-a/export/foundry-module'],
                      'download': 'world-a_foundry_module.zip'}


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
        ['open', '/api/worlds/world-a/export/project_backup?include_cache=1', '_self']]}


@pytest.mark.skipif(not NODE, reason="node is required")
def test_backup_failure_preserves_edits_and_does_not_start_download():
    result = _run("""
      const controller=exportsModule.create({...base,flushDocuments:async()=>false});
      await controller.exportProjectBackup();process.stdout.write(JSON.stringify(calls));
    """)
    assert result[0][:3] == ['announce', 'unavailable', 'Map changes could not be saved']
    assert all(row[0] != 'open' for row in result)


@pytest.mark.skipif(not NODE, reason='node is required')
def test_vtt_download_waits_for_save_and_keeps_its_requested_world():
    result = _run("""
      nodes.get('hexcrawl-format').value='foundry';nodes.get('hexcrawl-vtt-map').value='hex';
      nodes.get('hexcrawl-region').value='world';nodes.get('hexcrawl-size').value='1500';
      nodes.get('hexcrawl-pixels').value='2048';
      let release;const pending=new Promise(resolve=>release=resolve);
      const urls=[];
      const controller=exportsModule.create({...base,setTimeout:()=>null,flushDocuments:()=>pending,
        fetch:async url=>{urls.push(url);return {ok:true,blob:async()=>({})};}});
      controller.showHexSetup();const operation=controller.startHexDownload();
      const before=urls.length;state.activeWorldId='world-b';release(true);await operation;
      process.stdout.write(JSON.stringify({before,urls,filename:created[0].download}));
    """)
    assert result['before'] == 0
    assert result['urls'][0].startswith('/api/worlds/world-a/export/vtt-map?')
    assert result['filename'] == 'world-a_foundry_map.zip'


@pytest.mark.skipif(not NODE, reason='node is required')
def test_vtt_failure_leaves_the_setup_open_and_reports_the_backend_reason():
    result = _run("""
      nodes.get('hexcrawl-format').value='foundry';nodes.get('hexcrawl-vtt-map').value='hex';
      nodes.get('hexcrawl-region').value='world';nodes.get('hexcrawl-size').value='1500';
      nodes.get('hexcrawl-pixels').value='2048';
      const controller=exportsModule.create({...base,setTimeout:()=>null,
        fetch:async()=>({ok:false,json:async()=>({error:'The saved refinement is stale'})})});
      controller.showHexSetup();const result=await controller.startHexDownload();
      process.stdout.write(JSON.stringify({result,open:!nodes.get('hexcrawl-modal').classes.has('hidden'),
        text:nodes.get('hexcrawl-plan').textContent,created:created.length}));
    """)
    assert result == dict(result=False, open=True, text='The saved refinement is stale', created=0)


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
def test_the_stretched_sheet_is_offered_and_the_projection_on_screen_is_marked():
    """A tester in the Stretched projection found every projection to save
    in "and not the current projection"."""
    result = _run("""
      const chips=['equirectangular','equal-earth','web-mercator'].map(projection=>{
        const chip=control('chip-'+projection);chip.dataset.projection=projection;
        chip.classList.toggle=(name,on)=>on?chip.classes.add(name):chip.classes.delete(name);
        chip.removeAttribute=name=>chip.attributes.delete(name);return chip;});
      document.querySelectorAll=selector=>selector.includes('[data-projection]')?chips:[];
      state.mapPresentation={projection:'equirectangular'};
      const controller=exportsModule.create(base);controller.init();
      [...nodes.get('btn-dl-stretched').listeners.get('click')][0]({preventDefault(){}});
      controller.markCurrentProjection();
      const marked=chips.map(chip=>[chip.dataset.projection,chip.attributes.get('aria-current')||null,
        chip.classes.has('is-current')]);
      state.mapPresentation={projection:'mercator'};controller.markCurrentProjection();
      const mercator=chips.filter(chip=>chip.attributes.get('aria-current')).length;
      process.stdout.write(JSON.stringify({opened:calls.filter(row=>row[0]==='open'),marked,mercator}));
    """)
    assert result["opened"] == [[
        "open", "/api/worlds/world-a/export/projection?projection=equirectangular&source=relief", "_blank"]]
    assert result["marked"] == [["equirectangular", "true", True],
                                ["equal-earth", None, False], ["web-mercator", None, False]]
    # The Mercator on screen is the 3:2 sheet; the square export is not it.
    assert result["mercator"] == 0


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_under_the_ice_is_offered_only_on_a_world_with_ice_sheets():
    """The bed under the ice is the heightmap itself where there is none."""
    result = _run("""
      const chip=control('btn-dl-heightmap-bed');nodes.set(chip.id,chip);chip.classes.clear();
      chip.classList.toggle=(name,on)=>on?chip.classes.add(name):chip.classes.delete(name);
      document.querySelectorAll=()=>[];
      const controller=exportsModule.create(base);controller.init();
      const button=nodes.get('btn-export-dropdown'),menu=nodes.get('export-dropdown-menu');
      const open=()=>{menu.classes.add('hidden');[...button.listeners.get('click')][0]({stopPropagation(){},detail:1});
        return !chip.classes.has('hidden');};
      const shown={};
      state.activeWorldData={summary:{planet:{ice_sheet_area_km2:0}}};shown.none=open();
      state.activeWorldData={summary:{planet:{ice_sheet_area_km2:1250000}}};shown.ice=open();
      state.activeWorldData={summary:{}};shown.unknown=open();
      controller.dispose();
      process.stdout.write(JSON.stringify(shown));
    """)
    assert result == {"none": False, "ice": True, "unknown": False}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_chip_on_screen_saves_the_map_as_shown():
    """The owner (16 October 2026) removed Save this view: "we have multiple
    options to save already". The chip marked "on screen" now saves the map
    as it is on screen -- its turn, its grid, and the 3:2 Mercator, which no
    other chip makes -- and says so; the other chips draw their own sheet."""
    result = _run("""
      const chip=(id,projection,label,tip)=>{const value=control(id);value.dataset.projection=projection;value.classes.clear();
        value.classList.toggle=(name,on)=>(on??!value.classes.has(name))?value.classes.add(name):value.classes.delete(name);
        value.removeAttribute=name=>value.attributes.delete(name);
        value.attributes.set('aria-label',label);if(tip)value.attributes.set('data-tip',tip);
        nodes.set(id,value);return value;};
      const chips=[chip('btn-dl-stretched','equirectangular','Current map as a Stretched PNG'),
        chip('btn-dl-robinson','robinson','Current map as a Robinson PNG'),
        chip('btn-dl-mercator-shown','mercator','Current map as shown: Mercator'),
        chip('btn-dl-mercator','web-mercator','Current map as a Web Mercator PNG','The square sheet')];
      chips[2].classes.add('hidden');
      nodes.set('btn-dl-greyscale',control('btn-dl-greyscale'));
      document.querySelectorAll=selector=>selector.includes('[data-projection]')?chips:[];
      let described={projection:'equirectangular',label:'Current map as shown: Stretched, turned 90° E'};
      const saved=[];
      const viewPicture={describe:()=>described,save:async options=>{saved.push(options);
        return {name:'Runwaldestad - Biomes - Stretched - turned 90° E.png'};}};
      state.mapPresentation={projection:'equirectangular'};
      const controller=exportsModule.create({...base,viewPicture});controller.init();
      const click=async id=>[...nodes.get(id).listeners.get('click')][0]({preventDefault(){}});
      const read=()=>chips.map(value=>[value.id,value.attributes.get('aria-current')||null,
        value.attributes.get('aria-label'),value.attributes.get('data-tip')||null,value.classes.has('hidden')]);
      controller.markCurrentProjection();
      const stretched=read();
      await click('btn-dl-stretched');
      nodes.get('btn-dl-greyscale').attributes.set('aria-checked','true');
      await click('btn-dl-stretched');
      nodes.get('btn-dl-greyscale').attributes.set('aria-checked','false');
      // Another chip draws its own sheet in its projection.
      await click('btn-dl-robinson');
      described={projection:'mercator',label:'Current map as shown: Mercator'};
      state.mapPresentation={projection:'mercator'};
      controller.markCurrentProjection();
      const mercator=read();
      await click('btn-dl-mercator-shown');
      await click('btn-dl-mercator');
      // A map that is not a whole-world sheet saves as the chips always did.
      described=null;state.mapPresentation={projection:'equirectangular'};
      controller.markCurrentProjection();
      const plain=read();
      await click('btn-dl-stretched');
      process.stdout.write(JSON.stringify({stretched,mercator,plain,saved,
        opened:calls.filter(row=>row[0]==='open').map(row=>row[1]),
        announced:calls.filter(row=>row[0]==='announce').map(row=>[row[1],row[2]])}));
    """)
    on_screen_tip = "Save the map exactly as it is shown on screen."
    assert result["stretched"] == [
        ["btn-dl-stretched", "true", "Current map as shown: Stretched, turned 90° E",
         on_screen_tip, False],
        ["btn-dl-robinson", None, "Current map as a Robinson PNG", None, False],
        ["btn-dl-mercator-shown", None, "Current map as shown: Mercator", None, True],
        ["btn-dl-mercator", None, "Current map as a Web Mercator PNG", "The square sheet", False]]
    # Mercator on screen: its own chip, beside the square Web Mercator.
    assert result["mercator"] == [
        ["btn-dl-stretched", None, "Current map as a Stretched PNG", None, False],
        ["btn-dl-robinson", None, "Current map as a Robinson PNG", None, False],
        ["btn-dl-mercator-shown", "true", "Current map as shown: Mercator",
         on_screen_tip, False],
        ["btn-dl-mercator", None, "Current map as a Web Mercator PNG", "The square sheet", False]]
    assert result["plain"][0] == ["btn-dl-stretched", "true", "Current map as a Stretched PNG", None, False]
    assert result["plain"][2][4] is True
    assert result["saved"] == [{"grey": False}, {"grey": True}, {"grey": False}]
    assert result["opened"] == [
        "/api/worlds/world-a/export/projection?projection=robinson&source=relief",
        "/api/worlds/world-a/export/mercator?source=relief",
        "/api/worlds/world-a/export/projection?projection=equirectangular&source=relief"]
    assert result["announced"] == [
        ["completed", "Saved Runwaldestad - Biomes - Stretched - turned 90° E.png"]] * 3


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_turned_atlas_chip_saves_the_displayed_projection():
    result = _run("""
      const projection = require('./web/map-projection.js');
      const chip = control('btn-dl-orthographic');
      chip.dataset.projection = 'orthographic';
      nodes.set(chip.id, chip);
      document.querySelectorAll = () => [];
      const saved = [];
      const viewPicture = {
        describe: () => ({ projection: 'orthographic-meridian-p02375', label: 'Orthographic' }),
        save: async options => { saved.push(options); return { name: 'Orthographic.png' }; },
      };
      const controller = exportsModule.create({...base, projection, viewPicture});
      controller.init();
      await [...chip.listeners.get('click')][0]({preventDefault(){}});
      process.stdout.write(JSON.stringify({saved, opened: calls.filter(row => row[0] === 'open')}));
    """)
    assert result == {"saved": [{"grey": False}], "opened": []}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_vector_map_starts_from_the_views_rivers_and_grid():
    result = _run("""
      const boxes={rivers:{checked:true},graticule:{checked:true}};
      document.querySelector=selector=>{const match=/value="([^"]+)"/.exec(selector);
        return match?boxes[match[1]]||null:null;};
      nodes.set('vector-map-modal',control('vector-map-modal'));
      let grid=null;
      const controller=exportsModule.create({...base,extras:()=>({gridDrawing:()=>grid})});
      state.mapPresentation={rivers:false};
      controller.showVectorSetup();
      const first={...Object.fromEntries(Object.entries(boxes).map(([k,v])=>[k,v.checked]))};
      // The author's own tick stands while the view is unchanged.
      boxes.rivers.checked=true;controller.showVectorSetup();
      const kept=boxes.rivers.checked;
      grid={lines:'M 0 0',label:'10° grid'};state.mapPresentation={rivers:true};
      controller.showVectorSetup();
      process.stdout.write(JSON.stringify({first,kept,after:{rivers:boxes.rivers.checked,
        graticule:boxes.graticule.checked}}));
    """)
    assert result["first"] == {"rivers": False, "graticule": False}
    assert result["kept"] is True
    assert result["after"] == {"rivers": True, "graticule": True}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_pdf_setup_uses_the_plan_then_downloads_the_reviewed_options():
    result = _run("""
      const requests=[];
      const plan={page:'a3',page_mm:[297,420],labelled:false,plates:4,pages:7,
        world:'Hanahara',counts:{world:1,continent:1,region:2},estimated_bytes:2500000,
        density:{minimum_dpi:240,maximum_dpi:600,ceiling_dpi:600,reduced_plates:1},
        limitations:['Saved pixels up to 600 DPI.','sRGB; no bleed or crop marks.'],ready:true};
      const blob={size:2400000};
      const fetch=async url=>{requests.push(url);return {ok:true,
        json:async()=>plan,blob:async()=>blob};};
      const controller=exportsModule.create({...base,fetch});controller.init();
      nodes.get('atlas-pdf-page').value='a3';
      nodes.get('atlas-pdf-labels').value='unlabelled';
      await controller.exportPdfAtlas({preventDefault(){}});
      const planned={
        modal:nodes.get('atlas-pdf-modal').classes.has('hidden'),
        title:nodes.get('atlas-pdf-plan-title').textContent,
        summary:nodes.get('atlas-pdf-plan-summary').textContent,
        sheets:nodes.get('atlas-pdf-plan-sheets').textContent,
        density:nodes.get('atlas-pdf-plan-density').textContent,
        limits:nodes.get('atlas-pdf-limitations').textContent,
        disabled:nodes.get('btn-atlas-pdf-export').disabled};
      await controller.startConfiguredPdf({preventDefault(){}});
      process.stdout.write(JSON.stringify({requests,planned,
        download:created.at(-1).download,clicked:created.at(-1).clicked,
        status:nodes.get('atlas-pdf-status').textContent,
        interaction:nodes.get('atlas-pdf-modal').dataset.interactionState,
        calls}));
    """)
    assert result["requests"] == [
        "/api/worlds/world-a/export/atlas_pdf/plan?page=a3&labels=unlabelled&edges=margins&colour=srgb",
        "/api/worlds/world-a/export/atlas_pdf?page=a3&labels=unlabelled&edges=margins&colour=srgb",
    ]
    assert result["planned"]["modal"] is False
    assert "Hanahara · A3" in result["planned"]["title"]
    assert "7 pages" in result["planned"]["summary"]
    assert result["planned"]["sheets"] == \
        "1 world · 1 continent · 2 regional · without labels"
    assert "Lowest plate 240 DPI" in result["planned"]["density"]
    assert "no bleed" in result["planned"]["limits"]
    assert result["planned"]["disabled"] is False
    assert result["download"] == "world-a_atlas_a3-unlabelled.pdf"
    assert result["clicked"] is True
    assert "Downloaded world-a_atlas_a3-unlabelled.pdf" in result["status"]
    assert result["interaction"] == "completed"
    assert result["calls"][-1][:3] == [
        "announce", "completed", "Atlas PDF downloaded"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_quick_pdf_is_one_click_but_still_shows_plan_and_progress():
    result = _run("""
      const requests=[];const blob={size:1024};
      const fetch=async url=>{requests.push(url);return {ok:true,
        json:async()=>({page:'a4',page_mm:[210,297],labelled:true,plates:1,pages:4,
          world:'Hanahara',counts:{world:1,continent:0,region:0},estimated_bytes:1024,
          density:{minimum_dpi:300,maximum_dpi:300,ceiling_dpi:600,reduced_plates:0},
          limitations:[],ready:true}),blob:async()=>blob};};
      const controller=exportsModule.create({...base,fetch});controller.init();
      const value=await controller.exportPdfAtlasQuick({preventDefault(){}});
      process.stdout.write(JSON.stringify({value,requests,
        download:created.at(-1).download,
        modal:nodes.get('atlas-pdf-modal').classes.has('hidden')}));
    """)
    assert result == {
        "value": True,
        "requests": [
            "/api/worlds/world-a/export/atlas_pdf/plan?page=a4&labels=named&edges=margins&colour=srgb",
            "/api/worlds/world-a/export/atlas_pdf?page=a4&labels=named&edges=margins&colour=srgb",
        ],
        "download": "world-a_atlas_a4.pdf",
        "modal": False,
    }


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_print_shop_binding_asks_for_bleed_and_names_its_file():
    result = _run("""
      const requests=[];const blob={size:4096};
      const fetch=async url=>{requests.push(url);return {ok:true,
        json:async()=>({page:'a4',page_mm:[210,297],edges:'bleed',bleed_mm:3,
          labelled:true,plates:1,pages:4,world:'Hanahara',
          counts:{world:1,continent:0,region:0},estimated_bytes:4096,
          density:{minimum_dpi:300,maximum_dpi:300,ceiling_dpi:600,reduced_plates:0},
          limitations:['Every page is trimmed with 3 mm of parchment bleed and crop marks.'],
          ready:true}),blob:async()=>blob};};
      const controller=exportsModule.create({...base,fetch});controller.init();
      nodes.get('atlas-pdf-edges').value='bleed';
      await controller.exportPdfAtlas({preventDefault(){}});
      const title=nodes.get('atlas-pdf-plan-title').textContent;
      await controller.startConfiguredPdf({preventDefault(){}});
      process.stdout.write(JSON.stringify({requests,title,
        download:created.at(-1).download,
        progress:calls.find(call=>call[0]==='announce'&&call[1]==='progress')}));
    """)
    assert result["requests"] == [
        "/api/worlds/world-a/export/atlas_pdf/plan?page=a4&labels=named&edges=bleed&colour=srgb",
        "/api/worlds/world-a/export/atlas_pdf?page=a4&labels=named&edges=bleed&colour=srgb",
    ]
    assert "210 × 297 mm trim, 3 mm bleed and crop marks" in result["title"]
    assert result["download"] == "world-a_atlas_a4-print.pdf"
    assert "full bleed and crop marks" in result["progress"][3]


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
      // Named by the world's export stem once its record is open, as the
      // server names its own downloads.
      state.activeWorldData={id:'world-a',export_stem:'ashen-reach'};
      controller.downloadMapProvenance({preventDefault(){}});
      process.stdout.write(JSON.stringify({payload,
        filename:created[0].download,named:created[1].download,clicked:created[0].clicked,calls}));
    """)
    assert result["payload"]["kind"] == "atlas-map-provenance"
    assert result["payload"]["map"]["active_url"].endswith("scale=2")
    assert result["payload"]["evidence"]["primary_class"] == "simulated_field"
    assert result["payload"]["source"]["fields"][0] == {
        "id": "elevation", "unit": "m"}
    assert result["filename"] == "world-a_relief_provenance.json"
    assert result["named"] == "ashen-reach_relief_provenance.json"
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


def test_export_composition_keeps_save_barrier_and_catalog_setup():
    from app_composition_probe import run_app_section
    result=run_app_section('world-maps', """
      const calls=[];let context;
      window.AtlasMapExports={create:config=>{context=config;return {init:()=>calls.push('init')};}};
      services.renderStudioDomain={flush:async()=>{calls.push('saved');return true;}};
      services.mapCatalogDomain={init:()=>calls.push('catalog')};
      services.mapExportsDomain=section.composeMapExportsDomain();
      const saved=await context.flushDocuments();context.setupMapCatalog();section.setupLayerSwitcher();
      return {calls,saved};
    """)
    assert result == {'calls':['saved','catalog','init'],'saved':True}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_terrain_export_controls_use_the_active_world_and_require_one():
    result = _run("""
      const controller=exportsModule.create(base);controller.init();
      const event={preventDefault(){}};
      for (const id of ['btn-dl-geojson','btn-dl-geojson-rivers','btn-dl-geojson-outline','btn-dl-kml','btn-dl-stl','btn-dl-obj','btn-dl-terrain-kit']) {
        [...nodes.get(id).listeners.get('click')][0](event);
      }
      state.activeWorldId=null;
      for (const id of ['btn-dl-kml','btn-dl-stl','btn-dl-obj','btn-dl-terrain-kit']) {
        [...nodes.get(id).listeners.get('click')][0](event);
      }
      process.stdout.write(JSON.stringify(calls.filter(row=>row[0]==='open')));
    """)
    assert result == [
        ["open", "/api/worlds/world-a/export/geojson", "_blank"],
        ["open", "/api/worlds/world-a/export/geojson?features=rivers", "_blank"],
        ["open", "/api/worlds/world-a/export/geojson?features=outline", "_blank"],
        ["open", "/api/worlds/world-a/export/kml", "_blank"],
        ["open", "/api/worlds/world-a/export/stl", "_blank"],
        ["open", "/api/worlds/world-a/export/obj", "_blank"],
        ["open", "/api/worlds/world-a/export/terrain-kit", "_blank"],
    ]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_print_setup_asks_the_route_for_the_solid_it_describes():
    result = _run("""
      state.activeWorldData={resolution:{width:720,height:360},planet_radius_km:6100,
        summary:{planet:{highest_point_m:7230,deepest_point_m:-11420}}};
      const controller=exportsModule.create(base);controller.init();
      const set=(id,value)=>{nodes.get(id).value=value;};
      set('print-stl-width','150');set('print-stl-relief','10');set('print-stl-base','2');
      set('print-stl-sea','floor');set('print-stl-detail','quarter');
      const event={preventDefault(){}};
      [...nodes.get('btn-dl-print-stl').listeners.get('click')][0](event);
      const shown=!nodes.get('print-stl-modal').classes.has('hidden');
      const plan=nodes.get('print-stl-plan').textContent;
      set('print-stl-width','9');
      [...nodes.get('print-stl-width').listeners.get('input')][0]();
      const refused=[nodes.get('print-stl-plan').textContent,nodes.get('btn-print-stl-export').disabled];
      set('print-stl-width','150');
      [...nodes.get('btn-print-stl-export').listeners.get('click')][0](event);
      process.stdout.write(JSON.stringify({shown,plan,refused,
        hidden:nodes.get('print-stl-modal').classes.has('hidden'),
        opened:calls.filter(row=>row[0]==='open')}));
    """)
    assert result["shown"] is True
    assert result["plan"].startswith("About 150 × 75 × 12 mm · 180 × 90 samples · ")
    assert "exaggerated about" in result["plan"]
    assert result["refused"] == ["Model width must be between 50 and 500 mm", True]
    assert result["hidden"] is True
    assert result["opened"] == [["open", "/api/worlds/world-a/export/stl?print=solid&width_mm=150"
                                 "&relief_mm=10&base_mm=2&sea=floor&detail=quarter", "_blank"]]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_print_setup_asks_for_a_globe_when_the_shape_is_a_globe():
    """The tester, 2026-09-27: "we need a globe option for 3d printing"."""
    result = _run("""
      state.activeWorldData={resolution:{width:720,height:360},planet_radius_km:6371,
        summary:{planet:{highest_point_m:8849,deepest_point_m:-11000}}};
      const controller=exportsModule.create(base);controller.init();
      const set=(id,value)=>{nodes.get(id).value=value;};
      set('print-stl-width','200');set('print-stl-relief','12');set('print-stl-base','3');
      set('print-stl-sea','flat');set('print-stl-detail','half');set('print-stl-format','stl');
      set('print-stl-shape','globe');set('print-stl-diameter','150');set('print-stl-exaggeration','20');
      set('print-stl-body','hollow');set('print-stl-wall','2.4');set('print-stl-stand','flat');
      set('print-stl-drain','0');set('print-stl-split','whole');
      const event={preventDefault(){}};
      [...nodes.get('btn-dl-print-stl').listeners.get('click')][0](event);
      const shown={flat:nodes.get('print-stl-flat-fields').classes.has('hidden'),
        globe:nodes.get('print-stl-globe-fields').classes.has('hidden')};
      const plan=nodes.get('print-stl-plan').textContent;
      set('print-stl-diameter','400');
      [...nodes.get('print-stl-diameter').listeners.get('input')][0]();
      const refused=[nodes.get('print-stl-plan').textContent,nodes.get('btn-print-stl-export').disabled];
      set('print-stl-diameter','150');set('print-stl-body','solid');set('print-stl-format','obj');
      [...nodes.get('print-stl-body').listeners.get('change')][0]();
      const solid={wall:nodes.get('print-stl-wall').disabled,label:nodes.get('btn-print-stl-export').textContent};
      [...nodes.get('btn-print-stl-export').listeners.get('click')][0](event);
      process.stdout.write(JSON.stringify({shown,plan,refused,solid,
        opened:calls.filter(row=>row[0]==='open')}));
    """)
    assert result["shown"] == {"flat": True, "globe": False}
    assert result["plan"] == ("A 150 mm globe, hollow with a 2.4 mm wall · about 94,000 triangles · 4.7 MB. "
                              "At 20× the highest peak (8,849 m) rises 2.1 mm from a smooth sea.")
    assert result["refused"] == ["Globe diameter must be between 50 and 300 mm", True]
    assert result["solid"] == {"wall": True, "label": "Download OBJ"}
    assert result["opened"] == [["open", "/api/worlds/world-a/export/obj?print=solid&shape=globe"
                                 "&diameter_mm=150&exaggeration=20&sea=flat&body=solid&wall_mm=2.4"
                                 "&stand=flat&drain=0&split=whole&detail=half", "_blank"]]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_map_drawn_on_request_exports_with_its_on_screen_choices():
    """The user, 2026-09-26: "make the species map use the selected species
    in exports too"."""
    result = _run("""
      const view={id:'species_ranges',dynamic:{mode:'variants'}};
      const controller=exportsModule.create({...base,URLSearchParams,
        currentMapView:()=>view,
        mapViewUrl:()=>'/api/worlds/world-a/dynamic-map?view=species_ranges&projection=robinson'
          +'&world_revision=r1&appearance=graphical&include=_none&variant=suitability&species=coffee&scale=3'});
      const event={preventDefault(){}};
      state.activeLayer='species_ranges';
      controller.exportMercator(event);
      controller.exportProjection(event,'robinson');
      process.stdout.write(JSON.stringify(calls.filter(row=>row[0]==='open').map(row=>row[1])));
    """)
    mercator, robinson = result
    for url in result:
        assert "source=species_ranges" in url and "species=coffee" in url
        assert "variant=suitability" in url and "include=_none" in url
        for viewing in ("world_revision", "appearance", "scale=", "view="):
            assert viewing not in url
    assert mercator.startswith("/api/worlds/world-a/export/mercator?")
    assert robinson.startswith("/api/worlds/world-a/export/projection?projection=robinson&")
    assert robinson.count("projection=") == 1


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_vector_map_follows_the_map_on_screen_and_the_setup_choices():
    """A tester: "Other file formats like SVG, PDF ... that allow vector
    artists or world builders to just download and load into Illustrator or
    Affinity, Inkscape". The quick SVG and the setup both draw the map in the
    projection and turn on screen; the setup adds format, land, paper and
    layers, and a butterfly map keeps the projection shown in the viewer."""
    result = _run("""
      for (const id of ['btn-dl-vector-map','vector-map-modal','vector-map-format','vector-map-land',
        'vector-map-size','vector-map-layers','vector-map-projection','vector-map-note',
        'vector-map-status','btn-vector-map-export','btn-vector-map-close','btn-vector-map-cancel',
        'vector-map-edges']) {
        nodes.set(id, control(id));
      }
      nodes.get('vector-map-edges').value='bleed';
      const boxes=['ocean','land','coastline','labels'].map((value,i)=>({value,checked:i!==2}));
      document.querySelectorAll=selector=>selector.includes('vector-map-layer')?boxes:[];
      let lens={id:'equirectangular',centre:40};
      const projection={activeId:()=>lens.id,canTurn:()=>lens.id==='equirectangular',
        centreLongitude:()=>lens.centre,describe:id=>({short:{equirectangular:'Equirectangular',
          robinson:'Robinson',cahill:'Cahill butterfly'}[id]})};
      const controller=exportsModule.create({...base,projection});
      controller.init();
      const event={preventDefault(){}};
      controller.exportSvg(event);
      nodes.get('vector-map-format').value='pdf';
      nodes.get('vector-map-land').value='biomes';
      nodes.get('vector-map-size').value='a2';
      controller.showVectorSetup(event);
      const shown=!nodes.get('vector-map-modal').classes.has('hidden');
      const turned=nodes.get('vector-map-projection').textContent;
      nodes.get('btn-vector-map-export').listeners.get('click').forEach(handler=>handler(event));
      const closed=nodes.get('vector-map-modal').classes.has('hidden');
      lens={id:'cahill',centre:0};
      controller.showVectorSetup(event);
      const butterfly=[nodes.get('vector-map-projection').textContent,nodes.get('vector-map-note').textContent];
      boxes.forEach(box=>{box.checked=false;});
      const refused=controller.startVectorDownload(event);
      const button=[nodes.get('btn-vector-map-export').textContent,nodes.get('btn-vector-map-export').disabled,
        nodes.get('vector-map-status').textContent];
      process.stdout.write(JSON.stringify({opens:calls.filter(row=>row[0]==='open').map(row=>row[1]),
        shown,closed,turned,butterfly,refused,button}));
    """)
    quick, configured = result["opens"]
    assert quick == ("/api/worlds/world-a/export/vector-map/svg?projection=equirectangular"
                     "&land=bands&size=a3&centre_lon=40")
    assert configured.startswith("/api/worlds/world-a/export/vector-map/pdf?projection=equirectangular")
    assert "land=biomes" in configured and "size=a2" in configured and "centre_lon=40" in configured
    assert "layers=ocean%2Cland%2Clabels" in configured
    # Bleed and crop marks ride with a PDF only.
    assert "edges=bleed" in configured and "edges" not in quick
    # A PDF's setup stays open after the download, to say what the file measured.
    assert result["shown"] and not result["closed"]
    assert result["turned"] == "Equirectangular, centred 40°E"
    assert result["butterfly"][0] == "Cahill butterfly"
    assert result["butterfly"][1] == "PDF has no layers, and curved names are set straight."
    assert result["refused"] is False
    assert result["button"] == ["Download PDF", True, "Choose at least one layer."]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_print_poster_asks_its_exact_size_and_colour_and_reports_the_checked_file():
    """Board item DM1: a wall poster for a print shop. A custom size and
    print colour ride in the query, a size out of bounds is refused before
    anything is drawn, and the line under the choices says what the PDF will
    be, then what the written file measured, from the server's numbers."""
    result = _run("""
      for (const id of ['btn-dl-vector-map','vector-map-modal','vector-map-format','vector-map-land',
        'vector-map-size','vector-map-layers','vector-map-projection','vector-map-note',
        'vector-map-status','btn-vector-map-export','btn-vector-map-close','btn-vector-map-cancel',
        'vector-map-edges','vector-map-colour','vector-map-colour-wait','vector-map-custom',
        'vector-map-page-width','vector-map-page-height','vector-map-page-unit',
        'vector-map-size-note','vector-map-preflight']) {
        nodes.set(id, control(id));
      }
      const boxes=['ocean','land','shaded-relief','labels'].map(value=>({value,checked:true}));
      document.querySelectorAll=selector=>selector.includes('vector-map-layer')?boxes:[];
      const plans=[];let measured=null;
      const predicted={format:'pdf',size:'custom',exact:true,unit:'in',edges:'margins',colour:'cmyk',
        width_in:30,height_in:20,orientation:'landscape',relief_dpi:300};
      const fetch=async url=>{plans.push(url);return {ok:true,json:async()=>({predicted,measured,cmyk_available:true})};};
      const controller=exportsModule.create({...base,fetch,track:task=>task()});
      controller.init();
      const event={preventDefault(){}};
      controller.showVectorSetup(event);
      nodes.get('vector-map-format').value='pdf';
      nodes.get('vector-map-colour').value='cmyk';
      nodes.get('vector-map-size').value='custom';
      nodes.get('vector-map-page-unit').value='in';
      nodes.get('vector-map-page-width').value='90';nodes.get('vector-map-page-height').value='20';
      controller.renderVectorSetup();
      const tooBig=[nodes.get('btn-vector-map-export').disabled,nodes.get('vector-map-status').textContent,
        nodes.get('vector-map-custom').hidden,controller.startVectorDownload(event)];
      nodes.get('vector-map-page-width').value='20';nodes.get('vector-map-page-height').value='30';
      controller.renderVectorSetup();
      await new Promise(resolve=>setTimeout(resolve,400));
      const before=[nodes.get('vector-map-preflight').textContent,nodes.get('vector-map-size-note').textContent,
        nodes.get('vector-map-colour').disabled];
      measured={pages:1,page_in:[30,20],trim_in:[30,20],min_image_dpi:300.2,relief:true,colour:'cmyk',
        fonts_embedded:true,optional_content:false,unit:'in'};
      controller.startVectorDownload(event);
      await controller.vectorDownload();
      process.stdout.write(JSON.stringify({tooBig,before,
        after:nodes.get('vector-map-preflight').textContent,
        open:!nodes.get('vector-map-modal').classes.has('hidden'),
        opens:calls.filter(row=>row[0]==='open').map(row=>row[1]),plans}));
    """)
    disabled, status, custom_hidden, started = result["tooBig"]
    assert disabled and started is False and custom_hidden is False
    assert status == "A custom sheet is 100 to 2,000 mm (about 4 to 78 in) on each side."
    line, note, colour_disabled = result["before"]
    assert line == "Will be: 30 x 20 in landscape, shaded relief 300 dpi, CMYK"
    assert note == "The page is exactly this size, turned to hold the largest map."
    assert colour_disabled is False
    assert result["after"] == ("Checked in the file: 30 x 20 in landscape, shaded relief 300 dpi, "
                               "CMYK, fonts embedded, one flat page")
    assert result["open"], "the setup stays open to report the check"
    url, = result["opens"]
    assert url.startswith("/api/worlds/world-a/export/vector-map/pdf?")
    for part in ("size=custom", "page_width=20", "page_height=30", "page_unit=in", "colour=cmyk",
                 "layers=ocean%2Cland%2Cshaded-relief%2Clabels"):
        assert part in url, part
    assert all(plan.startswith("/api/worlds/world-a/export/vector-map/plan?format=pdf&")
               or plan.startswith("/api/worlds/world-a/export/script-fonts")
               for plan in result["plans"])


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_vector_setup_remembers_its_last_choices():
    result = _run("""
      function select(id,values){const node=control(id);node.options=values.map(value=>({value}));
        node.value=values[0];nodes.set(id,node);return node;}
      for (const id of ['btn-dl-vector-map','vector-map-modal','vector-map-layers','vector-map-projection',
        'vector-map-note','vector-map-status','btn-vector-map-export','btn-vector-map-close','btn-vector-map-cancel']) {
        nodes.set(id, control(id));
      }
      select('vector-map-format',['svg','pdf']);select('vector-map-land',['bands','biomes']);
      select('vector-map-size',['a3','a1']);
      const boxes=['ocean','land','pins','labels'].map(value=>({value,checked:true}));
      document.querySelectorAll=selector=>selector.includes('vector-map-layer')?boxes:[];
      const saved=new Map();const storage={getItem:key=>saved.get(key)??null,setItem:(key,value)=>saved.set(key,value)};
      const event={preventDefault(){}};
      const first=exportsModule.create({...base,storage});first.init();
      first.showVectorSetup(event);
      nodes.get('vector-map-format').value='pdf';nodes.get('vector-map-size').value='a1';
      boxes[2].checked=false;
      first.startVectorDownload(event);
      first.dispose();
      // A new session: everything back at its defaults until the setup opens.
      nodes.get('vector-map-format').value='svg';nodes.get('vector-map-size').value='a3';
      boxes.forEach(box=>{box.checked=true;});
      saved.set('cartovox.vectorMapChoices.v1',JSON.stringify({...JSON.parse(saved.get('cartovox.vectorMapChoices.v1')),land:'gone'}));
      const second=exportsModule.create({...base,storage});second.init();
      second.showVectorSetup(event);
      process.stdout.write(JSON.stringify({format:nodes.get('vector-map-format').value,
        size:nodes.get('vector-map-size').value,land:nodes.get('vector-map-land').value,
        layers:boxes.filter(box=>box.checked).map(box=>box.value)}));
    """)
    # A value the select no longer offers is left at its default.
    assert result == {"format": "pdf", "size": "a1", "land": "bands",
                      "layers": ["ocean", "land", "labels"]}

@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_your_defaults_start_the_vector_setup_and_are_saved_from_it():
    """M3: Make these my defaults keeps the setup's choices in the app's
    preferences; the first setup of a session starts from them instead of the
    last download's, and choices made since in the session stand."""
    result = _run("""
      function select(id,values){const node=control(id);node.options=values.map(value=>({value}));
        node.value=values[0];nodes.set(id,node);return node;}
      for (const id of ['btn-dl-vector-map','vector-map-modal','vector-map-layers','vector-map-projection',
        'vector-map-note','vector-map-status','btn-vector-map-export','btn-vector-map-close','btn-vector-map-cancel',
        'btn-vector-map-defaults','vector-map-defaults-status','vector-map-page-width','vector-map-page-height']) {
        nodes.set(id, control(id));
      }
      select('vector-map-style',['standard','wall','sea-chart']);
      select('vector-map-format',['svg','pdf']);select('vector-map-land',['bands','biomes','flat']);
      select('vector-map-size',['a3','a1','custom']);select('vector-map-colour',['srgb','cmyk']);
      select('vector-map-edges',['margins','bleed']);select('vector-map-page-unit',['in','mm']);
      nodes.get('vector-map-page-width').value='24';nodes.get('vector-map-page-height').value='36';
      const layerNames=['ocean','land','coastline','harbours','soundings','labels'];
      const boxes=layerNames.map(value=>({value,checked:true,defaultChecked:!['harbours','soundings'].includes(value)}));
      boxes.forEach(box=>{box.checked=box.defaultChecked;});
      document.querySelectorAll=selector=>selector.includes('vector-map-layer')?boxes:[];
      const settings=require(%(settings)s);
      let record=settings.normalize({});
      const preferences={get:()=>settings.normalize(record),
        set(changes){record={...record,defaults:{...record.defaults,...changes.defaults}};return this.get();}};
      const saved=new Map();
      saved.set('cartovox.vectorMapChoices.v1',JSON.stringify({format:'svg',size:'a1',land:'biomes'}));
      const storage={getItem:key=>saved.get(key)??null,setItem:(key,value)=>saved.set(key,value)};
      const projection={activeId:()=>'robinson',canTurn:()=>false,centreLongitude:()=>0,
        describe:id=>({short:id})};
      const event={preventDefault(){}};
      // The author sets a sea chart up and makes it their default.
      const first=exportsModule.create({...base,storage,preferences,projection});first.init();
      first.showVectorSetup(event);
      nodes.get('vector-map-style').value='sea-chart';
      nodes.get('vector-map-style').listeners.get('change').forEach(handler=>handler(event));
      nodes.get('vector-map-size').value='custom';
      nodes.get('vector-map-page-unit').value='mm';
      nodes.get('vector-map-page-width').value='600';nodes.get('vector-map-page-height').value='900';
      nodes.get('btn-vector-map-defaults').listeners.get('click').forEach(handler=>handler(event));
      const status=nodes.get('vector-map-defaults-status').textContent;
      const kept=JSON.parse(JSON.stringify(preferences.get().defaults));
      first.dispose();
      // A new session, every control back at its default: the setup opens on the saved defaults.
      for (const id of ['vector-map-style','vector-map-format','vector-map-land','vector-map-size',
        'vector-map-colour','vector-map-edges','vector-map-page-unit']) nodes.get(id).value=nodes.get(id).options[0].value;
      nodes.get('vector-map-page-width').value='24';nodes.get('vector-map-page-height').value='36';
      boxes.forEach(box=>{box.checked=box.defaultChecked;});
      record={...record,defaults:{...record.defaults,vectorMap:{...record.defaults.vectorMap,seaChartProjection:'waterman'}}};
      const second=exportsModule.create({...base,storage,preferences,projection});second.init();
      const choices=second.showVectorSetup(event);
      const opened=Object.fromEntries(['vector-map-style','vector-map-format','vector-map-land','vector-map-size',
        'vector-map-colour','vector-map-page-unit','vector-map-page-width','vector-map-page-height']
        .map(id=>[id,nodes.get(id).value]));
      const layers=boxes.filter(box=>box.checked).map(box=>box.value);
      // A choice made since stands when the setup opens again in this session.
      nodes.get('vector-map-format').value='svg';
      second.showVectorSetup(event);
      const again=nodes.get('vector-map-format').value;
      process.stdout.write(JSON.stringify({status,kept,opened,layers,again,projection:choices.projection}));
    """ % {"settings": json.dumps((WEB / "app-settings.js").as_posix())})
    assert result["status"] == "Saved. New vector maps start from these choices."
    assert result["kept"] == {"vectorMap": {
        "style": "sea-chart", "format": "pdf", "land": "flat", "size": "custom", "colour": "cmyk",
        "edges": "margins", "pageUnit": "mm", "pageWidth": "600", "pageHeight": "900",
        "seaChartProjection": "cahill"}}
    # The saved defaults win over the last download's choices.
    assert result["opened"] == {
        "vector-map-style": "sea-chart", "vector-map-format": "pdf", "vector-map-land": "flat",
        "vector-map-size": "custom", "vector-map-colour": "cmyk", "vector-map-page-unit": "mm",
        "vector-map-page-width": "600", "vector-map-page-height": "900"}
    # A print look ticks its own layers.
    assert result["layers"] == ["ocean", "land", "coastline", "harbours", "soundings", "labels"]
    assert result["again"] == "svg"
    # A sea chart off a butterfly view uses the butterfly made the default.
    assert result["projection"] == "waterman"


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_polyhedral_setup_remembers_its_last_choices():
    result = _run("""
      function select(id,values){const node=control(id);node.options=values.map(value=>({value}));
        node.value=values[0];nodes.set(id,node);return node;}
      function box(id,checked){const node=control(id);node.type='checkbox';node.checked=checked;nodes.set(id,node);return node;}
      for (const id of ['btn-dl-polyhedral-map','polyhedral-map-modal','polyhedral-map-note',
        'btn-polyhedral-map-export','btn-polyhedral-map-close','btn-polyhedral-map-cancel']) nodes.set(id, control(id));
      select('polyhedral-map-format',['png','svg','pdf']);select('polyhedral-map-land',['picture','bands','biomes']);
      select('polyhedral-map-hexes',['0','10','20']);select('polyhedral-map-orientation',['pole','fewest-cuts']);
      select('polyhedral-map-pixels',['4k','8k']);select('polyhedral-map-paper',['a3','a1']);
      box('polyhedral-map-tabs',true);box('polyhedral-map-bands',true);
      const saved=new Map();const storage={getItem:key=>saved.get(key)??null,setItem:(key,value)=>saved.set(key,value)};
      const event={preventDefault(){}};
      const first=exportsModule.create({...base,storage});first.init();
      first.showPolyhedralSetup(event);
      nodes.get('polyhedral-map-format').value='pdf';nodes.get('polyhedral-map-land').value='biomes';
      nodes.get('polyhedral-map-paper').value='a1';nodes.get('polyhedral-map-tabs').checked=false;
      const started=first.startPolyhedralDownload(event);
      first.dispose();
      // A new session: everything at its defaults until the setup opens.
      nodes.get('polyhedral-map-format').value='png';nodes.get('polyhedral-map-land').value='picture';
      nodes.get('polyhedral-map-paper').value='a3';nodes.get('polyhedral-map-tabs').checked=true;
      const kept=JSON.parse(saved.get('cartovox.polyhedralMapChoices.v1'));
      saved.set('cartovox.polyhedralMapChoices.v1',JSON.stringify({...kept,'polyhedral-map-hexes':'99'}));
      const second=exportsModule.create({...base,storage});second.init();
      second.showPolyhedralSetup(event);
      process.stdout.write(JSON.stringify({started,format:nodes.get('polyhedral-map-format').value,
        land:nodes.get('polyhedral-map-land').value,paper:nodes.get('polyhedral-map-paper').value,
        hexes:nodes.get('polyhedral-map-hexes').value,tabs:nodes.get('polyhedral-map-tabs').checked,
        bands:nodes.get('polyhedral-map-bands').checked}));
    """)
    # A value the list no longer offers is left at its default.
    assert result == {"started": True, "format": "pdf", "land": "biomes", "paper": "a1",
                      "hexes": "0", "tabs": False, "bands": True}


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_pdf_plan_names_the_gazetteer_when_the_book_carries_one():
    result = _run("""
      const plan={page:'a4',page_mm:[210,297],labelled:true,plates:6,pages:15,
        world:'Ulnrond',counts:{world:1,continent:1,region:4},estimated_bytes:2500000,
        density:{minimum_dpi:353,maximum_dpi:600,ceiling_dpi:600,reduced_plates:0},
        limitations:['sRGB.'],gazetteer:{pages:6,entries:1204,first_page:9},ready:true};
      const fetch=async()=>({ok:true,json:async()=>plan,blob:async()=>({size:1})});
      const controller=exportsModule.create({...base,fetch});controller.init();
      await controller.exportPdfAtlas({preventDefault(){}});
      const first=nodes.get('atlas-pdf-plan-summary').textContent;
      plan.gazetteer={pages:0,entries:0};plan.pages=9;
      await controller.exportPdfAtlas({preventDefault(){}});
      process.stdout.write(JSON.stringify([first,nodes.get('atlas-pdf-plan-summary').textContent]));
    """)
    assert result[0] == ("15 pages: 6 map plates, title, contents, a gazetteer of 1,204 places, "
                         "and production notes.")
    assert result[1] == "9 pages: 6 map plates, title, contents, and production notes."


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_world_without_drawn_plates_points_at_the_button_that_draws_them():
    result = _run("""
      const plan={page:'a4',page_mm:[210,297],labelled:true,plates:0,pages:0,world:'Kaguroka',
        counts:{world:0,continent:0,region:0},estimated_bytes:120000,density:{},limitations:[],
        gazetteer:{pages:0,entries:0},available:false,ready:false,
        freshness:{status:'not_drawn',plates:12,not_drawn:12,can_refresh:true}};
      const fetch=async()=>({ok:true,json:async()=>plan,blob:async()=>({size:1})});
      const controller=exportsModule.create({...base,fetch});controller.init();
      await controller.exportPdfAtlas({preventDefault(){}});
      const framed=nodes.get('atlas-pdf-plan-summary').textContent;
      plan.freshness={status:'none',can_refresh:false};
      await controller.exportPdfAtlas({preventDefault(){}});
      process.stdout.write(JSON.stringify([framed,nodes.get('atlas-pdf-plan-summary').textContent]));
    """)
    assert result == ["Its plates are framed but not drawn yet. Refresh sheets and export draws "
                      "them, then binds the PDF.", "Create the illustrated atlas first."]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_species_provenance_names_both_envelopes_and_comparison():
    result = _run("""
      state.activeLayer='species_ranges';
      state.dynamicMapFilters={'world-a:species_ranges':{
        variant:'difference',parameters:{species:'coffee',compare_species:'cod'}}};
      state.mapCatalog=[{id:'species_ranges',title:'Species',dynamic:{
        comparison_contract:{meaning:'habitat envelopes, not observed distribution',
          mixed_domains:'no comparable cells'},parameters:[
          {key:'species',default:'cattle',options:[{key:'coffee',label:'Coffee',domain:'land'}]},
          {key:'compare_species',default:'none',options:[{key:'cod',label:'Cod',domain:'sea'}]}]},
        contract:{evidence:{primary_class:'proxy'},source:{},resolution:{},
          visual_encoding:{},export:{provenance_sidecar:true}}}];
      exportsModule.create(base).downloadMapProvenance({preventDefault(){}});
      process.stdout.write(JSON.stringify(JSON.parse(await lastBlob.text()).habitat_comparison));
    """)
    assert result['variant'] == 'difference'
    assert result['selected_parameters']['species'] == {'value': 'coffee', 'label': 'Coffee', 'domain': 'land'}
    assert result['selected_parameters']['compare_species']['domain'] == 'sea'
    assert result['mixed_domains'] == 'no comparable cells'


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_globe_gores_setup_says_the_globe_size_and_downloads_the_choices():
    result = _run("""
      function select(id,values){const node=control(id);node.options=values.map(value=>({value}));
        node.value=values[0];nodes.set(id,node);return node;}
      for (const id of ['btn-dl-globe-gores','globe-gores-modal','globe-gores-note','btn-globe-gores-export',
        'btn-globe-gores-close','btn-globe-gores-cancel']) nodes.set(id, control(id));
      select('globe-gores-format',['pdf','svg']);select('globe-gores-count',['12','24']);
      select('globe-gores-paper',['a4','a3','letter','tabloid']);select('globe-gores-orientation',['auto','portrait','landscape']);
      select('globe-gores-fit',['largest','one-page']);select('globe-gores-source',['screen','relief','biomes','style_political']);
      const caps=control('globe-gores-caps');caps.type='checkbox';caps.checked=false;nodes.set('globe-gores-caps',caps);
      const asked=[];
      const fetch=async url=>{asked.push(url);const sheets=url.includes('fit=one-page')?1:3;
        return {ok:true,json:async()=>({diameter_mm:sheets===1?71:149,diameter_in:sheets===1?2.8:5.9,sheets,
          paper:'a4',orientation:'portrait'})};};
      const controller=exportsModule.create({...base,fetch});controller.init();
      await controller.showGoreSetup({preventDefault(){}});
      const shown=!nodes.get('globe-gores-modal').classes.has('hidden');
      const first=nodes.get('globe-gores-note').textContent;
      nodes.get('globe-gores-fit').value='one-page';nodes.get('globe-gores-count').value='24';
      nodes.get('globe-gores-source').value='biomes';nodes.get('globe-gores-format').value='svg';caps.checked=true;
      const one=await controller.showGoreSetup({preventDefault(){}});
      const second=nodes.get('globe-gores-note').textContent;
      const button=nodes.get('btn-globe-gores-export').textContent;
      const started=controller.startGoreDownload({preventDefault(){}});
      process.stdout.write(JSON.stringify({shown,first,second,button,started,plan:asked[0],
        opened:calls.filter(call=>call[0]==='open').map(call=>call[1]),
        hidden:nodes.get('globe-gores-modal').classes.has('hidden')}));
    """)
    assert result["shown"] is True
    assert result["plan"] == ("/api/worlds/world-a/export/globe-gores/plan?format=pdf&gores=12&caps=0"
                              "&paper=a4&orientation=auto&fit=largest&source=relief")
    assert result["first"] == "A globe 149 mm across (5.9 in), on 3 sheets of A4 in portrait."
    assert result["second"] == "A globe 71 mm across (2.8 in), on one sheet of A4 in portrait."
    assert result["button"] == "Download SVG"
    assert result["started"] is True and result["hidden"] is True
    assert result["opened"] == ["/api/worlds/world-a/export/globe-gores?format=svg&gores=24&caps=1"
                                "&paper=a4&orientation=auto&fit=one-page&source=biomes"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_the_schematic_setup_counts_the_stations_offers_the_landmasses_and_downloads():
    result = _run("""
      function select(id,values){const node=control(id);node.options=values.map(value=>({value}));
        node.value=values[0];node.children=[];node.replaceChildren=()=>{node.children=[];};
        node.appendChild=child=>node.children.push(child);nodes.set(id,node);return node;}
      for (const id of ['btn-dl-schematic-map','schematic-map-modal','schematic-map-note','btn-schematic-map-export',
        'btn-schematic-map-close','btn-schematic-map-cancel']) nodes.set(id, control(id));
      select('schematic-map-format',['svg','pdf']);select('schematic-map-network',['all','roads','railways','sea_lanes','trade','ley']);
      select('schematic-map-scope',['world']);select('schematic-map-stations',['hubs','all']);
      select('schematic-map-pace',['horse','foot','wagon','courier']);select('schematic-map-size',['a3','a4','a2']);
      const asked=[];
      const fetch=async url=>{asked.push(url);const empty=url.includes('network=ley');
        return {ok:true,json:async()=>({stations:empty?0:12,interchanges:empty?0:4,lines:empty?0:15,
          scopes:[{id:'L1',name:'Ithiliath',places:30},{id:'L5',name:"Khaz'Bar",places:11}]})};};
      const controller=exportsModule.create({...base,fetch});controller.init();
      await controller.showSchematicSetup({preventDefault(){}});
      const shown=!nodes.get('schematic-map-modal').classes.has('hidden');
      const first=nodes.get('schematic-map-note').textContent;
      const offered=nodes.get('schematic-map-scope').children.map(child=>child.value);
      nodes.get('schematic-map-network').value='ley';
      await controller.showSchematicSetup({preventDefault(){}});
      const empty=nodes.get('schematic-map-note').textContent;
      const disabled=nodes.get('btn-schematic-map-export').disabled;
      nodes.get('schematic-map-network').value='trade';nodes.get('schematic-map-scope').value='L5';
      nodes.get('schematic-map-format').value='pdf';nodes.get('schematic-map-stations').value='all';
      await controller.showSchematicSetup({preventDefault(){}});
      const button=nodes.get('btn-schematic-map-export').textContent;
      const started=controller.startSchematicDownload({preventDefault(){}});
      process.stdout.write(JSON.stringify({shown,first,offered,empty,disabled,button,started,plan:asked[0],
        opened:calls.filter(call=>call[0]==='open').map(call=>call[1]),
        hidden:nodes.get('schematic-map-modal').classes.has('hidden')}));
    """)
    assert result["shown"] is True
    assert result["plan"] == ("/api/worlds/world-a/export/schematic-map/plan?format=svg&network=all&scope=world"
                              "&stations=hubs&pace=horse&size=a3")
    assert result["first"] == "12 stations, 4 of them interchanges, on 15 lines."
    assert result["offered"] == ["world", "L1", "L5"]
    assert result["empty"].startswith("There are no routes of that kind") and result["disabled"] is True
    assert result["button"] == "Download PDF"
    assert result["started"] is True and result["hidden"] is True
    assert result["opened"] == ["/api/worlds/world-a/export/schematic-map?format=pdf&network=trade&scope=L5"
                                "&stations=all&pace=horse&size=a3"]


@pytest.mark.skipif(not NODE, reason="node is required")
def test_world_export_uses_the_active_body_after_cancelling_the_transfer_picker():
    urls = _run("""
      state.activeWorldData={ring_system:{active_ring_id:'home',rings:[{id:'home'},{id:'outer'}]}};
      for(const id of ['import-export-page','import-export-ring-row','import-export-ring-select','btn-dl-heightmap-16']){
        nodes.set(id,control(id));
      }
      nodes.get('import-export-page').querySelectorAll=()=>[];
      nodes.get('import-export-page').open=false;
      nodes.get('import-export-ring-row').hidden=false;
      nodes.get('import-export-ring-select').value='outer';
      const urls=[];
      const controller=exportsModule.create({...base,openExternal:url=>urls.push(url)});
      controller.init();
      await [...nodes.get('btn-dl-heightmap-16').listeners.get('click')][0]({preventDefault(){}});
      process.stdout.write(JSON.stringify(urls));
    """)
    assert urls == ["/api/worlds/world-a/export/heightmap?bits=16&ring=home"]


@pytest.mark.skipif(not NODE, reason="node is required")
def test_foundry_conflict_is_announced_without_a_rejected_click_or_download():
    result = _run("""
      const button=control('btn-dl-foundry-module');nodes.set(button.id,button);
      const controller=exportsModule.create({...base,
        fetch:async()=>({ok:false,status:409,json:async()=>({error:'Wait for the save.'})})});
      controller.init();
      await [...button.listeners.get('click')][0]({preventDefault(){}});
      process.stdout.write(JSON.stringify({error:calls.find(c=>c[1]==='failed'),downloads:created.length}));
    """)
    assert result["error"][2:4] == ["The Foundry module could not be created", "Wait for the save."]
    assert result["downloads"] == 0
