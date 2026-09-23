/* A geographic note location, distinct from scene-canvas coordinates. */
(function(root,factory){const api=factory();if(typeof module!=='undefined'&&module.exports)module.exports=api;if(root)root.AtlasLoreLocation=api;
}(typeof globalThis!=='undefined'?globalThis:this,function(){
  'use strict';
  function pointAt(box,x,y){if(!(box.width>0&&box.height>0))return null;const nx=(x-box.left)/box.width,ny=(y-box.top)/box.height;if(nx<0||nx>1||ny<0||ny>1)return null;return {lat:90-ny*180,lon:nx*360-180};}
  /* A note's pins, its location first; mirrors pins() in world/lore_import.py. */
  const MAX_PINS=8;
  function pinsOf(page,points,extras={}){const first=points[page.id];return first?[first,...(extras[page.id]||[])]:[];}
  function geojson(report,points,extras={}){return {type:'FeatureCollection',features:report.pages.flatMap(p=>pinsOf(p,points,extras).map((point,index)=>({type:'Feature',id:'imported_'+report.id+'_'+p.id+(index?'_pin'+(index+1):''),geometry:{type:'Point',coordinates:[point.lon,point.lat]},properties:{title:p.title,kind:p.kind,entity_type:p.entity_type||'note',batch_id:report.id,page_id:p.id,pin:index+1,codex_page:'codex/Imported lore/'+report.id+'/'+p.file}})))};}
  function create(context){
    const {document:doc,state}=context;
    const request = context.fetch;
    let cachedWorld=null,cachedRevision=null,cachedURL=null,pending=null;
    function clear(){if(cachedURL)URL.revokeObjectURL(cachedURL);cachedWorld=null;cachedRevision=null;cachedURL=null;pending=null;}
    async function background(world){
      const revision=state.activeWorldData?.active_revision;
      if(cachedWorld!==world||cachedRevision!==revision){clear();cachedWorld=world;cachedRevision=revision;}
      if(cachedURL)return cachedURL;
      if(pending)return pending;
      const job=(async()=>{
        const response=await request(`/api/worlds/${encodeURIComponent(world)}/render-studio/preview`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({base:'full',layers:['ocean','land','coastline'],detail:.3,appearance:{}})});
        if(!response.ok){const error=await response.json();throw Error(error.error||'The world map could not be drawn.');}
        const blob=await response.blob();
        if(cachedWorld!==world||cachedRevision!==revision||state.activeWorldId!==world)throw Error('The active world changed.');
        cachedURL=URL.createObjectURL(blob);return cachedURL;
      })();
      pending=job;
      try{return await job;}finally{if(pending===job)pending=null;}
    }
    function mount(host,{page,record,disabled=false,save,showMap}){
      const world=state.activeWorldId,points=record.locations?.points||{},saved=points[page.id]||null;
      const placed=pinsOf(page,points,record.locations?.extras||{});
      let mode='set';
      const el=(tag,text,attrs={})=>{const node=doc.createElement(tag);if(text!==null)node.textContent=text;for(const [key,value]of Object.entries(attrs))node.setAttribute(key,value);return node;};
      const button=(text,fn,off=false)=>{const node=el('button',text,{type:'button',class:'btn btn-ghost btn-sm'});node.disabled=disabled||off;node.addEventListener('click',fn);return node;};
      const section=el('section',null,{class:'lore-location','aria-label':'Imported note location'});host.append(section);
      section.append(el('h4','Location on this world'),el('p',saved?`${saved.lat.toFixed(4)}° latitude, ${saved.lon.toFixed(4)}° longitude`:'This note has no world location yet.',{role:'status','data-location-saved':''}));
      section.append(el('p','Place a note without changing terrain or creating a simulated settlement. Its pin appears under Imported lore notes in the world’s lore overlay. A note can be pinned in up to '+MAX_PINS+' places — a road through several towns, a people in two valleys; the first is its location.'));
      const where=(point)=>`${point.lat.toFixed(4)}°, ${point.lon.toFixed(4)}°`;
      if(placed.length>1){const list=el('ol',null,{class:'lore-location-pins','aria-label':'Other pins for this note',start:'2'});
        placed.slice(1).forEach((point,offset)=>{const index=offset+1,item=el('li',where(point)+' ');
          item.append(button(`Show pin ${index+1} on world map`,()=>showMap(point,index+1)),button(`Remove pin ${index+1}`,()=>save('remove',null,index)));list.append(item);});
        section.append(el('p',`Also pinned in ${placed.length-1} more place${placed.length===2?'':'s'}:`),list);}
      let draft=saved?{...saved}:null,ready=false,opened=false;
      const picker=el('div',null,{'data-location-picker':''});picker.hidden=true;
      const status=el('p','',{role:'status','data-location-status':''});
      const viewport=el('div',null,{class:'lore-location-viewport'});
      const canvas=doc.createElementNS('http://www.w3.org/2000/svg','svg');canvas.setAttribute('viewBox','0 0 1000 500');canvas.setAttribute('tabindex','0');canvas.setAttribute('role','application');canvas.setAttribute('aria-label','Place imported note on world map');canvas.style.width='100%';
      const image=doc.createElementNS(canvas.namespaceURI,'image');image.setAttribute('width','1000');image.setAttribute('height','500');canvas.append(image);
      const pin=doc.createElementNS(canvas.namespaceURI,'circle');pin.setAttribute('r','8');pin.setAttribute('fill','#ffcf5b');pin.setAttribute('stroke','#101921');pin.setAttribute('stroke-width','3');canvas.append(pin);viewport.append(canvas);
      const lat=el('input',null,{type:'number',min:'-90',max:'90',step:'any','aria-label':'Note latitude'}),lon=el('input',null,{type:'number',min:'-180',max:'180',step:'any','aria-label':'Note longitude'});
      const saveButton=button('Save note location',()=>save(mode,draft),true);
      function update(){pin.style.display=draft?'':'none';if(draft){pin.setAttribute('cx',String((draft.lon+180)/360*1000));pin.setAttribute('cy',String((90-draft.lat)/180*500));}lat.value=draft?.lat??'';lon.value=draft?.lon??'';saveButton.disabled=disabled||!draft;status.textContent=draft?`Chosen: ${draft.lat.toFixed(4)}°, ${draft.lon.toFixed(4)}°. Save to keep this location.`:'Click the map to choose a location. Arrow keys start at the map center.';}
      function cancel(){opened=false;picker.hidden=true;mode='set';draft=saved?{...saved}:null;saveButton.textContent='Save note location';status.textContent='Location choice cancelled.';choose.focus();}
      async function open(next='set'){mode=next;opened=true;picker.hidden=false;if(mode==='add')draft=null;saveButton.textContent=mode==='add'?'Save the new pin':'Save note location';update();if(ready){canvas.focus({preventScroll:true});return;}status.textContent='Drawing the world map…';
        try{const url=await background(world);if(!section.isConnected||state.activeWorldId!==world)return;
          image.onload=()=>{if(!section.isConnected||state.activeWorldId!==world)return;ready=true;if(opened){update();canvas.focus({preventScroll:true});}};image.onerror=()=>{ready=false;clear();status.textContent='The map image could not be loaded. Reopen the picker to retry, or use exact coordinates.';};image.setAttribute('href',url);
        }catch(error){if(section.isConnected&&state.activeWorldId===world)status.textContent=error.message+' Use exact coordinates or reopen the picker to retry.';}
      }
      const choose=button(saved?'Move note on world map':'Place note on world map',()=>open('set'));section.append(choose,button('Show note on world map',()=>showMap(saved),!saved),button('Remove note location',()=>save('set',null),!saved));
      if(saved)section.append(button('Pin this note in another place',()=>open('add'),placed.length>=MAX_PINS));
      section.append(button('Undo note location change',()=>save('undo'),!record.locations?.undo?.length),button('Redo note location change',()=>save('redo'),!record.locations?.redo?.length));
      picker.append(el('p','Click to choose; arrow keys move 1° (Shift: 10°), Enter saves, Escape cancels. This is a flat whole-world map, independent of the main map projection. Zoom for smaller locations.'));
      const zoom=el('select',null,{'aria-label':'Note map zoom'});for(const value of [1,2,4])zoom.append(el('option',value+'×',{value:String(value)}));zoom.addEventListener('change',()=>{canvas.style.width=(Number(zoom.value)*100)+'%';});picker.append(zoom,viewport,status);
      const exact=el('details',null);exact.append(el('summary','Exact note coordinates (optional)'));const latLabel=el('label','Latitude '),lonLabel=el('label','Longitude ');latLabel.append(lat);lonLabel.append(lon);exact.append(latLabel,lonLabel,button('Use note coordinates',()=>{const a=lat.value.trim(),b=lon.value.trim(),x=Number(a),y=Number(b);if(!a||!b||!Number.isFinite(x)||!Number.isFinite(y)||x < -90||x>90||y < -180||y>180){status.textContent='Enter latitude -90 to 90 and longitude -180 to 180.';return;}draft={lat:x,lon:y};update();}));picker.append(exact,saveButton,button('Cancel note placement',cancel));section.append(picker);
      canvas.addEventListener('click',event=>{if(!ready||disabled)return;const point=pointAt(canvas.getBoundingClientRect(),event.clientX,event.clientY);if(point){draft=point;update();}});
      canvas.addEventListener('keydown',event=>{if(disabled)return;if(event.key==='Escape'){event.preventDefault();event.stopPropagation();cancel();return;}if(event.key==='Enter'){event.preventDefault();if(draft)save(mode,draft);return;}const delta={ArrowLeft:[0,-1],ArrowRight:[0,1],ArrowUp:[1,0],ArrowDown:[-1,0]}[event.key];if(!delta||!ready)return;event.preventDefault();const p=draft||{lat:0,lon:0},step=event.shiftKey?10:1;draft={lat:Math.max(-90,Math.min(90,p.lat+delta[0]*step)),lon:Math.max(-180,Math.min(180,p.lon+delta[1]*step))};update();});
      picker.addEventListener('keydown',event=>{if(event.key==='Escape'){event.preventDefault();cancel();}});
    }
    return {mount,clear};
  }
  return {create,pointAt,geojson,pinsOf,MAX_PINS};
}));
