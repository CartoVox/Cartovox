/* Faith origins and language families, edited through the canon save/undo path. */
(function(root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  if (root) root.AtlasLineageEditor = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function() {
  'use strict';
  function layout(rows) {
    const positions = new Map(), levels = new Map(), pending = new Set(rows.map(r=>r.id));
    while (pending.size) {
      let progress = false;
      for (const row of rows) {
        if (!pending.has(row.id) || (row.parent_ids || []).some(p=>pending.has(p))) continue;
        const depth = Math.max(0, ...(row.parent_ids || []).map(p=>(levels.get(p) || 0)+1));
        levels.set(row.id, depth); pending.delete(row.id); progress = true;
      }
      if (!progress) break;
    }
    const counts = new Map();
    for (const row of rows) {
      const depth = levels.get(row.id) || 0, order = counts.get(depth) || 0;
      positions.set(row.id, {x: 20 + depth*230, y: 20 + order*76}); counts.set(depth, order+1);
    }
    return {positions, width: Math.max(300, ...[...positions.values()].map(p=>p.x+210)),
      height: Math.max(100, ...[...positions.values()].map(p=>p.y+66))};
  }
  function create({document: doc, state, fetch: request, escapeHtml: esc, save, suggestName}) {
    const node = id=>doc.getElementById(id);
    let data = null, epoch = 0, kind = 'religions', selected = null, mounted = false;
    const rows = ()=>data?.trees?.[kind] || [];
    const status = text=>{ node('le-tree-status').textContent = text; };
    const options = (list, current)=>list.map(r=>`<option value="${esc(r.id)}" ${r.id===current?'selected':''}>${esc(r.name)}</option>`).join('');
    function mount() {
      if (mounted) return true;
      const host = node('lore-editor-body'); if (!host) return false;
      mounted = true;
      const group = doc.createElement('details'); group.id='le-lineages'; group.className='le-group authoring-tool';
      group.innerHTML=`<summary>Religion &amp; language trees</summary>
        <div class="authoring-tool-body">
          <label>Tree <select id="le-tree-kind"><option value="religions">Religions</option><option value="languages">Languages</option></select></label>
          <p class="side-note">Trace origins, sects, families and dialects. Unconnected branches are roots; naming families group recorded speech communities.</p>
          <div id="le-tree-diagram" class="lineage-diagram" tabindex="0" aria-label="Scrollable hierarchy diagram"></div>
          <label>Branch <select id="le-tree-node"></select></label>
          <div class="btn-row"><button type="button" id="le-tree-new" class="btn btn-ghost btn-sm">Add branch</button><button type="button" id="le-tree-export" class="btn btn-ghost btn-sm">Export tree SVG</button></div>
          <label>Name <input id="le-tree-name" maxlength="120"></label>
          <label>Type <select id="le-tree-type"></select></label>
          <label>Parent branches <select id="le-tree-parents" multiple size="4"></select></label>
          <p class="side-note">Choose none for a root, or up to four origins. Use Ctrl/Cmd to select more than one.</p>
          <label>Description <textarea id="le-tree-description" rows="2" maxlength="2000"></textarea></label>
          <div class="btn-row"><button type="button" id="le-tree-suggest" class="btn btn-ghost btn-sm">Suggest names</button><button type="button" id="le-tree-save" class="btn btn-primary btn-sm">Save branch</button><button type="button" id="le-tree-remove" class="btn btn-ghost btn-sm">Remove added branch</button></div>
          <p id="le-tree-status" class="side-note" role="status"></p>
        </div>`;
      host.insertBefore(group, host.querySelector('.le-group'));
      node('btn-open-lineages')?.addEventListener('click',()=>{node('lore-editor').open=true;group.open=true;group.scrollIntoView({block:'start'});load();});
      group.addEventListener('toggle', ()=>{ if (group.open) load(); });
      node('le-tree-kind').addEventListener('change', ()=>{kind=node('le-tree-kind').value; selected=null; render();});
      node('le-tree-node').addEventListener('change', ()=>{ selected=node('le-tree-node').value; fill(); draw(); });
      node('le-tree-new').addEventListener('click', ()=>{selected=null;fill();status('New branch: save to add it to this world.');node('le-tree-name').focus();});
      node('le-tree-save').addEventListener('click', keep);
      node('le-tree-remove').addEventListener('click', remove);
      node('le-tree-suggest').addEventListener('click', ()=>{
        const world=state.activeWorldId;
        suggestName?.({name:node('le-tree-name').value, kind:'realm'}, suggestion=>{
          if(world===state.activeWorldId) node('le-tree-name').value=suggestion.name;
        });
      });
      node('le-tree-export').addEventListener('click', ()=>{
        const svg=node('le-tree-diagram').querySelector('svg'); if(!svg)return;
        const blob=new Blob([new XMLSerializer().serializeToString(svg)],{type:'image/svg+xml'});
        download(blob, `${kind}-tree.svg`);
      });
      const choose = target=>{const id=target.closest('[data-tree-node]')?.dataset.treeNode;if(!id)return;selected=id;fill();draw();node('le-tree-name').focus();};
      node('le-tree-diagram').addEventListener('click', e=>choose(e.target));
      node('le-tree-diagram').addEventListener('keydown', e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();choose(e.target);}});
      new MutationObserver(()=>{if(group.open)load();}).observe(node('le-realm-select'),{childList:true});
      return true;
    }
    function download(blob, filename) {
      const url=URL.createObjectURL(blob), link=doc.createElement('a');link.href=url;link.download=filename;link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
    }
    function draw() {
      const list=rows(), {positions,width,height}=layout(list);
      if(!list.length){node('le-tree-diagram').innerHTML='<p class="side-note">No branches recorded. Add a branch to start this tree.</p>';return;}
      const links=list.flatMap(row=>(row.parent_ids||[]).map(parent=>{
        const a=positions.get(parent), b=positions.get(row.id);if(!a||!b)return '';
        return `<path d="M${a.x+200},${a.y+26} C${a.x+215},${a.y+26} ${b.x-15},${b.y+26} ${b.x},${b.y+26}" fill="none" stroke="#99866d" stroke-width="1.5"/>`;
      })).join('');
      const branches=list.map(row=>{
        const {x,y}=positions.get(row.id), text=row.name.length>25?row.name.slice(0,24)+'…':row.name;
        return `<g transform="translate(${x} ${y})" data-tree-node="${esc(row.id)}" role="button" tabindex="0" aria-label="Edit ${esc(row.name)}" style="cursor:pointer">
          <title>${esc(row.name)} · ${esc(row.kind)}${row.suggested?' · suggestion':''}</title><rect width="200" height="54" rx="7" fill="${row.id===selected?'#f0dfb4':'#f3efe6'}" stroke="#99866d"/>
          <text x="10" y="22" font-family="sans-serif" font-size="13" fill="#28231c">${esc(text)}</text><text x="10" y="41" font-family="sans-serif" font-size="11" fill="#655b4d">${esc(row.kind)}${row.suggested?' · suggestion':''}</text></g>`;
      }).join('');
      node('le-tree-diagram').innerHTML=`<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}" viewBox="0 0 ${width} ${height}" aria-label="${kind==='religions'?'Religion':'Language'} hierarchy">${links}${branches}</svg>`;
    }
    function fill() {
      const current=rows().find(r=>r.id===selected);
      node('le-tree-node').value=current?.id||'';
      node('le-tree-name').value=current?.name||'';node('le-tree-description').value=current?.description||'';
      const type=current?.kind||(kind==='languages'?'Language':'Faith');
      node('le-tree-type').innerHTML=(data?.kinds?.[kind]||[]).map(k=>`<option ${k===type?'selected':''}>${esc(k)}</option>`).join('');
      node('le-tree-parents').innerHTML=options(rows().filter(r=>r.id!==selected));
      for(const option of node('le-tree-parents').options)option.selected=(current?.parent_ids||[]).includes(option.value);
      node('le-tree-save').disabled=!state.activeWorldId;
      node('le-tree-remove').disabled=!current?.authored || !(state.loreOverrides?.lineages?.[kind]?.added||[]).some(r=>r.id===selected);
    }
    function render() {
      node('le-tree-node').innerHTML='<option value="">New branch</option>'+options(rows(),selected);
      if(!rows().some(r=>r.id===selected))selected=rows()[0]?.id||null;
      fill();draw();if(data?.warnings?.length)status(data.warnings.join(' '));
    }
    async function load() {
      if(!mount()||!state.activeWorldId)return;
      const world=state.activeWorldId, version=++epoch;
      try {const response=await request(`/api/worlds/${encodeURIComponent(world)}/lineages`);const value=await response.json();
        if(world!==state.activeWorldId||version!==epoch)return;
        if(!response.ok)throw Error(value.error||'The trees could not be read');data=value;render();
      }catch(error){if(version===epoch)status(error.message);}
    }
    async function keep() {
      if(!state.activeWorldId)return;
      const name=node('le-tree-name').value.trim();if(!name){status('Give this branch a name.');return;}
      const world=state.activeWorldId, treeKind=kind, previousSelection=selected;
      const fields={name,kind:node('le-tree-type').value,parent_ids:[...node('le-tree-parents').selectedOptions].map(o=>o.value),description:node('le-tree-description').value.trim()};
      if(fields.parent_ids.length>4){status('Choose up to four parent branches.');return;}
      const pending=[...fields.parent_ids], seen=new Set();
      while(selected&&pending.length){
        const parent=pending.pop();
        if(parent===selected){status('A hierarchy cannot contain a cycle or be its own ancestor. Choose another parent.');return;}
        if(seen.has(parent))continue;seen.add(parent);pending.push(...(rows().find(r=>r.id===parent)?.parent_ids||[]));
      }
      const before=JSON.parse(JSON.stringify(state.loreOverrides||{}));
      state.loreOverrides ||= {};state.loreOverrides.lineages ||= {};
      const record=state.loreOverrides.lineages[treeKind] ||= {added:[],edits:{}};
      const added=(record.added||[]).find(r=>r.id===selected);
      if(added)Object.assign(added,fields);
      else if(selected){
        (record.edits ||= {})[selected]=fields;
      }
      else {selected='author_'+crypto.randomUUID();(record.added ||= []).push({id:selected,...fields});}
      if(treeKind==='religions'){
        state.loreOverrides.renames ||= {};state.loreOverrides.renames.religions ||= {};
        state.loreOverrides.renames.religions[selected]=name;
      }
      node('le-tree-save').disabled=true;
      const ok=await save(`the ${treeKind==='religions'?'religion':'language'} branch ${name}`);
      if(state.activeWorldId!==world)return;
      if(!ok){state.loreOverrides=before;selected=previousSelection;status('Branch not saved. Check the canon editor message; ancestry loops are not allowed.');node('le-tree-save').disabled=false;return;}
      await load();status(`Saved ${name}.`);
    }
    async function remove() {
      const record=state.loreOverrides?.lineages?.[kind], branch=record?.added?.find(r=>r.id===selected);
      if(!branch)return;
      const world=state.activeWorldId, before=JSON.parse(JSON.stringify(state.loreOverrides)), identifier=selected;
      record.added=record.added.filter(r=>r.id!==identifier);delete record.edits?.[identifier];
      if(kind==='religions')delete state.loreOverrides.renames?.religions?.[identifier];
      for(const child of rows().filter(r=>(r.parent_ids||[]).includes(identifier))){
        const parents=child.parent_ids.filter(id=>id!==identifier), added=record.added.find(r=>r.id===child.id);
        if(added)added.parent_ids=parents;
        else (record.edits||={})[child.id]={...(record.edits?.[child.id]||{}),parent_ids:parents};
      }
      node('le-tree-remove').disabled=true;
      const ok=await save(`removing the branch ${branch.name}`);
      if(world!==state.activeWorldId)return;
      if(!ok){state.loreOverrides=before;fill();status('The branch was not removed. Check the canon editor message.');return;}
      selected=null;await load();status(`Removed ${branch.name}; its children keep their other parents. Undo is available in the canon editor.`);
    }
    return {mount,load,render,layout};
  }
  return {create,layout};
}));
