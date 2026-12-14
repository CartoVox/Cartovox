"""Exercise async saves through the editor's public interface."""
import shutil
import subprocess
from pathlib import Path

import pytest

NODE = shutil.which('node')
MODULE = Path(__file__).resolve().parents[1] / 'web/map-documents.js'
pytestmark = pytest.mark.skipif(not NODE, reason='node is required')


def run(script):
    harness = r'''
    const assert=require('node:assert/strict'), api=require(process.argv[1]);
    const copy=x=>JSON.parse(JSON.stringify(x));
    let world='first', settings={detail:0,textures:{}}, fail=false, hold=null;
    const stored=new Map(), calls=[], applied=[];
    const context={document:{getElementById:()=>null},window:{crypto:{randomUUID:()=> 'copy-id'}},
      worldId:()=>world,snapshot:()=>settings,apply:x=>{settings=x;applied.push(copy(x));},
      textures:x=>settings.textures=x,confirm:async()=>true,
      setTimeout:(fn,delay)=>{if(delay===700)context.autoSave=fn;return 1;},clearTimeout:()=>{},
      fetch:async(url,options)=>{
        const key=url.split('/')[3];
        if(!options.body){
          if(fail)return {ok:false,json:async()=>({error:'offline'})};
          const rows=[...stored.values()].filter(x=>x.world===key);
          const id=new URL(url,'http://test').searchParams.get('id');
          return {ok:true,json:async()=>id?{document:copy(rows.find(x=>x.id===id))}:
            {documents:rows.map(x=>({id:x.id,name:x.name,revision:x.revision})),damaged:[]}};
        }
        const body=JSON.parse(options.body);calls.push({world:key,...copy(body)});
        if(hold){const waiting=hold;hold=null;await waiting;}
        const previous=stored.get(key+'/'+body.id);
        if(fail||body.revision!==(previous?.revision||0))return {ok:false,json:async()=>({error:'conflict'})};
        const value={...body,world:key,revision:body.revision+1,history:[{revision:body.revision+1,saved_at:1}]};
        stored.set(key+'/'+body.id,value);
        return {ok:true,json:async()=>({document:copy(value)})};
      }};
    require(require("path").join(require("path").dirname(process.argv[1]), "close-saves.js"));
    context.window.CartoVoxClose=CartoVoxClose;
    const editor=api.create(context);
    (async()=>{SCRIPT})().catch(error=>{console.error(error);process.exitCode=1;});
    '''.replace('SCRIPT', script)
    result = subprocess.run([NODE, '-e', harness, str(MODULE)], text=True, capture_output=True, timeout=30)
    assert result.returncode == 0, result.stderr


def test_initial_migration_and_reopen_use_project_not_browser_composition():
    run('''
      settings.detail=.2;await editor.open();
      assert.equal(calls.length,1);assert.equal(calls[0].revision,0);
      world='second';settings.detail=.4;await editor.open();
      world='first';settings.detail=.9;await editor.open();
      assert.equal(settings.detail,.2);assert.equal(calls.length,2);
    ''')


def test_a_drag_defers_autosave_but_not_an_explicit_flush():
    run('''
      await editor.open();
      context.dragging=()=>true;
      settings.detail=.3;editor.changed();
      const first=context.autoSave;
      first();
      assert.notEqual(context.autoSave,first);
      assert.equal(calls.length,1);
      assert.equal(await editor.flush(),true);
      assert.equal(calls[1].settings.detail,.3);
    ''')


def test_edits_during_save_are_serialized_with_new_revision():
    run('''
      await editor.open();settings.detail=.3;editor.changed();
      let release;hold=new Promise(resolve=>release=resolve);
      const saving=editor.flush();await Promise.resolve();await Promise.resolve();
      settings.detail=.7;editor.changed();release();assert.equal(await saving,true);
      assert.deepEqual(calls.map(x=>x.revision),[0,1,2]);
      assert.equal(stored.get('first/composition').settings.detail,.7);
      assert.equal(editor.dirty(),false);
    ''')


def test_failed_save_retains_edits_and_save_copy_recovers_from_conflict():
    run('''
      await editor.open();stored.get('first/composition').revision=2;
      settings.detail=.8;assert.equal(await editor.flush(),false);
      assert.equal(editor.dirty(),true);await editor.saveCopy();
      assert.equal(stored.get('first/copyid').settings.detail,.8);
      assert.equal(stored.get('first/composition').settings.detail,0);
      assert.equal(editor.dirty(),false);
    ''')


def test_world_switch_never_sends_queued_edits_to_wrong_world():
    run('''
      await editor.open();settings.detail=.8;editor.changed();
      let release;hold=new Promise(resolve=>release=resolve);
      const saving=editor.flush();await Promise.resolve();await Promise.resolve();
      world='second';settings={detail:.1,textures:{}};await editor.open();
      release();await saving;await editor.flush();
      assert.equal(stored.get('first/composition').settings.detail,.8);
      assert.equal(stored.get('second/composition').settings.detail,.1);
    ''')


