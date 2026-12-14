"""Shared artwork is portable, bounded, recoverable and independent of maps."""
import io
import json
import shutil
import subprocess
from pathlib import Path
import pytest
from PIL import Image
from world import artwork_library as lib
from studio_routes.registry import dispatch_exact_route
from test_map_objects import png_asset

@pytest.fixture
def library(tmp_path,monkeypatch):
    monkeypatch.setattr(lib,'data_root',lambda:tmp_path)
    return tmp_path

@pytest.mark.parametrize('patch',[{'data':'https://example.com/art.png'},{'id':'../escape'},{'name':''},{'pack':'x'*41},{'tags':'\n'},{'extra':1},{'data':'data:image/png;base64,AAAA'}])
def test_invalid_art_is_rejected_before_storage(library,patch):
    with pytest.raises(ValueError):lib.create({**png_asset(),**patch})
    assert not list(library.rglob('entry.json'))

def test_save_preview_edit_transfer_and_trash(library):
    asset=png_asset();saved=lib.create(asset,{'kind':'map','name':'Original map'})
    assert lib.listing()['entries']==[saved]
    assert lib.read(saved['id'])['artwork']==asset
    image=Image.open(io.BytesIO(lib.preview(saved['id'])))
    assert max(image.size)<=240 and image.getbbox()
    updated=lib.update(dict(action='metadata',id=saved['id'],revision=1,name='Moss',pack='Forest',tags='green'))['entry']
    assert updated['source']==saved['source'] and updated['digest']==saved['digest']
    exported=lib.read(saved['id'])['artwork']
    assert exported=={**asset,'name':'Moss','pack':'Forest','tags':'green'}
    copy=lib.create(exported);assert lib.read(copy['id'])['artwork']==exported
    lib.update(dict(action='trash',id=saved['id'],revision=2))
    assert lib.metadata(saved['id'])['trashed'] and lib.listing()['count']==2
    lib.update(dict(action='restore',id=saved['id'],revision=3))
    assert not lib.metadata(saved['id'])['trashed']

def test_conflicts_failures_and_quota_preserve_entries(library,monkeypatch):
    saved=lib.create(png_asset());identifier=saved['id']
    with pytest.raises(lib.Conflict):lib.update(dict(action='trash',id=identifier,revision=True))
    with pytest.raises(ValueError,match='trash'):lib.update(dict(action='delete',id=identifier,revision=1))
    lib.update(dict(action='trash',id=identifier,revision=1))
    with pytest.raises(lib.Conflict):lib.update(dict(action='restore',id=identifier,revision=1))
    monkeypatch.setattr(lib,'MAX_ENTRIES',1)
    with pytest.raises(ValueError,match='full'):lib.create(png_asset())
    lib.update(dict(action='delete',id=identifier,revision=2));assert lib.listing()['count']==0
    monkeypatch.setattr(lib,'MAX_BYTES',1)
    with pytest.raises(ValueError,match='full'):lib.create(png_asset())
    assert lib.listing()['count']==0

def test_atomic_failure_preserves_previous_entries(library,monkeypatch):
    saved=lib.create(png_asset())
    def fail(*args,**kwargs):raise OSError('interrupted')
    monkeypatch.setattr(lib,'atomic_write_json',fail)
    with pytest.raises(OSError):lib.create(png_asset())
    with pytest.raises(OSError):lib.update(dict(action='trash',id=saved['id'],revision=1))
    assert lib.listing()['entries']==[saved] and not list(lib.root().glob('.new-*'))

def test_integrity_path_safety_and_damaged_listing(library):
    saved=lib.create(png_asset());folder=lib.folder(saved['id'])
    (folder/'artwork.json').write_text('{}')
    with pytest.raises(ValueError,match='damaged'):lib.read(saved['id'])
    (folder/'preview.png').write_bytes(b'bad')
    with pytest.raises(ValueError,match='damaged'):lib.preview(saved['id'])
    (folder/'entry.json').write_text('{}')
    assert lib.listing()['damaged']==[saved['id']]
    for identifier in ('../escape','artwork_../foo',''):
        with pytest.raises(ValueError):lib.read(identifier)

def test_symlinks_never_followed(library):
    saved=lib.create(png_asset());folder=lib.folder(saved['id'])
    outside=library/'outside';outside.write_text('keep')
    (folder/'artwork.json').unlink();(folder/'artwork.json').symlink_to(outside)
    with pytest.raises(ValueError):lib.read(saved['id'])
    with pytest.raises(ValueError):lib.create(png_asset())
    lib.update(dict(action='trash',id=saved['id'],revision=1))
    with pytest.raises(ValueError):lib.update(dict(action='delete',id=saved['id'],revision=2))
    assert outside.read_text()=='keep'

