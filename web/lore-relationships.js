/* Explicit relationships use stable page identities, never guessed wiki targets. */
(function(root,factory){const api=factory();if(typeof module!=='undefined'&&module.exports)module.exports=api;if(root)root.AtlasLoreRelationships=api;
}(typeof globalThis!=='undefined'?globalThis:this,function(){
  'use strict';
  const kinds={related_to:'Related to',member_of:'Member of',located_in:'Located in',participated_in:'Participated in'};
  function supports(source,target,kind){return kind==='related_to'||kind==='member_of'&&source==='character'&&target==='faction'||kind==='located_in'&&target==='place'||kind==='participated_in'&&['character','faction'].includes(source)&&target==='event';}
  function create({document:doc}){
    let key='',draft={type:'related_to',target:'',query:''},review=null;
    function clear(){key='';review=null;draft={type:'related_to',target:'',query:''};}
    function accept(value){review=value;}
    function mount(host,{page,record,disabled,feedback,preview,save,change,open}){
      if(!record.report.selected.includes(page.id)||(page.entity_type||'note')==='note')return;
      const next=record.report.id+'/'+page.id;if(next!==key){clear();key=next;}
      if(review?.revision!==record.revision)review=null;
      const el=(tag,text,attrs={})=>{const node=doc.createElement(tag);if(text!==null)node.textContent=text;for(const[k,v]of Object.entries(attrs))node.setAttribute(k,v);return node;};
      const button=(text,fn,off=false)=>{const node=el('button',text,{type:'button',class:'btn btn-ghost btn-sm'});node.disabled=disabled||off;node.addEventListener('click',fn);return node;};
      const panel=el('section',null,{'aria-label':'Typed record relationships',class:'lore-relationships'});host.append(panel);panel.append(el('h4','Relationships'));if(feedback)panel.append(el('p',feedback,{role:'status','aria-live':'polite'}));
      panel.append(el('p','Links are directed and stay within this imported batch. Choose the exact target, review the sentence, then save. Duplicate names and aliases never select a target automatically. Wiki links remain unchanged. Undo/Redo applies to this whole batch, which can hold up to 500 relationships.'));
      const records=record.report.pages.filter(p=>record.report.selected.includes(p.id)&&(p.entity_type||'note')!=='note'),byId=new Map(records.map(p=>[p.id,p]));
      const state=record.relationships||{links:[],undo:[],redo:[]};
      const own=state.links.filter(link=>link.source===page.id||link.target===page.id);
      for(const link of own){const a=byId.get(link.source),b=byId.get(link.target),other=page.id===link.source?b:a;const row=el('article',null);
        row.append(el('p',`${a.title} (record ${a.id}) — ${kinds[link.type].toLowerCase()} → ${b.title} (record ${b.id})`));
        row.append(button('Open related record '+other.id+': '+other.title,()=>open(other)));
        if(!record.trash)row.append(button('Remove relationship '+a.id+' → '+b.id+' ('+kinds[link.type]+')',()=>change('remove',link.id)));
        panel.append(row);
      }
      if(!own.length)panel.append(el('p','No saved incoming or outgoing relationships for this record.'));
      if(record.trash){panel.append(el('p','Restore this batch to edit its relationships.'));return;}
      panel.append(button('Undo relationship change',()=>change('undo'),!state.undo.length),button('Redo relationship change',()=>change('redo'),!state.redo.length));
      const typeLabel=el('label','Relationship type '),type=el('select',null,{'aria-label':'Relationship type'});
      for(const[value,label]of Object.entries(kinds)){const option=el('option',label,{value});option.disabled=!records.some(p=>p.id!==page.id&&supports(page.entity_type,p.entity_type,value));type.append(option);}
      type.value=draft.type;type.disabled=disabled;typeLabel.append(type);panel.append(typeLabel);
      const searchLabel=el('label','Find relationship target '),search=el('input',null,{type:'search','aria-label':'Find relationship target',placeholder:'Name or alias in this batch'});search.value=draft.query;search.disabled=disabled;searchLabel.append(search);panel.append(searchLabel);
      const targetLabel=el('label','Relationship target '),target=el('select',null,{'aria-label':'Relationship target'});target.disabled=disabled;targetLabel.append(target);panel.append(targetLabel);
      const status=el('p','',{role:'status'}),previewArea=el('div',null,{'aria-live':'polite','data-relationship-review':''});panel.append(status);
      const reviewButton=button('Review relationship',()=>preview(page.id,draft.target,draft.type),!draft.target);panel.append(reviewButton,previewArea);
      function drawReview(){previewArea.replaceChildren();if(!review)return;
        previewArea.append(el('p',`Review: ${review.source.name} (${review.source.type}, record ${review.source.id}) — ${review.label.toLowerCase()} → ${review.target.name} (${review.target.type}, record ${review.target.id}). No link has been saved by this review.`));
        previewArea.append(button('Save reviewed relationship',()=>save(review)),button('Cancel relationship review',()=>{review=null;drawReview();}));
      }
      function options(){const query=draft.query.trim().toLocaleLowerCase(),matches=records.filter(p=>p.id!==page.id&&supports(page.entity_type,p.entity_type,draft.type)&&[p.title,...p.aliases].some(name=>name.toLocaleLowerCase().includes(query)));
        target.replaceChildren(el('option','Choose an exact target',{value:''}));
        for(const p of matches.slice(0,100))target.append(el('option',`${p.title} · ${p.entity_type} · record ${p.id} · ${record.report.files[p.source].name}:${p.row}`,{value:p.id}));
        if(![...target.options].some(o=>o.value===draft.target))draft.target='';target.value=draft.target;
        status.textContent=`${Math.min(100,matches.length)} of ${matches.length} matching typed records. Search to reach other targets. Names may repeat; record and source numbers distinguish them.`;
        reviewButton.disabled=disabled||!draft.target;drawReview();
      }
      search.addEventListener('input',()=>{draft.query=search.value;review=null;options();});
      type.addEventListener('change',()=>{draft.type=type.value;draft.target='';review=null;options();});
      target.addEventListener('change',()=>{draft.target=target.value;review=null;reviewButton.disabled=disabled||!draft.target;drawReview();});
      const mentions=page.links||[];if(mentions.length){const suggestions=el('details',null);suggestions.append(el('summary','Find targets mentioned in source wiki links'));for(const mention of mentions)suggestions.append(button('Find target '+mention.target,()=>{draft.query=mention.target;search.value=draft.query;draft.target='';review=null;options();search.focus();}));panel.append(suggestions);}
      options();
    }
    return {mount,clear,accept};
  }
  return {create,supports};
}));
