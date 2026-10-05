/* Reviewed local cave authoring from the inspected saved rock cell. */
(function (root) {
  'use strict';
  function create(context) {
    let cleanup = null;
    function dispose() { cleanup?.(); cleanup = null; }
    function mount(host, point, reading) {
      dispose(); if (!host) return;
      const worldId = context.state.activeWorldId, escape = context.escapeHtml;
      let live = true, busy = false, proposal = null, imageUrl = null, requestId = null;
      const owned = () => live && host.isConnected && context.state.activeWorldId === worldId;
      const candidate = ['limestone','reef_limestone','dolostone','chalk','marble','basalt'].includes(reading?.rock_key);
      host.innerHTML = `<details class="rock-editor cave-generator"><summary data-i18n="Create a cave or dungeon">Create a cave or dungeon</summary>
        <p class="cell-grid-note">${escape(reading?.rock || 'Unknown rock')} · ${escape(reading?.rock_source || 'No reading')}. Seeded fictional plans use limestone and other carbonate rocks for karst, or basalt for lava tubes. They do not establish a real cave or its stability.</p>
        ${candidate ? `<form data-cave-form class="rock-region-form">
          <div class="rock-editor-field"><label for="cave-name" data-i18n="Scene name">Scene name</label><input id="cave-name" name="name" aria-label="Scene name" maxlength="80" placeholder="Optional name" data-i18n-attrs="aria-label"></div>
          ${[['seed','Seed',1,0,2147483647],['rooms','Chambers',10,6,24],['size_m','Map width (m)',80,40,200],['ruins','Ruined chambers',0,0,6]].map(([key,label,value,min,max]) => `<div class="rock-editor-field"><label for="cave-${key}">${label}</label><input id="cave-${key}" name="${key}" aria-label="${label}" type="number" value="${value}" min="${min}" max="${max}" step="1" required></div>`).join('')}
          <div class="rock-editor-actions"><button type="submit" class="btn btn-ghost btn-sm" data-i18n="Preview cave">Preview cave</button><button type="button" class="btn btn-primary btn-sm" data-cave-create disabled data-i18n="Create editable scene">Create editable scene</button></div></form>` : '<p class="cell-grid-note">Inspect a land cell with carbonate rock or basalt. Authored rock regions also work.</p>'}
        <p data-cave-status role="status" aria-live="polite"></p><figure data-cave-preview hidden></figure><p data-cave-open></p></details>`;
      const status=host.querySelector('[data-cave-status]'), figure=host.querySelector('[data-cave-preview]');
      const save=host.querySelector('[data-cave-create]');
      function clear() {
        proposal=null; requestId=null; if(imageUrl) URL.revokeObjectURL(imageUrl); imageUrl=null;
        figure.hidden=true; if(save) save.disabled=true;
      }
      function setBusy(value) {
        busy=value; host.setAttribute('aria-busy',String(value));
        host.querySelectorAll('input,button').forEach(node=>{node.disabled=value;});
        if(save) save.disabled=value || !proposal;
      }
      async function act(action) {
        if(busy || !owned()) return;
        const form=host.querySelector('[data-cave-form]'); if(!form?.reportValidity()) return;
        let body;
        if(action==='preview') {
          const values=new FormData(form); body={lat:point.lat,lon:point.lon,name:values.get('name')};
          ['seed','rooms','size_m','ruins'].forEach(key=>{body[key]=Number(values.get(key));}); clear();
        } else { if(!proposal) return; body={...proposal.body,token:proposal.token,request_id:requestId}; }
        setBusy(true); status.textContent=action==='preview'?'Drawing the cave…':'Saving the scene…';
        try {
          const response=await context.fetch(`/api/worlds/${encodeURIComponent(worldId)}/cave-scene`,{
            method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({...body,action})});
          const result=await response.json();
          if(!response.ok) { if(response.status===409 && owned()) clear(); throw new Error(result.error || 'Could not save the cave'); }
          if(!owned()) return;
          if(action==='preview') {
            proposal={body,token:result.token}; requestId=crypto.randomUUID().replaceAll('-','');
            imageUrl=URL.createObjectURL(new Blob([result.svg],{type:'image/svg+xml'}));
            const img=document.createElement('img'); img.src=imageUrl; img.alt='Proposed connected cave floor and ruined chambers';
            const caption=document.createElement('figcaption'); caption.textContent=`${result.record.kind==='karst'?'Karst cave':'Lava tube'} · ${body.rooms} chamber centres · ${body.size_m} m width · ${result.record.source.rock}`;
            figure.replaceChildren(img,caption); figure.hidden=false; status.textContent=result.note;
          } else {
            const link=document.createElement('a'); link.href=result.url; link.textContent='Open generated scene';
            host.querySelector('[data-cave-open]').replaceChildren(link); proposal=null;
            status.textContent=result.reused?'This reviewed scene was already saved. Open it to keep editing.':'Scene saved. Edit its floor, walls, masonry and grid in Scene Studio.';
          }
        } catch(error) { if(owned()) { status.textContent=error.message; if(action==='preview') clear(); } }
        finally { if(owned()) setBusy(false); }
      }
      const submit=event=>{event.preventDefault();void act('preview');};
      const input=()=>{clear();status.textContent='Options changed. Preview again before saving.';};
      const click=()=>void act('create');
      host.querySelector('form')?.addEventListener('submit',submit);
      host.addEventListener('input',input);host.addEventListener('change',input);save?.addEventListener('click',click);
      cleanup=()=>{live=false;clear();host.querySelector('form')?.removeEventListener('submit',submit);host.removeEventListener('input',input);host.removeEventListener('change',input);save?.removeEventListener('click',click);};
    }
    return Object.freeze({mount,dispose});
  }
  root.AtlasCaveScenes=Object.freeze({create});
}(globalThis));
