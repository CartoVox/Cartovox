"""Offline Foundry package coordinates, confinement and retry contracts."""
import io
import json
from pathlib import Path
import shutil
import subprocess
import zipfile

from PIL import Image
import pytest

from world import foundry_module as module


@pytest.fixture
def saved(tmp_path, monkeypatch):
    from professionalization_world import build_professionalization_world
    data = tmp_path / 'library'
    monkeypatch.setenv('CARTOVOX_DATA_DIR', str(data))
    root = build_professionalization_world(data / 'worlds')
    from world.manifest import record_revision
    record_revision(str(root), kind='generate', label='Foundry fixture',
                    resolved_config=json.loads((root / 'world_config.json').read_text()))
    (root / 'projection_sources').mkdir()
    shutil.copyfile(root / '01_relief.png', root / 'projection_sources/01_relief.png')
    return root


def content(built):
    archive = zipfile.ZipFile(io.BytesIO(built['zip']))
    return archive, json.loads(archive.read(built['module'] + '/content.json'))


def test_real_gazetteer_package_has_resolvable_maps_journals_and_pins(saved):
    from world.gazetteer import build_gazetteer_index
    before = (saved / 'world_data.npz').read_bytes()
    built = module.build(saved)
    archive, value = content(built)
    assert built['scenes'] == 1 and built['pins'] > 0
    # A journal per gazetteer entry, and one per culture's calendar, whose
    # Simple Calendar file travels beside it.
    calendars = [row for row in value['journals'] if row['key'].startswith('calendar:')]
    assert built['journals'] == len(build_gazetteer_index(str(saved))['entries']) + len(calendars)
    files = [name for name in archive.namelist() if name.endswith('.simple-calendar.json')]
    assert len(files) == len(calendars) and calendars
    assert json.loads(archive.read(files[0]))['calendars'][0]['months']
    manifest = json.loads(archive.read(built['module'] + '/module.json'))
    assert manifest['compatibility'] == {'minimum': '13', 'maximum': '14'}
    assert 'packs' not in manifest and 'download' not in manifest
    assert archive.testzip() is None
    assert (saved / 'world_data.npz').read_bytes() == before
    journal_keys = {row['key'] for row in value['journals']}
    for row in value['scenes']:
        doc = row['document']
        assert doc['ownership'] == {'default': 0} and doc['active'] is False
        picture = doc['background']['src'].removeprefix('modules/')
        with Image.open(io.BytesIO(archive.read(picture))) as image:
            assert image.size == (doc['width'], doc['height'])
        assert all(pin['journal'] in journal_keys for pin in doc['notes'])
        if row['bounds']:
            assert doc['grid']['units'] == 'degrees'
    assert all(not name.endswith(('.npz', '.cartovox')) for name in archive.namelist())


