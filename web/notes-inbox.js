/* Phone captures announce changes, then enter the same reviewed vault sync. */
(function(root,factory){const api=factory();if(typeof module!=='undefined'&&module.exports)module.exports=api;if(root)root.AtlasNotesInbox=api;
}(typeof globalThis!=='undefined'?globalThis:this,function(){
  'use strict';
  // Interface text in the reader's language (web/interface-language.js).
  const t=(key,values={})=>globalThis.AtlasInterfaceLanguage?.t?.(key,values)
    ??String(key).replace(/\{(\w+)\}/g,(match,name)=>(name in values?String(values[name]):match));
  function create(context){
    const doc=context.document,state=context.state,win=context.window;
    const el=id=>doc.getElementById(id);
    let timer=null,owner=null,last=null,sequence=0,mounted=false;
    const bridge=()=>win.pywebview?.api;
    function message(text){if(el('notes-inbox-status'))el('notes-inbox-status').textContent=text;}
    async function api(action,world){const response=await context.fetch(`/api/worlds/${encodeURIComponent(world)}/codex/vault-sync`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({action})});const data=await response.json();if(!response.ok)throw Error(data.error||t('The inbox could not be checked.'));return data;}
    async function check(action='inbox-status'){
      const world=state.activeWorldId,ticket=++sequence;if(!world){clear();return;}
      try{const data=await api(action,world);if(world!==state.activeWorldId||ticket!==sequence)return;
        const changed=last!==null&&last!==data.fingerprint;last=data.fingerprint;
        el('notes-inbox-path').textContent=data.path;
        el('notes-inbox-create').hidden=data.exists;
        el('notes-inbox-review').disabled=!data.files.length;
        el('notes-inbox-choose').disabled=!bridge()?.choose_notes_inbox;
        el('notes-inbox-open').disabled=!bridge()?.open_folder;
        message(data.exists?[changed?t('Inbox changed.'):'',data.files.length===1?t('1 note available to review.'):t('{count} notes available to review.',{count:data.files.length}),timer?t('Watching every 20 seconds.'):t('Watching is off.')].filter(Boolean).join(' '):t('Create the default inbox or choose a dedicated synced folder in the installed app.'));
      }catch(error){if(world===state.activeWorldId&&ticket===sequence){el('notes-inbox-review').disabled=true;message(error.message);}}
    }
    function stop(){if(timer!==null)win.clearInterval(timer);timer=null;owner=null;if(el('notes-inbox-watch'))el('notes-inbox-watch').checked=false;}
    function watch(){stop();if(!state.activeWorldId)return;owner=state.activeWorldId;el('notes-inbox-watch').checked=true;timer=win.setInterval(()=>{if(state.activeWorldId!==owner){clear();return;}if(doc.visibilityState!=='hidden')check();},20000);check();}
    async function native(method){const world=state.activeWorldId;try{const api=bridge();if(!api?.[method])throw Error(t('Choose/open folders in the installed desktop app.'));const result=await api[method](...(method==='open_folder'?['inbox']:[]));if(world!==state.activeWorldId)return;if(result.cancelled){message(t('Inbox folder choice cancelled.'));return;}if(!result.ok)throw Error(result.error||t('The inbox folder action failed.'));last=null;await check();}catch(error){if(world===state.activeWorldId)message(error.message);}}
    function clear(){sequence++;stop();last=null;if(el('notes-inbox-path'))el('notes-inbox-path').textContent='';message(t('Open the inbox panel to check captures for this world.'));}
    function mount(){if(mounted)return;mounted=true;
      el('notes-inbox-panel')?.addEventListener('toggle',()=>{if(el('notes-inbox-panel').open)check();});
      el('notes-inbox-check')?.addEventListener('click',()=>check());
      el('notes-inbox-create')?.addEventListener('click',()=>check('inbox-create'));
      el('notes-inbox-watch')?.addEventListener('change',event=>{if(event.target.checked)watch();else{stop();check();}});
      el('notes-inbox-choose')?.addEventListener('click',()=>native('choose_notes_inbox'));
      el('notes-inbox-open')?.addEventListener('click',()=>native('open_folder'));
      el('notes-inbox-review')?.addEventListener('click',()=>{const vault=context.vault();vault.mount();vault.read(async()=>({inbox:true,label:'Notes inbox'}));});
      win.addEventListener('pagehide',stop);clear();
    }
    return{mount,check,clear};
  }
  return{create};
}));
