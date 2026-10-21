/* A bounded saved-world planetarium; scenario edits save only on an explicit action. */
(function attach(root,factory){'use strict';const api=Object.freeze(factory());
 if(typeof module!=='undefined'&&module.exports)module.exports=api;if(root)root.AtlasSkyObservatory=api;
}(typeof globalThis!=='undefined'?globalThis:this,function(){'use strict';
 const escape=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
 const t=(key)=>globalThis.AtlasInterfaceLanguage?.t(key)??key;
 const fields={moons:[['name','Name'],['mass_lunar','Mass (Moons)'],['radius_km','Radius (km)'],['distance_km','Orbit radius (km)'],['inclination_deg','Inclination (°)'],['node_deg','Ascending node (°)'],['phase_deg','Initial phase (°)'],['albedo','Albedo']],
 planets:[['name','Name'],['radius_earth','Radius (Earths)'],['distance_au','Orbit radius (AU)'],['phase_deg','Initial phase (°)'],['albedo','Albedo']],
 impacts:[['name','Name'],['lat','Latitude'],['lon','Longitude'],['radius_km','Radius (km)']]};
 const defaults={moons:{name:'Moon',mass_lunar:.1,radius_km:800,distance_km:200000,inclination_deg:5,node_deg:0,phase_deg:0,albedo:.12},
 planets:{name:'Companion',radius_earth:1,distance_au:1.7,phase_deg:90,albedo:.3},impacts:{name:'Authored impact',lat:0,lon:0,radius_km:25}};
 function create(context={}){
  const doc=context.document,request=context.fetch,state=context.state||{},win=context.window||doc?.defaultView;
  let host,initialized=false,version=0,worldId=null,revision=null,draft=null,data=null,timer=null,returnFocus=null,playing=false,playEpoch=0,draftEpoch=0,saveVersion=0,stageObserver=null;
  const listeners=[];const node=id=>doc?.getElementById(id);
  function listen(el,type,fn){if(el?.addEventListener){el.addEventListener(type,fn);listeners.push([el,type,fn]);}}
  function status(text){const el=node('sky-status');if(el)el.textContent=text;}
  function control(key,label,value,type='number'){return `<label><span data-i18n="${escape(label)}">${escape(t(label))}</span><input type="${type}" data-sky-setting="${key}" value="${escape(value)}" ${type==='number'?'step="any"':''}></label>`;}
  function form(){if(!draft)return;
   node('sky-setup').innerHTML=`<div class="sky-fields">${[
    ['star_radius_solar','Star radius (Suns)'],['primary_radius_km','Dominant moon radius (km)'],['primary_node_deg','Dominant moon node (°)'],['primary_phase_deg','Dominant moon phase (°)'],
    ['magnetic_lat','Magnetic pole latitude'],['magnetic_lon','Magnetic pole longitude'],['activity','Aurora activity scenario'],['star_seed','Sky seed']
   ].map(([k,l])=>control(k,l,draft[k])).join('')}</div>`+Object.keys(fields).map(kind=>`<fieldset><legend data-i18n="${escape({moons:'Additional moons',planets:'Companion planets',impacts:'Authored impact zones'}[kind])}">${escape(t({moons:'Additional moons',planets:'Companion planets',impacts:'Authored impact zones'}[kind]))}</legend>${draft[kind].map((row,index)=>`<div class="sky-body-row sky-fields" data-sky-kind="${kind}" data-sky-index="${index}">${fields[kind].map(([k,l])=>`<label><span data-i18n="${escape(l)}">${escape(t(l))}</span><input data-sky-body="${k}" type="${k==='name'?'text':'number'}" ${k==='name'?'maxlength="80"':'step="any"'} value="${escape(row[k])}"></label>`).join('')}<button type="button" class="btn btn-ghost btn-sm" data-sky-remove="${kind}" data-index="${index}" data-i18n="Remove">${escape(t('Remove'))}</button></div>`).join('')}<button type="button" class="btn btn-ghost btn-sm" data-sky-add="${kind}" data-i18n="Add" ${draft[kind].length>=({moons:4,planets:6,impacts:64}[kind])?'disabled':''}>${escape(t('Add'))}</button></fieldset>`).join('')+
    `<label><span data-i18n="Constellation names">${escape(t('Constellation names'))}</span><textarea id="sky-constellation-names" rows="3" maxlength="1000" data-i18n-attrs="placeholder" placeholder="${escape(t('One name per line'))}">${escape(draft.constellation_names.join('\n'))}</textarea></label>`;
  }
  function translate(){if(!host)return;
   host.querySelector('.explorer-panel-head strong').textContent=t('Sky & planet');
   for(const[id,key]of [['sky-save','Save sky setup'],['sky-refresh','Update'],['sky-export','Export']])node(id).textContent=t(key);
   node('sky-setup-section').querySelector('summary').textContent=t('Sky setup');
   node('sky-assumptions').querySelector('summary').textContent=t('Model assumptions');
   host.setAttribute('aria-label',t('Sky & planet'));
   node('sky-export').title=t('Export sky catalogue');node('sky-export').setAttribute('aria-label',t('Export sky catalogue'));
   host.querySelector('.sky-close').setAttribute('aria-label',t('Close sky & planet'));
   node('sky-map').alt=t('Planetary sky map');node('sky-stars').setAttribute('aria-label',t('Local night sky'));
   node('sky-play').textContent=t(playing?'Pause':'Play');
   const labels={'daylight':'Day & night','polar':'Polar day / night','aurora':'Auroral oval scenario','eclipse':'Solar eclipse footprint','stars':'Night sky','impacts':'Authored impact zones'};
   for(const option of node('sky-layer').options)option.textContent=t(labels[option.value]);
   for(const[k,label]of [['day','Day of year'],['hour','Local hour'],['lat','Latitude'],['lon','Longitude'],['layer','Layer']]){const input=node('sky-'+k);if(input.parentNode.firstChild?.nodeType===3)input.parentNode.firstChild.textContent=t(label);}
  }
  function drawStars() {
   const canvas=node('sky-stars');if(!canvas||!data||canvas.hidden)return;
   const box=canvas.getBoundingClientRect();if(!box.width||!box.height)return;
   const ratio=Math.min(win.devicePixelRatio||1,2),width=box.width,height=box.height;
   canvas.width=Math.round(width*ratio);canvas.height=Math.round(height*ratio);
   const ctx=canvas.getContext('2d');ctx.setTransform(ratio,0,0,ratio,0,0);
   ctx.clearRect(0,0,width,height);ctx.textAlign='left';
   const font=Math.max(12,parseFloat(win.getComputedStyle(canvas).fontSize)||12);
   const r=Math.max(1,Math.min(width,height)/2-font*1.5),cx=width/2,cy=height/2;
   const point=s=>{const d=(1-s.altitude/(Math.PI/2))*r;return[cx+Math.sin(s.azimuth)*d,cy-Math.cos(s.azimuth)*d];};
   ctx.fillStyle='#080f21';ctx.beginPath();ctx.arc(cx,cy,r,0,2*Math.PI);ctx.fill();
   const stars=new Map(data.stars.map(star=>[star.id,star]));ctx.strokeStyle='#548694';ctx.lineWidth=.6;
   for(const figure of data.constellations){ctx.beginPath();for(const[a,b]of figure.edges){if(!stars.has(a)||!stars.has(b))continue;ctx.moveTo(...point(stars.get(a)));ctx.lineTo(...point(stars.get(b)));}ctx.stroke();}
   for(const star of stars.values()){ctx.fillStyle='#e3eafa';ctx.beginPath();ctx.arc(...point(star),Math.max(.5,2.9-star.magnitude*.32),0,2*Math.PI);ctx.fill();}
   ctx.font=`${font}px sans-serif`;
   const occupied=[];
   function label(text,x,y,colour,maxWidth) {
    let name=text;while(name.length>1&&ctx.measureText(name).width>maxWidth)name=name.slice(0,-2)+'…';
    const w=ctx.measureText(name).width;
    for(const[left,bottom]of [[x+7,y-6],[x+7,y+font+4],[x-w-7,y-6],[x-w-7,y+font+4]]){
     const rect={x:left,y:bottom-font,w:w+4,h:font+5};
     if(rect.x<font||rect.y<font||rect.x+rect.w>width-font||rect.y+rect.h>height-font)continue;
     if(occupied.some(a=>rect.x<a.x+a.w&&rect.x+rect.w>a.x&&rect.y<a.y+a.h&&rect.y+rect.h>a.y))continue;
     occupied.push(rect);ctx.fillStyle=colour;ctx.fillText(name,left,bottom);return;
    }
   }
   for(const moon of data.moons){if(moon.geometry_available===false||moon.altitude_deg<0)continue;
    const[x,y]=point({altitude:moon.altitude_deg*Math.PI/180,azimuth:moon.azimuth});
    ctx.fillStyle='#f0d9a1';ctx.beginPath();ctx.arc(x,y,4,0,2*Math.PI);ctx.fill();label(moon.name,x,y,'#f0d9a1',Math.min(160,width*.4));
   }
   for(const figure of data.constellations){const anchor=stars.get(figure.edges[0]?.[0]);if(anchor)label(figure.name,...point(anchor),'#94b3c6',Math.min(120,width*.3));}
   ctx.fillStyle='#d4dce8';ctx.textAlign='center';ctx.fillText('N',cx,cy-r-5);ctx.fillText('S',cx,cy+r+font);ctx.fillText('E',cx+r+font,cy+font/3);ctx.fillText('W',cx-r-font,cy+font/3);
   if(data.local_sun_altitude_deg>-6){ctx.fillStyle='#ffe7a1';ctx.fillText(t('Daytime sky — stars shown for orientation'),cx,height-3,width-12);}
  }
  function metrics(rows) {
   return `<dl class="sky-metrics">${rows.map(([name,value])=>`<div><dt>${escape(t(name))}</dt><dd>${escape(value)}</dd></div>`).join('')}</dl>`;
  }
  function render() {
   if(!data)return;
   const stars=node('sky-layer').value==='stars';node('sky-stage').classList.toggle('is-sky-chart',stars);node('sky-map').hidden=stars;node('sky-stars').hidden=!stars;
   if(stars)drawStars();else node('sky-map').src=data.image;
   node('sky-hour').max=String(data.day_length_hours);node('sky-day').max=String(Math.max(0,data.year_days-.0001));
   const report=node('sky-report');
   const expanded=new Set([...report.querySelectorAll('details[open]')].map(el=>el.dataset.skyReading));
   const focus=doc.activeElement.closest?.('#sky-report details')?.dataset.skyReading;
   const reading=(id,name,summary,rows)=>`<article class="sky-body-reading"><div class="sky-body-summary"><strong>${escape(name)}</strong><span>${escape(summary)}</span></div><details data-sky-reading="${id}" ${expanded.has(id)?'open':''}><summary>${escape(t('Details'))}</summary>${metrics(rows)}</details></article>`;
   report.innerHTML=metrics([['Daylight',`${data.local_daylight_hours} h`],['Sun altitude',`${data.local_sun_altitude_deg}°`]])+
    data.moons.map((moon,index)=>moon.geometry_available===false?`<article class="sky-body-reading"><strong>${escape(moon.name)}</strong><p>${escape(moon.note)}</p></article>`:
     reading(`moon-${index}`,moon.name,`${Math.round(moon.illuminated_fraction*100)}% ${t('illuminated')}`,[['Altitude',`${moon.altitude_deg}°`],['Angular diameter',`${moon.angular_diameter_deg}°`],['Orbital period',`${moon.period_local_days} ${t('local days')}`],['Apparent magnitude',moon.apparent_magnitude],['Solar eclipse',moon.local_solar_eclipse],['Lunar eclipse',moon.lunar_eclipse]])).join('')+
    data.planets.map((planet,index)=>planet.warning?`<article class="sky-body-reading"><strong>${escape(planet.name)}</strong><p>${escape(planet.warning)}</p></article>`:
     reading(`planet-${index}`,planet.name,`${t('Apparent magnitude')}: ${planet.apparent_magnitude}`,[['Distance',`${planet.distance_au} AU`]])).join('');
   if(focus)report.querySelector(`[data-sky-reading="${focus}"] > summary`)?.focus({preventScroll:true});
   node('sky-warnings').textContent=data.screen.warnings.join(' · ');
   node('sky-limits').textContent=data.limits;
   node('sky-legend').textContent=t({daylight:'White ring: observer.',polar:'Dark: polar night · gold: polar day.',aurora:'Magnetic oval on the night side.',eclipse:'Purple: partial · amber: annular · pale: total.',stars:'Observer’s horizon',impacts:'Crosses: impact centres · ring: observer.'}[node('sky-layer').value]);
  }
  async function refresh(first=false){if(!initialized||!host?.open)return;const id=state.activeWorldId;if(!id)return;
   const token=++version;worldId=id;status(t('Loading…'));node('sky-export').disabled=true;node('sky-stage').setAttribute('aria-busy','true');
   const query=new URLSearchParams(Object.fromEntries(['day','hour','lat','lon','layer'].map(k=>[k,node('sky-'+k)?.value||'0'])));
   try{const response=await request(`/api/worlds/${encodeURIComponent(id)}/observatory?${query}`);const body=await response.json();
    if(token!==version||state.activeWorldId!==id||!host.open)return;if(!response.ok)throw Error(body.error||t('Could not load sky'));
    data=body;if(first||!draft){revision=body.revision;draft=body.setup;form();node('sky-save').disabled=false;}node('sky-play').disabled=false;node('sky-export').disabled=false;render();status('');return true;
   }catch(error){if(token===version&&state.activeWorldId===id){data=null;node('sky-play').disabled=true;node('sky-map').hidden=true;node('sky-stars').hidden=true;node('sky-report').textContent='';status(error.message);}}
   finally{if(token===version)node('sky-stage').setAttribute('aria-busy','false');}
  }
  async function save(){pause();if(!draft||worldId!==state.activeWorldId)return;const epoch=draftEpoch,id=worldId,saveToken=++saveVersion;
   const button=node('sky-save');button.disabled=true;status(t('Saving…'));
   try{const response=await request(`/api/worlds/${encodeURIComponent(id)}/observatory`,{method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify({revision,setup:draft})});const body=await response.json();
    if(saveToken!==saveVersion||state.activeWorldId!==id||!host.open)return;if(!response.ok)throw Error(body.error||t('Could not save sky'));
    revision=body.revision;if(epoch===draftEpoch){draft=body.setup;form();}const ok=await refresh();if(ok&&saveToken===saveVersion)status(t(epoch===draftEpoch?'Saved':'Unsaved form edits'));
   }catch(error){if(saveToken===saveVersion&&state.activeWorldId===id&&host.open)status(error.message);}finally{if(saveToken===saveVersion)button.disabled=false;}
  }
  function pause(){playing=false;playEpoch++;if(timer!==null){win?.clearTimeout(timer);timer=null;}const b=node('sky-play');if(b){b.textContent=t('Play');b.setAttribute('aria-pressed','false');}}
  async function playTick() {
   timer=null;const epoch=playEpoch;
   if(!playing||!initialized||!host?.open||doc.hidden){pause();return;}
   const dayHours=data?.day_length_hours||24,yearDays=data?.year_days||365;
   const totalHours=Number(node('sky-hour').value)+dayHours/48;
   // Keep the selected season's fractional date anchor. Moving that fraction
   // into the local clock changes midnight to noon on the first play step.
   node('sky-day').value=String((Number(node('sky-day').value)+Math.floor(totalHours/dayHours))%yearDays);
   node('sky-hour').value=String(totalHours%dayHours);
   const ok=await refresh();if(epoch!==playEpoch||!playing)return;
   if(ok)timer=win.setTimeout(playTick,500);else pause();
  }
  function togglePlay(){if(playing){pause();return;}if(!data)return;playing=true;node('sky-play').textContent=t('Pause');node('sky-play').setAttribute('aria-pressed','true');timer=win.setTimeout(playTick,500);}
  function close(){pause();version++;if(timer!==null){win?.clearTimeout(timer);timer=null;}host?.close?.();returnFocus?.focus?.();}
  function open(){if(!initialized||!state.activeWorldId)return;for(const key of ['sky-save','sky-play','sky-export'])node(key).disabled=true;returnFocus=doc.activeElement;host.showModal();
   translate();node('sky-map').removeAttribute('src');node('sky-stars').getContext?.('2d')?.clearRect(0,0,720,400);node('sky-day').value=String(context.getDay?.()??0);node('sky-hour').value='0';draft=null;data=null;node('sky-report').textContent='';node('sky-warnings').textContent='';node('sky-setup').textContent='';refresh(true);
  }
  function init(){if(initialized)return controller;host=node('sky-observatory');if(!host)return controller;initialized=true;
   host.innerHTML=`<header class="explorer-panel-head sky-header"><strong>${escape(t('Sky & planet'))}</strong><button type="button" class="icon-btn sky-close" data-panel-close aria-label="Close sky &amp; planet" data-i18n-attrs="aria-label">×</button></header>
    <div class="sky-content"><div class="sky-controls sky-fields"><label>${escape(t('Layer'))}<select id="sky-layer">${[['daylight','Day & night'],['polar','Polar day / night'],['aurora','Auroral oval scenario'],['eclipse','Solar eclipse footprint'],['stars','Night sky'],['impacts','Authored impact zones']].map(([k,l])=>`<option value="${k}">${escape(t(l))}</option>`).join('')}</select></label>
    ${['day','hour','lat','lon'].map((k,i)=>`<label>${escape(t(['Day of year','Local hour','Latitude','Longitude'][i]))}<input id="sky-${k}" type="number" step="any" min="${i===2?-90:i===3?-180:0}" ${i>1?`max="${i===2?90:180}"`:''} value="0"></label>`).join('')}</div><div class="sky-actions"><button id="sky-refresh" type="button" class="btn btn-ghost btn-sm">${escape(t('Update'))}</button><button id="sky-play" type="button" class="btn btn-ghost btn-sm" aria-pressed="false">${escape(t('Play'))}</button><button id="sky-export" type="button" class="btn btn-ghost btn-sm" title="${escape(t('Export sky catalogue'))}" aria-label="${escape(t('Export sky catalogue'))}">${escape(t('Export'))}</button></div><div class="sky-stage" id="sky-stage" aria-busy="false"><img id="sky-map" alt="${escape(t('Planetary sky map'))}"><canvas id="sky-stars" width="720" height="400" hidden aria-label="${escape(t('Local night sky'))}"></canvas></div>
    <p id="sky-legend" class="side-note"></p><p id="sky-status" role="status" aria-live="polite"></p><div id="sky-report"></div><p id="sky-warnings" class="side-note"></p>
    <details id="sky-setup-section"><summary>${escape(t('Sky setup'))}</summary><div id="sky-setup"></div><button id="sky-save" type="button" class="btn btn-primary">${escape(t('Save sky setup'))}</button></details>
    <details id="sky-assumptions"><summary>${escape(t('Model assumptions'))}</summary><p class="side-note" data-i18n="Local solar time: midnight is 0; noon is half the day length.">${escape(t('Local solar time: midnight is 0; noon is half the day length.'))}</p><p id="sky-limits" class="side-note"></p></details></div>`;
   listen(host.querySelector('.sky-close'),'click',close);
   listen(host,'close',()=>{saveVersion++;pause();context.onClose?.();version++;if(timer!==null){win?.clearTimeout(timer);timer=null;}});
   listen(doc,'visibilitychange',()=>{if(doc.hidden)pause();});
   listen(host.querySelector('.sky-controls'),'keydown',event=>{if(event.key==='Enter'&&event.target.matches('input')){event.preventDefault();pause();refresh();}});
   if(win.ResizeObserver){stageObserver=new win.ResizeObserver(()=>{if(host.open&&node('sky-layer').value==='stars')drawStars();});stageObserver.observe(node('sky-stage'));}
   listen(node('sky-play'),'click',togglePlay);listen(node('sky-refresh'),'click',()=>{pause();refresh();});listen(node('sky-layer'),'change',()=>{pause();refresh();});listen(node('sky-save'),'click',save);
   listen(node('sky-setup'),'input',event=>{if(!draft)return;draftEpoch++;const e=event.target;
    if(e.id==='sky-constellation-names'){draft.constellation_names=e.value.split('\n').slice(0,12);return;}
    if(e.dataset.skySetting)draft[e.dataset.skySetting]=Number(e.value);
    const row=e.closest?.('[data-sky-kind]');if(row&&e.dataset.skyBody)draft[row.dataset.skyKind][Number(row.dataset.skyIndex)][e.dataset.skyBody]=e.type==='number'?Number(e.value):e.value;
   });
   listen(node('sky-setup'),'click',event=>{if(!draft)return;const add=event.target.closest?.('[data-sky-add]'),remove=event.target.closest?.('[data-sky-remove]');
    if(add){draftEpoch++;const k=add.dataset.skyAdd;if(draft[k].length>=({moons:4,planets:6,impacts:64}[k]))return;draft[k].push({...defaults[k],...(k==='impacts'?{lat:Number(node('sky-lat').value),lon:Number(node('sky-lon').value)}:{})});form();}
    if(remove){draftEpoch++;draft[remove.dataset.skyRemove].splice(Number(remove.dataset.index),1);form();}
   });
   listen(node('sky-export'),'click',()=>{if(!data)return;const url=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:'application/json'}));const a=doc.createElement('a');a.href=url;a.download='sky-catalogue.json';a.click();win.setTimeout(()=>URL.revokeObjectURL(url),1000);});
   listen(win,'atlas:interface-language-changed',()=>{translate();if(data)render();});
   return controller;
  }
  function dispose(){close();stageObserver?.disconnect();stageObserver=null;initialized=false;while(listeners.length){const[e,k,f]=listeners.pop();e.removeEventListener(k,f);}data=draft=null;}
  const controller=Object.freeze({init,dispose,open,close,invalidate:close});return controller;
 }
 return{create};
}));