def test_gm_module_includes_complete_written_and_accepted_lore_without_attachments(saved):
    from world.lore_override import get_lore_overrides, save_lore_overrides, reapply_to_world
    from world import lore_import, lore_scope
    from test_lore_import import source
    overrides = get_lore_overrides(str(saved))
    full = '# Long secret\n\n' + '\n\n'.join('Paragraph ' + str(i) for i in range(9)) + '\n<script>secret</script>'
    shared = '# Harbour song\n\nSailors sing it.\n\n> [!secret]\n> The song names the smugglers.'
    overrides['notes'] = {'secret': full, 'song': shared}
    overrides['note_meta'] = {'secret': {'category': 'era', 'scope': {'world': True}},
                              'song': {'category': 'era', 'scope': {'world': True}, 'players': True}}
    save_lore_overrides(str(saved), overrides)
    reapply_to_world(str(saved))
    files = [source('church.md', '# Hidden church\n\nThe priest guards a secret.')]
    conversion = {'1': {'type': 'faith', 'coordinates': False, 'scope': {'world': True}}}
    review, _ = lore_import.prepare(saved, files, conversion)
    lore_import.commit(saved, files, review['token'], [row['id'] for row in review['pages']], conversion)
    built = module.build(saved)
    archive, value = content(built)
    authored = {row['id']: row for row in lore_scope.catalog(str(saved))['entries']}
    notes = [row for row in value['journals'] if row['key'] in authored]
    assert {row['name'] for row in notes} == {'Long secret', 'Hidden church', 'Harbour song'}
    text = next(row for row in notes if row['name'] == 'Long secret')['pages'][0]['text']['content']
    assert 'Paragraph 8' in text and '&lt;script&gt;secret&lt;/script&gt;' in text
    assert '<script>' not in text
    # The page shared with the players is open to them; its secret is on a
    # second page only the GM can open.
    song = next(row for row in notes if row['name'] == 'Harbour song')
    assert song['ownership'] == {'default': 2}
    shown, secrets = song['pages']
    assert 'Sailors sing it' in shown['text']['content'] and 'ownership' not in shown
    assert 'smugglers' not in json.dumps(shown)
    assert secrets['name'] == module.SECRETS_PAGE and secrets['ownership'] == {'default': 0}
    assert 'The song names the smugglers.' in secrets['text']['content']
    assert all(len(row['pages']) == 1 for row in notes if row is not song)
    assert all(row['ownership'] == {'default': 0} for row in notes if row is not song)
    assert not any(name.endswith(('.md', '.pdf', '.docx')) for name in archive.namelist())


@pytest.mark.parametrize('lat,lon,bounds,expected', [
    (0, 0, [-90, 90, -180, 180], (100, 50)),
    (0, -175, [-10, 10, 170, 190], (150, 50)),
    (0, 175, [-10, 10, 170, 190], (50, 50)),
    (0, 160, [-10, 10, 170, 190], None),
    (20, 175, [-10, 10, 170, 190], None),
    (float('nan'), 0, [-90, 90, -180, 180], None),
])
def test_geographic_pixels_wrap_at_date_line(lat, lon, bounds, expected):
    assert module.point(lat, lon, bounds, 200, 100) == expected


def test_crop_uses_exact_bounds_without_caption_padding():
    import numpy as np
    array = np.zeros((180, 360, 3), dtype='uint8')
    array[:, :180, 0] = 255
    buffer = io.BytesIO()
    Image.fromarray(array).save(buffer, format='PNG')
    with Image.open(io.BytesIO(module._crop(buffer.getvalue(), [-10, 10, 170, 190]))) as image:
        assert image.size == (360, 360)
        assert image.getpixel((10, 180))[0] == 0
        assert image.getpixel((350, 180))[0] == 255


def test_town_regional_and_hotspot_maps_keep_sources_and_positions(saved):
    from world.regional_projects import save_regional_projects
    save_regional_projects(str(saved), {'projects': [dict(id='east', title='Eastern lens',
        center={'lat': 0, 'lon': 179}, radius_km=1200,
        pins=[dict(id='local', title='Local place', summary='GM note', lat=0, lon=-179)])]})
    (saved / 'city_plans').mkdir()
    shutil.copyfile(saved / '01_relief.png', saved / 'city_plans/town.png')
    (saved / 'city_plans/city_plans.json').write_text(json.dumps({'plans': [dict(
        key='C1', name='Westhaven', path='city_plans/town.png', why='River crossing')]}))
    (saved / 'world_hotspots.json').write_text(json.dumps(dict(version=1, revision=1,
        pins=[dict(id='world-pin', label='Gate <script>', lat=0, lon=-179, note='<script>private</script>',
                  target=dict(kind='article', title='A note', path='codex/Note.md')),
              dict(id='regional-pin', label='Eastern gate', lat=0, lon=-179, map='east',
                   target=dict(kind='article', title='A note', path='codex/Note.md'))])))
    built = module.build(saved)
    archive, value = content(built)
    assert {row['key'] for row in value['scenes']} == {'world', 'region:east', 'town:C1'}
    region = next(row for row in value['scenes'] if row['key'] == 'region:east')
    assert {'region:east:pin:local', 'hotspot:world-pin', 'hotspot:regional-pin'} <= {
        row['key'] for row in region['document']['notes']}
    world = value['scenes'][0]
    assert 'hotspot:regional-pin' not in {row['key'] for row in world['document']['notes']}
    note = next(row for row in value['journals'] if row['key'] == 'hotspot:world-pin')
    assert '<script>' not in note['pages'][0]['text']['content']
    assert '&lt;script&gt;' in note['pages'][0]['text']['content']
    assert not any('Note.md' in name for name in archive.namelist())