def test_save_folder_copy_includes_trash_and_blocks_nesting(library,monkeypatch):
    from world import paths
    saved=lib.create(png_asset());lib.update(dict(action='trash',id=saved['id'],revision=1))
    monkeypatch.setattr(paths,'data_root',lambda:library)
    monkeypatch.setattr(paths,'storage_preference_path',lambda:library/'pref.json')
    target=library/'new-location';paths.set_data_root_preference(target)
    assert json.loads((target/'artwork-library'/saved['id']/'entry.json').read_text())['trashed']
    with pytest.raises(ValueError,match='outside'):paths.set_data_root_preference(library/'artwork-library'/'nested')
    assert not (library/'artwork-library'/'nested').exists()

def test_deletion_keeps_saved_scene_artwork(library,monkeypatch):
    from world import scene_projects as scenes,map_documents as docs
    monkeypatch.setattr(scenes,'data_root',lambda:library)
    saved=lib.create(png_asset());asset=lib.read(saved['id'])['artwork']
    scene=scenes.create('Independent');folder=scenes.resolve(scene['id'])
    document=docs.read_document(folder,'composition');document['settings']['appearance']['assets']=[asset]
    acknowledged=docs.save_document(folder,document)
    lib.update(dict(action='trash',id=saved['id'],revision=1));lib.update(dict(action='delete',id=saved['id'],revision=2))
    assert docs.read_document(folder,'composition')==acknowledged

def test_routes(library):
    url='/api/artwork-library'
    result=dispatch_exact_route('POST',url,body={'action':'save','artwork':png_asset()})
    assert result.status==201;identifier=result.body['entry']['id']
    assert dispatch_exact_route('GET',url).body['count']==1
    assert dispatch_exact_route('GET',url,query={'id':[identifier]}).body['artwork']==png_asset()
    image=dispatch_exact_route('GET',url+'/preview',query={'id':[identifier]})
    assert image.content_type=='image/png' and image.body.startswith(b'\x89PNG')
    assert dispatch_exact_route('POST',url,body={'action':'trash','id':identifier,'revision':0}).status==409
    assert dispatch_exact_route('POST',url,body={'action':'save','artwork':{}}).status==400
    assert dispatch_exact_route('GET',url,query={'id':['artwork_'+'0'*32]}).status==404


def test_a_whole_library_archive_imports_once_and_all_or_nothing(library,monkeypatch):
    first=png_asset();second={**png_asset(),'id':'art_second','name':'Fern','tags':'green'}
    kept=lib.create(first,{'kind':'map','name':'Old map'})
    lib.update(dict(action='metadata',id=kept['id'],revision=1,name='Moss',pack='Forest',tags='green'))
    # What the panel's Export library writes for each entry.
    archived=[dict(artwork=lib.read(kept['id'])['artwork'],source=kept['source']),dict(artwork=second)]
    result=lib.import_entries(archived)
    assert [row['name'] for row in result['added']]==['Fern'] and result['skipped']==['Moss']
    assert lib.read(result['added'][0]['id'])['artwork']==second
    again=lib.import_entries(archived)
    assert again=={'added':[],'skipped':['Moss','Fern']} and lib.listing()['count']==2
    # One bad entry, or a batch the library has no room for, adds nothing.
    third={**png_asset(),'id':'art_third','name':'Reed'}
    with pytest.raises(ValueError,match='entry 2'):lib.import_entries([dict(artwork=third),dict(artwork={**third,'data':'nope'})])
    monkeypatch.setattr(lib,'MAX_ENTRIES',2)
    with pytest.raises(ValueError,match='Nothing was imported'):lib.import_entries([dict(artwork=third)])
    assert lib.listing()['count']==2
    url='/api/artwork-library'
    assert dispatch_exact_route('POST',url,body={'action':'import','entries':[]}).status==400
    monkeypatch.setattr(lib,'MAX_ENTRIES',3)
    routed=dispatch_exact_route('POST',url,body={'action':'import','entries':[dict(artwork=third)]})
    assert routed.status==200 and routed.body['added'][0]['name']=='Reed'


NODE=shutil.which('node')

