/* Guided, saved-world feature labels that become ordinary editable captions. */
(function(root,factory){const api=factory();if(typeof module!=='undefined'&&module.exports)module.exports=api;if(root)root.AtlasRenderFeatureLettering=api;}(typeof globalThis!=='undefined'?globalThis:this,function(){
  'use strict';
  // Interface text in the reader's language (web/interface-language.js).
  const t=(key,values={})=>globalThis.AtlasInterfaceLanguage?.t?.(key,values)
    ??String(key).replace(/\{(\w+)\}/g,(match,name)=>(name in values?String(values[name]):match));
  const lettering=typeof module!=='undefined'&&module.exports?require('./render-lettering.js'):globalThis.AtlasRenderLettering;
  const GROUPS=['regions','terrain','rivers','routes'];
  const IDENTIFIER=/^[a-zA-Z0-9:_-]{1,100}$/;

  function validate(raw){
    if(!raw||raw.version!==1||!Array.isArray(raw.groups)||!Array.isArray(raw.candidates)||raw.candidates.length>160||!Number.isInteger(raw.total))throw Error(t('Invalid saved feature lettering catalogue.'));
    const seen=new Set();
    const groups=raw.groups.map(row=>{
      if(!row||!GROUPS.includes(row.id)||seen.has(row.id)||typeof row.label!=='string'||!row.label.trim()||typeof row.description!=='string'||!Number.isInteger(row.count)||row.count<0||row.count>160)throw Error(t('Invalid feature lettering group.'));
      seen.add(row.id);return {id:row.id,label:row.label.trim().slice(0,80),description:row.description.trim().slice(0,300),count:row.count};
    });
    const ids=new Set();
    const candidates=raw.candidates.map(row=>{
      if(!row||!IDENTIFIER.test(row.id)||ids.has(row.id)||!GROUPS.includes(row.group)||typeof row.label!=='string'||!row.label.trim()||typeof row.description!=='string')throw Error(t('Invalid saved feature lettering candidate.'));
      ids.add(row.id);const caption=lettering.validate([row.caption])[0];
      if(caption.source!==row.id)throw Error(t('Feature lettering source does not match its candidate.'));
      return {id:row.id,group:row.group,label:row.label.trim().slice(0,260),description:row.description.trim().slice(0,400),caption};
    });
    if(raw.total!==candidates.length)throw Error(t('Feature lettering total does not match its candidates.'));
    if(groups.some(group=>group.count!==candidates.filter(row=>row.group===group.id).length))throw Error(t('Feature lettering group counts do not match their candidates.'));
    return {version:1,groups,candidates,total:candidates.length,source:String(raw.source||'').slice(0,500)};
  }

  function create({document:doc,studio,state,request,onAdd,isLocal=()=>false}){
    const node=id=>doc.getElementById(id);let data=null,owner='',version=0,alive=true;
    function option(select,value,text){const item=doc.createElement('option');item.value=value;item.textContent=text;select.append(item);}
    function chosen(){return data?.candidates.find(row=>row.id===node('render-feature-label-select')?.value);}
    function renderChoice(){
      const row=chosen(),input=node('render-feature-label-text'),evidence=node('render-feature-label-evidence');
      if(input)input.value=row?.caption.text||'';
      if(evidence)evidence.textContent=row?`${row.description} ${t('This creates editable lettering only.')}`:t('No saved feature is available in this group.');
      renderAvailability();
    }
    function renderAvailability(){
      const row=chosen(),button=node('btn-render-feature-label');if(!button)return;
      button.disabled=!row;const copies=row?(studio.appearance?.page_labels||[]).filter(item=>item.source===row.id).length:0;
      button.textContent=copies?t('Add another label · {count} already on map',{count:copies}):t('Add feature label');
    }
    function renderCandidates(){
      const select=node('render-feature-label-select'),group=node('render-feature-label-group')?.value;if(!select)return;
      const previous=select.value;select.replaceChildren();
      for(const row of data?.candidates||[])if(row.group===group)option(select,row.id,row.label);
      if([...select.options].some(item=>item.value===previous))select.value=previous;
      renderChoice();
    }
    function renderData(){
      const group=node('render-feature-label-group');if(!group||!data)return;
      const previous=group.value;group.replaceChildren();
      for(const row of data.groups){option(group,row.id,`${row.label} · ${row.count}`);group.lastElementChild.disabled=!row.count;}
      if([...group.options].some(item=>item.value===previous&&!item.disabled))group.value=previous;
      else group.value=data.groups.find(row=>row.count)?.id||data.groups[0]?.id||'';
      const status=node('render-feature-label-status');if(status)status.textContent=data.total?t('{count} saved feature paths are ready. Choose one, review its text, then add it as an editable label.',{count:data.total}):t('This world has no compatible saved feature paths.');
      renderCandidates();
    }
    async function load(force=false){
      const panel=node('render-feature-label-panel'),world=state.activeWorldId||'';
      if(panel)panel.hidden=isLocal();
      if(isLocal())return;
      if(!world){owner='';data=null;return;}
      if(!force&&owner===world&&data){renderAvailability();return;}
      owner=world;data=null;const current=++version,status=node('render-feature-label-status');
      if(status)status.textContent=t('Reading saved regions, terrain, rivers and routes…');
      try{
        const response=await request(`/api/worlds/${encodeURIComponent(world)}/render-studio/feature-labels`),raw=await response.json();
        if(!response.ok)throw Error(raw.error||t('Saved feature lettering could not load.'));
        if(!alive||current!==version||state.activeWorldId!==world)return;
        data=validate(raw);renderData();
      }catch(error){if(alive&&current===version&&status)status.textContent=`${error.message} ${t('Reopen the map to retry.')}`;}
    }
    function init(){
      node('render-feature-label-group')?.addEventListener('change',renderCandidates);
      node('render-feature-label-select')?.addEventListener('change',renderChoice);
      node('btn-render-feature-label')?.addEventListener('click',()=>{
        const row=chosen(),input=node('render-feature-label-text');if(!row||!input)return;
        const text=input.value.trim();if(!text){input.setCustomValidity(t('Enter the label text.'));input.reportValidity();input.setCustomValidity('');return;}
        try{onAdd(lettering.validate([{...row.caption,text}])[0],row);renderAvailability();
          node('render-feature-label-status').textContent=t('Added “{text}” from {feature}. The saved feature and canonical name are unchanged.',{text,feature:row.label});
        }catch(error){node('render-feature-label-status').textContent=error.message;}
      });
    }
    return {init,render:()=>load(false),refresh:()=>load(true),validate,
      dispose(){alive=false;version+=1;}};
  }
  return {GROUPS,validate,create};
}));
