/* Explicit relationships use stable page identities, never guessed wiki targets. */
(function(root,factory){const api=factory();if(typeof module!=='undefined'&&module.exports)module.exports=api;if(root)root.AtlasLoreRelationships=api;
}(typeof globalThis!=='undefined'?globalThis:this,function(){
  'use strict';
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  /* Mirrors TYPES in world/lore_relationships.py: label, then the source and
     target record types a kind accepts (null means any). A test holds the
     two tables equal. */
  const PEOPLE=['character','faction'];
  const KINDS=Object.freeze({
    related_to:['Related to',null,null],
    member_of:['Member of',['character'],['faction']],
    located_in:['Located in',null,['place']],
    participated_in:['Participated in',PEOPLE,['event']],
    allied_with:['Allied with',PEOPLE,PEOPLE],
    rival_of:['Rival of',PEOPLE,PEOPLE],
    kin_of:['Kin of',['character'],['character']],
    leads:['Leads',['character'],['faction']],
    rules:['Rules',PEOPLE,['place','faction']],
    founded:['Founded',PEOPLE,['place','faction']],
    caused:['Caused',['character','faction','event'],['event']],
    owns:['Owns',PEOPLE,['item']],
  });
  const kinds=Object.fromEntries(Object.entries(KINDS).map(([key,[label]])=>[key,label]));
  function supports(source,target,kind){
    const row=KINDS[kind];if(!row)return false;
    return (!row[1]||row[1].includes(source))&&(!row[2]||row[2].includes(target));
  }
  function create({document:doc}){
    let key='',draft={type:'related_to',target:'',query:'',batch:'',since:'',until:'',note:''},review=null,describing='',mentions=null;
    function clear(){key='';review=null;describing='';mentions=null;draft={type:'related_to',target:'',query:'',batch:'',since:'',until:'',note:''};}
    function acceptMentions(value){mentions=value;}
    /* Optional words on a link, mirroring DETAILS in world/lore_relationships.py. */
    const WORDS=[['since','Since',60],['until','Until',60],['note','Note',500]];
    const wording=link=>[link.since&&t('since {date}',{date:link.since}),link.until&&t('until {date}',{date:link.until})].filter(Boolean).join(', ');
    const who=row=>t('{name} ({type}, record {id})',{name:row.name,type:row.type,id:row.id});
    const relation=label=>t(label).toLowerCase();
    function accept(value){review=value;}
    function mount(host,{page,record,disabled,feedback,preview,save,change,open,refresh,previewMentions,relateMentions}){
      if(!record.report.selected.includes(page.id)||(page.entity_type||'note')==='note')return;
      const next=record.report.id+'/'+page.id;if(next!==key){clear();key=next;}
      if(review?.revision!==record.revision)review=null;
      const el=(tag,text,attrs={})=>{const node=doc.createElement(tag);if(text!==null)node.textContent=text;for(const[k,v]of Object.entries(attrs))node.setAttribute(k,v);return node;};
      const button=(text,fn,off=false)=>{const node=el('button',text,{type:'button',class:'btn btn-ghost btn-sm'});node.disabled=disabled||off;node.addEventListener('click',fn);return node;};
      const panel=el('section',null,{'aria-label':t('Typed record relationships'),class:'lore-relationships'});host.append(panel);panel.append(el('h4',t('Relationships')));if(feedback)panel.append(el('p',feedback,{role:'status','aria-live':'polite'}));
      panel.append(el('p',t('Each link belongs to its source batch; Undo covers the whole batch.'),{'data-hint':''}));
      const local=record.report.pages.filter(p=>record.report.selected.includes(p.id)&&(p.entity_type||'note')!=='note');
      const graph=record.relationship_context||{batches:[],links:[],warnings:[]};
      const available=graph.batches.filter(b=>!b.trash&&b.records.length).sort((a,b)=>Number(b.id===record.report.id)-Number(a.id===record.report.id)||a.title.localeCompare(b.title)||a.id.localeCompare(b.id));
      if(!draft.batch||!available.some(b=>b.id===draft.batch))draft.batch=record.report.id;
      const selectedBatch=graph.batches.find(b=>b.id===draft.batch);
      const records=selectedBatch?.records||local.map(p=>({...p,source_name:record.report.files[p.source].name}));
      const state=record.relationships||{links:[],undo:[],redo:[]};
      const own=graph.links.filter(link=>link.source.batch_id===record.report.id&&link.source.id===page.id||link.target.batch_id===record.report.id&&link.target.id===page.id);
      panel.append(button(t('Refresh relationship targets'),refresh));
      for(const warning of graph.warnings)panel.append(el('p',`${warning.batch_id}: ${warning.message}`,{role:'status'}));
      for(const link of own){const a=link.source,b=link.target,other=a.batch_id===record.report.id&&a.id===page.id?b:a;const row=el('article',null);
        row.append(el('p',t('{source} (record {sourceId}) — {relation} → {target} (record {targetId})',{source:a.name,sourceId:a.id,relation:relation(kinds[link.type]),target:b.name,targetId:b.id})+(wording(link)?` · ${wording(link)}`:'')));
        if(link.note)row.append(el('p',link.note,{class:'lore-relationship-note'}));
        if(a.batch_id!==b.batch_id)row.append(el('p',t('Source batch: {sourceTitle} ({sourceId}). Target batch: {targetTitle} ({targetId}).',{sourceTitle:a.batch_title,sourceId:a.batch_id,targetTitle:b.batch_title,targetId:b.batch_id})));
        for(const endpoint of [a,b])if(endpoint.status!=='active')row.append(el('p',t('{name}: {status}. Restore the original batch from Import history or a world backup to reconnect this identity.',{name:endpoint.name,status:endpoint.status}),{role:'status'}));
        row.append(button(t('Open related record {id}: {name}',{id:other.id,name:other.name}),()=>open(other),!['active','trashed'].includes(other.status)));
        if(link.owner===record.report.id&&!record.trash){
          row.append(button(t('Remove relationship {source} → {target} ({relation})',{source:a.id,target:b.id,relation:t(kinds[link.type])}),()=>change('remove',link.id)));
          if(describing===link.id){
            const form=el('div',null,{class:'lore-relationship-words'}),inputs={};
            for(const[name,label,limit]of WORDS){const field=el('label',t(label)+' ');const input=el(name==='note'?'textarea':'input',null,{maxlength:String(limit),'aria-label':t('{field} of this relationship',{field:t(label)})});input.value=link[name]||'';input.disabled=disabled;field.append(input);form.append(field);inputs[name]=input;}
            form.append(button(t('Save dates and note'),()=>{describing='';change('describe',link.id,Object.fromEntries(WORDS.map(([name])=>[name,inputs[name].value])));}),
              button(t('Cancel'),()=>{describing='';const sibling=panel.nextSibling;panel.remove();mount(host,{page,record,disabled,feedback,preview,save,change,open,refresh,previewMentions,relateMentions});if(sibling)host.insertBefore(host.lastElementChild,sibling);}));
            row.append(form);
          } else {
            row.append(button(t('Dates and note for {source} → {target}',{source:a.id,target:b.id}),()=>{describing=link.id;const sibling=panel.nextSibling;panel.remove();mount(host,{page,record,disabled,feedback,preview,save,change,open,refresh,previewMentions,relateMentions});if(sibling)host.insertBefore(host.lastElementChild,sibling);host.querySelector('.lore-relationship-words input')?.focus();}));
          }
        }
        else if(link.owner!==record.report.id)row.append(el('p',t('This incoming link is owned by its source batch. Open the source record to remove it or use its Undo/Redo history.')));
        panel.append(row);
      }
      if(!own.length)panel.append(el('p',t('No saved incoming or outgoing relationships for this record.')));
      if(record.trash){panel.append(el('p',t('Restore this batch to edit its relationships.')));return;}
      panel.append(button(t('Undo relationship change'),()=>change('undo'),!state.undo.length),button(t('Redo relationship change'),()=>change('redo'),!state.redo.length));
      const batchLabel=el('label',t('Target import batch')+' '),batchPicker=el('select',null,{'aria-label':t('Target import batch')});
      for(const batch of available)batchPicker.append(el('option',batch.id===record.report.id?t('This batch: {title} · {id}',{title:batch.title,id:batch.id}):`${batch.title} · ${batch.id}`,{value:batch.id}));
      batchPicker.value=draft.batch;batchPicker.disabled=disabled;batchLabel.append(batchPicker);panel.append(batchLabel);
      batchPicker.addEventListener('change',()=>{draft.batch=batchPicker.value;draft.target='';draft.query='';review=null;const sibling=panel.nextSibling;panel.remove();mount(host,{page,record,disabled,feedback,preview,save,change,open,refresh,previewMentions,relateMentions});if(sibling)host.insertBefore(host.lastElementChild,sibling);host.querySelector('[aria-label="Target import batch"]')?.focus();});
      const typeLabel=el('label',t('Relationship type')+' '),type=el('select',null,{'aria-label':t('Relationship type')});
      for(const[value,label]of Object.entries(kinds)){const option=el('option',t(label),{value});option.disabled=!records.some(p=>(draft.batch!==record.report.id||p.id!==page.id)&&supports(page.entity_type,p.entity_type,value));type.append(option);}
      type.value=draft.type;type.disabled=disabled;typeLabel.append(type);panel.append(typeLabel);
      const searchLabel=el('label',t('Find relationship target')+' '),search=el('input',null,{type:'search','aria-label':t('Find relationship target'),placeholder:t('Name or alias in this batch')});search.value=draft.query;search.disabled=disabled;searchLabel.append(search);panel.append(searchLabel);
      const targetLabel=el('label',t('Relationship target')+' '),target=el('select',null,{'aria-label':t('Relationship target')});target.disabled=disabled;targetLabel.append(target);panel.append(targetLabel);
      const status=el('p','',{role:'status'}),previewArea=el('div',null,{'aria-live':'polite','data-relationship-review':''});panel.append(status);
      // When it began and ended, in the world's own dating, and a note: all optional.
      const words=el('div',null,{class:'lore-relationship-words'});
      for(const[name,label,limit]of WORDS){const field=el('label',t('{label} (optional)',{label:t(label)})+' ');const input=el(name==='note'?'textarea':'input',null,{maxlength:String(limit),'aria-label':name==='since'?t('Relationship since'):name==='until'?t('Relationship until'):t('Relationship note'),placeholder:name==='note'?'':t('Year 312, the Long Winter…')});input.value=draft[name];input.disabled=disabled;input.addEventListener('input',()=>{draft[name]=input.value;review=null;drawReview();});field.append(input);words.append(field);}
      panel.append(words);
      const reviewButton=button(t('Review relationship'),()=>preview(page.id,draft.target,draft.type,draft.batch,{since:draft.since,until:draft.until,note:draft.note}),!draft.target);panel.append(reviewButton,previewArea);
      function drawReview(){previewArea.replaceChildren();if(!review)return;
        const reviewed=wording(review.details||{});
        previewArea.append(el('p',t('Review: {source} — {relation} → {target}{details}. No link has been saved by this review.',{source:who(review.source),relation:relation(review.label),target:review.target.batch_id?t('{target} in {batch} ({batchId})',{target:who(review.target),batch:review.target.batch_title,batchId:review.target.batch_id}):who(review.target),details:reviewed?`, ${reviewed}`:''})));
        if(review.details?.note)previewArea.append(el('p',t('Note: {note}',{note:review.details.note})));
        previewArea.append(button(t('Save reviewed relationship'),()=>save(review)),button(t('Cancel relationship review'),()=>{review=null;drawReview();}));
      }
      function options(){const query=draft.query.trim().toLocaleLowerCase(),matches=records.filter(p=>(draft.batch!==record.report.id||p.id!==page.id)&&supports(page.entity_type,p.entity_type,draft.type)&&[p.title,...p.aliases].some(name=>name.toLocaleLowerCase().includes(query)));
        target.replaceChildren(el('option',t('Choose an exact target'),{value:''}));
        for(const p of matches.slice(0,100))target.append(el('option',t('{title} · {type} · record {id} · {file}:{row}',{title:p.title,type:p.entity_type,id:p.id,file:p.source_name,row:p.row}),{value:p.id}));
        if(![...target.options].some(o=>o.value===draft.target))draft.target='';target.value=draft.target;
        status.textContent=t('{shown} of {count} matching typed records in the selected batch. Search to reach other targets. Names may repeat; record and source numbers distinguish them.',{shown:Math.min(100,matches.length),count:matches.length});
        reviewButton.disabled=disabled||!draft.target;drawReview();
      }
      search.addEventListener('input',()=>{draft.query=search.value;review=null;options();});
      type.addEventListener('change',()=>{draft.type=type.value;draft.target='';review=null;options();});
      target.addEventListener('change',()=>{draft.target=target.value;review=null;reviewButton.disabled=disabled||!draft.target;drawReview();});
      const cited=page.links||[];if(cited.length){const suggestions=el('details',null);suggestions.append(el('summary',t('Find targets mentioned in source wiki links')));for(const mention of cited)suggestions.append(button(t('Find target {name}',{name:mention.target}),()=>{draft.query=mention.target;search.value=draft.query;draft.target='';review=null;options();search.focus();}));panel.append(suggestions);}
      // Every record this page's wiki links name uniquely, related in one reviewed step.
      if(cited.some(link=>link.status==='unique')&&previewMentions){
        const area=el('div',null,{'aria-live':'polite','data-mentions-review':''});
        panel.append(button(t('Relate the records this page mentions'),()=>previewMentions(page.id)),area);
        if(mentions&&mentions.revision===record.revision&&mentions.source.id===page.id){
          const names=mentions.targets.map(who).join(', ');
          area.append(el('p',mentions.targets.length?t('Review: {source} — related to → {targets}. No link has been saved by this review.',{source:mentions.source.name,targets:names}):t('No mentioned record is left to relate.')));
          if(mentions.skipped.length)area.append(el('p',t('Not related: {list}.',{list:mentions.skipped.map(row=>`${row.target} (${row.reason})`).join('; ')})));
          if(mentions.targets.length)area.append(button(mentions.targets.length===1?t('Save 1 relationship'):t('Save {count} relationships',{count:mentions.targets.length}),()=>relateMentions(mentions)));
        }
      }
      options();
    }
    return {mount,clear,accept,acceptMentions};
  }
  return {create,supports,KINDS};
}));