def test_changed_source_during_export_is_rejected_and_no_artifact_published(saved, monkeypatch):
    original = module._dossier_html
    def changed(dossier):
        (saved / 'world_hotspots.json').write_text(json.dumps(dict(version=1, revision=0, pins=[])))
        return original(dossier)
    monkeypatch.setattr(module, '_dossier_html', changed)
    with pytest.raises(ValueError, match='changed during export'):
        module.export(saved)
    assert not (saved / 'exports').exists()


def test_symlink_asset_is_rejected_before_read(saved, tmp_path):
    path = saved / 'projection_sources/01_relief.png'
    path.unlink()
    external = tmp_path / 'external.png'
    Image.new('RGB', (12, 6)).save(external)
    path.symlink_to(external)
    with pytest.raises(ValueError, match='symbolic links'):
        module.build(saved)


def test_exports_have_independent_complete_artifacts(saved):
    first, second = module.export(saved), module.export(saved)
    assert first != second
    for path in (first, second):
        with zipfile.ZipFile(path) as archive:
            assert archive.testzip() is None
    assert not list((saved / 'exports').glob('*.tmp'))


def test_linked_encounter_keeps_grid_and_saved_composition_pins(saved):
    from world import scene_projects, scene_hotspots
    from world.manifest import atomic_write_json
    item = scene_projects.create('Tower')
    folder = scene_projects.resolve(item['id'])
    world = json.loads((saved / 'world.json').read_text())
    world['active_revision'] = 'r1'
    atomic_write_json(str(saved / 'world.json'), world)
    item['link'] = dict(world_id=saved.name, world_created_at=world['created_at'],
        world_revision='r1', world_name=world['name'], region_id='', feature_id='',
        region_name='', feature_name='')
    atomic_write_json(str(folder / 'scene.json'), item)
    scene_hotspots.write_folder(folder, dict(version=1, revision=1, pins=[dict(
        id='room', document='composition', label='Room', x=25, y=75,
        target={'id': item['id'], 'name': item['name'], 'created_at': item['created_at']}, source_target=None)]))
    built = module.build(saved)
    _, value = content(built)
    scene = next(row for row in value['scenes'] if row['key'] == 'scene:' + item['id'])
    doc = scene['document']
    assert doc['grid']['type'] == 1 and doc['grid']['size'] >= 20
    assert len(doc['notes']) == 1
    assert doc['notes'][0]['x'] == doc['width'] / 4
    assert doc['notes'][0]['y'] == doc['height'] * .75


