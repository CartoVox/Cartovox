/* Shared on-disk structure catalog. Placed copies are ordinary map objects;
   a copy placed from here can stay linked to its entry (render-structure-links.js). */
(function(root,factory){const api=factory();
  if(typeof module!=='undefined'&&module.exports)module.exports=api;
  if(root)root.AtlasStructureLibrary=api;
}(typeof globalThis!=='undefined'?globalThis:this,function(){
  'use strict';
  // A figure from toFixed in the reader's decimal mark (web/formatting.js).
  const decimalText = figure => globalThis.AtlasFormatting?.localDecimal?.(figure) ?? figure;
  const Helpers=typeof module!=='undefined'&&module.exports?require('./shared-helpers.js'):globalThis.AtlasHelpers;
  // Interface text in the reader's language (web/interface-language.js).
  const t=(key,values={})=>globalThis.AtlasInterfaceLanguage?.t?.(key,values)
    ??String(key).replace(/\{(\w+)\}/g,(match,name)=>(name in values?String(values[name]):match));
  function create({document:doc,request,URL:urls,catalog,capture,loaded,onLoad,owner,loadVersion,confirm,canCapture,ownerId=()=>'',onReplaced=()=>{},onChanged=()=>{}}) {
    const node=id=>doc.getElementById(id), listeners=[];
    let entries=[], selected='', ready=false, busy=false, alive=true, metadataKey='';
    const status=text=>{if(alive)node('structure-library-status').textContent=text;};
    const current=()=>entries.find(entry=>entry.id===selected);
    const tools=()=>globalThis.AtlasRenderStructures;
    const images=()=>globalThis.AtlasRenderArt;
    function listen(id,event,fn){const el=node(id);if(!el)return;el.addEventListener(event,fn);listeners.push([el,event,fn]);}
    async function json(url,body){
      const response=await request(url,body?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{});
      const value=await response.json();if(!response.ok)throw Error(value.error||t('Structure library request failed.'));return value;
    }
    function sync(){
      if(!node('structure-library-panel'))return;
      const entry=current();
      for(const id of ['btn-library-refresh','structure-library-search','structure-library-filter','structure-library-list','structure-library-import'])if(node(id))node(id).disabled=busy;
      if(node('btn-library-export-all'))node('btn-library-export-all').disabled=busy||(ready&&!entries.some(entry=>!entry.trashed));
      node('btn-library-save-selection').disabled=busy||!canCapture();
      node('btn-library-save-loaded').disabled=busy||!loaded();
      for(const id of ['btn-library-load','btn-library-export','btn-library-metadata','structure-library-name','structure-library-tags'])node(id).disabled=busy||!entry;
      if(node('btn-library-replace'))node('btn-library-replace').disabled=busy||!entry||entry.trashed||!canCapture();
      if(node('btn-library-update-copies'))node('btn-library-update-copies').disabled=busy||!entry||entry.trashed;
      node('btn-library-trash').hidden=!entry||entry.trashed;node('btn-library-trash').disabled=busy||!entry;
      node('btn-library-restore').hidden=!entry?.trashed;node('btn-library-restore').disabled=busy||!entry;
      node('btn-library-delete').hidden=!entry?.trashed;node('btn-library-delete').disabled=busy||!entry;
    }
    function render(){
      if(!alive)return;
      const query=node('structure-library-search').value.trim().toLowerCase(), trash=node('structure-library-filter').value==='trash';
      const matches=entries.filter(entry=>entry.trashed===trash&&`${entry.name} ${entry.tags} ${entry.source.name}`.toLowerCase().includes(query));
      if(!matches.some(entry=>entry.id===selected))selected=matches[0]?.id||'';
      const list=node('structure-library-list');list.replaceChildren();
      for(const entry of matches){const option=doc.createElement('option');option.value=entry.id;option.textContent=`${entry.name} · ${t('{count} objects',{count:entry.objects})}`;list.append(option);}
      list.value=selected;
      const entry=current(), key=entry?`${entry.id}:${entry.revision}`:'';
      if(key!==metadataKey){
        metadataKey=key;
        node('structure-library-name').value=entry?.name||'';node('structure-library-tags').value=entry?.tags||'';
        const preview=node('structure-library-preview');preview.hidden=!entry;
        if(entry)preview.src=`/api/structure-library/preview?id=${encodeURIComponent(entry.id)}&revision=${entry.revision}`;
        else preview.removeAttribute('src');
      }
      node('structure-library-info').textContent=entry
        ? t(entry.source.kind==='selection'?'{count} objects · {images} images · Selection from {source} · saved {date}. Preview omits hidden objects.':'{count} objects · {images} images · Loaded structure: {source} · saved {date}. Preview omits hidden objects.',
          {count:entry.objects,images:entry.images,source:entry.source.name,date:new Date(entry.created_at*1000).toLocaleDateString(globalThis.AtlasInterfaceLanguage?.locale?.())})
        : ready?t('No matching saved structures. Save a selection, or load a file above and save it to the library.'):t('Open this library to read saved structures.');
      sync();
    }
    async function refreshData(preferred=''){
      const result=await json('/api/structure-library');if(!alive)return;
      entries=result.entries;ready=true;if(preferred)selected=preferred;render();onChanged();
      status(t('{count} / {max} entries · {size} / {limit} MiB, including trash.',{count:result.count,max:result.max_entries,size:decimalText((result.bytes/1048576).toFixed(1)),limit:Math.round(result.max_bytes/1048576)})+(result.damaged.length?' '+t('Damaged entries: {names}. They have not been removed.',{names:result.damaged.join(', ')}):''));
    }
    /* The pressed button and the list say the library is being read or
       written. */
    const track=(action,control)=>Helpers.trackWork(action,{control,region:node('structure-library-list'),
        notice:{title:'Still working in the structure library',detail:'Saved structures are read and written on this device; one with many images takes a moment.'}},doc);
    async function run(action,control=null){
      if(busy||!alive)return;busy=true;sync();
      try{await track(action,control);}catch(error){status(error.message+' '+t('Refresh the library to retry.'));}
      finally{busy=false;if(alive)sync();}
    }
    async function read(entry){
      const result=await json(`/api/structure-library?id=${encodeURIComponent(entry.id)}`);
      const value=tools().validate(result.structure,catalog());
      await images().verifyImages(value.assets);
      // Imported artwork keeps its original beside the saved maps it is placed in.
      if(ownerId()&&value.assets.some(asset=>asset.original))await json('/api/structure-library',{action:'adopt',id:entry.id,owner:ownerId()});
      return value;
    }
    function download(value){
      const url=urls.createObjectURL(new Blob([tools().encode(value)],{type:'application/json'}));
      const link=doc.createElement('a');link.href=url;link.download=`${value.name.replace(/[^a-zA-Z0-9_-]+/g,'-').slice(0,60)||'atlas'}.atlas-structure.json`;
      doc.body.append(link);link.click();link.remove();setTimeout(()=>urls.revokeObjectURL(url),1000);
    }
    /* The whole library in one file, and back. Entries go up in batches
       that stay under the server's request limit; the server skips any it
       already holds, so importing the same file twice adds nothing. */
    const ARCHIVE='cartovox-structure-library',BATCH_BYTES=24*1024*1024,BATCH_ENTRIES=100;
    function saveFile(name,value){
      const url=urls.createObjectURL(new Blob([JSON.stringify(value)],{type:'application/json'}));
      const link=doc.createElement('a');link.href=url;link.download=name;
      doc.body.append(link);link.click();link.remove();setTimeout(()=>urls.revokeObjectURL(url),1000);
    }
    function exportAll(){return run(async()=>{
      if(!ready)await refreshData();if(!alive)return;
      const active=entries.filter(entry=>!entry.trashed);if(!active.length)throw Error(t('The structure library has no saved structures to export.'));
      const archived=[];
      for(const [index,entry]of active.entries()){
        status(t('Reading {number} of {count} saved structures…',{number:index+1,count:active.length}));
        // Imported artwork's originals travel in the file too.
        const result=await json(`/api/structure-library?id=${encodeURIComponent(entry.id)}&originals=1`)
          .catch(error=>{throw Error(`${entry.name}: ${error.message}`);});if(!alive)return;
        archived.push({structure:result.structure,tags:entry.tags,source:entry.source,...(Object.keys(result.originals||{}).length?{originals:result.originals}:{})});
      }
      saveFile('cartovox-structure-library.json',{format:ARCHIVE,version:1,exported_at:new Date().toISOString(),entries:archived});
      status(archived.length===1?t('Exported 1 saved structure to one library file. Trash is not included.'):t('Exported {count} saved structures to one library file. Trash is not included.',{count:archived.length}));
    },node('btn-library-export-all'));}
    function batches(items){
      const out=[];let batch=[],bytes=0;
      for(const item of items){
        const size=JSON.stringify(item).length;
        if(batch.length&&(bytes+size>BATCH_BYTES||batch.length>=BATCH_ENTRIES)){out.push(batch);batch=[];bytes=0;}
        batch.push(item);bytes+=size;
      }
      if(batch.length)out.push(batch);return out;
    }
    function importFile(event){
      const input=event.target,file=input.files?.[0];input.value='';if(!file)return;
      return run(async()=>{
        let value;try{value=JSON.parse(await file.text());}catch(_){throw Error(t('{file} is not a structure library file.',{file:file.name}));}
        const items=value?.format===ARCHIVE&&value.version===1&&Array.isArray(value.entries)?value.entries
          :value?.format==='atlas-map-structure'?[{structure:value}]:null;
        if(!items?.length)throw Error(t('{file} is not a CartoVox structure library or structure file.',{file:file.name}));
        let added=0,skipped=0;
        try{
          for(const batch of batches(items)){
            const start=added+skipped;
            status(t('Importing {first}–{last} of {count}…',{first:start+1,last:start+batch.length,count:items.length}));
            const result=await json('/api/structure-library',{action:'import',entries:batch}).catch(error=>{
              // The server numbers entries within the batch; the author counts the file.
              throw Error(error.message.replace(/Archive entry (\d+)/,(_,n)=>`Entry ${start+Number(n)} of the file`));
            });if(!alive)return;
            added+=result.added.length;skipped+=result.skipped.length;
          }
        }catch(error){
          await refreshData();
          throw Error(t('{count} added before the import stopped: {error}',{count:added,error:error.message}));
        }
        node('structure-library-filter').value='active';node('structure-library-search').value='';
        await refreshData();
        status(skipped?(added===1?t('Imported 1 structure; {skipped} already in the library were skipped.',{skipped}):t('Imported {count} structures; {skipped} already in the library were skipped.',{count:added,skipped})):(added===1?t('Imported 1 structure.'):t('Imported {count} structures.',{count:added})));
      });
    }
    function save(fromSelection){return run(async()=>{
      const structure=fromSelection?capture():loaded();if(!structure)throw Error(t('Load a structure file first.'));
      const source={kind:fromSelection?'selection':'loaded',name:fromSelection?(node('map-document-name')?.value||'Map selection').slice(0,120):structure.name};
      const tags=node('structure-library-save-tags').value;
      status(t('Saving structure to this device…'));
      const result=await json('/api/structure-library',{action:'save',structure,tags,source,...(ownerId()?{owner:ownerId()}:{})});
      if(!alive)return;
      node('structure-library-filter').value='active';node('structure-library-search').value='';
      await refreshData(result.entry.id);status(t('Saved {name} to the shared structure library. Map artwork is unchanged.',{name:result.entry.name}));
    },node(fromSelection?'btn-library-save-selection':'btn-library-save-loaded'));}
    function mutate(action){return run(async()=>{
      const entry=current();if(!entry)return;
      const body={action,id:entry.id,revision:entry.revision,name:node('structure-library-name').value,tags:node('structure-library-tags').value};
      if(action==='delete'){
        if(!confirm||!await confirm({eyebrow:t('Structure library'),title:t('Permanently remove “{name}”?',{name:entry.name}),description:t('This removes the saved library entry and cannot be undone. Export it first to keep a portable copy. Copies already placed on maps, linked or not, keep drawing as they are.'),confirmLabel:t('Remove permanently')}))return;
        if(!alive)return;
      }
      status(t('Updating library…'));await json('/api/structure-library',body);if(!alive)return;
      await refreshData();
      status(t(action==='trash'?'Moved to library trash. Choose Trash to restore it. Placed copies are unaffected.':action==='restore'?'Restored. Choose Saved structures to use it.':action==='delete'?'Library entry permanently removed. Placed copies are unaffected.':'Saved library name and tags. Existing placements and already loaded copies keep their own names.'));
    },node('btn-library-'+action));}
    /* Save the selection over the chosen entry: a new version of the same
       structure. Linked copies are offered the update; plain copies never change. */
    function replace(){return run(async()=>{
      const entry=current();if(!entry)return;
      const structure=capture();
      if(confirm&&!await confirm({eyebrow:t('Structure library'),title:t('Save the selection over “{name}”?',{name:entry.name}),
        description:t('The saved structure becomes these {count} objects. Its name and tags stay. Linked copies change only when you update them; plain copies never change.',{count:structure.objects.length}),confirmLabel:t('Save over the structure')}))return;
      if(!alive)return;
      status(t('Saving a new version of the structure…'));
      const result=await json('/api/structure-library',{action:'replace',id:entry.id,revision:entry.revision,structure,...(ownerId()?{owner:ownerId()}:{})});
      if(!alive)return;
      await refreshData(result.entry.id);
      status(t('Saved a new version of {name}.',{name:result.entry.name}));
      onReplaced(result.entry);
    },node('btn-library-replace'));}
    function init(){
      if(!node('structure-library-panel'))return;
      listen('structure-library-panel','toggle',()=>{if(node('structure-library-panel').open&&!ready)run(()=>refreshData());});
      listen('btn-library-refresh','click',()=>run(()=>refreshData(),node('btn-library-refresh')));
      listen('structure-library-search','input',render);listen('structure-library-filter','change',render);
      listen('structure-library-list','change',event=>{selected=event.target.value;render();});
      listen('btn-library-save-selection','click',()=>save(true));listen('btn-library-save-loaded','click',()=>save(false));
      listen('btn-library-load','click',()=>run(async()=>{
        const entry=current(), previousOwner=owner(), previousLoad=loadVersion();if(!entry)return;status(t('Loading saved structure…'));
        const value=await read(entry);if(!alive)return;
        if(owner()!==previousOwner||loadVersion()!==previousLoad){status(t('Map or loaded structure changed during loading. Choose Load saved structure again in this map.'));return;}
        onLoad(value,entry);status(t('Loaded {name}. Place on canvas or Place at centre above; copies stay linked to this saved structure while Keep copies linked is ticked.',{name:value.name}));
      },node('btn-library-load')));
      listen('btn-library-export-all','click',exportAll);listen('structure-library-import','change',importFile);
      listen('btn-library-export','click',()=>run(async()=>{
        const entry=current();if(!entry)return;
        const result=await json(`/api/structure-library?id=${encodeURIComponent(entry.id)}&originals=1`);
        if(!alive)return;
        if(Object.keys(result.originals||{}).length){
          const archived={structure:result.structure,tags:result.entry.tags,source:result.entry.source,originals:result.originals};
          const portable={format:ARCHIVE,version:1,entries:[archived]};
          tools().decodePortable(portable,catalog());
          saveFile(`${result.structure.name.replace(/[^a-zA-Z0-9_-]+/g,'-').slice(0,60)||'atlas'}.structure-library.json`,portable);
          status(t('Exported {name} with its artwork originals. Load this file above or import it into another structure library.',{name:result.structure.name}));
        }else{
          const value=tools().validate(result.structure,catalog());await images().verifyImages(value.assets);
          if(alive){download(value);status(t('Exported {name} as a portable structure file.',{name:value.name}));}
        }
      },node('btn-library-export')));
      for(const action of ['metadata','trash','restore','delete'])listen('btn-library-'+action,'click',()=>mutate(action));
      listen('btn-library-replace','click',replace);
      listen('btn-library-update-copies','click',()=>{const entry=current();if(entry)onReplaced(entry);});
      listen('structure-library-preview','error',()=>{node('structure-library-preview').hidden=true;status(t('Preview unavailable. Refresh or export the saved structure to inspect it.'));});
      render();
    }
    return {init,sync,refresh:()=>ready?run(()=>refreshData()):Promise.resolve(),dispose(){alive=false;listeners.splice(0).forEach(([el,event,fn])=>el.removeEventListener(event,fn));}};
  }
  return {create};
}));
