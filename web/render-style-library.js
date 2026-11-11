/* Saved artwork styles: a name for a copied style, kept in the shared on-disk
   library beside structures and artwork. Using one makes it the copied style,
   so it reaches a map only through the ordinary preview and Apply. */
(function(root,factory){const api=factory();
  if(typeof module!=='undefined'&&module.exports)module.exports=api;
  if(root)root.AtlasStyleLibrary=api;
}(typeof globalThis!=='undefined'?globalThis:this,function(){
  'use strict';
  const Helpers=typeof module!=='undefined'&&module.exports?require('./shared-helpers.js'):globalThis.AtlasHelpers;
  // Interface text in the reader's language (web/interface-language.js).
  const t=(key,values={})=>globalThis.AtlasInterfaceLanguage?.t?.(key,values)
    ??String(key).replace(/\{(\w+)\}/g,(match,name)=>(name in values?String(values[name]):match));
  function create({document:doc,request,URL:urls,copied,onUse,confirm}) {
    const node=id=>doc.getElementById(id), listeners=[];
    let entries=[], selected='', ready=false, busy=false, alive=true, metadataKey='';
    const status=text=>{if(alive&&node('style-library-status'))node('style-library-status').textContent=text;};
    const current=()=>entries.find(entry=>entry.id===selected);
    function listen(id,event,fn){const el=node(id);if(!el)return;el.addEventListener(event,fn);listeners.push([el,event,fn]);}
    async function json(url,body){
      const response=await request(url,body?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{});
      const value=await response.json();if(!response.ok)throw Error(value.error||t('Style library request failed.'));return value;
    }
    function describe(values){
      const line=values.dash==='solid'?'solid line':`${values.dash} line`;
      const fill=values.fill==='none'?'no fill':`fill ${values.fill}`;
      const shadow=values.shadow>0?`, shadow ${Math.round(values.shadow*100)}%`:'';
      const blend=values.blend==='normal'?'':`, ${values.blend} blend`;
      const ends=values.cap==='auto'?'automatic line ends':`${values.cap} line ends`;
      return `Ink ${values.stroke}, ${fill}, ${values.width} px ${line}, ${Math.round(values.opacity*100)}% opacity${shadow}${blend}; ${ends}, ${values.join} corners.`;
    }
    function sync(){
      if(!node('style-library-panel'))return;
      const entry=current();
      for(const id of ['btn-style-library-refresh','style-library-search','style-library-filter','style-library-list','btn-style-library-export','style-library-import'])node(id).disabled=busy;
      node('btn-style-library-save').disabled=busy||!copied();
      for(const id of ['btn-style-library-use','btn-style-library-metadata','style-library-name','style-library-tags'])node(id).disabled=busy||!entry;
      node('btn-style-library-use').hidden=!!entry?.trashed;
      node('btn-style-library-trash').hidden=!entry||entry.trashed;node('btn-style-library-trash').disabled=busy||!entry;
      node('btn-style-library-restore').hidden=!entry?.trashed;node('btn-style-library-restore').disabled=busy||!entry;
      node('btn-style-library-delete').hidden=!entry?.trashed;node('btn-style-library-delete').disabled=busy||!entry;
    }
    function render(){
      if(!alive||!node('style-library-panel'))return;
      const query=node('style-library-search').value.trim().toLowerCase(), trash=node('style-library-filter').value==='trash';
      const matches=entries.filter(entry=>entry.trashed===trash&&`${entry.name} ${entry.tags}`.toLowerCase().includes(query));
      if(!matches.some(entry=>entry.id===selected))selected=matches[0]?.id||'';
      const list=node('style-library-list');list.replaceChildren();
      for(const entry of matches){const option=doc.createElement('option');option.value=entry.id;option.textContent=entry.tags?`${entry.name} · ${entry.tags}`:entry.name;list.append(option);}
      list.value=selected;
      const entry=current(), key=entry?`${entry.id}:${entry.revision}`:'';
      if(key!==metadataKey){metadataKey=key;node('style-library-name').value=entry?.name||'';node('style-library-tags').value=entry?.tags||'';}
      node('style-library-info').textContent=entry?describe(entry.values)
        :ready?(trash?t('The style trash is empty.'):t('No saved styles yet. Copy an object\'s style above, name it, and save it here.'))
        :t('Open this library to read saved styles.');
      sync();
    }
    async function refreshData(preferred=''){
      const result=await json('/api/style-library');if(!alive)return;
      entries=result.entries;ready=true;if(preferred)selected=preferred;render();
      status(t('{count} / {max} saved styles, including trash.',{count:result.count,max:result.max_entries})+(result.damaged.length?' '+t('Damaged entries: {names}. They have not been removed.',{names:result.damaged.join(', ')}):''));
    }
    /* The pressed button and the list say the library is being read or
       written. */
    const track=(action,control)=>Helpers.trackWork(action,{control,region:node('style-library-list'),
        notice:{title:'Still working in the style library',detail:'Saved styles are read and written on this device.'}},doc);
    async function run(action,control=null){
      if(busy||!alive)return;busy=true;sync();
      try{await track(action,control);}catch(error){status(error.message);}
      finally{busy=false;if(alive)sync();}
    }
    function save(){return run(async()=>{
      const style=copied();if(!style)throw Error(t('Copy an object style first, then save it here.'));
      const name=node('style-library-save-name').value.trim()||style.name;
      const result=await json('/api/style-library',{action:'save',name,tags:node('style-library-save-tags').value,values:style.values});
      if(!alive)return;
      node('style-library-save-name').value='';node('style-library-save-tags').value='';node('style-library-filter').value='active';node('style-library-search').value='';
      await refreshData(result.entry.id);status(t('Saved “{name}”. It can be used in any map or scene; no artwork changed.',{name:result.entry.name}));
    },node('btn-style-library-save'));}
    function mutate(action){return run(async()=>{
      const entry=current();if(!entry)return;
      const body={action,id:entry.id,revision:entry.revision,name:node('style-library-name').value,tags:node('style-library-tags').value};
      if(action==='delete'){
        if(!confirm||!await confirm({eyebrow:t('Style library'),title:t('Permanently remove “{name}”?',{name:entry.name}),description:t('This removes the saved style and cannot be undone. Export saved styles first to keep a portable copy. Artwork already styled with it keeps its colours and lines.'),confirmLabel:t('Remove permanently')}))return;
        if(!alive)return;
      }
      await json('/api/style-library',body);if(!alive)return;
      await refreshData();
      status(t(action==='trash'?'Moved to the style trash. Choose Trash to restore it. Styled artwork is unchanged.':action==='restore'?'Restored. Choose Saved styles to use it.':action==='delete'?'Saved style permanently removed. Styled artwork is unchanged.':'Saved the name and tags. Artwork already styled with it is unchanged.'));
    },node('btn-style-library-'+action));}
    function exportAll(){return run(async()=>{
      const documentValue=await json('/api/style-library?export=1');if(!alive)return;
      if(!documentValue.styles.length){status(t('There are no saved styles to export. Styles in the trash are not exported.'));return;}
      const url=urls.createObjectURL(new Blob([JSON.stringify(documentValue,null,2)],{type:'application/json'}));
      const link=doc.createElement('a');link.href=url;link.download='cartovox-saved-styles.json';
      doc.body.append(link);link.click();link.remove();setTimeout(()=>urls.revokeObjectURL(url),1000);
      status(documentValue.styles.length===1?t('Exported 1 saved style as one portable file.'):t('Exported {count} saved styles as one portable file.',{count:documentValue.styles.length}));
    },node('btn-style-library-export'));}
    function importFile(event){
      const file=event.target.files?.[0];event.target.value='';if(!file)return;
      return run(async()=>{
        if(file.size>2*1024*1024)throw Error(t('A saved styles file is limited to 2 MiB.'));
        let parsed;try{parsed=JSON.parse(await file.text());}catch{throw Error(t('That file is not a CartoVox saved styles file.'));}
        const result=await json('/api/style-library',{action:'import',document:parsed});if(!alive)return;
        node('style-library-filter').value='active';node('style-library-search').value='';
        await refreshData(result.entries[0]?.id||'');
        status(result.entries.length===1?t('Imported 1 saved style. Names that already existed are kept side by side.'):t('Imported {count} saved styles. Names that already existed are kept side by side.',{count:result.entries.length}));
      });
    }
    function init(){
      if(!node('style-library-panel'))return;
      listen('style-library-panel','toggle',()=>{if(node('style-library-panel').open&&!ready)run(()=>refreshData());});
      listen('btn-style-library-refresh','click',()=>run(()=>refreshData(),node('btn-style-library-refresh')));
      listen('style-library-search','input',render);listen('style-library-filter','change',render);
      listen('style-library-list','change',event=>{selected=event.target.value;render();});
      listen('btn-style-library-save','click',save);
      listen('btn-style-library-use','click',()=>{const entry=current();if(!entry||entry.trashed)return;onUse({name:entry.name,values:{...entry.values},saved:true});status(t('Using “{name}”. Select artwork, choose the properties above and preview.',{name:entry.name}));});
      for(const action of ['metadata','trash','restore','delete'])listen('btn-style-library-'+action,'click',()=>mutate(action));
      listen('btn-style-library-export','click',exportAll);
      listen('style-library-import','change',importFile);
      render();
    }
    return {init,sync,describe,dispose(){alive=false;listeners.splice(0).forEach(([el,event,fn])=>el.removeEventListener(event,fn));}};
  }
  return {create};
}));
