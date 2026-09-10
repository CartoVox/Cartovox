/* Correspondence evidence and reversible identity decisions. Detailed evidence stays behind each row. */
'use strict';
(() => {
  const labels={unchanged:'Unchanged match',changed:'Changed match',possible:'Possible match / incomplete evidence',original_only:'Unmatched original',rebuilt_only:'Unmatched rebuilt'};
  const pageSize=20;
  function text(host,tag,value) {const el=document.createElement(tag); el.textContent=value; host.append(el); return el;}
  function render(host,report,id,options={}) {
    const section=document.createElement('details'); section.className='rebuild-continuity';
    text(section,'summary','Which settlements and routes carried over?'); host.append(section);
    let data=report.continuity;
    if(!data) {text(section,'p','Individual correspondence is unavailable for this older report. Build a new comparison draft to include it. The existing table and save-copy workflow remain available.'); return;}
    const editable=options.editable && data.identity_review_version===1;
    if(data.identity_review_version===1) text(section,'p',editable ? 'Confirm a pair to keep its identity in the rebuilt copy. Rejected or unreviewed pairs get separate identities. Choose Every result to review unchanged pairs too.' : 'Saved identity decisions are read-only for this draft.');
    else text(section,'p','Identity decisions need a new comparison draft; this older report remains readable.');
    const reviewMessage=text(section,'p',''); reviewMessage.setAttribute('role','status'); reviewMessage.setAttribute('aria-label','Identity review status'); reviewMessage.className='identity-review-status';
    const counts=data.counts || {};
    text(section,'p',Object.entries(labels).map(([key,label])=>`${label}: ${counts[key] || 0}`).join(' · '));
    const help=document.createElement('details'); text(help,'summary','How these matches are judged'); text(help,'p',data.notice); section.append(help);
    if(data.missing_settlement_groups.length) text(section,'p',`Unavailable on one or both sides: ${data.missing_settlement_groups.join(', ')}. These groups are excluded, not counted as missing settlements.`);
    if(!data.routes_available) text(section,'p','Route comparison unavailable: one or both saved route exports are missing.');
    if(data.invalid_records) text(section,'p',`${data.invalid_records} malformed records were excluded from comparison.`);
    if(!data.radius_km) text(section,'p','The original world radius is unavailable. Distance-based name matching is disabled.');
    function control(caption,tag) {const label=text(section,'label',caption); const el=document.createElement(tag); el.id=`continuity-${id}-${caption.replaceAll(' ','-')}`; label.htmlFor=el.id; section.append(el);return el;}
    const search=control('Find a place or route','input'); search.type='search'; search.placeholder='Search names, endpoints or matching evidence';
    const kind=control('Record type','select');
    for(const [value,label] of [['all','Settlements and routes'],['settlement','Settlements'],['route','Routes']]) {const option=text(kind,'option',label); option.value=value;}
    const status=control('Show results','select');
    for(const [value,label] of [['changes','Changes and unmatched'],['all','Every result'],...Object.entries(labels),['unreviewed','Not reviewed yet'],['confirm','Confirmed identities'],['reject','Rejected matches']]) {const option=text(status,'option',label); option.value=value;}
    const reviewTotals=text(section,'p','');
    const bulk=text(section,'button','Confirm unchanged pairs on this page'); bulk.type='button';bulk.className='btn btn-ghost btn-sm';bulk.hidden=!editable;
    const summary=text(section,'p',''); summary.setAttribute('role','status'); summary.setAttribute('aria-label','Correspondence results');
    const list=document.createElement('div'); list.className='continuity-results'; section.append(list);
    const nav=document.createElement('div'); nav.className='btn-row'; section.append(nav);
    const prev=text(nav,'button','Previous results'), next=text(nav,'button','Next results');
    for(const button of [prev,next]) {button.type='button';button.className='btn btn-ghost btn-sm';}
    const download=text(section,'a','Download correspondence JSON'); download.className='btn btn-ghost btn-sm';
    download.href='data:application/json;charset=utf-8,'+encodeURIComponent(JSON.stringify(data,null,2)); download.download=`rebuild-${id}-correspondence.json`;
    let page=0, ready=false, saving=false, visible=[];
    async function save(changes,focusKey) {
      if(saving) return; saving=true; reviewMessage.textContent='Saving identity review…';
      section.querySelectorAll('button').forEach(button=>{button.disabled=true;});
      try {data=await options.save({changes,review_version:data.review_version}); reviewMessage.textContent='Identity review saved. Your original world is unchanged.';}
      catch(error) {reviewMessage.textContent=`${error.message} Refresh drafts to reload saved decisions before retrying.`;}
      finally {saving=false;draw();const row=[...list.children].find(item=>item.dataset.key===focusKey);if(row)row.querySelector('summary').focus();}
    }
    bulk.addEventListener('click',()=>save(visible.filter(row=>row.status==='unchanged' && row.reviewable && row.can_confirm && row.decision==='unreviewed').map(row=>({review_key:row.review_key,decision:'confirm'}))));
    function draw(reset=false) {
      if(reset) page=0;
      const query=search.value.trim().toLowerCase();
      const searchable=data.rows.map(row=>({row,search:JSON.stringify(row).toLowerCase()+' '+labels[row.status].toLowerCase()}));
      const rows=searchable.filter(({row,search:haystack})=>(kind.value==='all'||row.category===kind.value) && (status.value==='all'||status.value==='changes'&&row.status!=='unchanged'||row.status===status.value||row.decision===status.value) && (!query||haystack.includes(query))).map(entry=>entry.row);
      page=Math.max(0,Math.min(page,Math.ceil(rows.length/pageSize)-1));
      const opened=new Set([...list.children].filter(row=>row.open).map(row=>row.dataset.key));
      list.replaceChildren(); summary.textContent=rows.length ? `${rows.length} ${rows.length===1?'result':'results'} · ${page*pageSize+1}–${Math.min(rows.length,(page+1)*pageSize)} shown` : 'No matching results. Try Every result or clear the search.';
      visible=rows.slice(page*pageSize,(page+1)*pageSize);
      reviewTotals.textContent=data.review_counts ? `${data.review_counts.confirm} confirmed · ${data.review_counts.reject} rejected` : '';
      download.href='data:application/json;charset=utf-8,'+encodeURIComponent(JSON.stringify(data,null,2));
      for(const row of visible) {
        const card=document.createElement('details'); card.className='continuity-result'; card.dataset.key=row.review_key || '';card.open=opened.has(row.review_key);
        const name=row.before && row.after && row.before.name!==row.after.name ? `${row.before.name} → ${row.after.name}` : (row.after || row.before).name;
        text(card,'summary',`${name} · ${labels[row.status]}`);
        text(card,'p',row.basis);
        if(row.source_identity?.registered) text(card,'p','The original record already has a saved identity.');
        if(row.decision) text(card,'p',`Your decision: ${row.decision==='confirm'?'confirmed identity':row.decision==='reject'?'rejected match':'not reviewed'}`);
        if(row.changes.length) text(card,'p',row.changes.join(' · '));
        if(Number.isFinite(row.distance_km)) text(card,'p',`Site separation: ${row.distance_km.toFixed(2)} km, using the original world radius.`);
        if(Number.isFinite(row.length_delta_km)) text(card,'p',`Saved route length change: ${row.length_delta_km>=0?'+':''}${row.length_delta_km.toFixed(2)} km.`);
        for(const side of ['before','after']) {
          const value=row[side]; if(!value) continue;
          const detail=document.createElement('dl'); text(detail,'dt',side==='before'?'Original':'Rebuilt');
          text(detail,'dd',`${value.name} · ${value.tier} · saved ID ${value.id}`);
          if(value.position) text(detail,'dd',`Location: ${value.position[0]}°, ${value.position[1]}°`);
          if(value.kind) text(detail,'dd',`Character: ${value.kind}`);
          if(typeof value.port==='boolean') text(detail,'dd',value.port?'Port':'Not a port');
          if(value.endpoints) text(detail,'dd',`Saved endpoints: ${value.endpoints.join(' ↔ ')}`);
          if(value.route_class) text(detail,'dd',`Route class: ${value.route_class}`);
          if(Number.isFinite(value.length_km)) text(detail,'dd',`Saved length: ${value.length_km.toFixed(2)} km`);
          card.append(detail);
        }
        if(editable && row.reviewable) {
          if(row.category==='settlement') text(card,'p','Rejecting or clearing this decision also clears confirmations for routes that depend on it.');
          if(row.confirmation_hint) text(card,'p',row.confirmation_hint);
          const actions=document.createElement('div');actions.className='btn-row';
          for(const [decision,label] of [['confirm','Confirm same identity'],['reject','Reject this match'],['clear','Clear decision']]) {
            const button=text(actions,'button',label);button.type='button';button.className='btn btn-ghost btn-sm';
            button.disabled=saving || decision==='confirm'&&(!row.can_confirm || row.decision==='confirm') || decision==='reject'&&row.decision==='reject' || decision==='clear'&&row.decision==='unreviewed';
            button.addEventListener('click',()=>save([{review_key:row.review_key,decision}],row.review_key));
          }
          card.append(actions);
        } else if(editable && row.confirmation_hint) text(card,'p',row.confirmation_hint);
        list.append(card);
      }
      prev.disabled=saving || page===0; next.disabled=saving || (page+1)*pageSize>=rows.length;
      const eligible=visible.filter(row=>row.status==='unchanged' && row.reviewable && row.can_confirm && row.decision==='unreviewed').length;
      bulk.textContent=`Confirm unchanged pairs on this page (${eligible})`;bulk.disabled=saving || !eligible;
    }
    for(const el of [search,kind,status]) el.addEventListener(el===search?'input':'change',()=>draw(true));
    prev.addEventListener('click',()=>{page--;draw();if(prev.disabled)next.focus();});
    next.addEventListener('click',()=>{page++;draw();if(next.disabled)prev.focus();});
    section.addEventListener('toggle',()=>{if(section.open && !ready){ready=true;draw();}});
  }
  window.AtlasRebuildContinuity={render};
})();