def test_failed_open_never_overwrites_project_and_blocks_close_flush():
    run('''
      fail=true;await editor.open();assert.equal(await editor.flush(),false);
      assert.deepEqual(await CartoVoxClose.check(),[]);
      assert.equal(calls.length,0);assert.equal(applied.length,0);
    ''')


def test_equivalent_settings_key_order_does_not_create_a_version():
    run('''
      await editor.open();settings={textures:{},detail:0};
      editor.changed();assert.equal(await editor.flush(),true);
      assert.equal(calls.length,1);assert.equal(editor.dirty(),false);
    ''')


def test_failed_editor_application_cannot_overwrite_loaded_document_on_close():
    run('''
      await editor.open();world='second';settings.detail=.4;await editor.open();
      world='first';settings.detail=.9;context.apply=()=>{throw Error('unsupported editor data');};
      await editor.open();assert.equal(await editor.flush(),false);
      assert.equal(stored.get('first/composition').settings.detail,0);
      assert.equal(calls.length,2);
    ''')


def test_undo_to_saved_values_clears_pending_status_without_extra_write():
    run('''
      const label={textContent:''};context.document.getElementById=id=>id==='map-document-status'?label:null;
      await editor.open();settings.detail=.3;editor.changed();
      assert.match(label.textContent,/Changes not saved yet/);
      settings.detail=0;editor.changed();
      assert.match(label.textContent,/Saved with/);
      assert.equal(await editor.flush(),true);assert.equal(calls.length,1);
    ''')


def test_undo_during_inflight_save_waits_for_restoring_write():
    run('''
      const label={textContent:''};context.document.getElementById=id=>id==='map-document-status'?label:null;
      await editor.open();settings.detail=.3;editor.changed();
      let release;hold=new Promise(resolve=>release=resolve);
      const saving=editor.flush();await Promise.resolve();await Promise.resolve();
      settings.detail=0;editor.changed();assert.doesNotMatch(label.textContent,/^Saved with/);
      release();assert.equal(await saving,true);
      assert.equal(stored.get('first/composition').settings.detail,0);
      assert.equal(calls.length,3);assert.match(label.textContent,/^Saved with/);
    ''')


def test_save_now_offers_itself_only_while_something_is_unsaved():
    """A saved line beside an enabled Save now read as a contradiction
    (hands-on review U08): Save now waits for an edit, and an edit or a
    failed save offers it again."""
    run('''
      const label={textContent:'',dataset:{}}, save={disabled:false};
      context.document.getElementById=id=>id==='map-document-status'?label:id==='btn-map-document-save'?save:null;
      await editor.open();
      assert.match(label.textContent,/^Saved with this world · version 1/);assert.equal(save.disabled,true);
      settings.detail=.3;editor.changed();
      assert.equal(label.dataset.saveState,'pending');assert.equal(save.disabled,false);
      assert.equal(await editor.flush(),true);
      assert.equal(label.dataset.saveState,'saved');assert.equal(save.disabled,true);
      fail=true;settings.detail=.5;editor.changed();assert.equal(await editor.flush(),false);
      assert.equal(label.dataset.saveState,'error');assert.equal(save.disabled,false);
    ''')


def test_opening_and_failed_document_controls_explain_their_state():
    run("""
      require(require('node:path').join(require('node:path').dirname(process.argv[1]), 'interaction-state.js'));
      const control = () => {
        const attributes = new Map();
        return {
          disabled: false, dataset: {},
          getAttribute: key => attributes.get(key),
          setAttribute: (key, value) => attributes.set(key, value),
          removeAttribute: key => attributes.delete(key),
          replaceChildren() {}, appendChild() {},
        };
      };
      const ids = ['map-document-select', 'map-document-name', 'btn-map-document-restore'];
      const controls = Object.fromEntries(ids.map(id => [id, control()]));
      context.document.getElementById = id => controls[id];
      context.document.createElement = () => ({});

      function expectDisabled(reason) {
        for (const row of Object.values(controls)) {
          assert.equal(row.disabled, true);
          assert.equal(row.dataset.disabledReason, reason);
          assert.equal(row.getAttribute('aria-description'), reason);
        }
      }
      fail = true;
      const opening = editor.open();
      expectDisabled('Opening map documents…');
      await opening;
      expectDisabled('Choose Reopen saved to retry.');
      fail = false;
      await editor.open(true);
      for (const row of Object.values(controls)) {
        assert.equal(row.disabled, false);
        assert.equal(row.dataset.disabledReason, undefined);
        assert.equal(row.getAttribute('aria-description'), undefined);
      }
    """)


def test_close_reports_the_dirty_map_and_retries_without_changing_its_revision():
    run("""
      await editor.open();
      fail=true;settings.detail=.2;editor.changed();
      const issues=await CartoVoxClose.check();
      assert.equal(issues.length,1);
      assert.ok(issues[0].includes(calls[0].name));
      assert.ok(issues[0].includes('Render Studio'));
      fail=false;assert.deepEqual(await CartoVoxClose.check(true),[]);
      assert.equal(stored.get('first/composition').settings.detail,.2);
    """)