def test_importer_resume_permissions_concurrency_and_preserves_edits(tmp_path):
    node = shutil.which('node')
    if not node:
        pytest.skip('node is needed for importer contracts')
    importer = Path(__file__).resolve().parents[1] / 'assets/foundry/importer.js'
    script = r'''
      const fs=require('fs'),vm=require('vm'),assert=require('assert/strict');
      const id='__CARTOVOX_MODULE_ID__';let init,menu,sequence=0,failNotes=true,changeGM=false;
      const batches=[];
      const collection=()=>({contents:[]});
      const game={user:{id:'gm',isGM:true},users:{activeGM:{id:'gm'}},
        settings:{registerMenu:(module,key,value)=>{menu=value;}},
        folders:collection(),journal:collection(),scenes:collection(),tables:collection(),modules:new Map([[id,{}]])};
      const make=(data)=>({...structuredClone(data),id:data._id||String(++sequence),
        getFlag:(module,key)=>data.flags?.[module]?.[key]});
      const data={schema:1,module:id,name:'Saved world',journals:[{key:'place',name:'Place',
        pages:[{name:'Place',type:'text',text:{format:1,content:'original'}}],sceneLinks:['world']},
        {key:'shared',name:'Shared',ownership:{default:2},pages:[{name:'Shared',type:'text',ownership:{default:3},text:{format:1,content:'song'}},
          {name:'Secrets (GM only)',type:'text',ownership:{default:0},text:{format:1,content:'smugglers'}}]},
        {key:'owned',name:'Owned',ownership:{default:3},pages:[{name:'Owned',type:'text',text:{format:1,content:'x'}}]}],
        scenes:[{key:'world',document:{_id:'1234567890abcdef',name:'World',width:200,height:100,
          background:{src:'modules/'+id+'/map.png'},grid:{type:0},
          regions:[{name:'Mud',behaviors:[{type:'modifyMovementCost'},{type:'executeMacro'}]}],
          notes:[{key:'pin',journal:'place',x:50,y:25,text:'Place'}]}}],
        rollTables:[{key:'roll-table:hooks',document:{name:'Hooks',formula:'1d3',
          results:[{type:'text',text:'Hook',weight:3,range:[1,3]}]}}]};
      const foundry={applications:{api:{DialogV2:class{constructor(options){this.options=options;}}}},
        documents:{Folder:{create:async data=>{const doc=make(data);game.folders.contents.push(doc);return doc;}},
          JournalEntry:{createDocuments:async rows=>{batches.push(rows.length);const added=rows.map(row=>{
            const doc=make(row);doc.pages={contents:row.pages.map(page=>make(page))};
            game.journal.contents.push(doc);return doc;});
            if(changeGM){changeGM=false;game.users.activeGM.id='other';}return added;}},
          Scene:{createDocuments:async (rows,options)=>{assert.equal(options.keepId,true);return rows.map(row=>{
            const doc=make(row);doc.notes=collection();doc.createEmbeddedDocuments=async(type,rows)=>{
              if(failNotes){failNotes=false;throw Error('interrupted');}
              const added=rows.map(make);doc.notes.contents.push(...added);return added;};
            game.scenes.contents.push(doc);return doc;});}},
          RollTable:{createDocuments:async rows=>rows.map(row=>{const doc=make(row);game.tables.contents.push(doc);return doc;})}}};
      // A token's aura is a ring drawn on the token (a light would light a dark scene).
      let refresh;const drawn=[];
      class Graphics{constructor(){this.calls=[];this.destroyed=false;}clear(){this.calls=[];}
        lineStyle(...a){this.calls.push(['line',...a]);}beginFill(...a){this.calls.push(['fill',...a]);}
        drawCircle(...a){this.calls.push(['circle',...a]);}endFill(){}}
      const context={game,foundry,PIXI:{Graphics},canvas:{dimensions:{distancePixels:10}},
        Hooks:{once:(name,callback)=>{assert.equal(name,'init');init=callback;},
               on:(name,callback)=>{assert.equal(name,'refreshToken');refresh=callback;}},
        fetch:async()=>({ok:true,json:async()=>structuredClone(data)}),
        ui:{notifications:{info:()=>{},error:()=>{}}},console,structuredClone,
        // A Foundry without V13's movement cost: that behaviour is left out.
        CONFIG:{RegionBehavior:{dataModels:{executeMacro:{}}}}};
      vm.runInNewContext(fs.readFileSync(process.argv[1],'utf8'),context);init();
      const token={w:50,h:50,document:{flags:{cartovox:{aura:{radius:10,color:'#ffcc00',distance:10}}}},
        addChildAt(child,index){assert.equal(index,0);drawn.push(child);return child;}};
      refresh(token);assert.equal(drawn.length,1);
      assert.deepEqual(drawn[0].calls.find(call=>call[0]==='circle'),['circle',25,25,125]);
      assert.deepEqual(drawn[0].calls.find(call=>call[0]==='fill').slice(0,2),['fill',0xffcc00]);
      refresh(token);assert.equal(drawn.length,1);
      token.document.flags={};refresh(token);assert.equal(drawn[0].visible,false);
      const api=game.modules.get(id).api;
      assert.equal(game.scenes.contents.length,0);assert.equal(menu.restricted,true);
      (async()=>{
        game.user.isGM=false;await assert.rejects(api.importWorld(),/Only a GM/);
        game.user.isGM=true;game.users.activeGM.id='other';await assert.rejects(api.importWorld(),/active GM/);
        game.users.activeGM.id='gm';await assert.rejects(api.importWorld(),/interrupted/);
        assert.equal(game.journal.contents.length,3);assert.equal(game.scenes.contents.length,1);
        // Shared with the players: observers. Any other level asked for is GM only.
        assert.equal(game.journal.contents[1].ownership.default,2);assert.equal(game.journal.contents[2].ownership.default,0);
        // Its secrets page is GM only; the shown page keeps the journal's level.
        const shared=game.journal.contents[1].pages.contents;
        assert.equal(shared[0].ownership,undefined);assert.equal(shared[1].ownership.default,0);
        const journal=game.journal.contents[0];journal.name='GM edited';
        const scene=game.scenes.contents[0];scene.name='My map';
        assert.deepEqual(scene.regions[0].behaviors.map(row=>row.type),['executeMacro']);
        const results=await Promise.all([api.importWorld(),api.importWorld()]);
        assert.equal(game.journal.contents.length,3);assert.equal(game.scenes.contents.length,1);
        assert.equal(scene.notes.contents.length,1);assert.equal(journal.name,'GM edited');
        assert.equal(scene.name,'My map');assert.equal(scene.notes.contents[0].entryId,journal.id);
        assert.ok(journal.pages.contents[0].text.content.includes('@UUID[Scene.1234567890abcdef]'));
        assert.equal(scene.notes.contents[0].pageId,journal.pages.contents[0].id);
        assert.equal(scene.ownership.default,0);assert.equal(journal.ownership.default,0);
        assert.equal(game.tables.contents.length,1);const table=game.tables.contents[0];
        assert.equal(table.ownership.default,0);assert.equal(table.displayRoll,false);
        assert.deepEqual(table.results[0].range,[1,3]);table.name='My hooks';
        const result=await api.importWorld();assert.equal(result.created,0);assert.equal(result.pins,0);
        assert.equal(table.name,'My hooks');assert.equal(game.tables.contents.length,1);
        data.scenes[0].document.notes[0].journal='missing';await assert.rejects(api.importWorld(),/Invalid/);
        data.scenes[0].document.notes[0].journal='place';
        for(let i=0;i<60;i++)data.journals.push({key:'extra:'+i,name:'Extra '+i,pages:[{name:'Extra',type:'text'}]});
        batches.length=0;changeGM=true;
        await assert.rejects(api.importWorld(),/active GM/);
        assert.equal(game.journal.contents.length,28);assert.deepEqual(batches,[25]);
        game.users.activeGM.id='gm';await api.importWorld();
        assert.equal(game.journal.contents.length,63);assert.deepEqual(batches,[25,25,10]);
        assert.equal(journal.name,'GM edited');
        const originalFlag=scene.getFlag;scene.getFlag=()=> 'unrelated';
        await assert.rejects(api.importWorld(),/already in use/);
        assert.equal(game.scenes.contents.length,1);scene.getFlag=originalFlag;
        data.rollTables[0].document.results[0].range=[2,4];
        await assert.rejects(api.importWorld(),/weights or ranges/);
        assert.equal(game.tables.contents.length,1);assert.equal(game.journal.contents.length,63);
        console.log('passed');
      })().catch(error=>{console.error(error);process.exit(1);});
    '''
    result = subprocess.run([node, '-e', script, str(importer)], capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == 'passed'


def _no_field_picture(*_args, **_options):
    raise ValueError("this world keeps no field for the view")


def test_raw_legacy_projection_can_be_reconstructed_without_simulation(saved, monkeypatch):
    """The picture is drawn from the world's own fields; one that keeps none
    for the view has its saved sheet drawn again."""
    from world import projection
    monkeypatch.setattr('world.upsample.sharp_source', _no_field_picture)
    (saved / 'projection_sources/01_relief.png').unlink()
    calls = []
    def draw(folder, view):
        calls.append(view)
        shutil.copyfile(Path(folder) / '01_relief.png', Path(folder) / 'projection_sources/01_relief.png')
    monkeypatch.setattr(projection, 'render_saved_projection_source', draw)
    assert module.build(saved)['scenes'] == 1
    assert calls == ['relief']


@pytest.mark.parametrize('grid', ['none', 'hex'])
def test_encounter_gridless_and_drawn_hex_are_not_given_wrong_square_grid(saved, grid):
    from world import scene_projects, map_documents
    from world.manifest import atomic_write_json
    item = scene_projects.create('Floor')
    folder = scene_projects.resolve(item['id'])
    world = json.loads((saved / 'world.json').read_text())
    world['active_revision'] = 'r1'
    atomic_write_json(str(saved / 'world.json'), world)
    item['link'] = dict(world_id=saved.name, world_created_at=world['created_at'],
        world_revision='r1', world_name=world['name'], region_id='', feature_id='', region_name='', feature_name='')
    atomic_write_json(str(folder / 'scene.json'), item)
    document = map_documents.read_document(folder, 'composition')
    document['settings']['appearance']['scene']['grid'] = grid
    map_documents.save_document(folder, dict(id='composition', revision=document['revision'],
        name=document['name'], settings=document['settings']))
    _, value = content(module.build(saved))
    scene = next(row for row in value['scenes'] if row['key'].startswith('scene:'))
    assert scene['document']['grid']['type'] == 0
    assert bool(value['warnings']) == (grid == 'hex')


def test_module_importer_is_bundled_in_frozen_app():
    spec = Path(__file__).resolve().parents[1] / 'desktop/build/cartovox.spec'
    assert '(str(ROOT / "assets" / "foundry"), "assets/foundry")' in spec.read_text()


def test_dossier_keeps_scope_and_caveats_without_private_book_or_imported_text():
    dossier = dict(name='<script>Town</script>', subtitle='Capital', pronunciation={'say':'town'},
        sections=[dict(id='climate', title='Climate', facts=[dict(label='Rain', value='900 mm',
             status='measured', note='One grid cell')], paragraphs=['A dry season'], items=['A ford']),
             dict(id='books', title='Private book', facts=[dict(value='SECRET manuscript')]),
             dict(id='imported', title='Imported', paragraphs=['SECRET attachment'])],
        seasons=[dict(label='Summer', temperature_c=21, rain_mm=100, notes=['Long days'])],
        senses={'sound':['River']}, neighbours=[dict(name='Other town', distance_km=9, bearing='east')],
        caveats=['Suggestions are not canon'])
    rendered = module._dossier_html(dossier)
    assert 'SECRET' not in rendered and '<script>' not in rendered
    for text in ['&lt;script&gt;', 'One grid cell', 'A dry season', 'A ford', 'Summer',
                 '21 °C', 'River', 'Other town', '9 km east', 'Suggestions are not canon']:
        assert text in rendered


def test_incomplete_or_running_world_is_not_exported(saved, monkeypatch):
    from world.jobs import REGISTRY
    monkeypatch.setattr(REGISTRY, 'status_snapshot', lambda *_args: {'status':'running'})
    with pytest.raises(module.NotReady, match='running job'):
        module.export(saved)
    assert not (saved / 'exports').exists()
    monkeypatch.setattr(REGISTRY, 'status_snapshot', lambda *_args: {'status':'idle'})
    value = json.loads((saved / 'world.json').read_text())
    value['active_revision'] = None
    (saved / 'world.json').write_text(json.dumps(value))
    with pytest.raises(module.NotReady, match='Complete and save'):
        module.export(saved)


@pytest.mark.parametrize('unit', ['ft', 'm'])
def test_encounter_geometry_and_light_radii_follow_authored_units(saved, unit):
    from world import scene_projects, map_documents
    from world.map_objects import DEFAULT
    from world.manifest import atomic_write_json
    item = scene_projects.create('Lit room')
    folder = scene_projects.resolve(item['id'])
    world = json.loads((saved / 'world.json').read_text())
    item['link'] = dict(world_id=saved.name, world_created_at=world['created_at'],
        world_revision=world['active_revision'], world_name=world['name'], region_id='',
        feature_id='', region_name='', feature_name='')
    atomic_write_json(str(folder / 'scene.json'), item)
    document = map_documents.read_document(folder, 'composition')
    appearance = document['settings']['appearance']
    appearance['scene'].update(unit=unit, cell_size=5, columns=20)
    appearance['objects'] = [{**DEFAULT, 'id':'wall', 'kind':'path', 'points':[[-1,0],[1,0]],
                              'x':50,'y':50,'size':20,'height':10},
                            {**DEFAULT,'id':'door','kind':'door','x':50,'y':50,'size':4,'height':10}]
    appearance['lighting'].update(enabled=True, lights=[dict(id='lamp',name='Brazier',x=50,y=25,
        radius=10,intensity=.8,color='#ffcc66')])
    map_documents.save_document(folder, dict(id='composition',revision=document['revision'],
        name=document['name'],settings=document['settings']))
    _, value = content(module.build(saved))
    scene = next(row for row in value['scenes'] if row['key'].startswith('scene:'))['document']
    assert scene['grid']['units'] == unit and scene['grid']['distance'] == 5
    assert any(row['door'] == 1 for row in scene['walls'])
    assert scene['walls'] and scene['lights']
    assert scene['lights'][0]['config']['dim'] == pytest.approx(10, abs=.02)
    assert scene['lights'][0]['x'] == scene['width'] / 2
    assert scene['lights'][0]['y'] == scene['height'] / 4


@pytest.mark.parametrize('view', ['biomes', 'precipitation'])
def test_regional_scene_keeps_the_saved_view(saved, monkeypatch, view):
    # The saved sheets stand in for the ones drawn from the fields.
    monkeypatch.setattr('world.upsample.sharp_source', _no_field_picture)
    from world.regional_projects import save_regional_projects
    save_regional_projects(str(saved), {'projects':[dict(id='biomes', title='Habitats',
        view=view, center={'lat':0,'lon':0}, radius_km=1200)]})
    Image.new('RGB', (360,180), (201,20,150)).save(saved / 'projection_sources/02_biomes.png')
    if view == 'precipitation':
        buffer = io.BytesIO()
        Image.new('RGB', (360,180), (201,20,150)).save(buffer,format='PNG')
        def rain(_folder, name, **options):
            assert name == 'precipitation' and options == {'labels':False,'graticule':False}
            return buffer.getvalue()
        monkeypatch.setattr('world.dynamic_maps.render_dynamic_map', rain)
        # A misleading printable plate must never become the geographic crop.
        Image.new('RGB', (360,180), (0,0,0)).save(saved / '07_precipitation_bands_v1.png')
    built = module.build(saved)
    archive, value = content(built)
    scene = next(row for row in value['scenes'] if row['key'] == 'region:biomes')
    assert scene['view'] == view
    filename = scene['document']['background']['src'].removeprefix('modules/')
    with Image.open(io.BytesIO(archive.read(filename))) as image:
        assert image.getpixel((50,50)) == (201,20,150)


def test_pin_notes_wear_the_icon_the_author_chose(saved):
    from world.gazetteer import build_gazetteer_index
    from world.regional_projects import save_regional_projects
    save_regional_projects(str(saved), {'projects': [dict(id='east', title='Eastern lens',
        center={'lat': 0, 'lon': 179}, radius_km=1200,
        pins=[dict(id='keep', title='Sea keep', lat=0, lon=-179, icon='castle', colour='#6cc4ff'),
              dict(id='plain', title='Plain place', lat=0.5, lon=-179)])]})
    # A story pin is a place of power in the gazetteer once the world is built.
    summary = json.loads((saved / 'world_summary.json').read_text())
    summary['places_of_power'] = [dict(name='Old Keep', kind='Landmark', lat=10.0, lon=20.0,
                                       magical=False)]
    (saved / 'world_summary.json').write_text(json.dumps(summary))
    power = next(row for row in build_gazetteer_index(str(saved))['entries'] if row['kind'] == 'powers')
    (saved / 'overrides.json').write_text(json.dumps({'custom_pois': [dict(
        id='p1', name=power['name'], lat=power['lat'] + 0.2, lon=power['lon'], icon='skull',
        colour='#c9a7ff')]}))
    built = module.build(saved)
    archive, value = content(built)
    notes = {row['key']: row for scene in value['scenes'] for row in scene['document']['notes']}
    keep = notes['region:east:pin:keep']['texture']['src']
    assert keep == f"modules/{built['module']}/icons/castle-6cc4ff.svg"
    assert notes['region:east:pin:plain']['texture']['src'] == 'icons/svg/book.svg'
    assert notes[power['id']]['texture']['src'].endswith('/icons/skull-c9a7ff.svg')
    svg = archive.read(built['module'] + '/icons/castle-6cc4ff.svg').decode()
    assert svg.startswith('<svg') and 'fill="#6cc4ff"' in svg


def test_project_backup_finishing_during_foundry_capture_is_not_a_world_edit(saved, monkeypatch):
    from world import gazetteer, project_backup

    original = gazetteer.build_gazetteer_index

    def while_exporting(*args, **kwargs):
        project_backup.export_project_backup(str(saved))
        return original(*args, **kwargs)

    monkeypatch.setattr(gazetteer, "build_gazetteer_index", while_exporting)
    built = module.build(saved)
    assert (saved / project_backup.BACKUP_FILENAME).is_file()
    assert content(built)[0].testzip() is None


def test_finishing_a_backup_during_foundry_export_keeps_the_snapshot(saved, monkeypatch):
    from world.project_backup import export_project_backup

    calendars = module._calendars

    def backup_mid_capture(*args):
        assert Path(export_project_backup(str(saved))).is_file()
        return calendars(*args)

    monkeypatch.setattr(module, "_calendars", backup_mid_capture)
    assert module.build(saved)["zip"].startswith(b"PK")


def test_planet_uses_the_saved_system_revision_but_its_own_assets(saved, monkeypatch):
    from tests.test_planet_ring import request
    from world.ring_system import save_system, validate_system
    from world.jobs import REGISTRY

    owner = saved.parent / "haven"
    planet = owner / "rings" / "planet"
    planet.parent.mkdir(parents=True)
    saved.rename(planet)
    save_system(str(owner), validate_system(request()))
    body = {"id": "planet", "name": "Meridian", "project_status": "completed", "active_revision": None}
    (planet / "world.json").write_text(json.dumps(body))
    project = dict(body, id="haven", name="Haven", active_revision="r0004")
    manifest = owner / "world.json"
    manifest.write_text(json.dumps(project))
    jobs = []
    monkeypatch.setattr(REGISTRY, "status_snapshot", lambda key, *_: jobs.append(key) or {"status": "idle"})
    _, data = content(module.build(planet))
    assert data["source_revision"] == "r0004" and data["name"] == "Meridian"
    assert data["scenes"] and data["journals"] and set(jobs) == {"haven"}
    manifest.write_text(json.dumps(dict(project, active_revision=None)))
    with pytest.raises(module.NotReady, match="Complete and save"):
        module.build(planet)


def test_a_world_with_a_region_in_it_is_not_too_large(saved, monkeypatch):
    from world import gazetteer
    index = gazetteer.build_gazetteer_index(str(saved))
    monkeypatch.setattr(gazetteer, 'build_gazetteer_index', lambda _root: {**index, 'entries': index['entries'] + [
        dict(id=f'place:{number}', name=f'Place {number}', kind='regionplaces') for number in range(4000)]})
    monkeypatch.setattr(gazetteer, 'build_gazetteer_entry',
                        lambda _root, key, world=None: dict(id=key, name=key))
    built = module.build(saved)
    assert built['journals'] > 4000
