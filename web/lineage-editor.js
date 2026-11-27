/* Faith origins and language families, edited through the canon save/undo path. */
(function(root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  if (root) root.AtlasLineageEditor = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function() {
  'use strict';
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  function layout(rows, {vertical = false, columns = 2} = {}) {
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
    const counts = new Map(), totals = new Map(), depthY = new Map();
    if(vertical){
      for(const row of rows){const depth=levels.get(row.id)||0;totals.set(depth,(totals.get(depth)||0)+1);}
      let y=20;
      for(const depth of [...totals.keys()].sort((a,b)=>a-b)){depthY.set(depth,y);y+=Math.ceil(totals.get(depth)/columns)*76+28;}
    }
    for (const row of rows) {
      const depth = levels.get(row.id) || 0, order = counts.get(depth) || 0;
      positions.set(row.id, vertical ? {x: 20 + (order%columns)*230, y: depthY.get(depth) + Math.floor(order/columns)*76}
        : {x: 20 + depth*230, y: 20 + order*76}); counts.set(depth, order+1);
    }
    return {positions, width: Math.max(vertical?240:300, ...[...positions.values()].map(p=>p.x+(vertical?220:210))),
      height: Math.max(100, ...[...positions.values()].map(p=>p.y+66))};
  }
  function create({document: doc, state, fetch: request, escapeHtml: esc, save, suggestName}) {
    const node = id=>doc.getElementById(id);
    let data = null, epoch = 0, kind = 'religions', selected = null, mounted = false;
    let zoom = null, loadedWorld = null, diagramColumns = 1;
    const rows = ()=>data?.trees?.[kind] || [];
    const status = (text, values)=>{ node('le-tree-status').textContent = t(text, values); };
    const options = (list, current)=>list.map(r=>`<option value="${esc(r.id)}" ${r.id===current?'selected':''}>${esc(r.name)}</option>`).join('');
    function mount() {
      if (mounted) return true;
      const host = node('lore-editor-body'); if (!host) return false;
      mounted = true;
      const group = doc.createElement('details'); group.id='le-lineages'; group.className='le-group authoring-tool';
      group.innerHTML=`<summary data-i18n="Religion &amp; language trees">Religion &amp; language trees</summary>
        <div class="authoring-tool-body">
          <div class="lineage-toolbar">
            <label data-i18n="Tree">Tree <select id="le-tree-kind"><option value="religions" data-i18n="Religions">Religions</option><option value="languages" data-i18n="Languages">Languages</option></select></label>
            <button type="button" id="le-tree-export" class="btn btn-ghost btn-sm" data-i18n="Export tree SVG">Export tree SVG</button>
          </div>
          <figure class="lineage-preview">
            <figcaption><span data-i18n="Origins &amp; branches">Origins &amp; branches</span><span id="le-tree-count" class="side-note"></span></figcaption>
            <div class="lineage-view-tools" role="group" aria-label="Tree view" data-i18n-attrs="aria-label">
              <span class="side-note" data-i18n="Select a branch to edit it.">Select a branch to edit it.</span>
              <button type="button" class="btn btn-ghost btn-sm" data-tree-zoom="out" aria-label="Zoom out of tree" data-i18n-attrs="aria-label">−</button>
              <button type="button" class="btn btn-ghost btn-sm" data-tree-zoom="in" aria-label="Zoom into tree" data-i18n-attrs="aria-label">+</button>
              <button type="button" class="btn btn-ghost btn-sm" data-tree-zoom="fit" data-i18n="Fit tree">Fit tree</button>
            </div>
            <div id="le-tree-diagram" class="lineage-diagram" role="region" tabindex="0" aria-label="Scrollable hierarchy diagram" data-i18n-attrs="aria-label"></div>
          </figure>
          <section class="lineage-inspector" aria-labelledby="le-tree-heading">
            <header class="lineage-inspector-head"><h4 id="le-tree-heading" data-i18n="Edit branch">Edit branch</h4><button type="button" id="le-tree-new" class="btn btn-ghost btn-sm" data-i18n="Add branch">Add branch</button></header>
            <label data-i18n="Branch">Branch <select id="le-tree-node"></select></label>
            <div class="lore-form-grid">
              <label data-i18n="Name">Name <input id="le-tree-name" maxlength="120"></label>
              <label data-i18n="Type">Type <select id="le-tree-type"></select></label>
            </div>
            <fieldset class="lineage-parents"><legend data-i18n="Parent branches">Parent branches <span id="le-tree-parent-count"></span></legend>
              <p class="side-note" data-i18n="Choose up to four origins. Leave all unchecked for a root.">Choose up to four origins. Leave all unchecked for a root.</p>
              <div id="le-tree-parent-options"></div>
              <select id="le-tree-parents" multiple hidden aria-hidden="true" tabindex="-1"></select>
            </fieldset>
            <label data-i18n="Description">Description <textarea id="le-tree-description" rows="3" maxlength="2000" placeholder="Its origins, beliefs or speech communities" data-i18n-attrs="placeholder"></textarea></label>
            <button type="button" id="le-tree-suggest" class="btn btn-ghost btn-sm" data-i18n="Suggest names">Suggest names</button>
          </section>
          <div class="lore-section-footer">
            <div class="btn-row"><button type="button" id="le-tree-save" class="btn btn-primary btn-sm" data-i18n="Save branch">Save branch</button><button type="button" id="le-tree-remove" class="btn btn-ghost btn-sm" data-i18n="Remove added branch">Remove added branch</button></div>
            <p id="le-tree-status" class="side-note" role="status"></p>
          </div>
        </div>`;
      host.insertBefore(group, host.querySelector('.le-group'));
      node('btn-open-lineages')?.addEventListener('click',()=>{node('lore-editor').open=true;group.open=true;group.scrollIntoView({block:'start'});load();});
      group.addEventListener('toggle', ()=>{ if (group.open) load(); });
      node('le-tree-kind').addEventListener('change', ()=>{kind=node('le-tree-kind').value; selected=null; zoom=null; render();});
      node('le-tree-node').addEventListener('change', ()=>{ selected=node('le-tree-node').value; fill(); draw(); });
      node('le-tree-new').addEventListener('click', ()=>{selected=null;fill();status('New branch: save to add it to this world.');node('le-tree-name').focus();});
      node('le-tree-save').addEventListener('click', keep);
      node('le-tree-remove').addEventListener('click', remove);
      node('le-tree-parent-options').addEventListener('change', event=>{
        const box=event.target.closest('[data-tree-parent]');if(!box)return;
        const option=[...node('le-tree-parents').options].find(o=>o.value===box.dataset.treeParent);
        if(option)option.selected=box.checked;
        syncParents();
      });
      node('le-tree-parents').addEventListener('change', syncParents);
      group.querySelectorAll('[data-tree-zoom]').forEach(button=>button.addEventListener('click',()=>{
        const svg=node('le-tree-diagram').querySelector('svg');if(!svg)return;
        if(button.dataset.treeZoom==='fit')zoom=null;
        else zoom=Math.max(.25,Math.min(2,(zoom??fitScale(svg))*(button.dataset.treeZoom==='in'?1.25:.8)));
        sizeDiagram();
      }));
      node('le-tree-suggest').addEventListener('click', ()=>{
        const world=state.activeWorldId;
        suggestName?.({name:node('le-tree-name').value, kind:'realm'}, suggestion=>{
          if(world===state.activeWorldId) node('le-tree-name').value=suggestion.name;
        });
      });
      node('le-tree-export').addEventListener('click', ()=>{
        const svg=node('le-tree-diagram').querySelector('svg'); if(!svg)return;
        // Resolve the current theme into a full-size, self-contained export.
        // UI zoom and stylesheet tokens must not travel as dependencies.
        const copy=svg.cloneNode(true), win=doc.defaultView;
        copy.setAttribute('width',svg.dataset.width);copy.setAttribute('height',svg.dataset.height);
        const originals=svg.querySelectorAll('path, rect, text'), clones=copy.querySelectorAll('path, rect, text');
        originals.forEach((element,index)=>{
          const style=win.getComputedStyle(element);
          for(const property of ['fill','stroke','stroke-width','font-family','font-size','font-weight'])clones[index].setAttribute(property,style.getPropertyValue(property));
        });
        const background=doc.createElementNS('http://www.w3.org/2000/svg','rect');
        background.setAttribute('width',svg.dataset.width);background.setAttribute('height',svg.dataset.height);
        background.setAttribute('fill',win.getComputedStyle(node('le-tree-diagram')).backgroundColor);copy.prepend(background);
        const blob=new Blob([new XMLSerializer().serializeToString(copy)],{type:'image/svg+xml'});
        download(blob, `${kind}-tree.svg`);
      });
      const choose = target=>{const id=target.closest('[data-tree-node]')?.dataset.treeNode;if(!id)return;selected=id;fill();draw();node('le-tree-name').focus();};
      node('le-tree-diagram').addEventListener('click', e=>choose(e.target));
      node('le-tree-diagram').addEventListener('keydown', e=>{if((e.key==='Enter'||e.key===' ')&&e.target.closest('[data-tree-node]')){e.preventDefault();choose(e.target);}});
      if(doc.defaultView.ResizeObserver){
        const resize=new doc.defaultView.ResizeObserver(sizeDiagram);
        resize.observe(node('le-tree-diagram'));resize.observe(node('le-tree-heading'));
      }
      new MutationObserver(()=>{if(group.open)load();}).observe(node('le-realm-select'),{childList:true});
      return true;
    }
    function download(blob, filename) {
      const url=URL.createObjectURL(blob), link=doc.createElement('a');link.href=url;link.download=filename;link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
    }
    function fitScale(svg) {
      return Math.min(1,Math.max(1,node('le-tree-diagram').clientWidth)/Number(svg.dataset.width),300/Number(svg.dataset.height));
    }
    function sizeDiagram() {
      const svg=node('le-tree-diagram').querySelector('svg');if(!svg)return;
      if((node('le-tree-diagram').clientWidth>=470?2:1)!==diagramColumns){draw();return;}
      const scale=zoom??fitScale(svg);
      svg.setAttribute('width',Math.round(Number(svg.dataset.width)*scale));
      svg.setAttribute('height',Math.round(Number(svg.dataset.height)*scale));
      svg.querySelectorAll('[data-tree-label]').forEach(text=>{
        const label=text.dataset.treeLabel;text.textContent=label;
        if(text.getComputedTextLength()<=180)return;
        let low=0,high=label.length;
        while(low+1<high){
          const mid=Math.floor((low+high)/2);text.textContent=label.slice(0,mid)+'…';
          if(text.getComputedTextLength()>180)high=mid;else low=mid;
        }
        text.textContent=label.slice(0,low)+'…';
      });
    }
    function syncParents() {
      const parents=new Set([...node('le-tree-parents').selectedOptions].map(o=>o.value));
      node('le-tree-parent-options').querySelectorAll('[data-tree-parent]').forEach(box=>{
        box.checked=parents.has(box.dataset.treeParent);box.disabled=!box.checked&&parents.size>=4;
      });
      node('le-tree-parent-count').textContent=`${parents.size} / 4`;
    }
    function syncBranchControls() {
      const current=rows().find(r=>r.id===selected);
      node('le-tree-save').disabled=!state.activeWorldId;
      node('le-tree-remove').disabled=!current?.authored || !(state.loreOverrides?.lineages?.[kind]?.added||[]).some(r=>r.id===selected);
      syncParents();
    }
    function draw() {
      diagramColumns=node('le-tree-diagram').clientWidth>=470?2:1;
      const list=rows(), {positions,width,height}=layout(list,{vertical:true,columns:diagramColumns});
      node('le-tree-count').textContent=list.length===1?t('1 branch'):t('{count} branches',{count:list.length});
      if(!list.length){node('le-tree-diagram').innerHTML='<p class="side-note" data-i18n="No branches recorded. Add a branch to start this tree.">No branches recorded. Add a branch to start this tree.</p>';return;}
      const links=list.flatMap(row=>(row.parent_ids||[]).map(parent=>{
        const a=positions.get(parent), b=positions.get(row.id);if(!a||!b)return '';
        return `<path class="lineage-link" d="M${a.x+100},${a.y+54} C${a.x+100},${a.y+79} ${b.x+100},${b.y-25} ${b.x+100},${b.y}"/>`;
      })).join('');
      const branches=list.map(row=>{
        /* An unanswered faith question says so, as its Compendium page does. */
        const {x,y}=positions.get(row.id), type=row.question?t('Faith question · unwritten'):row.kind+(row.suggested?` · ${t('suggestion')}`:'');
        return `<g class="lineage-node${row.id===selected?' is-selected':''}" transform="translate(${x} ${y})" data-tree-node="${esc(row.id)}" role="button" tabindex="0" aria-label="${esc(t('Edit {name}',{name:row.name}))}" aria-pressed="${row.id===selected}">
          <title>${esc(row.name)} · ${esc(type)}</title><rect width="200" height="54" rx="7"/>
          <text class="lineage-node-name" data-tree-label="${esc(row.name)}" x="10" y="22">${esc(row.name)}</text><text class="lineage-node-type" data-tree-label="${esc(type)}" x="10" y="41">${esc(type)}</text></g>`;
      }).join('');
      node('le-tree-diagram').innerHTML=`<svg xmlns="http://www.w3.org/2000/svg" data-width="${width}" data-height="${height}" width="${width}" height="${height}" viewBox="0 0 ${width} ${height}" role="group" aria-label="${esc(kind==='religions'?t('Religion hierarchy'):t('Language hierarchy'))}">${links}${branches}</svg>`;
      sizeDiagram();
    }
    function fill() {
      const current=rows().find(r=>r.id===selected);
      node('le-tree-heading').textContent=current?t('Edit branch'):t('New branch');
      node('le-tree-node').value=current?.id||'';
      node('le-tree-name').value=current?.name||'';node('le-tree-description').value=current?.description||'';
      const type=current?.kind||(kind==='languages'?'Language':'Faith');
      node('le-tree-type').innerHTML=(data?.kinds?.[kind]||[]).map(k=>`<option ${k===type?'selected':''}>${esc(k)}</option>`).join('');
      node('le-tree-parents').innerHTML=options(rows().filter(r=>r.id!==selected));
      for(const option of node('le-tree-parents').options)option.selected=(current?.parent_ids||[]).includes(option.value);
      node('le-tree-parent-options').innerHTML=rows().filter(r=>r.id!==selected).map(r=>`<label class="lineage-parent"><input type="checkbox" data-tree-parent="${esc(r.id)}"><span>${esc(r.name)}<small>${esc(r.kind)}</small></span></label>`).join('')||'<p class="side-note" data-i18n="No other branches yet. This branch starts a tree.">No other branches yet. This branch starts a tree.</p>';
      syncBranchControls();
    }
    function render() {
      node('le-tree-node').innerHTML='<option value="" data-i18n="New branch">New branch</option>'+options(rows(),selected);
      if(!rows().some(r=>r.id===selected))selected=rows()[0]?.id||null;
      fill();draw();if(data?.warnings?.length)status(data.warnings.join(' '));
    }
    async function load() {
      if(!mount()||!state.activeWorldId)return;
      const world=state.activeWorldId, version=++epoch;
      try {const response=await request(`/api/worlds/${encodeURIComponent(world)}/lineages`);const value=await response.json();
        if(world!==state.activeWorldId||version!==epoch)return;
        if(!response.ok)throw Error(value.error||t('The trees could not be read'));
        const unchanged=loadedWorld===world&&JSON.stringify(data)===JSON.stringify(value);
        if(loadedWorld!==world){selected=null;zoom=null;}
        loadedWorld=world;data=value;
        if(!unchanged)render();else {syncBranchControls();sizeDiagram();}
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
      await load();status('Saved {name}.',{name});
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
      selected=null;await load();status('Removed {name}; its children keep their other parents. Undo is available in the canon editor.',{name:branch.name});
    }
    return {mount,load,render,layout};
  }
  return {create,layout};
}));
