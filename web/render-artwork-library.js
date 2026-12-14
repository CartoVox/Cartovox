/* Shared artwork stays independent from the assets embedded in each map. */
(function(root,factory){const api=factory();
  if(typeof module!=='undefined'&&module.exports)module.exports=api;
  if(root)root.AtlasArtworkLibrary=api;
}(typeof globalThis!=='undefined'?globalThis:this,function(){
  'use strict';
  // A figure from toFixed in the reader's decimal mark (web/formatting.js).
  const decimalText = figure => globalThis.AtlasFormatting?.localDecimal?.(figure) ?? figure;
  const Helpers=typeof module!=='undefined'&&module.exports?require('./shared-helpers.js'):globalThis.AtlasHelpers;
  // Interface text in the reader's language (web/interface-language.js).
  const t=(key,values={})=>globalThis.AtlasInterfaceLanguage?.t?.(key,values)
    ??String(key).replace(/\{(\w+)\}/g,(match,name)=>(name in values?String(values[name]):match));
  function create({document:doc,request,URL:urls,capture,owner,selectionKey,canTexture,onUse,confirm,ownerId=()=>''}){
    const node=id=>doc.getElementById(id), listeners=[];
    let entries=[],selected='',ready=false,busy=false,alive=true,metadataKey='';
    const current=()=>entries.find(entry=>entry.id===selected);
    const status=text=>{if(alive)node('artwork-library-status').textContent=text;};
    function listen(id,event,fn){const el=node(id);if(el){el.addEventListener(event,fn);listeners.push([el,event,fn]);}}
    async function json(url,body){
      const response=await request(url,body?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{});
      const value=await response.json();if(!response.ok)throw Error(value.error||t('Artwork library request failed.'));return value;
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
      node('artwork-library-info').textContent=entry?t('From {source} · saved {date}.',{source:entry.source.name,date:new Date(entry.created_at*1000).toLocaleDateString(globalThis.AtlasInterfaceLanguage?.locale?.())}):
        ready?t('No matching artwork. Import an image above, select it, then save it here.'):t('Open this library to read saved artwork.');
      sync();
    }
    async function refreshData(preferred=''){
      const result=await json('/api/artwork-library');if(!alive)return;
      entries=result.entries;ready=true;if(preferred)selected=preferred;render();
      status(t('{count} / {max} entries · {size} / {limit} MiB, including trash.',{count:result.count,max:result.max_entries,size:decimalText((result.bytes/1048576).toFixed(1)),limit:Math.round(result.max_bytes/1048576)})+(result.damaged.length?' '+t('Damaged entries: {names}. They have not been removed.',{names:result.damaged.join(', ')}):''));
    }
    /* The pressed button and the list say the library is being read or
       written. */
    const track=(action,control)=>Helpers.trackWork(action,{control,region:node('artwork-library-list'),
        notice:{title:'Still working in the artwork library',detail:'Saved artwork is read and written on this device; a large entry takes a moment.'}},doc);
    async function run(action,control=null){
      if(busy||!alive)return;busy=true;sync();
      try{await track(action,control);}catch(error){status(error.message+' '+t('Refresh the library to retry.'));}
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
      const active=entries.filter(entry=>!entry.trashed);if(!active.length)throw Error(t('The artwork library has no saved artwork to export.'));
      const archived=[];
      for(const [index,entry]of active.entries()){
        status(t('Reading {number} of {count} saved artwork entries…',{number:index+1,count:active.length}));
        const result=await json(`/api/artwork-library?id=${encodeURIComponent(entry.id)}&originals=1`);if(!alive)return;
        archived.push({artwork:result.artwork,source:entry.source,...(Object.keys(result.originals||{}).length?{originals:result.originals}:{})});
      }
      saveFile('cartovox-artwork-library.json',{format:ARCHIVE,version:1,exported_at:new Date().toISOString(),entries:archived});
      status(archived.length===1?t('Exported 1 saved artwork entry to one library file. Trash is not included.'):t('Exported {count} saved artwork entries to one library file. Trash is not included.',{count:archived.length}));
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
        let value;try{value=JSON.parse(await file.text());}catch(_){throw Error(t('{file} is not an artwork library file.',{file:file.name}));}
        const items=value?.format===ARCHIVE&&value.version===1&&Array.isArray(value.entries)?value.entries
          :value?.format==='cartovox-art-pack'&&value.version===1&&Array.isArray(value.assets)?value.assets.map(artwork=>{
            // An art pack carries its artwork's originals beside the assets.
            const original=artwork?.original?.file,data=original&&value.originals?.[original];
            return {artwork,...(data?{originals:{[original]:data}}:{})};
          }):null;
        if(!items?.length)throw Error(t('{file} is not a CartoVox artwork library or art pack.',{file:file.name}));
        let added=0,skipped=0;
        try{
          for(const batch of batches(items)){
            const start=added+skipped;
            status(t('Importing {first}–{last} of {count}…',{first:start+1,last:start+batch.length,count:items.length}));
            const result=await json('/api/artwork-library',{action:'import',entries:batch}).catch(error=>{
              // The server numbers entries within the batch; the author counts the file.
              throw Error(error.message.replace(/Archive entry (\d+)/,(_,n)=>`Entry ${start+Number(n)} of the file`));
            });if(!alive)return;
            added+=result.added.length;skipped+=result.skipped.length;
          }
        }catch(error){
          await refreshData();
          throw Error(t('{count} added before the import stopped: {error}',{count:added,error:error.message}));
        }
        node('artwork-library-search').value='';node('artwork-library-filter').value='active';
        await refreshData();
        status(t((added===1?'Imported 1 artwork entry':'Imported {count} artwork entries')+(skipped?'; {skipped} already in the library were skipped.':'.'),{count:added,skipped}));
      });
    }
    /* A map left while its artwork loads (Back to the scene list) keeps its
       settings object until the next map opens, so the map's id is compared
       too: a late read never lands in a closed map and calls it added. */
    function use(mode){return run(async()=>{
      const entry=current(),previousOwner=owner(),previousId=ownerId(),previousSelection=selectionKey();if(!entry)return;
      const moved=()=>owner()!==previousOwner||ownerId()!==previousId||(mode==='texture'&&selectionKey()!==previousSelection);
      status(t('Loading saved artwork…'));const asset=await read(entry,moved);if(!alive)return;
      if(moved()){
        status(t('Map or selection changed during loading. Choose the artwork action again.'));return;
      }
      const result=onUse(asset,mode);
      status(result);
    },node('artwork-library-'+mode));}
    function mutate(action){return run(async()=>{
      const entry=current();if(!entry)return;
      const body={action,id:entry.id,revision:entry.revision};
      for(const field of ['name','tags','pack'])body[field]=node('artwork-library-'+field).value;
      if(action==='delete'){
        if(!confirm||!await confirm({eyebrow:t('Shared artwork'),title:t('Permanently remove “{name}”?',{name:entry.name}),description:t('This removes the saved library entry and cannot be undone. Export it first to keep a portable copy. Artwork already copied to maps is unaffected.'),confirmLabel:t('Remove permanently')}))return;
        if(!alive)return;
      }
      await json('/api/artwork-library',body);if(!alive)return;await refreshData();
      status(t(action==='trash'?'Moved to artwork trash. Choose Trash to restore it.':action==='restore'?'Restored. Choose Saved artwork to use it.':action==='delete'?'Artwork entry permanently removed. Map copies are unaffected.':'Saved library details. Existing map copies keep their own details.'));
    },node('artwork-library-'+action));}
    function init(){
      if(!node('artwork-library-panel'))return;
      listen('artwork-library-panel','toggle',()=>{if(node('artwork-library-panel').open&&!ready)run(()=>refreshData());});
      listen('artwork-library-refresh','click',()=>run(()=>refreshData(),node('artwork-library-refresh')));
      listen('artwork-library-search','input',render);listen('artwork-library-filter','change',render);
      listen('artwork-library-list','change',event=>{selected=event.target.value;render();});
      listen('artwork-library-save','click',()=>run(async()=>{
        const artwork=capture();if(!artwork)throw Error(t('Select artwork from this map first.'));
        const source={kind:'map',name:(node('map-document-name')?.value||'Map artwork').slice(0,120)};
        const result=await json('/api/artwork-library',{action:'save',artwork,source,...(ownerId()?{owner:ownerId()}:{})});if(!alive)return;
        node('artwork-library-search').value='';node('artwork-library-filter').value='active';
        await refreshData(result.entry.id);status(t('Saved {name} to the shared artwork library.',{name:result.entry.name}));
      },node('artwork-library-save')));
      for(const action of ['add','stamp','texture','scatter'])listen('artwork-library-'+action,'click',()=>use(action));
      for(const action of ['metadata','trash','restore','delete'])listen('artwork-library-'+action,'click',()=>mutate(action));
      listen('artwork-library-export-all','click',exportAll);listen('artwork-library-import','change',importFile);
      /* The painted stamp set (world/map_painted_stamps.py), in the sheet's
         look when it has chosen one; painting seventeen pictures takes a few
         seconds, so the button says it is working. */
      listen('artwork-library-painted','click',()=>run(async()=>{
        const look=node('render-palette')?.value;
        status(t('Painting the stamp set…'));
        const result=await json('/api/artwork-library',{action:'painted',...(look&&look!=='world'?{look}:{})});if(!alive)return;
        node('artwork-library-search').value='painted';node('artwork-library-filter').value='active';
        await refreshData(result.added[0]?.id||'');
        status(t((result.added.length===1?'Added 1 painted stamp':'Added {count} painted stamps')+(result.skipped.length?'; {skipped} already in the library were skipped.':'.'),{count:result.added.length,skipped:result.skipped.length}));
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
        status(t('Exported {name}. Import CartoVox art pack restores the image and its name, pack and tags.',{name:asset.name}));
      },node('artwork-library-export')));
      listen('artwork-library-preview','error',()=>{node('artwork-library-preview').hidden=true;status(t('Preview unavailable. Refresh or export this artwork to inspect it.'));});
      render();
    }
    return {init,sync,dispose(){alive=false;listeners.splice(0).forEach(([el,event,fn])=>el.removeEventListener(event,fn));}};
  }
  /* The author's own symbol packs (world/symbol_packs.py): a folder or zip
     of pictures, kept on this device, drawn as Render Studio's mountains and
     forests, offered to the World map and scattered with the paint brush.
     SVG drawings are drawn to pictures here, where the browser's image
     sandbox runs no script in them, and go up as PNGs. */
  function createSymbolPacks({document:doc,request,onUse,confirm,current=()=>null,onChange=()=>{}}){
    const node=id=>doc.getElementById(id),listeners=[];
    let packs=[],pack=null,limits={batch:400,file_bytes:8*1048576},busy=false,alive=true,ready=false;
    const BATCH_BYTES=24*1024*1024,DRAWN_SIDE=512;
    const status=text=>{if(alive&&node('symbol-pack-status'))node('symbol-pack-status').textContent=text;};
    function listen(id,event,fn){const el=node(id);if(el){el.addEventListener(event,fn);listeners.push([el,event,fn]);}}
    async function json(url,body){
      const response=await request(url,body?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{});
      const value=await response.json();
      // The page's fetch says a server's error in the reader's language (interface-language.js).
      if(!response.ok)throw Error(value.error||t('Symbol pack request failed.'));
      // Why a picture was left out comes with its message (world/symbol_packs.py).
      return globalThis.AtlasInterfaceLanguage?.sayAll?.(value)??value;
    }
    function sync(){
      if(!node('symbol-packs-panel'))return;
      for(const id of ['folder','zip','list','symbols'])node('symbol-pack-'+id).disabled=busy;
      const chosen=node('symbol-pack-symbols').value;
      for(const id of ['scatter','add'])node('symbol-pack-'+id).disabled=busy||!pack||!chosen;
      node('symbol-pack-delete').disabled=busy||!pack;
    }
    function fillChoices(){
      // Render Studio's own choice of pack for the mountains and forests.
      const select=node('render-symbol-pack');if(!select)return;
      const keep=current?.()||'';
      [...select.options].slice(1).forEach(option=>option.remove());
      for(const entry of packs){const option=doc.createElement('option');option.value=entry.id;option.textContent=entry.name;option.dataset.i18nIgnore='';select.append(option);}
      select.value=packs.some(entry=>entry.id===keep)?keep:'';
    }
    function renderPacks(){
      const list=node('symbol-pack-list');list.replaceChildren();
      for(const entry of packs){const option=doc.createElement('option');option.value=entry.id;option.dataset.i18nIgnore='';
        option.textContent=`${entry.name} (${t(entry.count===1?'1 picture':'{count} pictures',{count:entry.count})})`;list.append(option);}
      list.value=pack?.id||'';
      const symbols=node('symbol-pack-symbols');symbols.replaceChildren();
      for(const symbol of pack?.symbols||[]){const option=doc.createElement('option');option.value=symbol.id;option.dataset.i18nIgnore='';
        option.textContent=[symbol.kind,symbol.group,symbol.name].filter(Boolean).join(' / ');symbols.append(option);}
      if(pack?.symbols?.length)symbols.value=pack.symbols[0].id;
      preview();fillChoices();sync();
    }
    function preview(){
      const image=node('symbol-pack-preview'),symbols=node('symbol-pack-symbols'),chosen=symbols.value;
      image.hidden=!pack||!chosen;
      // The picture is named as its row in the list is.
      image.alt=symbols.selectedOptions?.[0]?.textContent||t('Symbol preview');
      if(pack&&chosen)image.src=`/api/symbol-packs/picture?pack=${encodeURIComponent(pack.id)}&id=${encodeURIComponent(chosen)}`;
      else image.removeAttribute('src');
      sync();
    }
    async function refresh(preferred=''){
      const result=await json('/api/symbol-packs');if(!alive)return;
      packs=result.packs;limits=result.limits||limits;ready=true;
      const id=preferred||pack?.id||packs[0]?.id||'';
      pack=packs.some(entry=>entry.id===id)?await json(`/api/symbol-packs?id=${encodeURIComponent(id)}`):null;
      if(!alive)return;renderPacks();
      status(t('{count} packs · {symbols} of {max} pictures on this device.',{count:packs.length,symbols:result.symbols,max:limits.symbols}));
    }
    // The panel's controls are disabled while it works, which drops the
    // focus to the page: the control that had it gets it back.
    async function run(action){
      if(busy||!alive)return;busy=true;
      const held=doc.activeElement?.closest?.('#symbol-packs-panel')?doc.activeElement:null;
      sync();
      try{await action();}catch(error){
        const internal=error instanceof TypeError||error instanceof ReferenceError||error instanceof RangeError||error instanceof SyntaxError;
        if(internal){console.error(error);status(t('Could not update symbol packs.'));}
        else status(error?.message||t('Symbol pack request failed.'));
      }
      finally{busy=false;if(alive){sync();if(held?.isConnected&&!held.disabled&&(!doc.activeElement||doc.activeElement===doc.body))held.focus();}}
    }
    const base64=buffer=>{let text='';const bytes=new Uint8Array(buffer);for(let i=0;i<bytes.length;i+=32768)text+=String.fromCharCode(...bytes.subarray(i,i+32768));return btoa(text);};
    /* An SVG drawing as a PNG, at most DRAWN_SIDE pixels a side. */
    async function drawSvg(text){
      const url=URL.createObjectURL(new Blob([text],{type:'image/svg+xml'}));
      try{
        const image=new Image();image.src=url;await image.decode();
        const width=image.naturalWidth||DRAWN_SIDE,height=image.naturalHeight||DRAWN_SIDE,scale=DRAWN_SIDE/Math.max(width,height);
        const canvas=doc.createElement('canvas');canvas.width=Math.max(1,Math.round(width*scale));canvas.height=Math.max(1,Math.round(height*scale));
        canvas.getContext('2d').drawImage(image,0,0,canvas.width,canvas.height);
        return canvas.toDataURL('image/png').split(',')[1];
      }finally{URL.revokeObjectURL(url);}
    }
    const asPng=path=>path.replace(/\.svg$/i,'.png');
    /* Pictures go up in batches the server accepts: the first makes the
       pack, the rest are added to it. */
    async function upload(items,name,packId=''){
      let id=packId,added=0;const skipped=[];let batch=[],bytes=0;
      const send=async()=>{
        if(!batch.length)return;
        const result=id?await json('/api/symbol-packs',{action:'add',id,files:batch})
          :await json('/api/symbol-packs',{action:'import',name,files:batch});
        id=result.pack.id;added+=result.added;skipped.push(...result.skipped);batch=[];bytes=0;
        status(t('Imported {count} pictures…',{count:added}));
      };
      for(const item of items){
        if(batch.length>=limits.batch||bytes+item.data.length>BATCH_BYTES)await send();
        batch.push(item);bytes+=item.data.length;
      }
      await send();
      return {id,added,skipped};
    }
    function report(added,skipped){
      status(t(added===1?'Imported 1 picture.':'Imported {count} pictures.',{count:added})
        +(skipped.length?' '+t('{count} files were left out, such as {example}.',{count:skipped.length,example:skipped[0]}):''));
    }
    function importFolder(event){
      const files=[...(event.target.files||[])];event.target.value='';if(!files.length)return;
      return run(async()=>{
        const name=(files[0].webkitRelativePath||'').split('/')[0]||t('My symbols');
        const items=[];const meta=[];const skipped=[];
        for(const file of files){
          // The chosen folder's own name is the pack's, not a kind.
          const path=(file.webkitRelativePath||file.name).split('/').slice(1).join('/')||file.name;
          const leaf=path.split('/').pop()||'';
          const isWonderdraft=leaf.toLowerCase()==='.wonderdraft_symbols';
          if(!isWonderdraft&&/(^|\/)\./.test(path))continue;
          if(isWonderdraft){
            if(file.size<=2*1024*1024)meta.push({path,data:base64(await file.arrayBuffer())});
            continue;
          }
          if(!/\.(png|webp|svg)$/i.test(path)){skipped.push(path);continue;}
          if(file.size>limits.file_bytes){skipped.push(path);continue;}
          status(t('Reading {name}…',{name:path}));
          try{
            items.push(/\.svg$/i.test(path)?{path:asPng(path),data:await drawSvg(await file.text())}
              :{path,data:base64(await file.arrayBuffer())});
          }catch(_){skipped.push(path);}
          if(!alive)return;
        }
        if(!items.length)throw Error(t('No PNG, WebP or SVG pictures were found'));
        const result=await upload([...meta,...items],name);if(!alive)return;
        await refresh(result.id);report(result.added,[...skipped,...result.skipped]);onChange();
      });
    }
    function importZip(event){
      const file=event.target.files?.[0];event.target.value='';if(!file)return;
      return run(async()=>{
        if(file.size>(limits.zip_bytes||Infinity))throw Error(t('A symbol pack zip can be at most {size} MiB',{size:Math.round(limits.zip_bytes/1048576)}));
        status(t('Reading {name}…',{name:file.name}));
        const name=file.name.replace(/\.zip$/i,'');
        const result=await json('/api/symbol-packs',{action:'import',name,zip:base64(await file.arrayBuffer())});if(!alive)return;
        let added=result.added;const skipped=[...result.skipped];
        if(result.to_draw?.length){
          const drawn=[];
          for(const entry of result.to_draw){
            try{drawn.push({path:asPng(entry.path),data:await drawSvg(entry.svg)});}catch(_){skipped.push(entry.path);}
            if(!alive)return;
          }
          const more=await upload(drawn,name,result.pack.id);added+=more.added;skipped.push(...more.skipped);
        }
        await refresh(result.pack.id);report(added,skipped);onChange();
      });
    }
    function use(mode){return run(async()=>{
      const chosen=node('symbol-pack-symbols').value;if(!pack||!chosen)return;
      const result=await json(`/api/symbol-packs/artwork?pack=${encodeURIComponent(pack.id)}&id=${encodeURIComponent(chosen)}`);
      const assets=globalThis.AtlasRenderArt.validate([result.artwork]);
      await globalThis.AtlasRenderArt.verifyImages(assets);if(!alive)return;
      status(onUse(assets[0],mode));
    });}
    function remove(){return run(async()=>{
      if(!pack)return;const name=pack.name;
      if(!confirm||!await confirm({eyebrow:t('Your symbol packs'),title:t('Remove the symbol pack “{name}”?',{name}),
        description:t('Its pictures leave this device. Maps that used it draw their own symbols again; artwork already added to a map stays.'),
        confirmLabel:t('Remove this symbol pack')}))return;
      await json('/api/symbol-packs',{action:'delete',id:pack.id});if(!alive)return;
      pack=null;await refresh();status(t('Removed {name}.',{name}));onChange();
    });}
    function init(){
      if(!node('symbol-packs-panel'))return;
      listen('symbol-packs-panel','toggle',()=>{if(node('symbol-packs-panel').open&&!ready)run(()=>refresh());});
      listen('symbol-pack-folder','change',importFolder);listen('symbol-pack-zip','change',importZip);
      listen('symbol-pack-list','change',event=>run(()=>refresh(event.target.value)));
      listen('symbol-pack-symbols','change',preview);
      listen('symbol-pack-scatter','click',()=>use('scatter'));listen('symbol-pack-add','click',()=>use('add'));
      listen('symbol-pack-delete','click',remove);
      // The sheet's pack choice needs the list, so it is read once at start.
      run(()=>refresh());
    }
    return {init,refresh:()=>run(()=>refresh()),dispose(){alive=false;listeners.splice(0).forEach(([el,event,fn])=>el.removeEventListener(event,fn));}};
  }
  return {create,createSymbolPacks};
}));
