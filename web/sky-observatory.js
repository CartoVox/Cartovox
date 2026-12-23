/* A bounded saved-world planetarium; scenario edits save only on an explicit action. */
(function attach(root,factory){'use strict';const api=Object.freeze(factory());
 if(typeof module!=='undefined'&&module.exports)module.exports=api;if(root)root.AtlasSkyObservatory=api;
}(typeof globalThis!=='undefined'?globalThis:this,function(){'use strict';
 const Units=typeof module!=='undefined'&&module.exports?require('./units.js'):globalThis.AtlasUnits;
 // A figure from toFixed in the reader's decimal mark (web/formatting.js).
 const decimalText = figure => globalThis.AtlasFormatting?.localDecimal?.(figure) ?? figure;
 // A figure as the reader's language writes it (web/formatting.js): an
 // English interface keeps the device's own, as toLocaleString() wrote it.
 const deviceNumber = (value, options) => (globalThis.AtlasFormatting?.localeString
   ?? ((number, given) => number.toLocaleString(undefined, given)))(value, options, null);
 const escape=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
 // A figure that rounds to nothing has no sign: -0.0 reads 0.0 (web/formatting.js).
 const unsignedZero = text => (/^-[0.]+$/.test(text) ? text.slice(1) : text);
 const t=(key,values={})=>globalThis.AtlasInterfaceLanguage?.t(key,values)??key.replace(/\{(\w+)\}/g,(m,n)=>(n in values?String(values[n]):m));
 const fields={moons:[['name','Name'],['mass_lunar','Mass (Moons)'],['radius_km','Radius (km)'],['distance_km','Orbit radius (km)'],['inclination_deg','Inclination (°)'],['node_deg','Ascending node (°)'],['phase_deg','Initial phase (°)'],['albedo','Albedo']],
 planets:[['name','Name'],['radius_earth','Radius (Earths)'],['distance_au','Orbit radius (AU)'],['phase_deg','Initial phase (°)'],['albedo','Albedo'],['colour','Colour']],
 impacts:[['name','Name'],['lat','Latitude'],['lon','Longitude'],['radius_km','Radius (km)']]};
 fields.host_moons=fields.moons;
 const defaults={moons:{name:'Moon',mass_lunar:.1,radius_km:800,distance_km:200000,inclination_deg:5,node_deg:0,phase_deg:0,albedo:.12},
 planets:{name:'Companion',radius_earth:1,distance_au:1.7,phase_deg:90,albedo:.3,colour:'#c9a46b'},impacts:{name:'Authored impact',lat:0,lon:0,radius_km:25}};
 defaults.host_moons={...defaults.moons,distance_km:1_500_000};
 const bodyLimits={moons:8,host_moons:8,planets:16,impacts:64};
 /* What the foot's Export writes: the catalogue as JSON, or a star chart
    drawn for print (world/star_chart.py). */
 const EXPORTS=[['catalogue','Sky catalogue (JSON)'],['north:png','Northern star chart (PNG)'],['north:svg','Northern star chart (SVG)'],
  ['south:png','Southern star chart (PNG)'],['south:svg','Southern star chart (SVG)'],['both:pdf','Planisphere for print, both skies (PDF)'],
  ['tonight:png','Tonight’s sky here (PNG)'],['tonight:svg','Tonight’s sky here (SVG)'],
  ['handout:pdf','Star chart handout with stories (PDF)'],['poster:pdf','Star-map wall poster']];
 const LAYERS=[['daylight','Day & night'],['polar','Polar day / night'],['aurora','Auroral oval scenario'],['eclipse','Solar eclipse footprint'],['stars','Night sky'],['impacts','Authored impact zones'],['craters','Impact history']];
 /* The key for each picture, in the colours world/sky_observatory.py paints
    with: a swatch, a line or the observer's ring. */
 const KEYS={
  daylight:[['swatch','rgb(12,22,40)','Night'],['swatch','rgb(62,82,74)','Twilight'],['swatch','rgb(118,138,92)','Daylight'],['ring','','Observer']],
  polar:[['swatch','rgb(7,12,32)','Polar night'],['swatch','rgb(255,231,139)','Polar day'],['swatch','rgb(95,105,120)','Day and night'],['ring','','Observer']],
  aurora:[['swatch','rgb(77,242,210)','Auroral oval'],['swatch','rgb(12,22,40)','Night'],['ring','','Observer']],
  eclipse:[['swatch','rgb(144,123,213)','Partial eclipse'],['swatch','rgb(241,168,64)','Annular eclipse'],['swatch','rgb(249,239,168)','Total eclipse'],['line','rgb(250,240,174)','Eclipse track'],['line','rgb(201,163,90)','This year’s eclipse paths'],['ring','','Observer']],
  stars:[['dot','rgb(227,234,250)','Star'],['line','rgb(84,134,148)','Constellation'],['dot','rgb(240,217,161)','Moon'],['dot','rgb(201,164,107)','Planet'],['line','rgb(217,201,163)','Rings'],['dot','rgb(255,243,208)','Second sun']],
  impacts:[['swatch','rgb(236,153,70)','Impact zone'],['cross','rgb(255,228,172)','Impact centre'],['ring','','Observer']],
  craters:[['crater','rgb(255,179,92)','Fresh crater'],['crater','rgb(217,192,138)','Worn crater'],['crater','rgb(143,154,166)','Eroded crater'],['ring','','Observer']]};
 /* The world beside Earth (world/planet_comparison.py): each row's label,
    with its unit, and its decimals. A row whose change is a difference
    (degrees) says "+2.4", the rest say how many times Earth's. */
 const EARTH_ROWS={radius_km:['Radius',0,'distance-km'],surface_area_mkm2:['Surface area',1,'million-area-km2'],gravity_ms2:['Surface gravity (m/s²)',2],
  day_hours:['Day (hours)',1],year_local_days:['Year (its own days)',1],year_earth_days:['Year (Earth days)',1],axial_tilt_deg:['Axial tilt (°)',1],
  eccentricity:['Orbital eccentricity',3],starlight_wm2:['Starlight (W/m²)',0],surface_pressure_bar:['Surface pressure (bar)',2],
  mean_temperature_c:['Mean temperature',1,'temperature-c'],mean_rain_mm:['Rain a year, world mean',0,'precipitation-mm'],land_pct:['Land (% of the surface)',1],
  ice_sheet_mkm2:['Ice sheets',2,'million-area-km2'],mean_land_height_m:['Mean land height',0,'length-m'],highest_m:['Highest point',0,'length-m'],
  deepest_m:['Deepest point',0,'length-m'],moon_mass:['Moon mass (Moons)',2],moon_distance_km:['Moon distance',0,'distance-km'],
  month_local_days:['Month (its own days)',2],longest_river_km:['Longest river',0,'distance-km']};
 const formatNumber=(value,digits)=>deviceNumber(Number(value),{minimumFractionDigits:digits,maximumFractionDigits:digits,signDisplay:'negative'});
 /* The night sky's dome at a sun height, zenith then horizon: night below
    18 degrees down, blending through astronomical, nautical and civil
    twilight to a day sky. Exported for tests. */
 const DOME_STOPS=[[-18,[8,15,33],[14,24,46]],[-12,[12,22,46],[30,44,78]],[-6,[22,36,70],[66,84,120]],[0,[44,70,118],[150,150,150]],[8,[70,120,180],[170,200,225]]];
 function domeColours(altitude){
  const value=Number(altitude),a=Math.max(-18,Math.min(8,Number.isFinite(value)?value:-90));
  let i=0;while(i<DOME_STOPS.length-2&&a>DOME_STOPS[i+1][0])i++;
  const[lo,z0,h0]=DOME_STOPS[i],[hi,z1,h1]=DOME_STOPS[i+1],k=Math.max(0,Math.min(1,(a-lo)/(hi-lo)));
  const mix=(p,q)=>`rgb(${p.map((v,j)=>Math.round(v+(q[j]-v)*k)).join(',')})`;
  return[mix(z0,z1),mix(h0,h1)];
 }
 /* How a row differs from Earth's, in a few characters. Exported for tests. */
 function earthChange(row){
  if(row.world===null||row.world===undefined)return row.moonless?t('No moon'):'—';
  const [,digits=1,kind]=EARTH_ROWS[row.id]||[];
  if(row.ratio===null||row.ratio===undefined){
   const differenceKind=kind==='temperature-c'?'temperature-delta-c':kind;
   const difference=differenceKind?Units.convert(differenceKind,row.difference):row.difference;
   const step=10**-digits;if(Math.abs(difference)<step/2)return t('As Earth');
   if(differenceKind)return Units.format(differenceKind,row.difference,{digits,sign:true});
   return `${row.difference>0?'+':'−'}${formatNumber(Math.abs(row.difference),digits)}`;
  }
  if(Math.abs(row.ratio-1)<.005)return t('As Earth');
  return `×${formatNumber(row.ratio,2)}`;
 }
 /* Both planets to scale, side by side, the larger at 46 units. */
 function earthDiscs(radius){
  const big=Math.max(radius,6371),r=value=>Math.max(2,46*value/big);
  const world=r(radius),earth=r(6371),gap=12,width=world*2+earth*2+gap+8;
  return `<svg class="sky-earth-discs" viewBox="0 0 ${width.toFixed(1)} 112" role="img" aria-label="${escape(t('This world and Earth to scale'))}">
   <circle class="sky-earth-world" cx="${(4+world).toFixed(1)}" cy="${(50).toFixed(1)}" r="${world.toFixed(1)}"></circle>
   <circle class="sky-earth-earth" cx="${(4+world*2+gap+earth).toFixed(1)}" cy="50" r="${earth.toFixed(1)}"></circle>
   <text font-size="10" x="${(4+world).toFixed(1)}" y="108" text-anchor="middle">${escape(t('This world'))}</text>
   <text font-size="10" x="${(4+world*2+gap+earth).toFixed(1)}" y="108" text-anchor="middle">${escape(t('Earth'))}</text></svg>`;
 }
 /* What "Let the seas boil away" did to this world and why
    (world/runaway_greenhouse.py), in the reader's language. */
 function runawayNote(runaway){
  if(!runaway?.note)return'';
  const say=(field)=>runaway[field]?(globalThis.AtlasInterfaceLanguage?.say?.(runaway.i18n?.[field],runaway[field])??runaway[field]):'';
  return `<section class="sky-earth-runaway" data-runaway-greenhouse="${escape(runaway.stage||'')}"><strong>${escape(t('Runaway greenhouse'))}</strong>${
   ['note','outcome','peoples'].map(field=>say(field)).filter(Boolean).map(text=>`<p class="side-note">${escape(text)}</p>`).join('')}</section>`;
 }
 function earthTable(body){
  const radius=body.rows.find(row=>row.id==='radius_km')?.world||6371;
  const rows=body.rows.filter(row=>EARTH_ROWS[row.id]).map(row=>{const[label,digits,kind]=EARTH_ROWS[row.id];
   const figure=value=>kind?Units.format(kind,value,{digits:kind==='precipitation-mm'&&Units.current()==='imperial'?1:digits}):formatNumber(value,digits);
   const world=row.world===null||row.world===undefined?'—':figure(row.world);
   return `<tr data-earth-row="${escape(row.id)}"><th scope="row">${escape(t(label))}</th><td>${escape(world)}</td><td>${escape(figure(row.earth))}</td><td>${escape(earthChange(row))}</td></tr>`;}).join('');
  return `${earthDiscs(radius)}<table class="sky-earth-table"><thead><tr><th scope="col">${escape(t('Figure'))}</th><th scope="col">${escape(t('This world'))}</th><th scope="col">${escape(t('Earth'))}</th><th scope="col">${escape(t('Change'))}</th></tr></thead><tbody>${rows}</tbody></table>`
   +(body.rotation==='retrograde'?`<p class="side-note">${escape(t('This world turns backwards: its sun rises in the west.'))}</p>`:'')
   +runawayNote(body.runaway_greenhouse)
   +`<p class="side-note">${escape(t('Earth’s figures: NASA’s Earth fact sheet and commonly cited means. This world’s are its settings and its saved climate.'))}</p>`;
 }
 /* The year's eclipses (GET …/observatory/eclipses), as the almanac names them. */
 const ECLIPSE_KINDS={solar_total:'Total eclipse of the sun',solar_annular:'Annular eclipse of the sun',solar_partial:'Partial eclipse of the sun',
  lunar_total:'Total eclipse of the moon',lunar_partial:'Partial eclipse of the moon'};
 const SOLSTICE_ECLIPSES={none:'Modeled eclipses only',north:'Northern summer solstice',south:'Southern summer solstice'};
 const SEASONS={spring:'Northern spring',summer:'Northern summer',autumn:'Northern autumn',winter:'Northern winter'};
 // A disc has no north: its year is the hub's, and a sun standing over the
 // hub brings no seasons at all.
 const DISC_SEASONS={spring:'Spring at the hub',summer:'Summer at the hub',autumn:'Autumn at the hub',winter:'Winter at the hub'};
 function create(context={}){
  const doc=context.document,request=context.fetch,state=context.state||{},win=context.window||doc?.defaultView;
  let host,initialized=false,version=0,worldId=null,revision=null,draft=null,data=null,timer=null,returnFocus=null,playing=false,playEpoch=0,draftEpoch=0,saveVersion=0,stageObserver=null,calendar=null,calendarWorld=null,settle=null,earth=null,earthWorld=null,eclipses=null,eclipseWorld=null,discNight='',flatKmInputs=false;
  let openHomeOnLoad=false,systemEditor=null,systemData=null,orreryEpoch=0,savedSetup=null;
  let study=null,studyVersion=0,orreryView=null,eclipseVersion=0,showMoons=false;
  const listeners=[];const node=id=>doc?.getElementById(id);
  function listen(el,type,fn){if(el?.addEventListener){el.addEventListener(type,fn);listeners.push([el,type,fn]);}}
  function status(text){const el=node('sky-status');if(el)el.textContent=text;}
  function control(key,label,value,type='number'){return `<label><span data-i18n="${escape(label)}">${escape(t(label))}</span><input type="${type}" data-sky-setting="${key}" value="${escape(value)}" ${type==='number'?'step="any"':''}></label>`;}
  function solsticeEclipseForm(){
   if(!data?.solstice_eclipse_available)return '';
   return `<fieldset>
    <legend data-i18n="Annual solar eclipse">${escape(t('Annual solar eclipse'))}</legend>
    <p class="side-note" data-i18n="A moon’s orbit slowly swivels. Eclipse seasons drift as its orbit turns, and a solar eclipse still needs a new moon.">${escape(t('A moon’s orbit slowly swivels. Eclipse seasons drift as its orbit turns, and a solar eclipse still needs a new moon.'))}</p>
    <div class="sky-solstice-options">${Object.entries(SOLSTICE_ECLIPSES).map(([key,label])=>`<label>
     <input type="radio" name="sky-solstice-eclipse" value="${key}" ${draft.solstice_eclipse===key?'checked':''}>
     <span data-i18n="${escape(label)}">${escape(t(label))}</span></label>`).join('')}</div>
    <p class="side-note" data-i18n="Choose a solstice to record a fictional solar eclipse every year. The simulated eclipses and shadow map keep using the modeled orbits.">${escape(t('Choose a solstice to record a fictional solar eclipse every year. The simulated eclipses and shadow map keep using the modeled orbits.'))}</p>
   </fieldset>`;
  }
  function form(){if(!draft)return;
   // control() says each label in the reader's language.
   const settings=[
    ['star_radius_solar','Star radius (Suns)'],['primary_radius_km','Dominant moon radius (km)'],['primary_node_deg','Dominant moon node (°)'],['primary_phase_deg','Dominant moon phase (°)'],
    ['magnetic_lat','Magnetic pole latitude'],['magnetic_lon','Magnetic pole longitude'],['activity','Aurora activity scenario'],['star_seed','Sky seed'],
    // An asteroid belt for the orrery (world/planetary_system.py); 0 is none.
    ['belt_inner_au','Asteroid belt from (AU)'],['belt_outer_au','Asteroid belt to (AU)']
   ];
   node('sky-setup').innerHTML=`<div class="sky-fields">${settings.filter(([k])=>!data?.flat_sheet||k==='star_seed').map(([k,l])=>control(k,l,draft[k])).join('')}</div>`+solsticeEclipseForm()+Object.keys(fields).filter(kind=>data?.flat_sheet?['moons','planets'].includes(kind):(kind!=='host_moons'||data?.host)).map(kind=>{const legend=(data?.flat_sheet&&kind==='moons')?'Moons':{moons:'Additional moons',host_moons:'Moons of the giant host',planets:'Companion planets',impacts:'Authored impact zones'}[kind];const moonSet=kind==='moons'&&!data?.flat_sheet;return `<fieldset${moonSet?' data-sky-fieldset="moons"':''}><legend data-i18n="${escape(legend)}">${escape(t(legend))}</legend>${(draft[kind]||[]).map((row,index)=>`<div class="sky-body-row sky-fields" data-sky-kind="${kind}" data-sky-index="${index}">${fields[kind].map(([k,l])=>`<label><span data-i18n="${escape(l)}">${escape(t(l))}</span><input data-sky-body="${k}" type="${k==='name'?'text':k==='colour'?'color':'number'}" ${k==='name'?'maxlength="80"':k==='colour'?'':'step="any"'} value="${escape(row[k]??(k==='colour'?'#c9a46b':''))}"></label>`).join('')}<button type="button" class="btn btn-ghost btn-sm" data-sky-remove="${kind}" data-index="${index}" data-i18n="Remove">${escape(t('Remove'))}</button></div>`).join('')}<button type="button" class="btn btn-ghost btn-sm" data-sky-add="${kind}" data-i18n="Add" ${(draft[kind]?.length||0)>=bodyLimits[kind]?'disabled':''}>${escape(t('Add'))}</button>${moonSet?'<div id="sky-moon-set" class="sky-moon-set" role="status" aria-live="polite"></div>':''}</fieldset>`;}).join('')+
    `<label><span data-i18n="Constellation names">${escape(t('Constellation names'))}</span><textarea id="sky-constellation-names" rows="3" maxlength="1000" data-i18n-attrs="placeholder" placeholder="${escape(t('One name per line'))}">${escape(draft.constellation_names.join('\n'))}</textarea></label>`;
  }
  /* The date in the world's own calendar: its moon's months when it has a
     moon (world/calendar.py), else the day of its year, with the northern
     season either way; on a disc the hub's season, or none under a sun
     standing over the hub. */
  function yearDays(){return Number(data?.year_days||calendar?.year?.days/(Number(calendar?.day?.per_turn)||1))||365;}
  /* The Sky window goes by turns of the world. Where one is too long to be a
     day, the calendar, and the date shared with the Weather year, count days
     of 24 hours: this many in a turn (world/calendar.py counted_calendar). */
  function perTurn(){const hours=Number(state.activeWorldData?.summary?.planet?.day_length_hours||data?.day_length_hours);return hours>48?hours/24:1;}
  function turnOf(day){const counted=perTurn();return counted===1?Math.round(Number(day)||0):Math.floor((Number(day)||0)/counted);}
  function dateText(turn){
   const counted=perTurn(),day=turn*counted;
   const synodic=Number(calendar?.month?.synodic_days),whole=Math.floor(day);
   const said=synodic>0
    ?t('Month {month}, day {day}',{month:Math.floor(day/synodic)+1,day:Math.floor(day-Math.floor(day/synodic)*synodic)+1})
    :t('Day {day} of {days}',{day:whole+1,days:Math.round(yearDays()*counted)});
   const year=yearDays()*counted;
   const season=(calendar?.seasons||[]).find(row=>((day-Number(row.starts_on_day))%year+year)%year<Number(row.length_days));
   const names=data?.disc?(data.disc.sun==='hub'?{}:DISC_SEASONS):SEASONS;
   return season&&names[season.id]?`${said} · ${t(names[season.id])}`:said;
  }
  /* Local solar time: midnight is 0 and noon is half the world's day. Under
     a sun that never moves only the stars turn, and the hours count that. */
  function hourText(hour){
   const day=Number(data?.day_length_hours)||24,step=data?.still_sun?0:day/96;
   if(Math.abs(hour-day/2)<step/2)return t('Noon');
   if(hour<step/2||hour>day-step/2)return t('Midnight');
   const minutes=Math.round(hour*60);
   return `${String(Math.floor(minutes/60)).padStart(2,'0')}:${String(minutes%60).padStart(2,'0')}`;
  }
  /* A disc world's picture is the disc laid flat round its hub
     (world/sky_observatory.py _disc_grid): a latitude and longitude of its
     hidden globe is a point on it, km right of and above the hub, and back. */
  function discPoint(lat,lon){const disc=data?.disc;if(!disc)return null;
   const rho=2*disc.globe_radius_km*Math.sin((90-lat)*Math.PI/360),turn=lon*Math.PI/180;
   return{x:rho*Math.sin(turn),y:-rho*Math.cos(turn)};}
  function discLatLon(x,y){const disc=data.disc,far=Math.hypot(x,y),rho=Math.min(far,disc.rim_km),k=far>1e-9?rho/far:0;
   const arc=2*Math.asin(Math.min(1,rho/(2*disc.globe_radius_km)));
   return{lat:90-arc*180/Math.PI,lon:Math.atan2(x*k,-y*k)*180/Math.PI};}
  function observerDegrees(){
   const first=Number(node('sky-lat').value)||0,second=Number(node('sky-lon').value)||0;
   const sheet=data?.flat_sheet;
   if(sheet&&flatKmInputs){
    return {lat:first/(sheet.height_km/2)*90,lon:(second+sheet.width_km/2)/sheet.width_km*360-180};
   }
   return {lat:first,lon:second};
  }
  function writeObserver(lat,lon,digits=3){
   const sheet=data?.flat_sheet;
   if(sheet&&flatKmInputs){
    const east=(Number(lon)+180)/360*sheet.width_km-sheet.width_km/2;
    const north=Number(lat)/90*(sheet.height_km/2);
    node('sky-lat').value=unsignedZero(north.toFixed(1));
    node('sky-lon').value=unsignedZero(east.toFixed(1));
    return;
   }
   node('sky-lat').value=unsignedZero(Number(lat).toFixed(digits));
   node('sky-lon').value=unsignedZero(Number(lon).toFixed(digits));
  }
  function adoptFlatInputs(){
   const sheet=data?.flat_sheet;if(!sheet){flatKmInputs=false;return;}
   if(flatKmInputs)return;
   const at=observerDegrees();
   flatKmInputs=true;
   node('sky-lat').min=String(-sheet.height_km/2);node('sky-lat').max=String(sheet.height_km/2);
   node('sky-lon').min=String(-sheet.width_km/2);node('sky-lon').max=String(sheet.width_km/2);
   writeObserver(at.lat,at.lon);
  }
  function observerText(){
   const {lat,lon}=observerDegrees();
   // On a disc: how far from the hub and on what bearing, as its map says it.
   if(data?.flat_sheet){
    return globalThis.AtlasMapGeometry?.sheetMiddleText?.({lat,lon},data.flat_sheet)
     || `${deviceNumber(Math.round(lon/360*data.flat_sheet.width_km))} km E · ${deviceNumber(Math.round(lat/180*data.flat_sheet.height_km))} km N`;
   }
   const at=discPoint(lat,lon);
   if(at)return t('{distance} km from the hub, bearing {bearing}°',{distance:deviceNumber(Math.round(Math.hypot(at.x,at.y))),bearing:Math.round((Math.atan2(at.x,at.y)*180/Math.PI+360)%360)});
   // Written as the planet card writes its coordinates (globe.js).
   return `${decimalText(Math.abs(lat).toFixed(1))}°${lat<0?'S':'N'} ${decimalText(Math.abs(lon).toFixed(1))}°${lon<0?'W':'E'}`;
  }
  /* What the sun does on a disc, said plainly beside its picture. */
  function discSays(){const disc=data?.disc;if(!disc)return'';
   return disc.sun==='hub'
    ?t('The sun stands over the hub: it is always day on this disc. It stands overhead at the hub and lower toward the rim, {angle}° high at the rim.',{angle:disc.rim_altitude_deg})
    :t('The sun circles over the disc once a day: the lit side sweeps round the hub with the hours, and the seasons move it toward the hub and away.');}
  function readouts(){
   const day=Number(node('sky-day').value)||0,hour=Number(node('sky-hour').value)||0;
   const date=dateText(day),time=hourText(hour);
   node('sky-day-label').textContent=date;node('sky-day').setAttribute('aria-valuetext',date);
   node('sky-hour-label').textContent=time;node('sky-hour').setAttribute('aria-valuetext',time);
   const dayHours=Number(data?.day_length_hours)||24;
   node('sky-hour-caption').textContent=data?.still_sun?t('Turn of the stars · {hours} hours',{hours:Number(dayHours.toFixed(2))}):Math.abs(dayHours-24)<.01?t('Local solar time'):t('Local solar time · {hours}-hour day',{hours:Number(dayHours.toFixed(2))});
   node('sky-observer-readout').textContent=observerText();
   const marker=node('sky-marker'),{lat,lon}=observerDegrees();
   const at=discPoint(lat,lon),half=data?.disc?.half_km;
   if(at){marker.style.left=`${(at.x+half)/(2*half)*100}%`;marker.style.top=`${(half-at.y)/(2*half)*100}%`;return;}
   marker.style.left=`${(data?.flat_sheet ? lon+180 : ((lon+180)%360+360)%360)/3.6}%`;marker.style.top=`${(90-lat)/1.8}%`;
  }
  function key(){
   const layer=node('sky-layer').value;
   // Rings, planets and a second sun are keyed only where the world has them.
   const has={Rings:Boolean(data?.rings),Planet:Boolean(data?.planets?.length),'Second sun':Boolean(data?.second_suns?.length)};
   node('sky-legend').innerHTML=(KEYS[layer]||[]).filter(([, ,label])=>(!data?.flat_sheet||label!=='Moon')&&has[label]!==false).map(([kind,colour,label])=>`<span class="sky-key-item"><i class="sky-key-${kind}" aria-hidden="true"${colour?` style="--sky-key:${colour}"`:''}></i>${escape(t(label))}</span>`).join('');
   const stars=layer==='stars';
   const edit=node('sky-edit-constellations');if(edit)edit.hidden=!stars;
   node('sky-observer-hint').textContent=t(stars?'The sky as the observer sees it. Choose where they stand on any other layer.':'Click the map to move the observer.');
  }
  function translate(){if(!host)return;
   for(const[selector,label]of [['#sky-title','Sky & planet'],['#sky-edit-system','Edit star system'],['#sky-open-neighbours','Stellar neighbourhood'],['#sky-neighbour-label','Label nearby stars'],['#sky-edit-constellations','Edit constellations'],['#sky-body-maps','Maps of moons and planets'],['#sky-eyebrow','Weather'],['#sky-save','Save sky setup'],['#sky-refresh','Try again'],['#sky-export','Export'],
    ['#sky-setup-section > summary','Sky setup'],['#sky-assumptions > summary','Model assumptions'],['#sky-position > summary','Exact position'],['#sky-earth > summary','Compared with Earth'],['#sky-orrery > summary','Orrery'],['#sky-eclipses-title','This year’s eclipses'],
    ['#sky-layer-caption','Layer'],['#sky-day-caption','Date'],['#sky-observer-caption','Observer'],
    ['#sky-lat-caption',data?.flat_sheet?'North (km)':'Latitude'],['#sky-lon-caption',data?.flat_sheet?'East (km)':'Longitude'],
    ['#sky-assumptions .side-note','Local solar time: midnight is 0; noon is half the day length.']])host.querySelector(selector).textContent=t(label);
   host.setAttribute('aria-label',t('Sky & planet'));
   node('sky-export').title=t('Export the chosen sky catalogue or sheet as a file.');node('sky-export').setAttribute('aria-label',t('Export sky catalogue'));
   host.querySelector('.sky-close').setAttribute('aria-label',t('Close sky & planet'));
   node('sky-map').alt=t('Planetary sky map');node('sky-stars').setAttribute('aria-label',t('Local night sky'));
   node('sky-play').textContent=t(playing?'Pause':'Play');
   for(const option of node('sky-layer').options)option.textContent=t(LAYERS.find(([k])=>k===option.value)[1]);
   for(const option of node('sky-export-what')?.options||[])option.textContent=t(EXPORTS.find(([k])=>k===option.value)[1]);
   key();readouts();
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
   // The dome takes the sky's colour from the sun's height, as Stellarium's
   // atmosphere does: night, the three twilights, day, paler at the horizon.
   const sunAlt=data.flat_sheet ? Math.max(-90,...data.flat_sheet.suns.filter(s=>s.visible).map(s=>s.altitude_deg))
    : Number(data.local_sun_altitude_deg??-90);
   const [zenithInk,horizonInk]=domeColours(sunAlt);
   const dome=ctx.createRadialGradient?.(cx,cy,0,cx,cy,r);
   if(dome){dome.addColorStop(0,zenithInk);dome.addColorStop(1,horizonInk);ctx.fillStyle=dome;}else ctx.fillStyle=zenithInk;
   ctx.beginPath();ctx.arc(cx,cy,r,0,2*Math.PI);ctx.fill();
   const starLight=sunAlt>0?.35:sunAlt>-6?.7:1;
   const stars=new Map(data.stars.map(star=>[star.id,star]));ctx.strokeStyle='#548694';ctx.lineWidth=.6;
   // An author's figure and star keep the colour they gave it (sky-constellation-editor.js).
   for(const figure of data.constellations){ctx.strokeStyle=figure.colour||'#548694';ctx.beginPath();for(const[a,b]of figure.edges){if(!stars.has(a)||!stars.has(b))continue;ctx.moveTo(...point(stars.get(a)));ctx.lineTo(...point(stars.get(b)));}ctx.stroke();}
   ctx.globalAlpha=starLight;
   for(const star of stars.values()){ctx.fillStyle=star.colour||'#e3eafa';ctx.beginPath();ctx.arc(...point(star),Math.max(.5,2.9-star.magnitude*.32),0,2*Math.PI);ctx.fill();}
   ctx.globalAlpha=1;
   ctx.font=`${font}px sans-serif`;
   // The compass letters are placed first, so no figure's name covers one.
   const occupied=[[cx,cy-r-5],[cx,cy+r+font],[cx+r+font,cy+font/3],[cx-r-font,cy+font/3]].map(([x,y])=>({x:x-font,y:y-font,w:font*2,h:font+4}));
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
   /* A moon's giant host: a disc as wide as it looks, lit to its phase, fixed
      where it hangs (world/sky_observatory.py _host_body), its lit side
      turned toward the sun: a short step from the host along the great
      circle to the sun, drawn on the chart, gives that bearing. */
   const giant=data.host;
   if(giant&&giant.geometry_available!==false&&giant.altitude_deg>=0){
    const altitude=giant.altitude_deg*Math.PI/180;
    const[x,y]=point({altitude,azimuth:giant.azimuth});
    const size=Math.max(6,Math.min(r*.3,giant.angular_diameter_deg/180*r)),lit=giant.illuminated_fraction;
    const local=(alt,az)=>[Math.cos(alt)*Math.sin(az),Math.cos(alt)*Math.cos(az),Math.sin(alt)];
    const h=local(altitude,giant.azimuth),s=local(data.local_sun_altitude_deg*Math.PI/180,data.local_sun_azimuth||0);
    const along=s[0]*h[0]+s[1]*h[1]+s[2]*h[2],toward=s.map((v,i)=>v-along*h[i]);
    const length=Math.hypot(...toward);
    let turn=0;
    if(length>1e-6){
     const step=h.map((v,i)=>v+.02*toward[i]/length),norm=Math.hypot(...step);
     const[sx,sy]=point({altitude:Math.asin(step[2]/norm),azimuth:Math.atan2(step[0],step[1])});
     turn=Math.atan2(sy-y,sx-x);
    }
    ctx.save();ctx.translate(x,y);ctx.rotate(turn);
    ctx.fillStyle='#3a3226';ctx.beginPath();ctx.arc(0,0,size,0,2*Math.PI);ctx.fill();
    ctx.fillStyle='#e8c98f';ctx.beginPath();ctx.arc(0,0,size,-Math.PI/2,Math.PI/2);
    ctx.ellipse(0,0,size*Math.abs(1-2*lit),size,0,Math.PI/2,-Math.PI/2,lit<.5);ctx.fill();
    ctx.restore();
    label(t('Giant host'),x+size-7,y,'#e8c98f',Math.min(160,width*.4));
   }
   for(const moon of data.moons){if(moon.geometry_available===false||moon.altitude_deg<0)continue;
    const[x,y]=point({altitude:moon.altitude_deg*Math.PI/180,azimuth:moon.azimuth});
    ctx.fillStyle='#f0d9a1';ctx.beginPath();ctx.arc(x,y,4,0,2*Math.PI);ctx.fill();label(moon.name,x,y,'#f0d9a1',Math.min(160,width*.4));
   }
   /* The rings across the sky (world/planetary_system.py ring_arc): lanes
      from the inner edge to the outer, dark where the planet's shadow
      lies on them and dim when seen from their unlit face. */
   const rings=data.rings;
   if(rings){
    ctx.save();ctx.lineCap='round';ctx.lineWidth=Math.max(2,r*.018);
    for(const segment of rings.segments){
     ctx.globalAlpha=Math.max(.15,rings.opacity)*(segment.shadow?.3:rings.seen_lit?.85:.45);
     ctx.strokeStyle=rings.colour||'#d9c9a3';ctx.beginPath();
     segment.points.forEach(([altitude,azimuth],index)=>{const[x,y]=point({altitude,azimuth});if(index)ctx.lineTo(x,y);else ctx.moveTo(x,y);});
     ctx.stroke();
    }
    ctx.restore();
   }
   // The sibling planets where they stand tonight, in their own colours.
   for(const planet of data.planets||[]){if(planet.warning||!(planet.altitude_deg>=0))continue;
    const[x,y]=point({altitude:planet.altitude_deg*Math.PI/180,azimuth:planet.azimuth});
    const size=Math.max(2,Math.min(5,3.4-Number(planet.apparent_magnitude)*.35));
    ctx.fillStyle=planet.colour||'#c9a46b';ctx.beginPath();ctx.arc(x,y,size,0,2*Math.PI);ctx.fill();
    label(planet.name,x,y,planet.colour||'#c9a46b',Math.min(140,width*.35));
   }
   // A second sun: a glowing disc for a close pair, a brilliant point for a far companion.
   for(const sun of data.second_suns||[]){if(!(sun.altitude_deg>=0))continue;
    const[x,y]=point({altitude:sun.altitude_deg*Math.PI/180,azimuth:sun.azimuth});
    const size=data.star_system==='circumbinary'?Math.max(4,Math.min(r*.06,sun.angular_diameter_deg/180*r*6)):3;
    const glow=ctx.createRadialGradient?.(x,y,0,x,y,size*3);
    if(glow){glow.addColorStop(0,'rgba(255,240,200,.9)');glow.addColorStop(1,'rgba(255,240,200,0)');ctx.fillStyle=glow;ctx.beginPath();ctx.arc(x,y,size*3,0,2*Math.PI);ctx.fill();}
    ctx.fillStyle='#fff3d0';ctx.beginPath();ctx.arc(x,y,size,0,2*Math.PI);ctx.fill();
    label(t('Second sun'),x+size,y,'#ffe7a1',Math.min(140,width*.35));
   }
   for(const star of stars.values())if(star.nearby){
    const [x,y]=point(star);
    ctx.beginPath();ctx.arc(x,y,5,0,Math.PI*2);ctx.strokeStyle='#83e7c5';ctx.lineWidth=1;ctx.stroke();
    label(star.name,x,y,'#83e7c5',Math.min(142,width*.32));
   }
   for(const figure of data.constellations){const anchor=stars.get(figure.edges[0]?.[0]);if(anchor)label(figure.name,...point(anchor),'#94b3c6',Math.min(120,width*.3));}
   // The brightest stars by their own names (world/sky_observatory.py STAR_MEANINGS), where room is left.
   for(const star of stars.values()){if(star.name&&!star.nearby)label(star.name,...point(star),'#c9d6ea',Math.min(110,width*.28));}
   ctx.fillStyle='#d4dce8';ctx.textAlign='center';ctx.fillText('N',cx,cy-r-5);ctx.fillText('S',cx,cy+r+font);ctx.fillText('E',cx+r+font,cy+font/3);ctx.fillText('W',cx-r-font,cy+font/3);
   if(sunAlt>-6){ctx.fillStyle='#ffe7a1';ctx.fillText(t('Daytime sky — stars shown for orientation'),cx,height-3,width-12);}
  }
  function metrics(rows) {
   return `<dl class="sky-metrics">${rows.map(([name,value])=>`<div><dt>${escape(t(name))}</dt><dd>${escape(value)}</dd></div>`).join('')}</dl>`;
  }
  /* Draw the observatory's moment over the saved ground of the open map.
     It uses the same solar clock and that map's own town lights. */
  function mapNight(){
   const maps=win?.AtlasContinentMaps?.instance||globalThis.AtlasContinentMaps?.instance;
   const open=maps?.isOpen?.()?maps.current?.():null;
   const wanted=open&&Number.isFinite(data?.prime_hour)&&node('sky-layer').value==='daylight'&&host?.open;
   if(!wanted){if(discNight){maps?.setToolLayer?.('daylight',null);discNight='';}return;}
   const subject=open.region?{region:open.region,level:open.level||'standard'}:{number:open.number};
   const query=new URLSearchParams({...subject,kind:'night',season:open.season||'midsummer',
    day:String(data.prime_day),prime_hour:String(data.prime_hour)});
   const url=`/api/worlds/${encodeURIComponent(state.activeWorldId)}/${open.region?'region':'continent'}-weather?${query}`;
   if(url===discNight)return;discNight=url;
   const picture=new (win?.Image||globalThis.Image)();
   picture.onload=()=>{if(discNight!==url)return;const canvas=doc.createElement('canvas');canvas.width=picture.naturalWidth;canvas.height=picture.naturalHeight;
    canvas.getContext('2d')?.drawImage(picture,0,0);maps.setToolLayer?.('daylight',{framePicture:{canvas,rect:{fx:0,fy:0,fw:1,fh:1},opacity:1}});};
   picture.onerror=()=>{if(discNight===url)discNight='';};
   picture.src=url;
  }
  function render() {
   if(!data)return;
   mapNight();key();
   const fate=data.home_fate, home=node('sky-home-recovery');
   if(home){
    home.hidden=!fate;
    if(fate){
     const slider=node('sky-home-epoch'),label=t('Home after the fall: {name}',{name:fate.name});
     node('sky-home-label').textContent=label;
     slider.hidden=fate.kind!=='recovering';
     slider.setAttribute('aria-label',label);
     slider.value=String(fate.epochs.indexOf(fate.epoch));
     slider.setAttribute('aria-valuetext',t(fate.i18n.epoch_name.key));
     node('sky-home-line').textContent=t(fate.i18n.chronicle_line.key,fate.i18n.chronicle_line.values);
     const query=new URLSearchParams({view:'natural_colour',epoch:fate.epoch});
     if(fate.ring)query.set('ring',fate.ring);
     if(fate.globe)query.set('globe','1');
     const base='/api/worlds/'+encodeURIComponent(fate.world_id);
     const url=fate.region ? base+'/card-picture?size=720&v='+encodeURIComponent(fate.epoch)
                           : base+'/dynamic-map?'+query;
     const picture=node('sky-home-picture');
     if(picture.getAttribute('src')!==url)picture.src=url;
    }
   }
   const stars=node('sky-layer').value==='stars';node('sky-stage').classList.toggle('is-sky-chart',stars);node('sky-map').hidden=stars;node('sky-stars').hidden=!stars;
   // A disc's picture is the disc, square; its hidden globe's degrees are not offered.
   node('sky-stage').classList.toggle('is-disc',Boolean(data.disc));node('sky-position').hidden=Boolean(data.disc);
   node('sky-disc-note').hidden=!data.disc;node('sky-disc-note').textContent=discSays();
   node('sky-stage').style.setProperty('--sky-map-ratio',data.flat_sheet&&!stars ? String(data.flat_sheet.width_km/data.flat_sheet.height_km) : '2');
   node('sky-earth').hidden=Boolean(data.flat_sheet);
   node('sky-orrery').hidden=Boolean(data.flat_sheet||data.disc);
   node('sky-open-neighbours').hidden=node('sky-orrery').hidden;
   node('sky-neighbour-toggle').hidden=!stars||node('sky-orrery').hidden;
   if(stars)drawStars();else node('sky-map').src=data.image;
   node('sky-hour').max=String(data.day_length_hours);node('sky-hour').step=String(data.day_length_hours/96);node('sky-day').max=String(Math.max(0,Math.ceil(data.year_days)-1));
   // A year of one day (a planet locked to its star) has no other date.
   const oneDay=Math.ceil(data.year_days)<=1;node('sky-day').closest('.sky-slider').hidden=oneDay;node('sky-play').hidden=oneDay;
   host.querySelector('#sky-assumptions .side-note').hidden=Boolean(data.still_sun);
   readouts();
   const report=node('sky-report');
   const expanded=new Set([...report.querySelectorAll('details[open]')].map(el=>el.dataset.skyReading));
   const focus=doc.activeElement.closest?.('#sky-report details')?.dataset.skyReading;
   // A moon, a planet or the giant host can be mapped (web/body-maps.js).
   const mapButton=mapId=>mapId?`<button type="button" class="btn btn-ghost btn-sm" data-tip="Open the surface map of this celestial body." data-body-map="${escape(mapId)}">${escape(t('Map this body'))}</button>`:'';
   const reading=(id,name,summary,rows,mapId)=>`<article class="sky-body-reading"><div class="sky-body-summary"><strong>${escape(name)}</strong><span>${escape(summary)}</span>${mapButton(mapId)}</div><details data-sky-reading="${id}" ${expanded.has(id)?'open':''}><summary>${escape(t('Details'))}</summary>${metrics(rows)}</details></article>`;
   // The dominant moon of the world's settings is the body map's "moon";
   // the Sky setup's own moons follow it, counted from one.
   const moonMapId=index=>data.flat_sheet?null:data.moons[0]?.name==='Dominant moon'?(index?`moon-${index}`:'moon'):`moon-${index+1}`;
   const giant=data.host,seasons=giant?.eclipses;
   const hostReading=!giant?'':giant.geometry_available===false?`<article class="sky-body-reading"><strong>${escape(t('Giant host'))}</strong><p>${escape(giant.note)}</p></article>`:
    reading('host',t('Giant host'),giant.visible?`${Math.round(giant.illuminated_fraction*100)}% ${t('illuminated')} · ${t('fixed in the sky')}`:t('Never rises here, on the far side'),[['Altitude',`${giant.altitude_deg}°`],['Angular diameter',`${giant.angular_diameter_deg}°`],['Phases repeat',t('Once a local day')],['Solar eclipse',giant.local_solar_eclipse],
     ['Eclipses',seasons.every_orbit?t('Every orbit, all year'):t('Around each equinox, {days} days',{days:seasons.season_length_local_days})],['Longest eclipse',`${seasons.longest_hours} h`]],'host')+`<p class="side-note" data-sky-host-notes>${giant.notes.map(escape).join(' ')}</p>`;
   // The impact history's numbers (world/impact_history.py); a ring
   // without a centre on the map lies under the sea.
   const craters=data.impact_history;
   const largest=craters?.largest;
   const craterDetails=largest ? [
     ['Largest crater’s remaining bowl depth',Math.round(largest.remaining_depth_m)+' m'],
     ['Largest crater’s bright ejecta contrast',t('{percent}% of the fresh contrast',{percent:Math.round(100*largest.exposed_ejecta_contrast)})],
   ] : [];
   const showers=(data.meteor_streams||[]).map(stream=>reading('stream-'+stream.id,
     t('Meteor stream {number}',{number:stream.id}),
     t('Peak on day {day} at solar longitude {angle}°',{day:stream.peak_day,angle:stream.peak_solar_longitude_deg}),
     [['Relative activity',Math.round(100*stream.relative_activity)+'%'],
      ['Radiant altitude',stream.radiant_altitude_deg+'°'],
      ['Stream model',t('Seeded encounter. A dark sky and a radiant above the horizon favour viewing.')]])).join('');
   const history=!craters?'':reading('impacts',t('Impact history'),t('{count} craters from {size} km, {sea} under the sea',{count:craters.total,size:craters.counted_from_km,sea:craters.under_sea}),
    [['Fresh crater',craters.states.fresh],['Worn crater',craters.states.worn],['Eroded crater',craters.states.eroded],...craterDetails]);
   // The pole star of the simulated year: the axis's wobble walks the pole
   // through the stars (world/sky_observatory.py celestial_pole).
   const pole=data.celestial_pole;
   const poleStar=row=>row?t('{name}, {distance}° from the pole',{name:row.name||t('Star {id}',{id:row.id}),distance:row.pole_distance_deg}):t('No bright star near the pole');
   const poleReading=!pole?'':reading('pole',t('Pole star'),poleStar(pole.north_star),[['South pole star',poleStar(pole.south_star)],
    ...(pole.period_years>0?[['Axis wobble',t('{degrees}° round its cone, once every {years} years',{degrees:Math.round(pole.precession_deg),years:deviceNumber(Math.round(pole.period_years))})],
     ['Next pole star',pole.next_north_star?t('In {years} years: {name}',{years:deviceNumber(pole.next_north_star.years_from_now),name:pole.next_north_star.name||t('Star {id}',{id:pole.next_north_star.id})}):t('None in a whole wobble')]]:[])]);
   const second=data.flat_sheet?.suns[1];
   const twin=second?metrics([['Second sun',`${second.altitude_deg}°`]]):'';
   // The second star of a pair or a far companion (world/planetary_system.py).
   const other=data.second_suns?.[0];
   const binary=other?reading('second-sun',t('Second sun'),other.altitude_deg>=0?t('{altitude}° up',{altitude:other.altitude_deg}):t('Below the horizon'),
    [['Apparent magnitude',other.apparent_magnitude],['Share of the light',`${decimalText(unsignedZero((other.share_of_light*100).toFixed(1)))}%`],['Angular diameter',`${other.angular_diameter_deg}°`]]):'';
   report.innerHTML=metrics([['Daylight',data.still_sun?t(data.local_daylight_hours>0?'Sun never sets':'Sun never rises'):`${decimalText(Number(data.local_daylight_hours).toFixed(1))} h`],['Sun altitude',`${data.local_sun_altitude_deg}°`]])+twin+binary+poleReading+history+showers+hostReading+
    data.moons.map((moon,index)=>moon.geometry_available===false?`<article class="sky-body-reading"><strong>${escape(moon.name)}</strong><p>${escape(moon.note)}</p></article>`:
     reading(`moon-${index}`,t(moon.name),`${Math.round(moon.illuminated_fraction*100)}% ${t('illuminated')}`,[['Altitude',`${moon.altitude_deg}°`],['Angular diameter',`${moon.angular_diameter_deg}°`],['Orbital period',`${moon.period_local_days} ${t('local days')}`],['Apparent magnitude',moon.apparent_magnitude],['Solar eclipse',moon.local_solar_eclipse],['Lunar eclipse',moon.lunar_eclipse]],moonMapId(index))).join('')+
    data.planets.map((planet,index)=>planet.warning?`<article class="sky-body-reading"><strong>${escape(planet.name)}</strong><p>${escape(planet.warning)}</p></article>`:
     reading(`planet-${index}`,planet.name,`${t('Apparent magnitude')}: ${planet.apparent_magnitude}`,[['Distance',`${planet.distance_au} AU`],
      ...(planet.altitude_deg!==undefined?[['Altitude',`${planet.altitude_deg}°`]]:[])],data.flat_sheet?null:`planet-${index+1}`)).join('');
   if(focus)report.querySelector(`[data-sky-reading="${focus}"] > summary`)?.focus({preventScroll:true});
   if(data.flat_sheet&&!data.flat_sheet.inside)report.textContent=t('Outside the world');
   node('sky-warnings').textContent=data.screen.warnings.join(' · ');
   renderMoonSet();
   // The server's English limits (world/sky_observatory.py), a sentence at a time.
   node('sky-limits').textContent=String(data.limits||'').split(/(?<=\.)\s+(?=[A-Z])/).map(sentence=>t(sentence)).join(' ');
   node('sky-moon-study').hidden=Boolean(data.flat_sheet||data.disc||(!data.host&&!data.moons.length));
   // A flat world has no moon of its own: it maps the Sky setup's moons and planets, if any.
   node('sky-body-maps').hidden=data.flat_sheet?!((data.setup?.moons||[]).length||(data.setup?.planets||[]).length)
    :!data.host&&!(data.moons||[]).length&&!(data.planets||[]).length;
   if(study&&study.revision!==data.revision)resetStudy();
   renderStudy();
  }
  function resetStudy(){
   study=null;studyVersion++;node('sky-study-run').disabled=false;
   node('sky-study-status').textContent='';node('sky-study-results').textContent='';
  }
  /* Under the Sky setup's moons: whether the saved set keeps its orbits
     (the N-body run and the Roche, Hill and spacing checks of
     world/sky_observatory.py screen), the tide the moons raise together and
     whether together they steady the tilt (moon_set). */
  function moonSetMarkup(){
   const screen=data?.screen,set=data?.moon_set;
   if(!screen||!set)return '';
   const figure=(value,digits=1)=>deviceNumber(Number(value),{maximumFractionDigits:digits});
   const n=screen.n_body||{},count=(data.moons||[]).length;
   const lines=[];
   if(!count)lines.push(`<p>${escape(t('No moons to check.'))}</p>`);
   else{
    const values={orbits:figure(n.outer_orbits,0),days:figure(n.simulated_days,0)};
    let verdict,tone='ok';
    if(!n.stable){tone='warn';verdict=t('Not stable: the set comes apart within {days} Earth days of an N-body run.',{days:figure(Math.max(n.simulated_days,.1),1)});}
    else if(!n.complete)verdict=t('No moon came apart before the step limit, {orbits} orbits of the outermost moon. Run the Moon orbital study for a longer check.',values);
    else if((screen.screening_warnings||[]).length){tone='caution';verdict=t('Plausibly stable: every moon kept its orbit for {orbits} orbits of the outermost ({days} Earth days) in an N-body run, but these rules of thumb warn:',values);}
    else verdict=t('Plausibly stable: every moon kept its orbit for {orbits} orbits of the outermost ({days} Earth days) in an N-body run, and the Roche, Hill and spacing checks pass.',values);
    lines.push(`<p class="sky-moon-verdict" data-tone="${tone}"><strong>${escape(verdict)}</strong></p>`);
    if(!n.stable&&(n.findings||[]).length)lines.push(`<ul>${n.findings.map(event=>`<li>${escape(studyFinding(event))}</li>`).join('')}</ul>`);
    if(n.stable&&n.complete&&(screen.screening_warnings||[]).length)lines.push(`<ul>${screen.screening_warnings.map((warning,index)=>`<li>${escape(globalThis.AtlasInterfaceLanguage?.say(screen.screening_messages?.[index],warning)??warning)}</li>`).join('')}</ul>`);
    if(set.added&&set.tides_enabled)lines.push(`<p>${escape(t('Together the moons raise a {total} m equilibrium tide, {main} m of it from the dominant moon. Shelves and bays amplify the sum; rebuild the world to carry a changed set to its coasts.',{total:figure(set.total_range_m,2),main:figure(set.main_range_m,2)}))}</p>`);
    if(set.tilt)lines.push(`<p>${escape(t(set.tilt.steadied?'The moons give {share}% of the pull that turns the axis (Earth’s Moon gives {earth}%): enough to steady the tilt, as the Moon steadies Earth’s.':'The moons give {share}% of the pull that turns the axis (Earth’s Moon gives {earth}%): too little to steady the tilt, which could wander over millions of years as Mars’s does.',{share:figure(set.tilt.moons_share*100,0),earth:figure(set.tilt.earth_moon_share*100,0)}))}</p>`);
   }
   lines.push(`<p class="side-note">${escape(t('This checks the saved moons. Save the sky setup to check your changes.'))}</p>`);
   return lines.join('');
  }
  function renderMoonSet(){const el=node('sky-moon-set');if(el)el.innerHTML=moonSetMarkup();}
  function studyFinding(event){
   const [first,second]=event.names;
   const name=first==='This world'?t('This world'):first;
   if(event.kind==='roche')return t('{name} reaches the Roche or contact limit.',{name});
   if(event.kind==='escape')return t('{name} crosses the model’s escape boundary.',{name});
   if(event.kind==='collision')return t('{name} and {other} collide.',{name,other:second==='This world'?t('This world'):second});
   return t('{name} leaves its starting orbital range.',{name});
  }
  function renderStudy(){
   if(!study)return;
   const numbers=value=>deviceNumber(value,{maximumFractionDigits:8});
   const forcing=rows=>rows.map(row=>`<li>${escape(row.name)} · ${escape(row.tide_m===null?t('No separated-orbit estimate'):t('{tide} m tide range · {flux} W/m² reflected light',{tide:numbers(row.tide_m),flux:numbers(row.reflected_wm2)}))}</li>`).join('');
   const frame=(title,result,rows)=>{
    if(!result)return '';
    const n=result.n_body;
    const verdict=!n.stable?t('Disruption found'):n.complete?t('No disruption during the run'):t('No disruption before the step limit');
    const length=t('{orbits} outer orbits of {target} requested · {days} Earth days',{orbits:numbers(n.outer_orbits),target:numbers(n.target_outer_orbits),days:numbers(n.simulated_days)});
    const screen=t('Orbital screen: {count} warnings · Hill radius {radius} km',{count:result.screening_warnings.length,radius:numbers(result.hill_radius_km)});
    return `<section class="sky-body-reading"><h3>${escape(t(title))}</h3><p>${escape(screen)}</p>`
     +result.screening_warnings.map((warning,index)=>`<p class="side-note">${escape(globalThis.AtlasInterfaceLanguage?.say(result.screening_messages?.[index],warning)??warning)}</p>`).join('')
     +`<p><strong>${escape(verdict)}</strong> · ${escape(length)}</p><ul>${n.findings.map(event=>`<li>${escape(studyFinding(event))}</li>`).join('')}${forcing(rows)}</ul></section>`;
   };
   const climate=study.host?.saved_climate;
   const saved=climate?t('Host climate inputs: equatorial mean {near} W/m² facing the host and {far} W/m² on the far side · tidal heat {heat} W/m²',{
    near:numbers(climate.near_side_equator_wm2),far:numbers(climate.far_side_equator_wm2),heat:numbers(climate.tidal_heating_wm2)}):'';
   node('sky-study-results').innerHTML=frame('Moons orbiting this world',study.world,study.forcing)
    +frame('Moons orbiting the giant host',study.host,study.host?.forcing||[])
    +(saved?`<p>${escape(saved)}</p>`:'');
  }
  async function runStudy(){
   if(!data||!host?.open)return;
   const id=state.activeWorldId,stamp=data.revision,token=++studyVersion;
   const button=node('sky-study-run'),statusLine=node('sky-study-status');
   button.disabled=true;statusLine.textContent=t('Integrating saved orbits…');
   try{
    const response=await request(`/api/worlds/${encodeURIComponent(id)}/observatory?study=1`);
    const body=await response.json();
    if(token!==studyVersion||id!==state.activeWorldId||!host.open)return;
    if(!response.ok||stamp!==body.revision||stamp!==data?.revision)throw Error();
    study=body;renderStudy();statusLine.textContent=t('Orbital study complete.');
   }catch(_error){if(token===studyVersion&&host.open)statusLine.textContent=t('The orbital study could not be completed.');}
   finally{if(token===studyVersion)button.disabled=false;}
  }
  async function loadCalendar(id){
   if(calendarWorld===id)return;calendarWorld=id;calendar=null;
   try{const response=await request(`/api/worlds/${encodeURIComponent(id)}/calendar`);if(!response.ok)return;
    const body=await response.json();if(calendarWorld===id&&state.activeWorldId===id){calendar=body;if(host?.open)readouts();}
   }catch(_error){/* The date reads as a day of the year without it. */}
  }
  /* The world beside Earth, read once per world when its section opens. */
  async function loadEarth(){
   const id=state.activeWorldId,holder=node('sky-earth-body');if(!id||!holder)return;
   if(earthWorld===id&&earth){holder.innerHTML=earthTable(earth);return;}
   earthWorld=id;earth=null;holder.textContent=t('Loading…');
   try{const response=await request(`/api/worlds/${encodeURIComponent(id)}/planet-comparison`);const body=await response.json();
    if(earthWorld!==id||state.activeWorldId!==id)return;if(!response.ok)throw Error(body.error||t('Could not compare with Earth'));
    earth=body;holder.innerHTML=earthTable(body);
   }catch(error){if(earthWorld===id){earthWorld=null;holder.textContent=error.message;}}
  }
  /* The orrery: the sibling planets, the belt and the stars from above,
     with a time scrubber, and their paths through this sky
     (world/planetary_system.py orrery, drawn by web/sky-orrery.js). */
  async function loadOrrery(){
   const id=state.activeWorldId,holder=node('sky-orrery-body');if(!id||!holder)return;
   const Orrery=globalThis.AtlasSkyOrrery;if(!Orrery){holder.textContent=t('The orrery could not load.');return;}
   const epoch=++orreryEpoch;
   systemData=null;node('sky-edit-system').hidden=true;
   orreryView?.stop();orreryView=null;holder.textContent=t('Loading…');
   try{const response=await request(`/api/worlds/${encodeURIComponent(id)}/observatory/orrery`);const body=await response.json();
    if(epoch!==orreryEpoch||!host.open||state.activeWorldId!==id||!node('sky-orrery').open)return;if(!response.ok)throw Error(body.error||t('The orrery could not load.'));
    systemData=body;node('sky-edit-system').hidden=!body.editor;
    orreryView=Orrery.render(holder,body,{window:win,dateText,download:params=>downloadOrrery(id,params)});
    if(openHomeOnLoad){openHomeOnLoad=false;editSystem();}
   }catch(error){if(epoch===orreryEpoch)holder.textContent=error.message;}
  }
  function stopSystem(){
   orreryEpoch++;openHomeOnLoad=false;
   orreryView?.stop();orreryView=null;
   systemEditor?.close();systemEditor=null;
   skyMode('is-editing-system', false);
  }
  async function openNeighbours(){
   if(!worldId||systemEditor||worldId!==state.activeWorldId)return;
   pause();node('sky-orrery').open=false;
   const id=worldId,epoch=++orreryEpoch,button=node('sky-open-neighbours');
   const current=()=>host.open&&id===state.activeWorldId&&epoch===orreryEpoch;
   async function send(fields){
    const response=await request('/api/worlds/'+encodeURIComponent(id)+'/observatory/neighbourhood',fields?
      {method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify(fields)}:{});
    const result=await response.json();
    if(!response.ok)throw Error(t(result.error||'Could not load sky'));
    return result;
   }
   button.disabled=true;status(t('Loading…'));
   try{
    const model=await send();
    if(!current())return;
    status('');
    skyMode('is-editing-system', true);
    systemEditor=globalThis.AtlasStellarNeighbourhood.open(node('sky-neighbourhood'),model,{
     confirm:context.requestConfirmation,save:send,
     back(keyName){
      if(!current())return;
      stopSystem();
      if(keyName==='sky'){
       node('sky-layer').value='stars';node('sky-neighbour-check').checked=true;key();
       node('sky-neighbour-check').focus();
      }else if(keyName==='home'){
       node('sky-orrery').open=true;openHomeOnLoad=true;
      }else button.focus();
      refresh();
     }
    });
   }catch(error){if(current()){stopSystem();status(error.message);}}
   finally{button.disabled=false;}
  }
  function editSystem(){
   if(!systemData||systemEditor||!draft||worldId!==state.activeWorldId)return;
   if(systemData.editor.revision!==revision){status(t('Sky inputs changed; reopen the explorer before saving'));return;}
   if(JSON.stringify(draft)!==JSON.stringify(savedSetup)||node('sky-save').disabled){
    status(t('Save your Sky setup changes before editing the system.'));return;
   }
   const id=worldId,epoch=++orreryEpoch;
   const current=()=>host.open&&id===state.activeWorldId&&epoch===orreryEpoch;
   async function send(path,method,fields){
    const response=await request('/api/worlds/'+encodeURIComponent(id)+'/'+path,{
      method,headers:{'Content-Type':'application/json'},body:JSON.stringify(fields)});
    const result=await response.json();
    if(!current())throw Error(t('The orrery could not load.'));
    if(!response.ok)throw Error(result.i18n?.error?t(result.i18n.error.key,result.i18n.error.values):t(result.error||'Could not save sky'));
    return result;
   }
   pause();orreryView?.stop();
   skyMode('is-editing-system', true);
   systemEditor=globalThis.AtlasOrreryEditor.open(node('sky-system-editor'),systemData,{
    confirm:context.requestConfirmation,
    back(){
     if(!current())return;
     stopSystem();refresh();loadOrrery().then(()=>node('sky-edit-system')?.focus());
    },
    async save(visual){
     const result=await send('observatory','PATCH',{revision,setup:{...savedSetup,...visual}});
     revision=result.revision;savedSetup=result.setup;draft=structuredClone(result.setup);
     form();eclipseVersion++;eclipseWorld=null;eclipses=null;
     return result.setup;
    },
    async rebuild(changes,labels){
     const apply=preview=>send('climate-apply','POST',{changes,preview,orrery_revision:revision});
     const plan=await apply(true);
     const notice=globalThis.AtlasInterfaceLanguage?.sayAll?.(plan.generator)??plan.generator;
     const moonLabels={name:'Moon name',distance_km:'Moon distance (km)',radius_km:'Radius (km)',
       mass_lunar:'Moon mass (lunar)',phase_deg:'Phase (°)',inclination_deg:'Inclination (°)'};
     const moonChanges=(from,to)=>Array.from({length:Math.max(from.length,to.length)},(_,i)=>{
      if(!from[i]||!to[i])return (from[i]?.name||'—')+' → '+(to[i]?.name||'—');
      const details=Object.entries(moonLabels).filter(([key])=>from[i][key]!==to[i][key])
       .map(([key,label])=>t(label)+' '+from[i][key]+' → '+to[i][key]);
      return details.length?[from[i].name,...details].join(', '):'';
     }).filter(Boolean).join('. ');
     const description=[
      ...Object.values(plan.changed).map(({field,from,to})=>field==='moons'
        ? t('Additional moons')+' '+moonChanges(from,to)+'.'
        : t(labels[field])+' '+from+' → '+to+'.'),
      t('The whole world is simulated again with this setting. Places keep their names where they are still there, your edits are kept, and the world as it is now stays in its history as a restore point.'),
      globalThis.AtlasInterfaceLanguage?.say?.(plan.estimate?.i18n?.text,plan.estimate?.text||''),
      notice?.title,notice?.detail
     ].filter(Boolean).join(' ');
     if(!await context.requestConfirmation({eyebrow:t('Climate'),title:t('Apply this change and rebuild the world?'),
       description,confirmLabel:t('Apply and rebuild')})||!current())return;
     await apply(false);
     const label=t('Home orbit, seasons and moons');
     close();
     context.startJob(id,{kind:'climate',startText:label,subtitle:t('Climate · whole rebuild'),
       doneText:t('{label}. A restore point is in this world’s history.',{label})});
    }
   });
  }
  async function downloadOrrery(id, {format, size, day}) {
   const lang=globalThis.__atlasInterfaceLanguage?.language?.()||'en';
   const params=new URLSearchParams({format,size,day,lang});
   const response=await request(`/api/worlds/${encodeURIComponent(id)}/observatory/orrery?${params}`);
   if(!response.ok){
    const problem=await response.json().catch(()=>({}));
    throw Error(globalThis.AtlasInterfaceLanguage?.say(problem.i18n?.error,problem.error)
     ||problem.error||t('The orrery could not be drawn.'));
   }
   const url=URL.createObjectURL(await response.blob());
   const link=doc.createElement('a');
   link.href=url;link.download=`${t('orrery')}.${format}`;link.click();
   win.setTimeout(()=>URL.revokeObjectURL(url),1000);
  }
  /* The year's eclipses beside the eclipse picture: each one's date and
     kind, and Show, which stands the observer where it is seen best at its
     greatest moment. Read once per world. */
  function renderEclipses(){
   const holder=node('sky-eclipses');if(!holder)return;
   const shown=node('sky-layer').value==='eclipse';holder.hidden=!shown;if(!shown)return;
   const authored=node('sky-authored-eclipse'),event=data?.authored_eclipse;
   authored.hidden=!event;
   authored.textContent=event?t('Authored solar eclipse every year: {solstice} · {date}',{
    solstice:t(SOLSTICE_ECLIPSES[event.hemisphere]),date:dateText(event.day)
   }):'';
   const list=node('sky-eclipse-list');
   if(!eclipses){list.textContent=t('Loading…');return;}
   if(!eclipses.events.length){
    list.textContent=t(event?'The model shows no eclipses this year.':'No eclipse of the sun or the moon this year.');
    return;
   }
   list.innerHTML=eclipses.events.map((row,index)=>`<li><span>${escape(dateText(row.day))}</span><strong>${escape(t(ECLIPSE_KINDS[row.kind]||row.kind))}</strong><button type="button" class="btn btn-ghost btn-sm" data-sky-eclipse="${index}">${escape(t('Show'))}</button></li>`).join('');
  }
  async function loadEclipses(){
   const id=state.activeWorldId;if(!id)return;
   if(eclipseWorld===id){renderEclipses();return;}
   const token=++eclipseVersion;
   eclipseWorld=id;eclipses=null;renderEclipses();
   try{const response=await request(`/api/worlds/${encodeURIComponent(id)}/observatory/eclipses`);const body=await response.json();
    if(token!==eclipseVersion||eclipseWorld!==id||state.activeWorldId!==id)return;if(!response.ok)throw Error(body.error||t('Could not find this year’s eclipses'));
    eclipses=body;renderEclipses();
   }catch(error){if(token===eclipseVersion&&eclipseWorld===id){eclipseWorld=null;const list=node('sky-eclipse-list');if(list)list.textContent=error.message;}}
  }
  function showEclipse(index){
   const row=eclipses?.events?.[index];if(!row)return;pause();
   node('sky-day').value=String(row.day);node('sky-hour').value=String(row.hour);
   writeObserver(row.at.lat,row.at.lon);
   readouts();refresh();
  }
  async function refresh(first=false){if(!initialized||!host?.open)return;const id=state.activeWorldId;if(!id)return;
   if(settle!==null){win?.clearTimeout(settle);settle=null;}
   const token=++version;worldId=id;status(t('Loading…'));node('sky-refresh').hidden=true;node('sky-export').disabled=true;node('sky-stage').setAttribute('aria-busy','true');
   const here=observerDegrees();
   const query=new URLSearchParams({day:node('sky-day')?.value||'0',hour:node('sky-hour')?.value||'0',lat:String(here.lat),lon:String(here.lon),layer:node('sky-layer')?.value||''});
   if(node('sky-neighbour-check').checked&&node('sky-layer').value==='stars')query.set('neighbours','1');
   try{const response=await request(`/api/worlds/${encodeURIComponent(id)}/observatory?${query}`);const body=await response.json();
    if(token!==version||state.activeWorldId!==id||!host.open)return;if(!response.ok)throw Error(body.error||t('Could not load sky'));
    data=body;if(first||!draft){revision=body.revision;savedSetup=body.setup;draft=structuredClone(body.setup);form();node('sky-save').disabled=false;}
    adoptFlatInputs();
    // On a disc the observer starts on it: halfway out, below the hub.
    const here=observerDegrees();
    const at=discPoint(here.lat,here.lon);
    if(first&&at&&Math.hypot(at.x,at.y)>body.disc.rim_km){const start=discLatLon(0,-body.disc.rim_km/2);writeObserver(start.lat,start.lon);return refresh();}node('sky-play').disabled=false;node('sky-export').disabled=false;render();renderEclipses();status('');
    // Create's moon settings open the sky at its added moons.
    if(showMoons){showMoons=false;const moons=host.querySelector('[data-sky-fieldset="moons"]');moons?.scrollIntoView?.({block:'start'});moons?.querySelector('[data-sky-add]')?.focus?.({preventScroll:true});}
    return true;
   }catch(error){if(token===version&&state.activeWorldId===id){data=null;node('sky-play').disabled=true;node('sky-map').hidden=true;node('sky-stars').hidden=true;node('sky-report').textContent='';status(error.message);node('sky-refresh').hidden=false;}}
   finally{if(token===version)node('sky-stage').setAttribute('aria-busy','false');}
  }
  /* A dragged slider asks once it rests, not for every pixel it passes. */
  async function moveHomeEpoch(){
   const fate=data?.home_fate, id=state.activeWorldId, slider=node('sky-home-epoch');
   if(!fate||slider.disabled)return;
   pause();slider.disabled=true;
   try{
    const response=await request('/api/worlds/'+encodeURIComponent(fate.world_id)+'/home-fate',{
     method:'POST',headers:{'Content-Type':'application/json'},
     body:JSON.stringify({action:'epoch',epoch:fate.epochs[Number(slider.value)],ring:fate.ring})});
    const body=await response.json();
    if(!response.ok)throw new Error(body.i18n?.error?t(body.i18n.error.key,body.i18n.error.values):body.error);
    if(id!==state.activeWorldId||!host.open)return;
    doc.dispatchEvent(new CustomEvent('cartovox:home-fate',{detail:{worldId:fate.world_id,record:body}}));
    state.historicalMapData=null;
    await refresh();
   }catch(error){render();status(error.message);}
   finally{slider.disabled=false;}
  }
  function refreshSoon(){readouts();if(settle!==null)win?.clearTimeout(settle);settle=win.setTimeout(()=>{settle=null;refresh();},140);}
  async function save(){pause();if(!draft||worldId!==state.activeWorldId)return;const epoch=draftEpoch,id=worldId,saveToken=++saveVersion;
   const button=node('sky-save');button.disabled=true;status(t('Saving…'));
   try{const response=await request(`/api/worlds/${encodeURIComponent(id)}/observatory`,{method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify({revision,setup:draft})});const body=await response.json();
    if (response.ok && saveToken === saveVersion && state.activeWorldId === id && data?.flat_sheet) {
      win?.AtlasFlatWorldMap?.instance?.skySaved?.(id, body.setup);
    }
    if(saveToken!==saveVersion||state.activeWorldId!==id||!host.open)return;if(!response.ok)throw Error(t(body.error||'Could not save sky'));
    revision=body.revision;savedSetup=body.setup;
    if(epoch===draftEpoch){draft=structuredClone(body.setup);form();}
    eclipseVersion++;eclipseWorld=null;eclipses=null;
    const ok=await refresh();
    if(ok&&node('sky-layer').value==='eclipse')loadEclipses();
    if(node('sky-orrery')?.open)loadOrrery();if(ok&&saveToken===saveVersion)status(t(epoch===draftEpoch?'Saved':'Unsaved form edits'));
   }catch(error){if(saveToken===saveVersion&&state.activeWorldId===id&&host.open)status(error.message);}finally{if(saveToken===saveVersion)button.disabled=false;}
  }
  function pause(){playing=false;playEpoch++;if(timer!==null){win?.clearTimeout(timer);timer=null;}const b=node('sky-play');if(b){b.textContent=t('Play');b.setAttribute('aria-pressed','false');}}
  async function playTick() {
   timer=null;const epoch=playEpoch;
   if(!playing||!initialized||!host?.open||doc.hidden){pause();return;}
   const dayHours=data?.day_length_hours||24,days=data?.year_days||365;
   const totalHours=Number(node('sky-hour').value)+dayHours/48;
   // Keep the selected date as it is; the clock carries into the next day
   // rather than moving the date's anchor into the local clock.
   node('sky-day').value=String((Number(node('sky-day').value)+Math.floor(totalHours/dayHours))%Math.ceil(days));
   node('sky-hour').value=String(totalHours%dayHours);
   const ok=await refresh();if(epoch!==playEpoch||!playing)return;
   if(ok)timer=win.setTimeout(playTick,500);else pause();
  }
  function togglePlay(){if(playing){pause();return;}if(!data)return;playing=true;node('sky-play').textContent=t('Pause');node('sky-play').setAttribute('aria-pressed','true');timer=win.setTimeout(playTick,500);}
  function close(){stopSystem();if(editor?.isOpen())editor.close();bodyMaps?.close();pause();if(discNight){(win?.AtlasContinentMaps?.instance||globalThis.AtlasContinentMaps?.instance)?.setToolLayer?.('daylight',null);discNight='';}version++;if(timer!==null){win?.clearTimeout(timer);timer=null;}if(settle!==null){win?.clearTimeout(settle);settle=null;}host?.close?.();returnFocus?.focus?.();}
  /* `layer` opens on one picture: World › Tools › Sky & planet opens on the
     daylight layer, as the Weather drawer's Sky & planet keeps the last. */
  function open(options={}){if(!initialized||!state.activeWorldId)return;
   const flat=Boolean(state.activeWorldData?.flat_world||state.activeWorldData?.summary?.planet?.sheet_km||doc.body?.classList?.contains('flat-world-open'));
   for(const option of node('sky-layer').options)option.hidden=option.disabled=flat&&!['daylight','stars'].includes(option.value);
   if(flat&&!['daylight','stars'].includes(options.layer||node('sky-layer').value))options={...options,layer:'daylight'};
   if(options.layer&&LAYERS.some(([k])=>k===options.layer)){node('sky-layer').value=options.layer;key();}
   // The Planet card's Compared with Earth opens on that section.
   const earthSection=node('sky-earth');if(earthSection){earthSection.open=!flat&&options.section==='earth';if(earthSection.open){loadEarth();win?.requestAnimationFrame?.(()=>earthSection.scrollIntoView?.({block:'nearest'}));}}
   // Create's moon settings open the Sky setup at its added moons.
   showMoons=!flat&&options.section==='moons';const setupSection=node('sky-setup-section');if(setupSection&&showMoons)setupSection.open=true;
  for(const key of ['sky-save','sky-play','sky-export'])node(key).disabled=true;returnFocus=doc.activeElement;host.showModal();
   node('sky-orrery').open=false;node('sky-orrery').hidden=true;
   node('sky-open-neighbours').hidden=true;node('sky-neighbour-toggle').hidden=true;node('sky-neighbour-check').checked=false;
   node('sky-home-recovery').hidden=true;
   node('sky-map').removeAttribute('src');node('sky-stars').getContext?.('2d')?.clearRect(0,0,720,400);
   // The year's length arrives with the first view; until then the slider
   // must not clamp a late day of a long year.
   node('sky-day').max='100000';node('sky-day').value=String(turnOf(context.getDay?.()??0));node('sky-hour').value='0';
   // A place's Night sky here stands the observer there.
   if(Number.isFinite(Number(options.lat))&&Number.isFinite(Number(options.lon)))writeObserver(Number(options.lat),Number(options.lon));
   if(node('sky-layer').value==='eclipse')loadEclipses();else renderEclipses();
   resetStudy();node('sky-moon-study').hidden=true;
   draft=null;data=null;flatKmInputs=false;node('sky-lat').min='-90';node('sky-lat').max='90';node('sky-lon').min='-180';node('sky-lon').max='180';node('sky-report').textContent='';node('sky-warnings').textContent='';node('sky-setup').textContent='';
   translate();loadCalendar(state.activeWorldId);refresh(true);
  }
  /* The observer stands where the map is clicked: the picture is the whole
     world, equirectangular, so a point on it is a latitude and longitude;
     on a disc world it is the disc, and a point on it is so far from the hub
     (never past the rim). */
  function placeObserver(event){
   if(node('sky-layer').value==='stars'||!data)return;
   const box=node('sky-map').getBoundingClientRect();if(!box.width||!box.height)return;
   const x=Math.max(0,Math.min(1,(event.clientX-box.left)/box.width)),y=Math.max(0,Math.min(1,(event.clientY-box.top)/box.height));
   if(data.disc){const half=data.disc.half_km,at=discLatLon((2*x-1)*half,(1-2*y)*half);
    writeObserver(at.lat,at.lon);pause();readouts();refresh();return;}
   writeObserver(90-y*180,x*360-180,1);
   pause();readouts();refresh();
  }
  /* A star chart: a hemisphere or both for print, or the sky now over the
     observer at the chosen day and hour, as a night sky. */
  async function exportChart(what){const id=worldId||state.activeWorldId;if(!id)return;
   await globalThis.AtlasHelpers?.warnUndrawableScripts?.(id,{},request,doc);
   const[kind,format]=what.split(':');
   if(kind==='poster'){
    pause();
    context.openStarPoster?.({day:Number(node('sky-day').value)||0,allowInset:!data?.flat_sheet&&!data?.disc});
    return;
   }
   const lang=globalThis.__atlasInterfaceLanguage?.language?.()||'en';
   const params=new URLSearchParams({kind,format,lang,style:kind==='tonight'?'night':'print'});
   // A handout carries the constellations' stories on its back (world/star_chart.py).
   if(kind==='handout')params.set('stories','1');
   if(kind==='tonight'){const here=observerDegrees();params.set('lat',String(here.lat));params.set('lon',String(here.lon));params.set('day',String(Number(node('sky-day')?.value)||0));params.set('hour',String(Number(node('sky-hour')?.value)||0));}
   status(t('Drawing the star chart…'));
   try{const response=await request(`/api/worlds/${encodeURIComponent(id)}/star-chart?${params}`);
    if(!response.ok){const body=await response.json().catch(()=>({}));throw new Error(body.error||t('The star chart could not be drawn'));}
    const blob=await response.blob(),url=URL.createObjectURL(blob),a=doc.createElement('a');
    a.href=url;a.download=`${kind==='tonight'?'tonights-sky':kind==='both'?'planisphere':kind==='handout'?'star-chart-handout':`${kind}ern-star-chart`}.${format}`;a.click();win.setTimeout(()=>URL.revokeObjectURL(url),1000);
    status(t('Star chart downloaded.'));
   }catch(error){status(error.message);}
  }
  /* The constellation editor (web/sky-constellation-editor.js) takes the
     window's body while it is open; closing it brings the sky back, redrawn
     with the author's stars. */
  let editor=null;
  function editConstellations(){
   const Editor=typeof module!=='undefined'&&module.exports?require('./sky-constellation-editor.js'):globalThis.AtlasSkyConstellationEditor;
   if(!Editor||!state.activeWorldId)return;pause();
   editor=editor||Editor.create({document:doc,window:win,fetch:request,worldId:()=>state.activeWorldId,
    onSaved:saved=>{revision=saved;},
    onClose:()=>{skyMode('is-editing-sky', false);refresh();node('sky-edit-constellations')?.focus();}});
   skyMode('is-editing-sky', true);
   editor.open(node('sky-constellations'));
  }
  /* The map of a moon or planet (web/body-maps.js) takes the window's body
     while it is open, as the constellation editor does. */
  let bodyMaps=null;
  function mapBody(id){
   const Maps=typeof module!=='undefined'&&module.exports?require('./body-maps.js'):globalThis.AtlasBodyMaps;
   if(!Maps||!state.activeWorldId)return;pause();
   bodyMaps=bodyMaps||Maps.create({document:doc,window:win,fetch:request,worldId:()=>state.activeWorldId,
    onClose:()=>{skyMode('is-mapping-body', false);node('sky-body-maps')?.focus();}});
   skyMode('is-mapping-body', true);
   bodyMaps.open(node('sky-body-map'),id||null);
  }
  function skyMode(name, on) {
   host?.querySelector('.sky-body')?.classList.toggle(name, on);
   host?.classList.toggle(name, on);
  }
  function init(){if(initialized)return controller;host=node('sky-observatory');if(!host)return controller;initialized=true;
   host.setAttribute('aria-labelledby','sky-title');
   host.innerHTML=`<div class="modal-head sky-head"><div><span class="eyebrow" id="sky-eyebrow">${escape(t('Weather'))}</span><h2 id="sky-title">${escape(t('Sky & planet'))}</h2></div>
    <button type="button" class="close-modal sky-close" data-panel-close aria-label="Close sky &amp; planet" data-i18n-attrs="aria-label">&times;</button></div>
    <div class="modal-body sky-body">
     <div class="sky-main">
      <section id="sky-home-recovery" hidden>
       <strong id="sky-home-label"></strong>
       <img id="sky-home-picture" width="220" alt="${escape(t('Home after the fall'))}" data-i18n-attrs="alt">
       <input id="sky-home-epoch" type="range" min="0" max="3" step="1" title="${escape(t('The map shows this epoch of the same climate.'))}" data-i18n-attrs="title">
       <p id="sky-home-line" class="side-note" aria-live="polite"></p>
      </section>
      <div class="sky-stage" id="sky-stage" aria-busy="false"><img id="sky-map" alt="${escape(t('Planetary sky map'))}"><canvas id="sky-stars" width="720" height="400" hidden aria-label="${escape(t('Local night sky'))}"></canvas><span id="sky-marker" class="sky-marker" aria-hidden="true"></span></div>
      <div id="sky-legend" class="sky-key"></div><p id="sky-disc-note" class="side-note" data-keep-note hidden></p>
      <span class="side-note" data-i18n="Preview time leaves the calendar unchanged.">${escape(t('Preview time leaves the calendar unchanged.'))}</span>
      <div class="sky-time">
       <div><button id="sky-time-reset" data-tip="${escape(t('Restore the starting time of the sky preview.'))}" type="button" class="btn btn-ghost btn-sm" data-i18n="Reset">${escape(t('Reset'))}</button>
       <button data-tip="Start or pause the passage of time in the sky preview." id="sky-play" type="button" class="btn btn-ghost btn-sm" aria-pressed="false">${escape(t('Play'))}</button></div>
       <div class="sky-slider"><label for="sky-day"><span id="sky-day-caption">${escape(t('Date'))}</span><output id="sky-day-label" for="sky-day"></output></label><input data-tip="See how the sky and daylight change on another day of the year." id="sky-day" type="range" min="0" max="364" step="1" value="0"></div>
       <div class="sky-slider"><label for="sky-hour"><span id="sky-hour-caption">${escape(t('Local solar time'))}</span><output id="sky-hour-label" for="sky-hour"></output></label><input data-tip="Set the local solar time for the sky above this place." id="sky-hour" type="range" min="0" max="24" step="0.25" value="0"></div>
      </div>
     </div>
     <div class="sky-side">
      <label class="sky-field"><span id="sky-layer-caption">${escape(t('Layer'))}</span><select data-tip="Choose which sky phenomenon to display on the map." id="sky-layer">${LAYERS.map(([k,l])=>`<option value="${k}">${escape(t(l))}</option>`).join('')}</select></label>
      <div class="sky-observer"><span class="sky-caption" id="sky-observer-caption">${escape(t('Observer'))}</span><strong id="sky-observer-readout"></strong><p id="sky-observer-hint" class="sky-hint"></p>
       <details id="sky-position"><summary>${escape(t('Exact position'))}</summary><div class="sky-fields"><label for="sky-lat"><span id="sky-lat-caption">${escape(t(data?.flat_sheet?'North (km)':'Latitude'))}</span><input id="sky-lat" type="number" step="0.001" min="-90" max="90" value="0"></label><label for="sky-lon"><span id="sky-lon-caption">${escape(t(data?.flat_sheet?'East (km)':'Longitude'))}</span><input id="sky-lon" type="number" step="0.001" min="-180" max="180" value="0"></label></div></details></div>
      <button id="sky-open-neighbours" class="btn btn-secondary btn-sm" type="button" data-tip="Explore and edit nearby star systems." hidden>${escape(t('Stellar neighbourhood'))}</button>
      <label id="sky-neighbour-toggle" data-tip="Label visible neighbours in the night sky." hidden><input type="checkbox" id="sky-neighbour-check"> <span id="sky-neighbour-label">${escape(t('Label nearby stars'))}</span></label>
      <button data-tip="Draw and name the constellations for this world’s sky." id="sky-edit-constellations" type="button" class="btn btn-secondary btn-sm" hidden>${escape(t('Edit constellations'))}</button>
      <div id="sky-report"></div><p id="sky-warnings" class="side-note"></p>
      <button data-tip="Browse surface maps for the moons and planets in this system." id="sky-body-maps" type="button" class="btn btn-secondary btn-sm">${escape(t('Maps of moons and planets'))}</button>
      <details id="sky-moon-study" hidden>
       <summary data-i18n="Moon orbital study">Moon orbital study</summary>
       <p data-i18n="Run a finite integration of the saved sky. It uses mutual gravity and a simplified stellar tide. The result covers only the reported time.">Run a finite integration of the saved sky. It uses mutual gravity and a simplified stellar tide. The result covers only the reported time.</p>
       <button id="sky-study-run" type="button" class="btn btn-secondary btn-sm" data-i18n="Run orbital study">Run orbital study</button>
       <p id="sky-study-status" class="side-note" role="status"></p><div id="sky-study-results"></div>
       <p data-i18n="Tide readings are equilibrium ranges and reflected light assumes full phase. For a host sibling they use the closest possible orbital spacing. Saved climate is unchanged.">Tide readings are equilibrium ranges and reflected light assumes full phase. For a host sibling they use the closest possible orbital spacing. Saved climate is unchanged.</p>
      </details>
      <section id="sky-eclipses" class="sky-eclipses" hidden><h3 id="sky-eclipses-title">${escape(t('This year’s eclipses'))}</h3><p id="sky-authored-eclipse" hidden></p><ol id="sky-eclipse-list"></ol></section>
      <details id="sky-earth"><summary>${escape(t('Compared with Earth'))}</summary><div id="sky-earth-body" class="sky-earth"></div></details>
      <details id="sky-orrery"><summary>${escape(t('Orrery'))}</summary><button id="sky-edit-system" type="button" class="btn btn-secondary btn-sm" data-tip="Edit the stars, planets and moons in the orrery." hidden>${escape(t('Edit star system'))}</button><div id="sky-orrery-body" class="sky-orrery"></div></details>
      <details id="sky-setup-section"><summary>${escape(t('Sky setup'))}</summary><div id="sky-setup"></div><button id="sky-save" type="button" class="btn btn-primary">${escape(t('Save sky setup'))}</button></details>
      <details id="sky-assumptions"><summary>${escape(t('Model assumptions'))}</summary><p class="side-note" data-i18n="Local solar time: midnight is 0; noon is half the day length.">${escape(t('Local solar time: midnight is 0; noon is half the day length.'))}</p><p id="sky-limits" class="side-note"></p></details>
     </div>
     <section id="sky-neighbourhood" hidden></section>
     <section id="sky-system-editor" aria-label="${escape(t('Edit star system'))}" hidden></section>
     <section id="sky-constellations" class="sky-constellations" aria-labelledby="sky-cons-title" hidden></section>
     <section id="sky-body-map" class="sky-body-map" aria-labelledby="sky-bm-title" hidden></section>
    </div>
    <div class="modal-foot sky-foot"><p id="sky-status" role="status" aria-live="polite" data-i18n-live></p><button id="sky-refresh" data-tip="Draw the sky again for the selected place and time." type="button" class="btn btn-ghost" hidden>${escape(t('Try again'))}</button><label class="sky-export-what"><span class="sr-only" data-i18n="What to export">${escape(t('What to export'))}</span><select data-tip="Choose the sky catalogue, chart or printable sheet to download." id="sky-export-what">${EXPORTS.map(([value,label])=>`<option value="${value}">${escape(t(label))}</option>`).join('')}</select></label><button id="sky-export" type="button" class="btn btn-secondary" title="${escape(t('Export the chosen sky catalogue or sheet as a file.'))}" aria-label="${escape(t('Export sky catalogue'))}">${escape(t('Export'))}</button></div>`;
   listen(host.querySelector('.sky-close'),'click',()=>systemEditor?systemEditor.requestClose():close());
   listen(node('sky-edit-system'),'click',editSystem);
   listen(node('sky-open-neighbours'),'click',openNeighbours);
   listen(node('sky-neighbour-check'),'change',()=>{pause();refresh();});
   listen(node('sky-edit-constellations'),'click',editConstellations);
   listen(node('sky-body-maps'),'click',()=>mapBody(null));
   listen(node('sky-report'),'click',event=>{const button=event.target.closest?.('[data-body-map]');if(button)mapBody(button.dataset.bodyMap);});
   // Escape while editing the sky closes the editor first, and asks before
   // it lets unsaved edits go.
   listen(host,'cancel',event=>{if(systemEditor){event.preventDefault();systemEditor.requestClose();}
    else if(editor?.isOpen()){event.preventDefault();editor.requestClose();}
    else if(bodyMaps?.isOpen()){event.preventDefault();bodyMaps.close();}});
   listen(host,'close',()=>{stopSystem();if(editor?.isOpen())editor.close();saveVersion++;pause();context.onClose?.();version++;if(timer!==null){win?.clearTimeout(timer);timer=null;}});
   listen(doc,'visibilitychange',()=>{if(doc.hidden)pause();});
   listen(node('sky-position'),'keydown',event=>{if(event.key==='Enter'&&event.target.matches('input')){event.preventDefault();pause();readouts();refresh();}});
   listen(node('sky-position'),'change',event=>{if(event.target.matches('input')){pause();readouts();refresh();}});
   for(const id of ['sky-day','sky-hour']){listen(node(id),'input',()=>{pause();refreshSoon();});listen(node(id),'change',()=>{pause();readouts();refresh();});}
   // One date with the Weather year and the Satellite look (shared-helpers.js shareWorldDate).
   const Helpers=globalThis.AtlasHelpers;
   listen(node('sky-day'),'input',()=>Helpers?.shareWorldDate?.(doc,state.activeWorldId,(Number(node('sky-day').value)||0)*perTurn(),'sky'));
   listen(doc,Helpers?.WORLD_DATE_EVENT||'cartovox:world-date',event=>{const d=event.detail||{};
    if(!host.open||playing||d.source==='sky'||d.worldId!==state.activeWorldId)return;
    const day=String(turnOf(d.day));if(node('sky-day').value!==day){node('sky-day').value=day;refreshSoon();}});
   listen(node('sky-stage'),'click',placeObserver);
   listen(node('sky-home-epoch'),'change',moveHomeEpoch);
   if(win.ResizeObserver){stageObserver=new win.ResizeObserver(()=>{if(host.open&&node('sky-layer').value==='stars')drawStars();});stageObserver.observe(node('sky-stage'));}
   listen(node('sky-study-run'),'click',runStudy);
   listen(node('sky-earth'),'toggle',()=>{if(node('sky-earth').open)loadEarth();});
   // The system from above (web/sky-orrery.js), read when it opens.
   listen(node('sky-orrery'),'toggle',()=>{if(node('sky-orrery').open)loadOrrery();else orreryView?.stop();});
   listen(node('sky-time-reset'),'click',()=>{
     pause();
     node('sky-day').value=String(turnOf(context.getDay?.()??0));
     node('sky-hour').value='0';
     refresh();
   });
   listen(node('sky-play'),'click',togglePlay);listen(node('sky-refresh'),'click',()=>{pause();refresh();});listen(node('sky-layer'),'change',()=>{pause();key();refresh();if(node('sky-layer').value==='eclipse')loadEclipses();else renderEclipses();});
   listen(node('sky-eclipses'),'click',event=>{const button=event.target.closest?.('[data-sky-eclipse]');if(button)showEclipse(Number(button.dataset.skyEclipse));});listen(node('sky-save'),'click',save);
   listen(node('sky-setup'),'input',event=>{if(!draft)return;draftEpoch++;const e=event.target;
    if(e.name==='sky-solstice-eclipse'){draft.solstice_eclipse=e.value;return;}
   if(e.id==='sky-constellation-names'){draft.constellation_names=e.value.split('\n').slice(0,12);return;}
    if(e.dataset.skySetting)draft[e.dataset.skySetting]=Number(e.value);
    const row=e.closest?.('[data-sky-kind]');if(row&&e.dataset.skyBody)draft[row.dataset.skyKind][Number(row.dataset.skyIndex)][e.dataset.skyBody]=e.type==='number'?Number(e.value):e.value;
   });
   listen(node('sky-setup'),'click',event=>{if(!draft)return;const add=event.target.closest?.('[data-sky-add]'),remove=event.target.closest?.('[data-sky-remove]');
    if(add){draftEpoch++;const k=add.dataset.skyAdd;draft[k]??=[];if(draft[k].length>=bodyLimits[k])return;
     // A second moon or planet is numbered, so the body maps' list can tell them apart.
     const taken=new Set(draft[k].map(row=>row.name));let name=defaults[k].name;for(let n=2;taken.has(name);n++)name=`${defaults[k].name} ${n}`;
     const here=observerDegrees();draft[k].push({...defaults[k],name,...(k==='impacts'?{lat:here.lat,lon:here.lon}:{})});form();
     // form() redraws the fields: the keyboard goes on in the new body's first field, not the page.
     node('sky-setup').querySelector(`[data-sky-kind="${k}"][data-sky-index="${draft[k].length-1}"] input`)?.focus();}
    if(remove){draftEpoch++;const k=remove.dataset.skyRemove;draft[k].splice(Number(remove.dataset.index),1);form();
     node('sky-setup').querySelector(`[data-sky-add="${k}"]`)?.focus();}
   });
   listen(node('sky-export'),'click',()=>{const what=node('sky-export-what')?.value||'catalogue';
    if(what!=='catalogue'){exportChart(what);return;}
    if(!data)return;const url=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:'application/json'}));const a=doc.createElement('a');a.href=url;a.download='sky-catalogue.json';a.click();win.setTimeout(()=>URL.revokeObjectURL(url),1000);});
   listen(win,'atlas:interface-language-changed',()=>{translate();if(data)render();
    if(systemEditor)systemEditor.translate();else if(host.open&&node('sky-orrery').open)loadOrrery();
    if(earth&&node('sky-earth')?.open)node('sky-earth-body').innerHTML=earthTable(earth);renderEclipses();});
   translate();
   return controller;
  }
  function dispose(){close();orreryView?.stop();orreryView=null;editor?.dispose();editor=null;bodyMaps?.dispose();bodyMaps=null;stageObserver?.disconnect();stageObserver=null;initialized=false;while(listeners.length){const[e,k,f]=listeners.pop();e.removeEventListener(k,f);}data=draft=calendar=earth=eclipses=null;calendarWorld=earthWorld=eclipseWorld=null;}
  const controller=Object.freeze({init,dispose,open,close,invalidate:close});return controller;
 }
 return{create,earthChange,domeColours};
}));
