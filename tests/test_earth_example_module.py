"""Bundled example failure and stale results never replace an author's map."""
import pytest
from test_import_workshop_module import NODE, _run

pytestmark = pytest.mark.skipif(not NODE, reason='node is required')

SETUP = """
nodes['btn-import-earth-example']=node('btn-import-earth-example');
nodes['earth-example-note']=node('earth-example-note');
const previous={name:'author.png',data_url:'data:image/png;base64,OLD'};
state.terrainImportUpload=previous;
"""


def test_example_failure_retains_current_import_and_reenables_button():
    result = _run(SETUP + """
      const controller=workshopModule.create({...base,fetch:async url=>{
        calls.push(url); if(url.includes('/assets/'))throw new Error('Bundled sample unavailable');
        return {ok:false,json:async()=>({})};
      }});controller.init();
      const loaded=await controller.loadEarthExample();
      process.stdout.write(JSON.stringify({loaded,upload:state.terrainImportUpload,
        disabled:nodes['btn-import-earth-example'].disabled,note:nodes['earth-example-note'].textContent,calls}));
    """)
    assert result['loaded'] is False
    assert result['upload']['name'] == 'author.png'
    assert result['disabled'] is False
    assert result['note'] == 'Bundled sample unavailable'
    assert all(not url.startswith('http') for url in result['calls'])


def test_slow_example_cannot_replace_newer_file_selection():
    result = _run(SETUP + """
      let resolveAsset;
      const controller=workshopModule.create({...base,fetch:async url=>{
        if(url.endsWith('.npz'))return new Promise(resolve=>resolveAsset=resolve);
        if(url.endsWith('.json'))return {ok:true,json:async()=>({schema_version:1,width:360,height:180})};
        return {ok:false,json:async()=>({})};
      }});controller.init();
      const pending=controller.loadEarthExample();
      controller.readImportFile({name:'newer.png',size:4});
      resolveAsset({ok:true,blob:async()=>({size:100})});
      const loaded=await pending;
      process.stdout.write(JSON.stringify({loaded,name:state.terrainImportUpload.name,
        disabled:nodes['btn-import-earth-example'].disabled,note:nodes['earth-example-note'].textContent}));
    """)
    assert result == {'loaded': False, 'name': 'newer.png', 'disabled': False,
                      'note': 'Kept your newer selected map. The Earth example was not loaded.'}


def test_disposal_rejects_inflight_bundled_example():
    result = _run(SETUP + """
      let resolveAsset;
      const controller=workshopModule.create({...base,fetch:async url=>{
        if(url.endsWith('.npz'))return new Promise(resolve=>resolveAsset=resolve);
        if(url.endsWith('.json'))return {ok:true,json:async()=>({schema_version:1,width:360,height:180})};
        return {ok:false,json:async()=>({})};
      }});controller.init();
      const pending=controller.loadEarthExample();controller.dispose();
      resolveAsset({ok:true,blob:async()=>({size:100})});
      const loaded=await pending;
      process.stdout.write(JSON.stringify({loaded,name:state.terrainImportUpload.name}));
    """)
    assert result == {'loaded': False, 'name': 'author.png'}
