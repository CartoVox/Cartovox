/* A world's realm flags, with live SVG preview and matching SVG/PNG exports. */
(function(root,factory){const api=factory();if(typeof module==='object'&&module.exports)module.exports=api;if(root)root.AtlasFlagEditor=api;}
(typeof globalThis!=='undefined'?globalThis:this,function(){
  'use strict';
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  function create({document:doc,state,fetch:request,escapeHtml:esc,save}){
    const node=id=>doc.getElementById(id);
    let mounted=false,data=null,realm=null,image=null,epoch=0,previewEpoch=0,vector=null,valid=false;
    const status=(text,values)=>{node('le-flag-status').textContent=t(text,values);};
    // The saved values are ids (world/flags.py); each list shows their names.
    // "Key" alone is a map's key, and "Centre" or "Fly" alone read as verbs.
    const LABELS={plain:'Plain|flag',horizontal:'Horizontal stripes',vertical:'Vertical stripes',nordic:'Nordic cross',
      diagonal:'Diagonal|flag',quartered:'Quartered',key:'Key|object',centre:'In the centre',hoist:'At the hoist',fly:'At the fly'};
    const label=v=>t(LABELS[v]||(v.charAt(0).toUpperCase()+v.slice(1)).replaceAll('_',' '));
    const options=(values,current,blank='')=>(blank?`<option value="">${esc(blank)}</option>`:'')+values.map(v=>`<option value="${esc(v)}" ${v===current?'selected':''}>${esc(/^\d+:\d+$/.test(v)?v:label(v))}</option>`).join('');
    function mount(){
      if(mounted)return true;const host=node('le-arms');if(!host)return false;mounted=true;
      const group=doc.createElement('details');group.id='le-flags';group.className='le-group authoring-tool realm-design';
      group.innerHTML=`<summary data-i18n="Flag maker">Flag maker</summary><div class="authoring-tool-body">
        <label class="realm-design-realm" data-i18n="Realm">Realm<select id="le-flag-realm-select"></select></label>
        <figure class="flag-preview realm-design-preview" aria-label="Flag preview" data-i18n-attrs="aria-label">
          <div class="realm-design-art"><img id="le-flag-image" alt="Flag preview" data-i18n-attrs="alt"></div>
          <figcaption id="le-flag-realm" class="realm-design-name" data-i18n="Choose a realm.">Choose a realm.</figcaption>
        </figure>
        <div class="flag-controls">
          <fieldset class="realm-design-fields">
            <legend data-i18n="Pattern &amp; proportions">Pattern &amp; proportions</legend>
            <label data-i18n="Pattern">Pattern<select id="le-flag-pattern"></select></label>
            <label data-i18n="Aspect ratio">Aspect ratio<select id="le-flag-ratio"></select></label>
            <div class="realm-design-palette realm-design-wide">
              <label data-i18n="First colour">First colour<input id="le-flag-colour-0" type="color"></label>
              <label data-i18n="Second colour">Second colour<input id="le-flag-colour-1" type="color"></label>
              <label data-i18n="Third colour">Third colour<input id="le-flag-colour-2" type="color"></label>
            </div>
          </fieldset>
          <fieldset class="realm-design-fields">
            <legend data-i18n="Emblem">Emblem</legend>
            <label data-i18n="Emblem">Emblem<select id="le-flag-emblem"></select></label>
            <label data-i18n="Emblem position">Emblem position<select id="le-flag-position"></select></label>
            <label data-i18n="Emblem colour">Emblem colour<input id="le-flag-emblem-colour" type="color"></label>
            <label data-i18n="Emblem size">Emblem size<input id="le-flag-size" type="range" min="15" max="80" value="55"></label>
          </fieldset>
        </div>
        <div class="realm-design-footer">
          <div class="btn-row realm-design-actions"><button type="button" id="le-flag-keep" class="btn btn-primary btn-sm" data-i18n="Save realm flag">Save realm flag</button><button type="button" id="le-flag-random" class="btn btn-ghost btn-sm" data-i18n="Randomise">Randomise</button><button type="button" id="le-flag-import" class="btn btn-ghost btn-sm" data-i18n="Import a picture">Import a picture</button><button type="button" id="le-flag-designed" class="btn btn-ghost btn-sm" hidden data-i18n="Use the designed flag">Use the designed flag</button><button type="button" id="le-flag-remove" class="btn btn-ghost btn-sm" data-i18n="Remove realm flag">Remove realm flag</button><input type="file" id="le-flag-import-file" accept="image/png,image/jpeg,image/svg+xml" hidden></div>
          <div class="realm-design-exports"><span data-i18n="Download flag">Download flag</span><div class="btn-row"><button type="button" id="le-flag-svg" class="btn btn-ghost btn-sm" data-i18n="Export SVG">Export SVG</button><button type="button" id="le-flag-png" class="btn btn-ghost btn-sm" data-i18n="Export PNG">Export PNG</button></div></div>
          <p id="le-flag-status" class="side-note realm-design-status" role="status"></p>
        </div></div>`;
      host.after(group);group.addEventListener('toggle',()=>{if(group.open)load();});
      // A field reached by Tab under the footer that stays in view is
      // scrolled clear of it (the desk's scroll-padding, compendium-workspace.css).
      group.addEventListener('focusin',event=>{
        const footer=group.querySelector('.realm-design-footer');
        if(!footer||footer.contains(event.target))return;
        if(event.target.getBoundingClientRect().bottom>footer.getBoundingClientRect().top)event.target.scrollIntoView({block:'nearest'});
      });
      node('btn-open-flags')?.addEventListener('click',()=>{
        group.dispatchEvent(new Event('atlas:lore-section-request', {bubbles:true}));
        node('lore-editor').open=true;
        group.open=true;
        group.scrollIntoView({block:'start'});
        load();
      });
      group.addEventListener('input',event=>{if(event.target.matches('input,select')&&event.target.id!=='le-flag-realm-select')preview();});
      node('le-flag-realm-select').addEventListener('change',()=>{node('le-realm-select').value=node('le-flag-realm-select').value;node('le-realm-select').dispatchEvent(new Event('change',{bubbles:true}));});
      node('le-realm-select').addEventListener('change',()=>{if(group.open)load();});
      new MutationObserver(()=>{if(group.open)load();}).observe(node('le-realm-select'),{childList:true});
      node('le-flag-random').addEventListener('click',()=>{if(!data)return;const spec={...data.options.default};
        const pick=list=>list[Math.floor(Math.random()*list.length)];spec.pattern=pick(data.options.patterns);spec.emblem=pick(data.options.emblems);
        const colours=['#1f4f8f','#b0271f','#2d7a3c','#f1efe8','#d9a92e','#1e1c1b'];spec.colours=[...colours].sort(()=>Math.random()-.5).slice(0,3);fill(spec);preview();});
      node('le-flag-keep').addEventListener('click',()=>keep(false));node('le-flag-remove').addEventListener('click',()=>keep(true));
      node('le-flag-designed').addEventListener('click',useDesigned);
      node('le-flag-import').addEventListener('click',()=>node('le-flag-import-file').click());
      node('le-flag-import-file').addEventListener('change',event=>{const file=event.target.files?.[0];if(file)importPicture(file);});
      node('le-flag-svg').addEventListener('click',()=>exportFlag('svg'));node('le-flag-png').addEventListener('click',()=>exportFlag('png'));
      enable();
      return true;
    }
    function spec(){return {pattern:node('le-flag-pattern').value,ratio:node('le-flag-ratio').value,colours:[0,1,2].map(i=>node('le-flag-colour-'+i).value),
      emblem:node('le-flag-emblem').value,emblem_colour:node('le-flag-emblem-colour').value,position:node('le-flag-position').value,size:Number(node('le-flag-size').value)/100};}
    function fill(value){
      const o=data.options;for(const [key,list]of Object.entries({pattern:o.patterns,ratio:o.ratios,emblem:o.emblems,position:o.positions}))node('le-flag-'+key).innerHTML=options(list,value[key],key==='emblem'?t('No emblem'):'');
      [0,1,2].forEach(i=>{node('le-flag-colour-'+i).value=value.colours[i];});node('le-flag-emblem-colour').value=value.emblem_colour;node('le-flag-size').value=Math.round(value.size*100);
    }
    function enable(){
      const imported=Boolean(image);
      node('le-flag-keep').disabled=!valid||!realm||imported;
      node('le-flag-random').disabled=!realm||imported;
      for(const id of ['svg','png'])node('le-flag-'+id).disabled=!realm||(!imported&&!valid);
      node('le-flag-designed').hidden=!imported;node('le-flag-designed').disabled=!imported;
      node('le-flag-remove').disabled=!realm?.flag&&!imported;
      for(const id of ['pattern','ratio','colour-0','colour-1','colour-2','emblem','position','emblem-colour','size'])node('le-flag-'+id).disabled=imported;
      if(imported)return;
      for(const id of ['position','size','emblem-colour'])node('le-flag-'+id).disabled=!node('le-flag-emblem').value;
      node('le-flag-colour-1').disabled=node('le-flag-pattern').value==='plain';
      node('le-flag-colour-2').disabled=['plain','quartered'].includes(node('le-flag-pattern').value);
    }
    async function load(){
      if(!mount()||!state.activeWorldId)return;const world=state.activeWorldId,version=++epoch;++previewEpoch;valid=false;enable();
      try{const response=await request(`/api/worlds/${encodeURIComponent(world)}/flags`);const value=await response.json();
        if(world!==state.activeWorldId||version!==epoch)return;if(!response.ok)throw Error(value.error||t('Flags could not be read'));data=value;
        const realms=state.activeWorldData?.lore?.realms||[],id=node('le-realm-select').value;
        realm=realms.find(r=>r.id===id||r.name===id)||null;
        node('le-flag-realm-select').innerHTML=realms.map(r=>`<option value="${esc(r.id||r.name)}" ${r===realm?'selected':''}>${esc(r.name)}</option>`).join('');
        node('le-flag-realm').textContent=realm?t('Flag of {name}',{name:realm.name}):t('Choose a realm above.');
        if(!realm){image=null;node('le-flag-image').removeAttribute('src');enable();return;}
        const saved=(value.flags||[]).find(row=>row.id===(realm.id||realm.name));
        image=saved?.image||null;
        fill(realm.flag||saved?.spec||data.options.default);
        if(image){
          node('le-flag-image').src=`/api/worlds/${encodeURIComponent(world)}/file/flags/${encodeURIComponent(realm.id||realm.name)}.svg?v=${encodeURIComponent(image.file)}`;
          node('le-flag-image').alt=t('Flag of {name}',{name:realm.name});
          vector=null;valid=false;enable();status('Your imported flag. Use the designed flag to go back to the drawn one.');
          return;
        }
        await preview();status(realm.flag?'Saved realm flag.':'Draft flag. Save it to give this realm a flag.');
      }catch(error){if(version===epoch)status(error.message);}
    }
    async function preview(){
      if(!realm||!data||image)return;const world=state.activeWorldId,target=realm.id,version=++previewEpoch;valid=false;enable();
      try{const response=await request(`/api/worlds/${encodeURIComponent(world)}/flags/preview`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({spec:spec()})});const value=await response.json();
        if(version!==previewEpoch||world!==state.activeWorldId||target!==realm?.id)return;if(!response.ok)throw Error(value.error||t('Flag could not be drawn'));
        vector=value.svg;node('le-flag-image').src='data:image/svg+xml;charset=utf-8,'+encodeURIComponent(vector);node('le-flag-image').alt=t('Flag of {name}',{name:realm.name});valid=true;enable();status('Draft changes. Save realm flag to keep them.');
      }catch(error){if(version===previewEpoch)status(error.message);}
    }
    async function keep(remove){
      if(!realm||(!remove&&(!valid||image)))return;const world=state.activeWorldId,name=realm.name,target=realm.id||realm.name;
      const before=JSON.parse(JSON.stringify(state.loreOverrides||{}));state.loreOverrides||={};state.loreOverrides.realms||={};
      const record=state.loreOverrides.realms[target]||={};record.flag=remove?null:spec();delete record.flag_image;valid=false;enable();
      const ok=await save(`${remove?'removing':'saving'} the flag of ${name}`);
      if(world!==state.activeWorldId)return;if(!ok){state.loreOverrides=before;await load();status('The flag was not saved. Check the canon editor message.');return;}
      await load();status(remove?'Removed the flag of {name}.':'Saved the flag of {name}.',{name});
    }
    function readPicture(file){
      return new Promise((resolve,reject)=>{
        const reader=new doc.defaultView.FileReader();
        reader.onload=()=>resolve(String(reader.result||''));
        reader.onerror=()=>reject(new Error(t('This picture could not be read.')));
        reader.readAsDataURL(file);
      });
    }
    /* An imported SVG needs a PNG beside it for the exports; drawing it on a
       canvas here is the app's only SVG renderer. */
    function rasterise(data){
      return new Promise((resolve,reject)=>{
        const ImageCtor=doc.defaultView?.Image;
        if(!ImageCtor){reject(new Error(t('The SVG picture could not be drawn.')));return;}
        const picture=new ImageCtor();
        picture.onload=()=>{
          try{
            const scale=Math.min(1,2048/Math.max(picture.naturalWidth||300,picture.naturalHeight||300));
            const canvas=doc.createElement('canvas');
            canvas.width=Math.max(1,Math.round((picture.naturalWidth||300)*scale));
            canvas.height=Math.max(1,Math.round((picture.naturalHeight||300)*scale));
            canvas.getContext('2d').drawImage(picture,0,0,canvas.width,canvas.height);
            resolve(canvas.toDataURL('image/png'));
          }catch(error){reject(error);}
        };
        picture.onerror=()=>reject(new Error(t('The SVG picture could not be drawn.')));
        picture.src=data;
      });
    }
    async function importPicture(file){
      if(!file||!realm)return;const world=state.activeWorldId,name=realm.name,target=realm.id||realm.name;
      status(t('Reading the picture…'));
      try{
        const data=await readPicture(file);
        const body={target,data,name:file.name};
        if(file.type==='image/svg+xml'||/\.svg$/i.test(file.name))body.raster=await rasterise(data);
        const answer=await request(`/api/worlds/${encodeURIComponent(world)}/flags/import`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
        const value=await answer.json();
        if(!answer.ok)throw Error(value.error||t('The picture could not be imported'));
        if(world!==state.activeWorldId)return;
        state.loreOverrides||={};state.loreOverrides.realms||={};
        const record=state.loreOverrides.realms[target]||={};record.flag_image=value.image;
        const ok=await save(`the imported flag of ${name}`);
        if(world!==state.activeWorldId)return;
        if(!ok){await load();status('The flag was not saved. Check the canon editor message.');return;}
        await load();status('Imported a picture for the flag of {name}.',{name});
      }catch(error){status(error.message);}
      finally{const input=node('le-flag-import-file');if(input)input.value='';}
    }
    async function useDesigned(){
      if(!realm||!image)return;const world=state.activeWorldId,name=realm.name,target=realm.id||realm.name;
      const before=JSON.parse(JSON.stringify(state.loreOverrides||{}));state.loreOverrides||={};state.loreOverrides.realms||={};
      const record=state.loreOverrides.realms[target]||={};delete record.flag_image;
      const ok=await save(`going back to the designed flag of ${name}`);
      if(world!==state.activeWorldId)return;
      if(!ok){state.loreOverrides=before;await load();status('The flag was not saved. Check the canon editor message.');return;}
      await load();status('{name} bears the designed flag again.',{name});
    }
    async function exportFlag(format){
      if((!valid&&!image)||!realm)return;const design=spec(),name=realm.name,world=state.activeWorldId,target=realm.id||realm.name;
      try{
        let blob;
        if(image){
          const response=await request(`/api/worlds/${encodeURIComponent(world)}/file/flags/${encodeURIComponent(target)}.${format}?v=${encodeURIComponent(image.file)}`);
          if(!response.ok)throw Error(t('PNG could not be exported.'));
          blob=await response.blob();
        }else{
          blob=new Blob([vector],{type:'image/svg+xml'});
          if(format==='png'){const response=await request(`/api/worlds/${encodeURIComponent(world)}/flags/preview`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({spec:design,format:'png'})});if(!response.ok)throw Error(t('PNG could not be exported.'));blob=await response.blob();}
        }
        if(world!==state.activeWorldId)return;
        const url=URL.createObjectURL(blob),link=doc.createElement('a');link.href=url;link.download=`${name.replace(/[^a-zA-Z0-9_-]/g,'_')}-flag.${format}`;link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
      }catch(error){if(world===state.activeWorldId)status(error.message);}
    }
    return {mount,load};
  }
  return {create};
}));
