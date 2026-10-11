/* Shared artwork stays independent from the assets embedded in each map. */
(function(root,factory){const api=factory();
  if(typeof module!=='undefined'&&module.exports)module.exports=api;
  if(root)root.AtlasArtworkLibrary=api;
}(typeof globalThis!=='undefined'?globalThis:this,function(){
  'use strict';
  const Helpers=typeof module!=='undefined'&&module.exports?require('./shared-helpers.js'):globalThis.AtlasHelpers;
  function create({document:doc,request,URL:urls,capture,owner,selectionKey,canTexture,onUse,confirm,ownerId=()=>''}){
    const node=id=>doc.getElementById(id), listeners=[];
    let entries=[],selected='',ready=false,busy=false,alive=true,metadataKey='';
    const current=()=>entries.find(entry=>entry.id===selected);
    const status=text=>{if(alive)node('artwork-library-status').textContent=text;};
    function listen(id,event,fn){const el=node(id);if(el){el.addEventListener(event,fn);listeners.push([el,event,fn]);}}
    async function json(url,body){
      const response=await request(url,body?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{});
      const value=await response.json();if(!response.ok)throw Error(value.error||'Artwork library request failed.');return value;
    }
    function sync(){
      if(!node('artwork-library-panel'))return;
      const entry=current();
      for(const id of ['refresh','search','filter','list','import','painted'])if(node('artwork-library-'+id))node('artwork-library-'+id).disabled=busy;
      if(node('artwork-library-export-all'))node('artwork-library-export-all').disabled=busy||(ready&&!entries.some(entry=>!entry.trashed));
      node('artwork-library-save').disabled=busy||!capture();
      for(const id of ['add','stamp','export','metadata','name','tags','pack'])node('artwork-library-'+id).disabled=busy||!entry;
      if(node('artwork-library-scatter'))node('artwork-library-scatter').disabled=busy||!entry;
      node('artwork-library-texture').disabled=busy||!entry||!canTexture();
      for(const action of ['trash','restore','delete']){
        node('artwork-library-'+action).hidden=!entry||(action==='trash'?entry.trashed:!entry.trashed);
        node('artwork-library-'+action).disabled=busy||!entry;
      }
    }
    function render(){
      if(!alive)return;
      const query=node('artwork-library-search').value.trim().toLowerCase(),trash=node('artwork-library-filter').value==='trash';
      const matches=entries.filter(entry=>entry.trashed===trash&&`${entry.name} ${entry.tags} ${entry.pack} ${entry.source.name}`.toLowerCase().includes(query));
      if(!matches.some(entry=>entry.id===selected))selected=matches[0]?.id||'';
      const list=node('artwork-library-list');list.replaceChildren();
      for(const entry of matches){const option=doc.createElement('option');option.value=entry.id;option.textContent=entry.pack?`${entry.pack} / ${entry.name}`:entry.name;list.append(option);}
      list.value=selected;
      const entry=current(),key=entry?`${entry.id}:${entry.revision}`:'';
      if(key!==metadataKey){
        metadataKey=key;
        for(const field of ['name','tags','pack'])node('artwork-library-'+field).value=entry?.[field]||'';
        const preview=node('artwork-library-preview');preview.hidden=!entry;
        if(entry)preview.src=`/api/artwork-library/preview?id=${encodeURIComponent(entry.id)}&revision=${entry.revision}`;
        else preview.removeAttribute('src');
      }
      node('artwork-library-info').textContent=entry?`From ${entry.source.name} · saved ${new Date(entry.created_at*1000).toLocaleDateString()}.`:
        ready?'No matching artwork. Import an image above, select it, then save it here.':'Open this library to read saved artwork.';
      sync();
    }
    async function refreshData(preferred=''){
      const result=await json('/api/artwork-library');if(!alive)return;
      entries=result.entries;ready=true;if(preferred)selected=preferred;render();
      status(`${result.count} / ${result.max_entries} entries · ${(result.bytes/1048576).toFixed(1)} / ${Math.round(result.max_bytes/1048576)} MiB, including trash.${result.damaged.length?' Damaged entries: '+result.damaged.join(', ')+'. They have not been removed.':''}`);
    }
    /* The pressed button and the list say the library is being read or
       written. */
    const track=(action,control)=>Helpers.trackWork(action,{control,region:node('artwork-library-list'),
        notice:{title:'Still working in the artwork library',detail:'Saved artwork is read and written on this device; a large entry takes a moment.'}},doc);
    async function run(action,control=null){
      if(busy||!alive)return;busy=true;sync();
      try{await track(action,control);}catch(error){status(error.message+' Refresh the library to retry.');}
      finally{busy=false;if(alive)sync();}
    }
    async function read(entry,stale=()=>false){
      const result=await json(`/api/artwork-library?id=${encodeURIComponent(entry.id)}`);
      const assets=globalThis.AtlasRenderArt.validate([result.artwork]);
      await globalThis.AtlasRenderArt.verifyImages(assets);
      // Artwork imported larger than a working copy brings its original to this map's project,
      // and only to the map that asked for it.
      if(assets[0].original&&ownerId()&&!stale())await json('/api/artwork-library',{action:'adopt',id:entry.id,owner:ownerId()});
      return assets[0];
    }
    /* The whole library in one file, and back. Entries go up in batches
       that stay under the server's request limit; the server skips any it
       already holds, so importing the same file twice adds nothing. An art
       pack exported from a map or a single entry imports the same way. */
    const ARCHIVE='cartovox-artwork-library',BATCH_BYTES=24*1024*1024,BATCH_ENTRIES=500;
    function saveFile(name,value){
      const url=urls.createObjectURL(new Blob([JSON.stringify(value)],{type:'application/json'}));
      const link=doc.createElement('a');link.href=url;link.download=name;
      doc.body.append(link);link.click();link.remove();setTimeout(()=>urls.revokeObjectURL(url),1000);
    }
    function exportAll(){return run(async()=>{
      if(!ready)await refreshData();if(!alive)return;
      const active=entries.filter(entry=>!entry.trashed);if(!active.length)throw Error('The artwork library has no saved artwork to export.');
      const archived=[];
      for(const [index,entry]of active.entries()){
        status(`Reading ${index+1} of ${active.length} saved artwork entries…`);
        const result=await json(`/api/artwork-library?id=${encodeURIComponent(entry.id)}&originals=1`);if(!alive)return;
        archived.push({artwork:result.artwork,source:entry.source,...(Object.keys(result.originals||{}).length?{originals:result.originals}:{})});
      }
      saveFile('cartovox-artwork-library.json',{format:ARCHIVE,version:1,exported_at:new Date().toISOString(),entries:archived});
      status(`Exported ${archived.length} saved artwork entr${archived.length===1?'y':'ies'} to one library file. Trash is not included.`);
    },node('artwork-library-export-all'));}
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
        let value;try{value=JSON.parse(await file.text());}catch(_){throw Error(`${file.name} is not an artwork library file.`);}
        const items=value?.format===ARCHIVE&&value.version===1&&Array.isArray(value.entries)?value.entries
          :value?.format==='cartovox-art-pack'&&value.version===1&&Array.isArray(value.assets)?value.assets.map(artwork=>{
            // An art pack carries its artwork's originals beside the assets.
            const original=artwork?.original?.file,data=original&&value.originals?.[original];
            return {artwork,...(data?{originals:{[original]:data}}:{})};
          }):null;
        if(!items?.length)throw Error(`${file.name} is not a CartoVox artwork library or art pack.`);
        let added=0,skipped=0;
        try{
          for(const batch of batches(items)){
            const start=added+skipped;
            status(`Importing ${start+1}–${start+batch.length} of ${items.length}…`);
            const result=await json('/api/artwork-library',{action:'import',entries:batch}).catch(error=>{
              // The server numbers entries within the batch; the author counts the file.
              throw Error(error.message.replace(/Archive entry (\d+)/,(_,n)=>`Entry ${start+Number(n)} of the file`));
            });if(!alive)return;
            added+=result.added.length;skipped+=result.skipped.length;
          }
        }catch(error){
          await refreshData();
          throw Error(`${added} added before the import stopped: ${error.message}`);
        }
        node('artwork-library-search').value='';node('artwork-library-filter').value='active';
        await refreshData();
        status(`Imported ${added} artwork entr${added===1?'y':'ies'}${skipped?`; ${skipped} already in the library were skipped`:''}.`);
      });
    }
    /* A map left while its artwork loads (Back to the scene list) keeps its
       settings object until the next map opens, so the map's id is compared
       too: a late read never lands in a closed map and calls it added. */
    function use(mode){return run(async()=>{
      const entry=current(),previousOwner=owner(),previousId=ownerId(),previousSelection=selectionKey();if(!entry)return;
      const moved=()=>owner()!==previousOwner||ownerId()!==previousId||(mode==='texture'&&selectionKey()!==previousSelection);
      status('Loading saved artwork…');const asset=await read(entry,moved);if(!alive)return;
      if(moved()){
        status('Map or selection changed during loading. Choose the artwork action again.');return;
      }
      const result=onUse(asset,mode);
      status(result);
    },node('artwork-library-'+mode));}
    function mutate(action){return run(async()=>{
      const entry=current();if(!entry)return;
      const body={action,id:entry.id,revision:entry.revision};
      for(const field of ['name','tags','pack'])body[field]=node('artwork-library-'+field).value;
      if(action==='delete'){
        if(!confirm||!await confirm({eyebrow:'Shared artwork',title:`Permanently remove “${entry.name}”?`,description:'This removes the saved library entry and cannot be undone. Export it first to keep a portable copy. Artwork already copied to maps is unaffected.',confirmLabel:'Remove permanently'}))return;
        if(!alive)return;
      }
      await json('/api/artwork-library',body);if(!alive)return;await refreshData();
      status(action==='trash'?'Moved to artwork trash. Choose Trash to restore it.':action==='restore'?'Restored. Choose Saved artwork to use it.':action==='delete'?'Artwork entry permanently removed. Map copies are unaffected.':'Saved library details. Existing map copies keep their own details.');
    },node('artwork-library-'+action));}
    function init(){
      if(!node('artwork-library-panel'))return;
      listen('artwork-library-panel','toggle',()=>{if(node('artwork-library-panel').open&&!ready)run(()=>refreshData());});
      listen('artwork-library-refresh','click',()=>run(()=>refreshData(),node('artwork-library-refresh')));
      listen('artwork-library-search','input',render);listen('artwork-library-filter','change',render);
      listen('artwork-library-list','change',event=>{selected=event.target.value;render();});
      listen('artwork-library-save','click',()=>run(async()=>{
        const artwork=capture();if(!artwork)throw Error('Select artwork from this map first.');
        const source={kind:'map',name:(node('map-document-name')?.value||'Map artwork').slice(0,120)};
        const result=await json('/api/artwork-library',{action:'save',artwork,source,...(ownerId()?{owner:ownerId()}:{})});if(!alive)return;
        node('artwork-library-search').value='';node('artwork-library-filter').value='active';
        await refreshData(result.entry.id);status(`Saved ${result.entry.name} to the shared artwork library.`);
      },node('artwork-library-save')));
      for(const action of ['add','stamp','texture','scatter'])listen('artwork-library-'+action,'click',()=>use(action));
      for(const action of ['metadata','trash','restore','delete'])listen('artwork-library-'+action,'click',()=>mutate(action));
      listen('artwork-library-export-all','click',exportAll);listen('artwork-library-import','change',importFile);
      /* The painted stamp set (world/map_painted_stamps.py), in the sheet's
         look when it has chosen one; painting seventeen pictures takes a few
         seconds, so the button says it is working. */
      listen('artwork-library-painted','click',()=>run(async()=>{
        const look=node('render-palette')?.value;
        status('Painting the stamp set…');
        const result=await json('/api/artwork-library',{action:'painted',...(look&&look!=='world'?{look}:{})});if(!alive)return;
        node('artwork-library-search').value='painted';node('artwork-library-filter').value='active';
        await refreshData(result.added[0]?.id||'');
        status(`Added ${result.added.length} painted stamp${result.added.length===1?'':'s'}${result.skipped.length?`; ${result.skipped.length} already in the library were skipped`:''}.`);
      },node('artwork-library-painted')));
      listen('artwork-library-export','click',()=>run(async()=>{
        const entry=current();if(!entry)return;const asset=await read(entry);if(!alive)return;
        // Must match what Render Studio imports. This file is branch-only, so main's
        // CartoVox rename never reached it and a pack exported here could not be
        // imported there at all.
        const pack={format:'cartovox-art-pack',version:1,assets:[asset]};
        const url=urls.createObjectURL(new Blob([JSON.stringify(pack,null,2)],{type:'application/json'}));
        const link=doc.createElement('a');link.href=url;link.download=`${asset.name.replace(/[^a-zA-Z0-9_-]+/g,'-').slice(0,60)||'artwork'}.cartovox-art-pack.json`;
        doc.body.append(link);link.click();link.remove();setTimeout(()=>urls.revokeObjectURL(url),1000);
        status(`Exported ${asset.name}. Import CartoVox art pack restores the image and its name, pack and tags.`);
      },node('artwork-library-export')));
      listen('artwork-library-preview','error',()=>{node('artwork-library-preview').hidden=true;status('Preview unavailable. Refresh or export this artwork to inspect it.');});
      render();
    }
    return {init,sync,dispose(){alive=false;listeners.splice(0).forEach(([el,event,fn])=>el.removeEventListener(event,fn));}};
  }
  return {create};
}));
