/* Full rebuild review is independent of the current map's sculpt draft. */
'use strict';
(() => {
  const node = id => document.getElementById(id);
  const panel = node('rebuild-drafts-panel');
  if (!panel) return;
  let epoch = 0, refreshSequence = 0, busy = false, timer, retrySubmission = null;
  const renderKeys = new WeakMap();
  const owner = () => window.mapEditor?.currentWorldId;
  const message = text => {node('rebuild-draft-status').textContent = text;};
  const current = (world, ticket) => owner() === world && epoch === ticket;
  async function api(world, body) {
    const response = await fetch(`/api/worlds/${world}/rebuild-drafts`, {
      method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body), signal:AbortSignal.timeout(30000)});
    const data = await response.json();
    if (!response.ok) {const error=Error(data.error || 'The draft request failed.'); error.serverResponse=true; throw error;}
    return data;
  }
  function button(host, text, action, disabled = false) {
    const el = document.createElement('button'); el.type = 'button'; el.className = 'btn btn-ghost btn-sm'; el.textContent = text; el.disabled = disabled;
    el.addEventListener('click', action); host.append(el); return el;
  }
  function paragraph(host, text) {const el = document.createElement('p'); el.textContent = text; host.append(el);}
  async function act(world, row, action) {
    if (busy || owner() !== world) return;
    const ticket = epoch;
    if (action === 'accept' || action === 'discard') {
      const accepted = await window.AtlasEditorBridge?.requestConfirmation?.({
        title: action === 'accept' ? 'Save this rebuilt copy as a new world?' : 'Discard this comparison draft?',
        description: action === 'accept' ? 'The original world stays unchanged. This creates a separate world with the rebuilt results and copied project files. Existing scene links still point to the original. Your pending sculpt edits remain on the original.' : 'Remove this draft and its comparison files. Your original world and pending sculpt edits remain available.',
        confirmLabel: action === 'accept' ? 'Save rebuilt copy' : 'Discard draft'});
      if (!accepted || !current(world, ticket)) return;
    }
    busy = true; refreshSequence++; message('Updating draft…');
    try {await api(world, {action, id:row.id}); if (current(world,ticket)) message(action === 'accept' ? 'Rebuilt copy saved. Open it from this draft or the World Library.' : 'Draft updated.');}
    catch(error) {if(current(world,ticket)) message(error.message);}
    finally {busy = false; if(current(world,ticket)) await refresh(false);}
  }
  function render(world, rows) {
    const host = node('rebuild-draft-list'); const focused=host.contains(document.activeElement) ? document.activeElement : null; const previous=new Map([...host.children].map(el=>[el.dataset.id,el])); const content=document.createDocumentFragment();
    for (const row of rows.filter(row => row.status !== 'discarded')) {
      const prior=previous.get(row.id), key=JSON.stringify(row);
      if(prior && renderKeys.get(prior)===key) {content.append(prior); continue;}
      const card = document.createElement('details'); card.className = 'rebuild-draft-card'; card.dataset.id=row.id; renderKeys.set(card,key); card.open=prior?.open || false;
      const summary = document.createElement('summary'); summary.textContent = `${row.name} · ${row.status}${row.stale ? ' · source changed' : ''}`; card.append(summary);
      paragraph(card, `From revision ${row.active_revision} · ${new Date(row.created_at*1000).toLocaleString()}`);
      if (row.error) paragraph(card, row.error);
      if (row.stale) paragraph(card, 'The source changed since this draft began. It cannot be accepted; build a fresh draft to compare the current world.');
      if (row.status === 'queued' || row.status === 'building') paragraph(card, row.step || 'Building the isolated draft…');
      if (row.report) {
        paragraph(card, row.report.notice);
        const table = document.createElement('table');
        const caption = document.createElement('caption'); caption.textContent = 'Measured changes across the saved grid'; table.append(caption);
        const head = table.createTHead().insertRow(); for(const text of ['System','Changed cells','Range / detail']) {const th=document.createElement('th'); th.scope='col'; th.textContent=text; head.append(th);}
        const body = table.createTBody();
        for(const field of row.report.fields) {
          const tr=body.insertRow();
          const values=[field.label, field.available ? `${field.changed_cells.toLocaleString()} (${field.percent.toFixed(2)}%)` : 'Unavailable',
            field.available && field.unit ? `${field.minimum.toFixed(2)} to ${field.maximum.toFixed(2)} ${field.unit}; tolerance ${field.tolerance}` : field.available ? 'Cells with a different classification' : 'Missing or incompatible saved field'];
          values.forEach(text=>{const td=tr.insertCell(); td.textContent=text;});
        }
        card.append(table);
        for(const record of row.report.records) paragraph(card, `${record.label}: ${record.available ? record.changed ? 'saved collection changed' : 'unchanged' : 'comparison unavailable'}`);
        const maps=document.createElement('details'); const title=document.createElement('summary'); title.textContent='Compare map thumbnails'; maps.append(title);
        for(const pair of row.report.images) {
          const group=document.createElement('div'); group.className='rebuild-draft-images';
          for(const side of ['before','after']) {const figure=document.createElement('figure'); const img=document.createElement('img'); img.src=pair[side]; img.alt=`${pair.label} — ${side === 'before' ? 'original' : 'rebuilt draft'}`; const label=document.createElement('figcaption'); label.textContent=img.alt; figure.append(img,label); group.append(figure);}
          maps.append(group);
        }
        card.append(maps);
      }
      const actions=document.createElement('div'); actions.className='btn-row';
      if(row.status === 'ready') button(actions,'Save rebuilt copy',()=>act(world,row,'accept'),row.stale);
      if(row.status === 'accepted') {const link=document.createElement('a'); link.className='btn btn-ghost btn-sm'; link.href='/?scene_world='+encodeURIComponent(row.target_id); link.textContent='Open rebuilt copy'; actions.append(link);}
      else if(['building','queued'].includes(row.status)) button(actions,'Cancel draft build',()=>act(world,row,'cancel'));
      else button(actions,'Discard draft',()=>act(world,row,'discard'));
      card.append(actions); content.append(card);
    }
    host.replaceChildren(content);
    if(focused?.isConnected) focused.focus({preventScroll:true});
    if(!host.children.length) paragraph(host,'No comparison drafts yet. Your pending edits stay on the original until you choose what to keep.');
  }
  async function refresh(clearMessage = true) {
    clearTimeout(timer); const world=owner(), ticket=epoch, sequence=++refreshSequence;
    if(!world || !panel.open || busy) return;
    try {
      const data=await api(world,{action:'list'});
      if(!current(world,ticket) || sequence!==refreshSequence) return;
      render(world,data.drafts);
      if(clearMessage) message('Drafts refreshed. The original world is unchanged.');
      if(data.drafts.some(row=>['building','queued'].includes(row.status))) timer=setTimeout(()=>refresh(false),2500);
    } catch(error) {if(current(world,ticket) && sequence===refreshSequence) message(`Could not refresh drafts: ${error.message} Use Refresh drafts to retry.`);}
  }
  node('btn-build-draft').addEventListener('click',async()=>{
    if(busy || !owner()) return;
    const submission=window.mapEditor.rebuildSubmission(), world=owner(), ticket=epoch;
    const key=JSON.stringify(submission);
    const approved=await window.AtlasEditorBridge?.requestConfirmation?.({title:'Build a separate comparison draft?',
      description:'This runs the full simulation and copies the project files, which needs additional time and disk space. The original world stays unchanged. You will review completed results before saving a separate world.',confirmLabel:'Build comparison draft'});
    if(!approved || !current(world,ticket)) return;
    if(key!==JSON.stringify(window.mapEditor.rebuildSubmission())) {message('The edits changed during confirmation. Review them and try again.'); return;}
    busy=true; refreshSequence++; node('btn-build-draft').disabled=true; message('Starting isolated rebuild…');
    if(!retrySubmission || retrySubmission.key!==key) retrySubmission={key,id:crypto.randomUUID().replaceAll('-','')};
    try {const result=await api(world,{...submission,action:'start',id:retrySubmission.id}); retrySubmission=null; if(current(world,ticket)) message(['started','queued','building'].includes(result.status) ? 'Draft started. Pending edits remain on your original world.' : 'Previous request found. Review its status below; use Build comparison draft again for a new run.');}
    catch(error) {if(error.serverResponse) retrySubmission=null; if(current(world,ticket)) message(error.serverResponse ? error.message : `${error.message} Refresh drafts before retrying; the build may already have started.`);}
    finally {busy=false; node('btn-build-draft').disabled=false; if(current(world,ticket)) await refresh(false);}
  });
  node('btn-refresh-drafts').addEventListener('click',()=>refresh());
  panel.addEventListener('toggle',()=>{if(panel.open) refresh(); else clearTimeout(timer);});
  window.AtlasRebuildDrafts={worldChanged(){epoch++; clearTimeout(timer); retrySubmission=null; node('rebuild-draft-list').replaceChildren(); message(''); setTimeout(()=>refresh(),0);}};
})();