@pytest.mark.skipif(not NODE,reason='node is required to exercise browser modules')
@pytest.mark.parametrize('leave',[True,False])
def test_a_late_read_never_lands_in_a_map_that_was_left(leave):
    # Back to the scene list keeps the left map's settings object until the next
    # one opens; only its id says it is closed. A read that lands then was added
    # to the closed map, lost with it, and reported as added (2026-10-11).
    module=(Path(__file__).resolve().parents[1]/'web'/'render-artwork-library.js').as_posix()
    script=f"""
      const api=require({json.dumps(module)});
      const nodes=new Map();
      function el(id){{if(!nodes.has(id)){{const listeners={{}};nodes.set(id,{{id,value:'',hidden:false,disabled:false,
        textContent:'',open:false,src:'',addEventListener(e,fn){{listeners[e]=fn;}},removeEventListener(){{}},
        removeAttribute(){{}},replaceChildren(){{}},append(){{}},fire(e){{return listeners[e]&&listeners[e]({{target:this}});}}}});}}return nodes.get(id);}}
      el('artwork-library-filter').value='active';
      globalThis.AtlasRenderArt={{validate:list=>list,verifyImages:async()=>{{}}}};
      const entry={{id:'art_1',revision:1,name:'Moss tile',tags:'',pack:'',trashed:false,source:{{name:'Map'}},created_at:0}};
      const requests=[];let release;
      const request=async(url,options)=>{{requests.push([url,options?.body?JSON.parse(options.body).action:'GET']);
        if(url.includes('?id='))await new Promise(resolve=>{{release=resolve;}});
        return {{ok:true,async json(){{return url.includes('?id=')?{{artwork:{{name:'Moss tile',original:{{file:'o.png'}}}}}}
          :{{entries:[entry],damaged:[],count:1,max_entries:500,bytes:0,max_bytes:1}};}}}};}};
      let open='scene_a';const map={{}},used=[];
      const library=api.create({{document:{{getElementById:el,createElement:()=>({{}})}},request,URL:{{}},
        capture:()=>null,owner:()=>map,selectionKey:()=>'',canTexture:()=>true,
        onUse:(asset,mode)=>{{used.push(mode);return 'Added artwork to this map.';}},ownerId:()=>open||''}});
      library.init();el('artwork-library-panel').open=true;el('artwork-library-panel').fire('toggle');
      const settle=()=>new Promise(resolve=>setTimeout(resolve,20));
      (async()=>{{
        await settle();el('artwork-library-add').fire('click');await settle();
        if({'true' if leave else 'false'})open=null;
        release();await settle();
        process.stdout.write(JSON.stringify({{used,requests,status:el('artwork-library-status').textContent}}));
      }})();
    """
    out=json.loads(subprocess.run([NODE,'-e',script],capture_output=True,text=True,timeout=60,check=True).stdout)
    adopted=[row for row in out['requests'] if row[1]=='adopt']
    if leave:
        assert out['used']==[] and out['status'].startswith('Map or selection changed during loading')
        assert adopted==[],'the original is not brought to a map that was left'
    else:
        assert out['used']==['add'] and out['status']=='Added artwork to this map.'
        assert len(adopted)==1


@pytest.mark.skipif(not NODE,reason='node is required to exercise browser modules')
def test_symbol_packs_handles_empty_library_and_never_leaks_typeerror():
    """SL-1: createSymbolPacks.init() on an empty Scene Studio library must work
    with a null current pack and never surface raw JS TypeError text to users."""
    module=(Path(__file__).resolve().parents[1]/'web'/'render-artwork-library.js').as_posix()
    script=f"""
      const api=require({json.dumps(module)});
      const makeDoc=()=>{{
        const nodes=new Map();
        const el=id=>{{if(!nodes.has(id)){{nodes.set(id,{{id,value:'',hidden:false,disabled:false,textContent:'',
          open:false,src:'',alt:'',options:[{{value:'',textContent:'None',remove(){{}}}}],dataset:{{}},
          selectedOptions:[],addEventListener(){{}},removeEventListener(){{}},removeAttribute(){{}},
          replaceChildren(){{}},append(o){{this.options.push(o);}}}});}}return nodes.get(id);}};
        return {{doc:{{getElementById:el,createElement:()=>({{value:'',textContent:'',dataset:{{}},remove(){{}}}})}},el}};
      }};
      const okReq=async()=>({{ok:true,async json(){{return {{packs:[],symbols:0,limits:{{batch:400,file_bytes:8388608,symbols:5000}}}};}}}});
      const a=makeDoc();
      const spA=api.createSymbolPacks({{document:a.doc,request:okReq,onUse:()=>'',current:()=>null}});
      spA.init();
      const b=makeDoc();
      const origErr=console.error;console.error=()=>{{}};
      const spB=api.createSymbolPacks({{document:b.doc,request:okReq,onUse:()=>'',current:()=>{{throw new TypeError("Cannot read properties of null (reading 'symbol_pack')");}}}});
      spB.init();
      setTimeout(()=>{{
        console.error=origErr;
        process.stdout.write(JSON.stringify({{ok:a.el('symbol-pack-status').textContent,err:b.el('symbol-pack-status').textContent}}));
      }},30);
    """
    out=json.loads(subprocess.run([NODE,'-e',script],capture_output=True,text=True,timeout=60,check=True).stdout)
    assert out['ok']=='0 packs · 0 of 5000 pictures on this device.'
    assert out['err']=='Could not update symbol packs.'
    assert 'Cannot read properties' not in out['err'] and 'TypeError' not in out['err']
