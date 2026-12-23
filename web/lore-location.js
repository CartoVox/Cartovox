/* A geographic note location, distinct from scene-canvas coordinates. */
(function(root,factory){const api=factory();if(typeof module!=='undefined'&&module.exports)module.exports=api;if(root)root.AtlasLoreLocation=api;
}(typeof globalThis!=='undefined'?globalThis:this,function(){
  'use strict';
  // A figure from toFixed in the reader's decimal mark (web/formatting.js).
  const decimalText = figure => globalThis.AtlasFormatting?.localDecimal?.(figure) ?? figure;
  // A figure that rounds to nothing has no sign: -0.0 reads 0.0 (web/formatting.js).
  const unsignedZero = text => (/^-[0.]+$/.test(text) ? text.slice(1) : text);
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  /* A globe names a note by latitude and longitude. A disc has a hub; a
     flat sheet has a middle. */
  function shapedPlace(point){
    if(!point)return null;
    return globalThis.AtlasMapGeometry?.shapedPointText?.({lat:Number(point.lat),lon:Number(point.lon)})||null;
  }
  function placeWords(point){
    const shaped=shapedPlace(point);
    if(shaped)return shaped;
    return t('{lat}° latitude, {lon}° longitude',{lat:decimalText(unsignedZero(Number(point.lat).toFixed(4))),lon:decimalText(unsignedZero(Number(point.lon).toFixed(4)))});
  }
  function openDisc(){
    const disc=globalThis.AtlasContinentMaps?.instance?.disc?.()||null;
    return disc&&Number(disc.globe_radius_km)>0?disc:null;
  }
  function flatSheet(){
    return globalThis.AtlasMapGeometry?.flatSheet?.()||null;
  }
  function discKm(point){
    const disc=openDisc();if(!disc||!point)return null;
    const lat=Number(point.lat),lon=Number(point.lon);
    if(!Number.isFinite(lat)||!Number.isFinite(lon))return null;
    const back=disc.face==='back';
    const arc=back?90+lat:90-lat;
    const rho=2*Number(disc.globe_radius_km)*Math.sin(arc*Math.PI/360);
    const turn=lon*Math.PI/180;
    const x=back?-rho*Math.sin(turn):rho*Math.sin(turn);
    const y=back?-rho*Math.cos(turn):-rho*Math.cos(turn);
    return {distance:Math.hypot(x,y),bearing:Math.round((Math.atan2(x,y)*180/Math.PI+360)%360)%360,rim:Number(disc.rim_km)||0};
  }
  function discLatLon(distance,bearing){
    const disc=openDisc();if(!disc)return null;
    const rim=Number(disc.rim_km)||0,far=Math.max(0,Math.min(Number(distance),rim||Number(distance)));
    const turn=Number(bearing)*Math.PI/180,x=far*Math.sin(turn),y=far*Math.cos(turn);
    const back=disc.face==='back',rho=Math.hypot(x,y);
    const arc=2*Math.asin(Math.min(1,rho/(2*Number(disc.globe_radius_km))));
    const lat=back?arc*180/Math.PI-90:90-arc*180/Math.PI;
    const lon=Math.atan2(back?-x:x,back?y:-y)*180/Math.PI;
    return {lat,lon};
  }
  function flatKm(point){
    return globalThis.AtlasMapGeometry?.sheetPointKm?.(point,flatSheet())||null;
  }
  function flatLatLon(east,north){
    const sheet=flatSheet();if(!sheet)return null;
    return {lon:(Number(east)+sheet.width_km/2)/sheet.width_km*360-180,lat:Number(north)/(sheet.height_km/2)*90};
  }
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
        if(!response.ok){const error=await response.json();throw Error(error.error||t('The world map could not be drawn.'));}
        const blob=await response.blob();
        if(cachedWorld!==world||cachedRevision!==revision||state.activeWorldId!==world)throw Error(t('The active world changed.'));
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
      const section=el('section',null,{class:'lore-location','aria-label':t('Imported note location')});host.append(section);
      section.append(el('h4',t('Location on this world')),el('p',saved?placeWords(saved):t('This note has no world location yet.'),{role:'status','data-location-saved':''}));
      section.append(el('p',t('Up to {count} pins; the first is its location. Terrain is not changed.',{count:MAX_PINS}),{'data-hint':''}));
      const where=(point)=>shapedPlace(point)||`${decimalText(unsignedZero(point.lat.toFixed(4)))}°, ${decimalText(unsignedZero(point.lon.toFixed(4)))}°`;
      if(placed.length>1){const list=el('ol',null,{class:'lore-location-pins','aria-label':t('Other pins for this note'),start:'2'});
        placed.slice(1).forEach((point,offset)=>{const index=offset+1,item=el('li',where(point)+' ');
          item.append(button(t('Show pin {number} on world map',{number:index+1}),()=>showMap(point,index+1)),button(t('Remove pin {number}',{number:index+1}),()=>save('remove',null,index)));list.append(item);});
        section.append(el('p',placed.length===2?t('Also pinned in 1 more place:'):t('Also pinned in {count} more places:',{count:placed.length-1})),list);}
      let draft=saved?{...saved}:null,ready=false,opened=false;
      const picker=el('div',null,{'data-location-picker':''});picker.hidden=true;
      const status=el('p','',{role:'status','data-location-status':''});
      const viewport=el('div',null,{class:'lore-location-viewport'});
      const canvas=doc.createElementNS('http://www.w3.org/2000/svg','svg');canvas.setAttribute('viewBox','0 0 1000 500');canvas.setAttribute('tabindex','0');canvas.setAttribute('role','application');canvas.setAttribute('aria-label',t('Place imported note on world map'));canvas.style.width='100%';
      const image=doc.createElementNS(canvas.namespaceURI,'image');image.setAttribute('width','1000');image.setAttribute('height','500');canvas.append(image);
      const pin=doc.createElementNS(canvas.namespaceURI,'circle');pin.setAttribute('r','8');pin.setAttribute('fill','#ffcf5b');pin.setAttribute('stroke','#101921');pin.setAttribute('stroke-width','3');canvas.append(pin);viewport.append(canvas);
      const disc=openDisc(),sheet=flatSheet();
      const lat=el('input',null,{type:'number',step:'any','aria-label':disc?t('Distance from the hub in km'):sheet?t('East (km)'):t('Note latitude')}),lon=el('input',null,{type:'number',step:'any','aria-label':disc?t('Bearing (0–359°)'):sheet?t('North (km)'):t('Note longitude')});
      if(!disc&&!sheet){lat.setAttribute('min','-90');lat.setAttribute('max','90');lon.setAttribute('min','-180');lon.setAttribute('max','180');}
      const saveButton=button(t('Save note location'),()=>save(mode,draft),true);
      function fillExact(){
        if(!draft){lat.value='';lon.value='';return;}
        if(disc){const at=discKm(draft);lat.value=at?String(Math.round(at.distance)):'';lon.value=at?String(at.bearing):'';return;}
        if(sheet){const at=flatKm(draft);lat.value=at?String(Math.round(at.x)):'';lon.value=at?String(Math.round(at.y)):'';return;}
        lat.value=draft.lat;lon.value=draft.lon;
      }
      function update(){pin.style.display=draft?'':'none';if(draft){pin.setAttribute('cx',String((draft.lon+180)/360*1000));pin.setAttribute('cy',String((90-draft.lat)/180*500));}fillExact();saveButton.disabled=disabled||!draft;status.textContent=draft?(shapedPlace(draft)?t('Chosen: {place}. Save to keep this location.',{place:shapedPlace(draft)}):t('Chosen: {lat}°, {lon}°. Save to keep this location.',{lat:unsignedZero(draft.lat.toFixed(4)),lon:unsignedZero(draft.lon.toFixed(4))})):t('Click the map to choose a location. Arrow keys start at the map centre.');}
      function cancel(){opened=false;picker.hidden=true;mode='set';draft=saved?{...saved}:null;saveButton.textContent=t('Save note location');status.textContent=t('Location choice cancelled.');choose.focus();}
      async function open(next='set'){mode=next;opened=true;picker.hidden=false;if(mode==='add')draft=null;saveButton.textContent=mode==='add'?t('Save the new pin'):t('Save note location');update();if(ready){canvas.focus({preventScroll:true});return;}status.textContent=t('Drawing the world map…');
        try{const url=await background(world);if(!section.isConnected||state.activeWorldId!==world)return;
          image.onload=()=>{if(!section.isConnected||state.activeWorldId!==world)return;ready=true;if(opened){update();canvas.focus({preventScroll:true});}};image.onerror=()=>{ready=false;clear();status.textContent=t('The map image could not be loaded. Reopen the picker to retry, or use exact coordinates.');};image.setAttribute('href',url);
        }catch(error){if(section.isConnected&&state.activeWorldId===world)status.textContent=`${error.message} ${t('Use exact coordinates or reopen the picker to retry.')}`;}
      }
      const choose=button(saved?t('Move note on world map'):t('Place note on world map'),()=>open('set'));section.append(choose,button(t('Show note on world map'),()=>showMap(saved),!saved),button(t('Remove note location'),()=>save('set',null),!saved));
      if(saved)section.append(button(t('Pin this note in another place'),()=>open('add'),placed.length>=MAX_PINS));
      section.append(button(t('Undo note location change'),()=>save('undo'),!record.locations?.undo?.length),button(t('Redo note location change'),()=>save('redo'),!record.locations?.redo?.length));
      picker.append(el('p',(disc||sheet)?t('Arrow keys move the pin (Shift: farther).'):t('Arrow keys move 1° (Shift: 10°).'),{'data-hint':''}));
      const zoom=el('select',null,{'aria-label':t('Note map zoom')});for(const value of [1,2,4])zoom.append(el('option',value+'×',{value:String(value)}));zoom.addEventListener('change',()=>{canvas.style.width=(Number(zoom.value)*100)+'%';});picker.append(zoom,viewport,status);
      const exact=el('details',null);exact.append(el('summary',t('Exact note coordinates (optional)')));const latLabel=el('label',`${disc?t('Distance from the hub in km'):sheet?t('East (km)'):t('Latitude')} `),lonLabel=el('label',`${disc?t('Bearing (0–359°)'):sheet?t('North (km)'):t('Longitude')} `);latLabel.append(lat);lonLabel.append(lon);exact.append(latLabel,lonLabel,button(t('Use note coordinates'),()=>{const a=lat.value.trim(),b=lon.value.trim(),x=Number(a),y=Number(b);if(!a||!b||!Number.isFinite(x)||!Number.isFinite(y)){status.textContent=disc?t('Enter a distance from the hub and a bearing.'):sheet?t('Enter kilometres east and north of the middle.'):t('Enter latitude -90 to 90 and longitude -180 to 180.');return;}
        if(disc){if(x<0||(disc.rim_km&&x>Number(disc.rim_km))||y<0||y>359){status.textContent=t('Enter a distance from the hub and a bearing.');return;}draft=discLatLon(x,y);update();return;}
        if(sheet){if(Math.abs(x)>sheet.width_km/2||Math.abs(y)>sheet.height_km/2){status.textContent=t('Enter kilometres east and north of the middle.');return;}draft=flatLatLon(x,y);update();return;}
        if(x < -90||x>90||y < -180||y>180){status.textContent=t('Enter latitude -90 to 90 and longitude -180 to 180.');return;}draft={lat:x,lon:y};update();}));picker.append(exact,saveButton,button(t('Cancel note placement'),cancel));section.append(picker);
      canvas.addEventListener('click',event=>{if(!ready||disabled)return;const point=pointAt(canvas.getBoundingClientRect(),event.clientX,event.clientY);if(point){draft=point;update();}});
      canvas.addEventListener('keydown',event=>{if(disabled)return;if(event.key==='Escape'){event.preventDefault();event.stopPropagation();cancel();return;}if(event.key==='Enter'){event.preventDefault();if(draft)save(mode,draft);return;}const delta={ArrowLeft:[0,-1],ArrowRight:[0,1],ArrowUp:[1,0],ArrowDown:[-1,0]}[event.key];if(!delta||!ready)return;event.preventDefault();const p=draft||{lat:0,lon:0},step=event.shiftKey?10:1;draft={lat:Math.max(-90,Math.min(90,p.lat+delta[0]*step)),lon:Math.max(-180,Math.min(180,p.lon+delta[1]*step))};update();});
      picker.addEventListener('keydown',event=>{if(event.key==='Escape'){event.preventDefault();cancel();}});
    }
    return {mount,clear};
  }
  return {create,pointAt,geojson,pinsOf,MAX_PINS};
}));
