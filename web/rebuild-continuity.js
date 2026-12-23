/* Correspondence evidence and reversible identity decisions. Detailed evidence stays behind each row. */
'use strict';
(() => {
  // A figure from toFixed in the reader's decimal mark (web/formatting.js).
  const decimalText = figure => globalThis.AtlasFormatting?.localDecimal?.(figure) ?? figure;
  // A figure that rounds to nothing has no sign: -0.0 reads 0.0 (web/formatting.js).
  const unsignedZero = text => (/^-[0.]+$/.test(text) ? text.slice(1) : text);
  // A change shows its sign, except one that rounds to nothing: +1.2, -0.4, 0.0.
  const signedChange = text => {
    const shown = unsignedZero(text);
    return shown.startsWith('-') || /^[0.]+$/.test(shown) ? shown : `+${shown}`;
  };
  // Interface text in the reader's language (web/interface-language.js).
  const uiText=(key,values={})=>globalThis.AtlasInterfaceLanguage?.t?.(key,values)
    ??String(key).replace(/\{(\w+)\}/g,(match,name)=>(name in values?String(values[name]):match));
  const labels={manual:'Manual pair',unchanged:'Unchanged match',changed:'Changed match',possible:'Possible match / incomplete evidence',original_only:'Unmatched original',rebuilt_only:'Unmatched rebuilt'};
  const pageSize=20;
  function text(host,tag,value) {const el=document.createElement(tag); el.textContent=value; host.append(el); return el;}
  function evidence(host,value,caption) {
    const detail=document.createElement('dl'); text(detail,'dt',caption);
    text(detail,'dd',uiText('{name} · {tier} · saved ID {id}',{name:value.name,tier:value.tier,id:value.id}));
    if(value.position) {
      const shaped=globalThis.AtlasMapGeometry?.shapedPointText?.({lat:Number(value.position[0]),lon:Number(value.position[1])});
      text(detail,'dd',shaped?uiText('Location: {place}',{place:shaped}):uiText('Location: {latitude}°, {longitude}°',{latitude:value.position[0],longitude:value.position[1]}));
    }
    if(value.kind) text(detail,'dd',uiText('Character: {kind}',{kind:value.kind}));
    if(typeof value.port==='boolean') text(detail,'dd',value.port?uiText('Port'):uiText('Not a port'));
    if(value.endpoints) text(detail,'dd',uiText('Saved endpoints: {endpoints}',{endpoints:value.endpoints.join(' ↔ ')}));
    if(value.route_class) text(detail,'dd',uiText('Route class: {route}',{route:value.route_class}));
    if(Number.isFinite(value.length_km)) text(detail,'dd',uiText('Saved length: {length} km',{length:decimalText(value.length_km.toFixed(2))}));
    host.append(detail);
  }
  function sceneReconnection(card,row) {
    const area=document.createElement('div');area.className='scene-reconnection';card.append(area);
    const status=text(area,'p',uiText('Review the current scene link against this saved copy. Reconnecting changes this scene only; artwork, child scenes and geographic bounds stay as saved.'));status.setAttribute('role','status');
    const review=text(area,'button',uiText('Review scene reconnection'));review.type='button';review.className='btn btn-ghost btn-sm';
    const controls=document.createElement('div');area.append(controls);
    async function request(body){const url=`/api/scenes/${encodeURIComponent(row.scene_id)}/link`+(body?'':`?rebuild_world_id=${encodeURIComponent(row.target_world_id)}`);const response=await fetch(url,body?{method:'POST',headers:{'Content-Type':'application/json','X-Atlas-Session':document.querySelector('meta[name="atlas-session-token"]').content},body:JSON.stringify(body)}:{});const data=await response.json();if(!response.ok)throw Error(data.error||uiText('Scene reconnection failed'));return data;}
    const trackWork = (task, options) => window.AtlasHelpers.trackWork(task, options);
    review.addEventListener('click',async()=>{
      review.disabled=true;controls.replaceChildren();status.textContent=uiText('Checking current scene and rebuilt world…');
      try{
        const proposal=await trackWork(()=>request(),{control:review,working:'Checking…',notice:{title:'Still checking the scene link',detail:'The saved scene and the rebuilt world are being compared.'}});
        if(proposal.already_reconnected){status.textContent=uiText('Already reconnected: {message}',{message:proposal.current.message});review.hidden=true;return;}
        const describe=link=>[link.world_name||link.world_id,link.region_name,link.feature_name,link.article_name].filter(Boolean).join(' → ');
        text(controls,'p',uiText('Saved context: {context}',{context:describe(proposal.original)}));
        text(controls,'p',uiText('Proposed context: {context}',{context:describe(proposal.destination)}));
        if(proposal.article_released)text(controls,'p',uiText('The rebuilt copy no longer has this scene’s article, so the new link leaves it out.'));
        let choice=null;
        if(proposal.region_review_required){const label=text(controls,'label',uiText('Regional map after reconnecting'));choice=document.createElement('select');choice.setAttribute('aria-label',uiText('Regional map after reconnecting'));label.append(choice);choice.append(new Option(uiText('Choose how to handle the saved region'),''),new Option(uiText('Link without a regional map'),'clear'));if(proposal.region)choice.append(new Option(uiText('Retain {name} (review its unchanged bounds)',{name:proposal.region.name}),'retain'));text(controls,'p',uiText('Copied regional bounds have not been recalculated around the rebuilt place.'));}
        const save=text(controls,'button',uiText('Reconnect this scene'));save.type='button';save.className='btn btn-primary';save.disabled=!!choice;
        if(choice)choice.addEventListener('change',()=>{save.disabled=!choice.value;});
        status.textContent=uiText('Nothing has changed. Reconnect only after reviewing the destination. The former link will remain as saved source context.');
        save.addEventListener('click',async()=>{save.disabled=true;review.disabled=true;if(choice)choice.disabled=true;
          try{const result=await trackWork(()=>request({rebuild_world_id:row.target_world_id,revision:proposal.revision,proof:proposal.proof,region_choice:choice?.value||'clear'}),{control:save,working:'Reconnecting…',notice:{title:'Still reconnecting the scene',detail:'The scene link is being rewritten against the rebuilt world.'}});controls.replaceChildren();status.textContent=uiText('Scene reconnected: {message}. Its former link is retained as source context.',{message:result.message});review.hidden=true;}
          catch(error){status.textContent=uiText('{message} Review the current link again before retrying.',{message:error.message});controls.replaceChildren();}
          finally{review.disabled=false;}
        });
      }catch(error){status.textContent=error.message;}
      finally{review.disabled=false;}
    });
    const open=text(area,'a',uiText('Open scene'));open.className='btn btn-ghost btn-sm';open.href='/scene-studio.html?'+new URLSearchParams({scene:row.scene_id});
  }
  function referenceReview(host,id,editable,onSelect,accepted) {
    const section=document.createElement('details');section.className='rebuild-reference-impact';host.append(section);
    text(section,'summary',uiText('Which references need review?'));
    const scope=text(section,'p','');
    const selectionStatus=text(section,'p','');selectionStatus.setAttribute('role','status');selectionStatus.setAttribute('aria-label',uiText('Reference selections'));
    const saveStatus=text(section,'p','');saveStatus.setAttribute('role','status');saveStatus.setAttribute('aria-label',uiText('Reference selection status'));
    const coverage=document.createElement('details');text(coverage,'summary',uiText('What this report checks'));
    text(coverage,'p',uiText('Checks authored name choices; realm, culture, religion and place-of-power override keys; campaign reveal IDs; regional inherited feature IDs; structured lore feature IDs; and active scene links. Checks at most 5,000 references, files up to 8 MiB and lore nesting up to 32 levels. Prose, wiki links, historical snapshots, arbitrary imported relationships and other entity types need separate review. Scene context is a captured snapshot; check its current link before editing.'));section.append(coverage);
    const notice=text(section,'p','');notice.setAttribute('role','status');notice.setAttribute('aria-label',uiText('Reference coverage'));
    function field(caption,tag){const label=text(section,'label',caption),el=document.createElement(tag);el.id=`reference-${id}-${tag}`;label.htmlFor=el.id;section.append(el);return el;}
    const search=field(uiText('Find a reference'),'input');search.type='search';search.placeholder=uiText('Owner, name or saved ID');
    const filter=field(uiText('Reference outcome'),'select');
    const labels={canon_review:'Choose canon destination',canon_transfer:'Canon transfer selected',release_name:'Review copied-name release',applied:'Applied in rebuilt copy',retarget:'Different confirmed ID',unresolved:'Identity needs review',unsupported:'Manual reference review',context:'Scene or lore context review',same_id:'Confirmed ID retained'};
    for(const [value,label] of [['attention','Needs attention'],['all','Every reference'],['selected','Selected changes'],['author_names','Author names'],...Object.entries(labels)]) text(filter,'option',label).value=value;
    const count=text(section,'p','');count.setAttribute('role','status');count.setAttribute('aria-label',uiText('Reference results'));
    const list=document.createElement('div');section.append(list);
    const nav=document.createElement('div');nav.className='btn-row';section.append(nav);
    const prev=text(nav,'button',uiText('Previous references')),next=text(nav,'button',uiText('Next references'));
    for(const button of [prev,next]){button.type='button';button.className='btn btn-ghost btn-sm';}
    const download=text(section,'a',uiText('Download reference review JSON'));download.className='btn btn-ghost btn-sm';download.download=`rebuild-${id}-references.json`;
    const kinds={author_name:'Author name',canon:'Canon override',campaign:'Campaign reveal',region:'Regional map',lore:'Lore reference',scene:'Scene link'};
    let data=null,page=0;
    function draw(reset=false){
      if(reset)page=0;
      const rows=(data?.rows||[]).filter(row=>(filter.value==='all'||filter.value==='attention'&&!['same_id','applied'].includes(row.status)||filter.value==='selected'&&row.selected||filter.value==='author_names'&&row.kind==='author_name'||row.status===filter.value)&&(!search.value.trim()||[row.owner,row.feature_id,row.original_name,row.target_name,row.author_name,uiText(kinds[row.kind])].join(' ').toLowerCase().includes(search.value.trim().toLowerCase())));
      page=Math.max(0,Math.min(page,Math.ceil(rows.length/pageSize)-1));
      const opened=new Set([...list.children].filter(row=>row.open).map(row=>row.dataset.location));
      const namePanels=new Map([...list.children].map(row=>[row.dataset.location,{preview:row.querySelector('.name-transfer-preview')?.open,sources:row.querySelector('.name-transfer-sources')?.open,coverage:row.querySelector('.name-transfer-coverage')?.open}]));list.replaceChildren();
      count.textContent=rows.length?(rows.length===1?uiText('1 reference · {first}–{last} shown',{first:page*pageSize+1,last:Math.min(rows.length,(page+1)*pageSize)}):uiText('{count} references · {first}–{last} shown',{count:rows.length,first:page*pageSize+1,last:Math.min(rows.length,(page+1)*pageSize)})):data?.rows.length?uiText('No matching references. Try Every reference or clear the search.'):uiText('No references found in the checked fields. Other reference types may still need review.');
      for(const row of rows.slice(page*pageSize,(page+1)*pageSize)){
        const card=document.createElement('details');card.className='reference-result';card.dataset.location=row.location;card.open=opened.has(row.location);
        text(card,'summary',`${row.canon_review?.label||row.owner} · ${row.original_name||row.feature_id} · ${uiText(kinds[row.kind])} · ${uiText(labels[row.status])}`);
        if(!(accepted&&row.kind==='scene'))text(card,'p',uiText('Original reference: {name} ({id})',{name:row.original_name||row.feature_id,id:row.feature_id}));
        if(!(accepted&&row.kind==='scene')&&row.target_feature_id&&row.name_resolution!=='release')text(card,'p',uiText('Confirmed destination: {name} ({id}) in the rebuilt copy.',{name:row.target_name,id:row.target_feature_id}));
        if(!(accepted&&row.kind==='scene'))text(card,'p',row.explanation);
        if(row.application_hint)text(card,'p',row.application_hint);
        if(row.can_review_name_owner){
          const releasing=row.name_resolution==='release';
          text(card,'p',row.status==='applied'?uiText('The released owner’s saved name records are archived in this rebuilt copy, including their lock and notes.'):releasing?uiText('Release proposed: archive this owner’s authored name records in the rebuilt copy, including any lock and notes. The combined preview shows the final label. Include the changes separately to apply them.'):uiText('This copied name has no confirmed destination. Keep it unchanged while you review identity, or propose releasing it from the reused saved ID. Release archives the authored records in the rebuilt copy; the original world keeps them.'));
          if(editable){const button=text(card,'button',releasing?uiText('Keep copied name instead'):uiText('Review release of copied name'));button.type='button';button.className='btn btn-ghost btn-sm';button.disabled=!releasing&&!(data.name_evidence?.application?.version===1&&data.name_evidence?.generation_baseline?.status==='verified');button.dataset.tip=button.disabled?'Build a new comparison draft with verified naming evidence to review this release.':'Save a reversible name-ownership proposal. This clears selected reference changes so their combined effects can be reviewed again. No identity is confirmed and no name changes until you include the changes and save the copy.';button.addEventListener('click',()=>onSelect({action:'review-reference',location:row.location,name_resolution:releasing?'keep':'release'},row.location));}
        }
        if(row.name_review){
          const detail=document.createElement('details');detail.className='name-transfer-preview';detail.open=!!namePanels.get(row.location)?.preview;text(detail,'summary',uiText('Preview author-name transfer'));card.append(detail);
          const review=row.name_review,hasRelease=row.name_resolution==='release'||review.group?.moves.some(move=>move.action==='release');
          if(hasRelease)text(detail,'p',row.status==='applied'?uiText('Reviewed name changes applied. Released authored records are archived in this copy; lore and exports are current. Rendered map labels need refresh.'):uiText('Include the combined changes below to apply them when saving the copy. Released names and their notes remain in the archive.'));
          if(!hasRelease)text(detail,'p',row.status==='applied'?uiText('Name transfer applied. Lore and text/vector exports were refreshed; rendered map labels need refresh.'):row.selectable?(row.selected?uiText('Selected transfer: saving this copy will move the related name records together and rebuild lore and exports. Rendered map labels will need refresh.'):uiText('Optional transfer: include this name below to move its related saved name records together when saving the copy. Lore and text/vector exports will be rebuilt; rendered map labels need refresh.')):uiText('Review only: saving this copy does not transfer author names or rebuild their text.'));
          if(review.group){
            text(detail,'p',uiText(hasRelease?'{count} related name changes must be reviewed and selected together. Transferred names keep their lock setting; released records retain theirs in the archive.':'{count} related name moves must be reviewed and selected together. Transferred names keep their lock setting; released records retain theirs in the archive.',{count:review.group.moves.length}));
            for(const move of review.group.moves)text(detail,'p',`${move.name||uiText('Unnamed')}${move.locked?` ${uiText('(locked)')}`:''}: ${move.source_id} → ${move.action==='release'?uiText('archive copied name'):move.destination_id||uiText('confirm destination first')}`);
          }
          if(review.author_name&&(!hasRelease||!review.group))text(detail,'p',uiText('Authored name: {name}',{name:review.author_name}));
          if(review.destination_feature_id&&!hasRelease)text(detail,'p',uiText('Confirmed destination: {name} ({id})',{name:review.destination_name||uiText('Unnamed'),id:review.destination_feature_id}));
          if(review.generated_fallback&&!hasRelease)text(detail,'p',uiText(review.group?'Generated baseline name for {id}: {name}. The combined changes below show its final name.':review.baseline_status==='verified'?'Verified generated fallback for {id}: {name}.':'Recorded generated fallback for {id}: {name}. This registry value needs verification against the generated lore.',{id:row.feature_id,name:review.generated_fallback}));
          if(review.lore_input_name&&!hasRelease)text(detail,'p',uiText('Name used when generating lore for {id}: {name}. Transferring the name must also reconcile this prose.',{id:row.feature_id,name:review.lore_input_name}));
          for(const change of review.effects)text(detail,'p',`${change.role==='destination'?uiText('Name the destination'):uiText('Release the old saved ID')}: ${change.feature_id} · ${change.before} → ${change.after}`);
          if(review.notice&&!row.selectable&&row.status!=='applied')text(detail,'p',review.notice);
          for(const issue of review.issues)text(detail,'p',issue.message);
          if(review.coupled_sources.length){const sources=document.createElement('details');sources.className='name-transfer-sources';sources.open=!!namePanels.get(row.location)?.sources;text(sources,'summary',uiText('Related saved name records'));for(const value of review.coupled_sources)text(sources,'p',value);detail.append(sources);}
          const coverage=document.createElement('details');coverage.className='name-transfer-coverage';coverage.open=!!namePanels.get(row.location)?.coverage;text(coverage,'summary',uiText('Name evidence coverage'));
          if(hasRelease){if(review.generated_fallback)text(coverage,'p',uiText('Generated baseline for {id}: {name}.',{id:row.feature_id,name:review.generated_fallback}));if(review.lore_input_name)text(coverage,'p',uiText('Name used by generated lore: {name}.',{name:review.lore_input_name}));}
          if(review.baseline_message)text(coverage,'p',review.baseline_message);
          const warnings=(data.name_evidence?.warnings||[]).filter(message=>message!==review.baseline_message);
          text(coverage,'p',!review.available?uiText('Name-specific evidence was not captured for this report.'):warnings.join(' ')||uiText('Map labels, name choices and city rename overrides were captured with this draft.'));detail.append(coverage);
        }
        if(row.canon_review){
          const review=row.canon_review;
          const singular=review.singular||'realm';
          const pretty=key=>key.split('.').map(part=>part.replaceAll('_',' ')).join(' · ').replace(/^./,letter=>letter.toUpperCase());
          const display=value=>typeof value==='string'?value:value==null?uiText('No generated value'):JSON.stringify(value);
          const bucketRecords=bucket=>data.canon_evidence?.version===2?data.canon_evidence?.buckets?.[bucket]?.records||[]:bucket==='realms'?data.canon_evidence?.realms||[]:[];
          text(card,'p',uiText('Fields to move: {fields}. Generated and measured identity anchors stay with their current entities.',{fields:Object.keys(review.fields).map(pretty).join(', ')}));
          if(review.remaining_fields.length)text(card,'p',uiText('Kept at the copied key: {fields}',{fields:review.remaining_fields.join(', ')}));
          const preview=document.createElement('div');card.append(preview);
          function show(target,expanded=false){preview.replaceChildren();const option=review.options.find(item=>item.id===target);if(!option)return;const context=(option.context||[]).map(item=>`${item.label}: ${display(item.value)}`).join(' · ');text(preview,'p',uiText('Destination: {name}',{name:option.name})+(option.capital?' · '+uiText('Capital: {name}',{name:option.capital}):context?' · '+context:''));if(option.reason)text(preview,'p',option.reason);const changes=document.createElement('details');changes.className='canon-field-preview';changes.open=expanded;text(changes,'summary',Object.keys(review.fields).length===1?uiText('Preview 1 field change'):uiText('Preview {count} field changes',{count:Object.keys(review.fields).length}));for(const [key,value] of Object.entries(review.fields)){if(key==='ruler'){for(const [field,detail] of Object.entries(value)){if(field.startsWith('_'))continue;text(changes,'p',uiText('Ruler {field}',{field:field.replaceAll('_',' ')})+': '+display(option.fields.ruler?.[field])+' → '+display(detail));}}else text(changes,'p',pretty(key)+': '+display(option.fields[key])+' → '+display(value));}const original=bucketRecords(review.bucket||'realms').find(item=>item.id===review.copied_owner);if(original)text(changes,'p',uiText('The copied {kind}, {name}, returns to its generated values for the moved fields. Its remaining authored fields stay there. No {kind} identity or generated anchor is transferred.',{kind:uiText(singular),name:original.name}));preview.append(changes);}
          if(review.plan){const plan=document.createElement('details');plan.className='canon-transfer-plan';text(plan,'summary',review.plan.ready?uiText('Coordinated canon plan ready'):uiText('Complete the coordinated canon plan'));for(const move of review.plan.moves){const bucket=move.bucket||'realms',original=bucketRecords(bucket).find(item=>item.id===(move.source_entity||move.source_realm));text(plan,'p',`${move.label?move.label+' · ':''}${original?.name||move.source_key} → ${move.target_name} · ${move.fields.map(pretty).join(', ')}`);}if(!review.plan.ready)text(plan,'p',uiText('At least one selected destination still owns an authored field, or two moves compete for the same field. Move the related owner elsewhere or remove a selection.'));for(const owner of review.required_owners||[]){const key=owner.key||owner,location=owner.location;const related=text(plan,'button',uiText('Review {key} canon',{key}));related.type='button';related.className='btn btn-ghost btn-sm';related.addEventListener('click',()=>{search.value=key;filter.value='all';draw(true);const match=[...list.querySelectorAll('.reference-result')].find(item=>location?item.dataset.location===location:item.dataset.location.endsWith('/'+key));if(match){match.open=true;match.querySelector('summary').focus();}});}card.append(plan);}
          if(editable){
            const searchLabel=text(card,'label',uiText('Find a destination {kind}',{kind:uiText(singular)})),search=document.createElement('input');search.type='search';searchLabel.append(search);
            const label=text(card,'label',uiText('Destination {kind}',{kind:uiText(singular)})),select=document.createElement('select');select.setAttribute('aria-label',uiText('Destination {kind}',{kind:uiText(singular)}));label.append(select);
            function fill(){const current=select.value||review.target;select.replaceChildren(new Option(uiText('Choose a {kind} to preview',{kind:uiText(singular)}),''));for(const option of review.options.filter(item=>item.id===current||[item.name,item.context?.map(value=>value.value).join(' '),item.capital,item.id].join(' ').toLowerCase().includes(search.value.trim().toLowerCase()))){const suffix=option.blocked?uiText(' — canon cannot be moved'):option.occupied_fields?.length?uiText(' — move current owner too'):'';const node=new Option(option.name+suffix,option.id);node.disabled=option.blocked;select.append(node);}select.value=current;}fill();search.addEventListener('input',fill);
            const include=text(card,'button',uiText('Include {kind} canon transfer',{kind:uiText(singular)}));include.type='button';include.className='btn btn-ghost btn-sm';include.disabled=!select.value||select.value===review.target;include.dataset.tip=uiText('Move only the listed authored {kind} fields when saving the rebuilt copy. Generated and measured anchors stay with each {kind}. Lore, Compendium pages and exports rebuild in a temporary world copy. The original world stays unchanged.',{kind:uiText(singular)});
            select.addEventListener('change',()=>{show(select.value,true);include.disabled=!select.value||select.value===review.target;});
            include.addEventListener('click',()=>onSelect({action:'review-reference',location:row.location,canon_target:select.value},row.location));
            if(row.selected){const remove=text(card,'button',uiText('Keep canon at copied {kind}',{kind:uiText(singular)}));remove.type='button';remove.className='btn btn-ghost btn-sm';remove.addEventListener('click',()=>onSelect({action:'review-reference',location:row.location,canon_target:''},row.location));}
          }
          show(review.target);
        }
        if(editable && !row.canon_review && (row.selectable||row.selected)){
          const select=text(card,'button',row.name_review?.group?(row.selected?uiText('Remove related name moves'):uiText(row.name_review.group.moves.some(move=>move.action==='release')?'Include {count} related name changes':'Include {count} related name moves',{count:row.name_review.group.moves.length})):(row.selected?uiText('Remove selected change'):uiText('Include change when saving copy')));
          select.type='button';select.className='btn btn-ghost btn-sm';select.setAttribute('aria-pressed',String(row.selected));
          select.dataset.tip=row.kind==='author_name'?'Apply all reviewed name changes together, including their name choices, rename overrides and lock settings. Released records are archived. Saving prepares one temporary world copy and rebuilds lore, city plans and exports. This can take time and extra disk space.':'Queue or remove this ID change for copy acceptance. Regional bounds, campaign history and scene context are not updated.';
          select.addEventListener('click',()=>onSelect({action:'review-reference',location:row.location,selected:!row.selected},row.location));
        }
        if(row.kind==='scene'&&accepted)sceneReconnection(card,row);
        if(row.region_id)text(card,'p',uiText('Scene regional context also needs review: {region}',{region:row.region_id}));
        text(card,'p',uiText('Saved field: {location}',{location:row.location}));list.append(card);
      }
      prev.disabled=page===0;next.disabled=(page+1)*pageSize>=rows.length;
    }
    search.addEventListener('input',()=>draw(true));filter.addEventListener('change',()=>draw(true));
    prev.addEventListener('click',()=>{page--;draw();if(prev.disabled)next.focus();});next.addEventListener('click',()=>{page++;draw();if(next.disabled)prev.focus();});
    return (value,message)=>{data=value;if(message!==undefined)saveStatus.textContent=message;
      scope.textContent=data?.application_available?uiText('Selected campaign/regional references, eligible settlement names and reviewed realm, culture, faith and place-of-power canon transfers are applied when saving the copy. Canon transfers move only the listed authored fields; generated and measured anchors stay with their entities. Name and canon transfers rebuild lore and exports using an extra temporary world copy; rendered labels need refresh. After saving the copy, scene rows offer a separate reconnection preview. Historical snapshots still need manual review. Any change to identity decisions clears your reference selections so you can review their destinations again.'):uiText('This report proposes reference changes from confirmed identities. Saving a rebuilt copy does not apply these changes. Build a new comparison draft to enable checked campaign and regional changes. Existing scenes stay with the original world.');
      const canonCounts=data?.canon_transfer_counts||{},canonParts=Object.entries(canonCounts).map(([bucket,total])=>bucket==='places_of_power'?(total===1?uiText('1 place of power'):uiText('{count} places of power',{count:total})):bucket==='religions'?(total===1?uiText('1 faith'):uiText('{count} faiths',{count:total})):bucket==='cultures'?(total===1?uiText('1 culture'):uiText('{count} cultures',{count:total})):(total===1?uiText('1 realm'):uiText('{count} realms',{count:total}))),canonSummary=data?.canon_transfer_count?(canonParts.length===1&&canonCounts.realms?uiText('{count} realm canon transfers',{count:data.canon_transfer_count}):canonParts.length?uiText('{count} canon transfers ({parts})',{count:data.canon_transfer_count,parts:canonParts.join(' · ')}):uiText('{count} canon transfers',{count:data.canon_transfer_count})):'';
      selectionStatus.textContent=data?.applied_count?uiText('{count} reference changes applied in the saved copy.',{count:data.applied_count}):data?.application_available?`${data.name_transfer_count?uiText('{count} saved records selected for the rebuilt copy',{count:data.selection_count}):uiText('{count} selected for the rebuilt copy',{count:data.selection_count})}${data.name_transfer_count?` · ${data.name_release_count?uiText('{count} name changes ({released} released)',{count:data.name_transfer_count,released:data.name_release_count}):data.name_transfer_count===1?uiText('1 name transfer'):uiText('{count} name transfers',{count:data.name_transfer_count})}`:''}${canonSummary?` · ${canonSummary}${data.canon_coordinated_count?` ${uiText('({count} moves use occupied slots)',{count:data.canon_coordinated_count})}`:''}`:''}${data.blocked_count?` · ${data.name_transfer_count||data.canon_transfer_count?uiText('{count} with conflicts; resolve them before saving',{count:data.blocked_count}):uiText('{count} with duplicate destinations; resolve them before saving',{count:data.blocked_count})}`:''}.`:'';
      notice.textContent=data?`${uiText('Captured {date} · {count} checked references',{date:new Date(data.captured_at*1000).toLocaleString(globalThis.AtlasInterfaceLanguage?.locale?.()),count:(data.rows||[]).length})}${data.omitted?` ${uiText('· {count} additional or invalid references omitted',{count:data.omitted})}`:''}. ${(data.warnings||[]).join(' ')}`:uiText('Reference inventory is unavailable for this older report. Build a new comparison draft to include it.');
      for(const el of [search.previousElementSibling,search,filter.previousElementSibling,filter,list,nav,download,count])el.hidden=!data;
      if(data){download.href='data:application/json;charset=utf-8,'+encodeURIComponent(JSON.stringify(data,null,2));draw();}};
  }
  function render(host,report,id,options={}) {
    const section=document.createElement('details'); section.className='rebuild-continuity';
    text(section,'summary',uiText('Which settlements and routes carried over?')); host.append(section);
    let data=report.continuity;
    if(!data) {text(section,'p',uiText('Individual correspondence is unavailable for this older report. Build a new comparison draft to include it. The existing table and save-copy workflow remain available.')); return;}
    const editable=options.editable && data.identity_review_version===1;
    const updateReferences=referenceReview(section,id,editable,(payload,location)=>save(payload,null,false,location),options.accepted);updateReferences(data.reference_impact);
    if(data.identity_review_version===1) text(section,'p',editable ? uiText('Confirm a pair to keep its identity in the rebuilt copy. Rejected or unreviewed pairs get separate identities. Choose Every result to review unchanged pairs too.') : uiText('Saved identity decisions are read-only for this draft.'));
    else text(section,'p',uiText('Identity decisions need a new comparison draft; this older report remains readable.'));
    const reviewMessage=text(section,'p',''); reviewMessage.setAttribute('role','status'); reviewMessage.setAttribute('aria-label',uiText('Identity review status')); reviewMessage.className='identity-review-status';
    const counts=data.counts || {};
    const countsText=text(section,'p',Object.entries(labels).map(([key,label])=>`${label}: ${counts[key] || 0}`).join(' · '));
    const help=document.createElement('details'); text(help,'summary',uiText('How these matches are judged')); text(help,'p',data.notice); section.append(help);
    if(data.missing_settlement_groups.length) text(section,'p',uiText('Unavailable on one or both sides: {groups}. These groups are excluded, not counted as missing settlements.',{groups:data.missing_settlement_groups.join(', ')}));
    if(!data.routes_available) text(section,'p',uiText('Route comparison unavailable: one or both saved route exports are missing.'));
    if(data.invalid_records) text(section,'p',uiText('{count} malformed records were excluded from comparison.',{count:data.invalid_records}));
    if(!data.radius_km) text(section,'p',uiText('The original world radius is unavailable. Distance-based name matching is disabled.'));
    function control(caption,tag) {const label=text(section,'label',uiText(caption)); const el=document.createElement(tag); el.id=`continuity-${id}-${caption.replaceAll(' ','-')}`; label.htmlFor=el.id; section.append(el);return el;}
    const search=control('Find a place or route','input'); search.type='search'; search.placeholder=uiText('Search names, endpoints or matching evidence');
    const kind=control('Record type','select');
    for(const [value,label] of [['all','Settlements and routes'],['settlement','Settlements'],['route','Routes']]) {const option=text(kind,'option',label); option.value=value;}
    const status=control('Show results','select');
    for(const [value,label] of [['changes','Changes and unmatched'],['all','Every result'],...Object.entries(labels),['unreviewed','Not reviewed yet'],['confirm','Confirmed identities'],['reject','Rejected matches']]) {const option=text(status,'option',label); option.value=value;}
    const reviewTotals=text(section,'p','');
    const bulk=text(section,'button',uiText('Confirm unchanged pairs on this page')); bulk.type='button';bulk.className='btn btn-ghost btn-sm';bulk.hidden=!editable;
    const summary=text(section,'p',''); summary.setAttribute('role','status'); summary.setAttribute('aria-label',uiText('Correspondence results'));
    const mapBrowser=window.AtlasRebuildMapBrowser?.create(section,{onChoose:key=>{if(saving)return;revealKey=key;draw();const row=[...list.children].find(item=>item.dataset.key===key);row?.scrollIntoView({block:'nearest'});row?.querySelector('summary').focus();}});
    const list=document.createElement('div'); list.className='continuity-results'; section.append(list);
    const nav=document.createElement('div'); nav.className='btn-row'; section.append(nav);
    const prev=text(nav,'button',uiText('Previous results')), next=text(nav,'button',uiText('Next results'));
    for(const button of [prev,next]) {button.type='button';button.className='btn btn-ghost btn-sm';}
    const download=text(section,'a',uiText('Download correspondence JSON')); download.className='btn btn-ghost btn-sm';
    download.href='data:application/json;charset=utf-8,'+encodeURIComponent(JSON.stringify(data,null,2)); download.download=`rebuild-${id}-correspondence.json`;
    let page=0, ready=false, saving=false, visible=[], revealKey=null;
    const pickerState=new Map(),locationStates=new Map();
    function locationMap(host,row,key){const state=locationStates.get(key)||{};locationStates.set(key,state);window.AtlasRebuildLocationMaps?.render(host,data.location_maps,row,state);}
    async function save(changes,focusKey,revealRow=false,referenceLocation=null) {
      if(saving) return; saving=true; reviewMessage.textContent=referenceLocation?uiText('Saving reference selection…'):uiText('Saving identity review…');
      if(referenceLocation)updateReferences(data.reference_impact,reviewMessage.textContent);
      section.querySelectorAll('button').forEach(button=>{button.disabled=true;});
      try {data=await options.save({...(Array.isArray(changes)?{changes}:changes),review_version:data.review_version}); reviewMessage.textContent=referenceLocation?('canon_target' in changes?uiText('Realm canon selection saved. Only included fields move when you save the rebuilt copy.'):changes.name_resolution?uiText('Name ownership proposal saved. Review the final labels, then include the changes to apply them when saving the copy.'):uiText('Reference selection saved. Only included changes apply when you save the rebuilt copy.')):uiText('Identity review saved. Your original world is unchanged.');if(data.cleared_reference_selections)reviewMessage.textContent+=` ${uiText('{count} reference selections cleared; review their destinations again.',{count:data.cleared_reference_selections})}`;if(revealRow){search.value='';status.value='all';revealKey=focusKey;}}
      catch(error) {reviewMessage.textContent=uiText('{message} Refresh drafts to reload saved decisions before retrying.',{message:error.message});}
      finally {saving=false;draw();if(referenceLocation){updateReferences(data.reference_impact,reviewMessage.textContent);const ref=[...section.querySelectorAll('.reference-result')].find(item=>item.dataset.location===referenceLocation);if(ref)ref.querySelector('summary').focus();else {const status=section.querySelector('[aria-label="Reference selection status"]');status.tabIndex=-1;status.focus();}return;}const row=[...list.children].find(item=>item.dataset.key===focusKey);if(row)row.querySelector('summary').focus();else {reviewMessage.tabIndex=-1;reviewMessage.focus();}}
    }
    bulk.addEventListener('click',()=>save(visible.filter(row=>row.status==='unchanged' && row.reviewable && row.can_confirm && row.decision==='unreviewed').map(row=>({review_key:row.review_key,decision:'confirm'}))));
    function pairing(card,row) {
      const picker=document.createElement('details');picker.className='continuity-pairing';
      text(picker,'summary',uiText('Choose a rebuilt record'));card.append(picker);
      const remembered=pickerState.get(row.review_key) || {query:'',page:0,key:'',open:false};pickerState.set(row.review_key,remembered);
      picker.open=remembered.open;picker.addEventListener('toggle',()=>{remembered.open=picker.open;});
      text(picker,'p',row.category==='settlement' ? uiText('Choose an unmatched settlement, including one whose tier changed. Check its name, tier and location. Distance does not prove identity.') : uiText('Choose an unmatched route of the same travel type. Its corresponding endpoint settlements must be confirmed before this route can carry identity.'));
      function field(caption,tag) {const label=text(picker,'label',caption),el=document.createElement(tag);el.id=`pair-${id}-${row.review_key}-${tag}`;label.htmlFor=el.id;picker.append(el);return el;}
      const query=field(uiText('Find rebuilt candidates'),'input');query.type='search';query.value=remembered.query;query.placeholder=uiText('Name, saved ID, tier or endpoints');
      const candidates=data.rows.filter(item=>item.status==='rebuilt_only' && item.manual_pairable && item.category===row.category && (row.category==='settlement'||item.after.tier===row.before.tier)).sort((a,b)=>a.after.name.localeCompare(b.after.name)||a.review_key.localeCompare(b.review_key));
      const count=text(picker,'p','');count.setAttribute('role','status');count.setAttribute('aria-label',uiText('Rebuilt candidates'));
      const select=field(uiText('Rebuilt candidate'),'select');
      const nav=document.createElement('div');nav.className='btn-row';picker.append(nav);
      const back=text(nav,'button',uiText('Previous candidates')),forward=text(nav,'button',uiText('Next candidates'));
      const preview=document.createElement('div');preview.className='continuity-candidate-preview';preview.setAttribute('aria-live','polite');picker.append(preview);
      const candidateMap=window.AtlasRebuildMapBrowser?.create(picker,{candidates:true,origin:row.before,onChoose:key=>{if(saving)return;const needle=query.value.trim().toLowerCase();const matches=candidates.filter(item=>JSON.stringify(item.after).toLowerCase().includes(needle));const index=matches.findIndex(item=>item.review_key===key);if(index<0)return;remembered.page=Math.floor(index/pageSize);remembered.key=key;choices();preview.scrollIntoView({block:'nearest'});select.focus();}});
      const use=text(picker,'button',uiText('Use this pair for review'));
      use.dataset.tip='Save the selected pair as a proposal. Confirm its identity after reviewing both records.';
      for(const button of [back,forward,use]) {button.type='button';button.className='btn btn-ghost btn-sm';}
      text(picker,'p',uiText('This saves a reversible proposal. Confirm same identity afterward to carry the original identity into the rebuilt copy. Only unmatched records are offered. To free an automatic proposal, reject it and open Reassign this rejected match.'));
      function selected() {
        remembered.key=select.value;preview.replaceChildren();
        const chosen=candidates.find(item=>item.review_key===select.value);
        if(chosen){evidence(preview,chosen.after,uiText('Selected rebuilt record'));locationMap(preview,{category:row.category,before:row.before,after:chosen.after},`candidate:${row.review_key}:${chosen.review_key}`);}
        if(window.AtlasInteractionState) window.AtlasInteractionState.setDisabled(use,saving || !chosen,saving?'Wait for the current review to finish saving.':'Select a rebuilt candidate to review this pair.');
        else use.disabled=saving || !chosen;
      }
      function choices() {
        remembered.query=query.value;const needle=query.value.trim().toLowerCase();
        const matches=candidates.filter(item=>JSON.stringify(item.after).toLowerCase().includes(needle));
        remembered.page=Math.max(0,Math.min(remembered.page,Math.ceil(matches.length/pageSize)-1));
        const start=remembered.page*pageSize;select.replaceChildren();
        text(select,'option',uiText('Select a rebuilt record')).value='';
        for(const item of matches.slice(start,start+pageSize)) text(select,'option',`${item.after.name} · ${item.after.tier} · ${item.after.id}`).value=item.review_key;
        select.value=[...select.options].some(option=>option.value===remembered.key)?remembered.key:'';
        select.disabled=saving || !matches.length;
        count.textContent=matches.length ? (matches.length===1?uiText('1 candidate · {first}–{last} shown',{first:start+1,last:Math.min(matches.length,start+pageSize)}):uiText('{count} candidates · {first}–{last} shown',{count:matches.length,first:start+1,last:Math.min(matches.length,start+pageSize)})) : uiText('No available candidates. Clear the search or remove an existing manual pair to free its record.');
        back.disabled=saving || remembered.page===0;forward.disabled=saving || start+pageSize>=matches.length;
        selected();candidateMap?.update(data.location_maps,matches,saving);
      }
      query.addEventListener('input',()=>{remembered.page=0;choices();});select.addEventListener('change',selected);
      back.addEventListener('click',()=>{remembered.page--;choices();select.focus();});
      forward.addEventListener('click',()=>{remembered.page++;choices();select.focus();});
      use.addEventListener('click',()=>save({review_key:row.review_key,decision:'pair',target_key:select.value},row.review_key));
      choices();
    }
    function reassignment(card,row) {
      if(!row.can_release_proposal && !row.released_proposal) return;
      const detail=document.createElement('details');detail.className='continuity-reassignment';card.append(detail);
      text(detail,'summary',row.released_proposal?uiText('Original automatic proposal'):uiText('Reassign this rejected match'));
      if(row.released_proposal) {
        text(detail,'p',uiText('Original matching evidence: {basis}',{basis:row.released_proposal.basis}));
        evidence(detail,row.released_proposal.after,uiText('Previously proposed rebuilt record'));
        text(detail,'p',!editable?uiText('This original proposal is retained as read-only evidence.'):row.can_restore_proposal?uiText('Restore this proposal with its rejected decision. Confirm it separately if you now accept the original match.'):uiText('Remove the manual pairs using either of these records before restoring this proposal. Other records and their decisions stay in place.'));
      } else {
        text(detail,'p',uiText('Release the original and rebuilt records shown above so either can be paired differently. They become two unmatched records. This does not confirm an identity or change your original world.'));
        if(row.category==='settlement') text(detail,'p',uiText('Rejecting this settlement already cleared dependent route confirmations. Reassignment never restores those confirmations automatically.'));
        text(detail,'p',uiText('You can restore the rejected proposal while both records are free. The original matching evidence is retained.'));
      }
      if(!editable) return;
      const decision=row.released_proposal?'restore':'release';
      const button=text(detail,'button',decision==='restore'?uiText('Restore rejected proposal'):uiText('Release both records for pairing'));button.type='button';button.className='btn btn-ghost btn-sm';
      button.dataset.tip=decision==='restore'?'Restore the original proposal as rejected; identity confirmation stays separate.':'Make both records available to the manual pairing picker. No identity is confirmed.';
      const disabled=saving || decision==='restore'&&!row.can_restore_proposal;
      if(window.AtlasInteractionState) window.AtlasInteractionState.setDisabled(button,disabled,saving?'Wait for the review to finish saving.':'Remove the manual pairs using these two records before restoring this proposal.');
      else button.disabled=disabled;
      button.addEventListener('click',()=>save({review_key:row.review_key,decision},row.review_key,true));
    }
    function draw(reset=false) {
      updateReferences(data.reference_impact);
      if(reset) page=0;
      countsText.textContent=Object.entries(labels).map(([key,label])=>`${label}: ${data.counts?.[key] || 0}`).join(' · ');
      const query=search.value.trim().toLowerCase();
      const searchable=data.rows.map(row=>({row,search:JSON.stringify(row).toLowerCase()+' '+uiText(labels[row.status]).toLowerCase()}));
      const rows=searchable.filter(({row,search:haystack})=>(kind.value==='all'||row.category===kind.value) && (status.value==='all'||status.value==='changes'&&row.status!=='unchanged'||row.status===status.value||row.decision===status.value) && (!query||haystack.includes(query))).map(entry=>entry.row);
      mapBrowser?.update(data.location_maps,rows,saving);
      if(revealKey){const index=rows.findIndex(row=>row.review_key===revealKey);if(index>=0)page=Math.floor(index/pageSize);}
      page=Math.max(0,Math.min(page,Math.ceil(rows.length/pageSize)-1));
      const opened=new Set([...list.children].filter(row=>row.open).map(row=>row.dataset.key));
      if(revealKey){opened.add(revealKey);revealKey=null;}
      list.replaceChildren(); summary.textContent=rows.length ? (rows.length===1?uiText('1 result · {first}–{last} shown',{first:page*pageSize+1,last:Math.min(rows.length,(page+1)*pageSize)}):uiText('{count} results · {first}–{last} shown',{count:rows.length,first:page*pageSize+1,last:Math.min(rows.length,(page+1)*pageSize)})) : uiText('No matching results. Try Every result or clear the search.');
      visible=rows.slice(page*pageSize,(page+1)*pageSize);
      reviewTotals.textContent=data.review_counts ? uiText('{confirmed} confirmed · {rejected} rejected',{confirmed:data.review_counts.confirm,rejected:data.review_counts.reject}) : '';
      download.href='data:application/json;charset=utf-8,'+encodeURIComponent(JSON.stringify(data,null,2));
      for(const row of visible) {
        const card=document.createElement('details'); card.className='continuity-result'; card.dataset.key=row.review_key || '';card.open=opened.has(row.review_key);
        const name=row.before && row.after && row.before.name!==row.after.name ? `${row.before.name} → ${row.after.name}` : (row.after || row.before).name;
        text(card,'summary',`${name} · ${uiText(labels[row.status])}`);
        text(card,'p',row.basis);
        if(row.source_identity?.registered) text(card,'p',uiText('The original record already has a saved identity.'));
        if(row.decision) text(card,'p',uiText('Your decision: {decision}',{decision:row.decision==='confirm'?uiText('confirmed identity'):row.decision==='reject'?uiText('rejected match'):uiText('not reviewed')}));
        if(row.changes.length) text(card,'p',row.changes.join(' · '));
        if(Number.isFinite(row.distance_km)) text(card,'p',uiText('Site separation: {distance} km, using the original world radius.',{distance:decimalText(row.distance_km.toFixed(2))}));
        if(Number.isFinite(row.length_delta_km)) text(card,'p',uiText('Saved route length change: {change} km.',{change:decimalText(signedChange(row.length_delta_km.toFixed(2)))}));
        for(const side of ['before','after']) {
          const value=row[side]; if(!value) continue;
          evidence(card,value,side==='before'?uiText('Original'):uiText('Rebuilt'));
        }
        locationMap(card,row,row.review_key);
        if(editable && row.reviewable) {
          if(row.category==='settlement') text(card,'p',uiText('Rejecting or clearing this decision also clears confirmations for routes that depend on it.'));
          if(row.confirmation_hint) text(card,'p',row.confirmation_hint);
          const actions=document.createElement('div');actions.className='btn-row';
          for(const [decision,label] of [['confirm','Confirm same identity'],['reject','Reject this match'],['clear','Clear decision']]) {
            const button=text(actions,'button',label);button.type='button';button.className='btn btn-ghost btn-sm';
            button.disabled=saving || decision==='confirm'&&(!row.can_confirm || row.decision==='confirm') || decision==='reject'&&row.decision==='reject' || decision==='clear'&&row.decision==='unreviewed';
            button.addEventListener('click',()=>save([{review_key:row.review_key,decision}],row.review_key));
          }
          if(row.manual_pair_target) {
            text(card,'p',uiText('Removing this manual pair restores both unmatched records and clears this decision and dependent route confirmations.'));
            const remove=text(actions,'button',uiText('Remove manual pair'));remove.type='button';remove.className='btn btn-ghost btn-sm';remove.disabled=saving;
            remove.addEventListener('click',()=>save({review_key:row.review_key,decision:'unpair'},row.review_key));
          }
          card.append(actions);
        } else if(editable && row.confirmation_hint && !(row.status==='original_only' && row.manual_pairable)) text(card,'p',row.confirmation_hint);
        if(editable && row.status==='original_only' && row.manual_pairable) pairing(card,row);
        if(row.released_proposal || editable && row.can_release_proposal) reassignment(card,row);
        list.append(card);
      }
      prev.disabled=saving || page===0; next.disabled=saving || (page+1)*pageSize>=rows.length;
      const eligible=visible.filter(row=>row.status==='unchanged' && row.reviewable && row.can_confirm && row.decision==='unreviewed').length;
      bulk.textContent=uiText('Confirm unchanged pairs on this page ({count})',{count:eligible});bulk.disabled=saving || !eligible;
    }
    for(const el of [search,kind,status]) el.addEventListener(el===search?'input':'change',()=>draw(true));
    prev.addEventListener('click',()=>{page--;draw();if(prev.disabled)next.focus();});
    next.addEventListener('click',()=>{page++;draw();if(next.disabled)prev.focus();});
    section.addEventListener('toggle',()=>{if(section.open && !ready){ready=true;draw();}});
  }
  window.AtlasRebuildContinuity={render};
})();
