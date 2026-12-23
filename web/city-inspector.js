/* SPDX-License-Identifier: MIT
 * CartoVox city builder: the inspector (Delta V15). Whatever is selected (a district, a
 * road, a wall, a square, a landmark, a terrain edit, or one street or building of the
 * city), its figures, and the controls that change it. Every change is a command, so
 * it can be undone.
 */
import {SQUARE_SHAPES} from './cartovox-city-layout.js';
import {intentSquareRing} from './cartovox-city-squares.js';
import {DISTRICT_TYPES,DISTRICT_TYPE,districtTypeLabel,PATTERNS,ROAD_CLASSES,CROSSINGS,LANDMARK_KINDS,PLAZA_SIZES,TERRAIN_OP,WATER_KINDS,
 fullIntent,featureLocks,authoredDistrictStats,plannedDistrictStats,wallStats,lineLength,ringArea,movedTerrainEdit} from './city-editor.js';
import {occupantsButton} from './city-occupants.js';
import {purposeFields} from './city-purposes.js';
import {ui} from './city-tools-overlay.js';
import {STAMP_KINDS,STAMP_SHAPES,stampFootprint} from './cartovox-city-plots.js';
import {STAMP_KIND_LABELS,STAMP_SHAPE_LABELS} from './city-tools-plot.js';
import {wealthAt} from './cartovox-city-wealth.js';
import {layoutsFor,layoutIcon} from './cartovox-city-compounds.js';
import {LABEL_FACES,roleCapMm} from './cartovox-city-art-styles.js';
// A figure from toFixed in the reader's decimal mark (web/formatting.js).
const decimalText = figure => globalThis.AtlasFormatting?.localDecimal?.(figure) ?? figure;

export function createInspector(container,ctx){
 const {t,editor}=ctx;
 const km2=m2=>t('{area} km²',{area:decimalText((m2/1e6).toFixed(m2<1e5?3:2))});
 const metres=m=>m>=1000?t('{km} km',{km:decimalText((m/1000).toFixed(2))}):t('{m} m',{m:Math.round(m)});
 const people=n=>ctx.number(Math.round(n));

 function heading(text,sub){
  const h=document.createElement('h3');h.textContent=text;
  container.append(h);
  if(sub){const p=document.createElement('p');p.className='city-inspector-sub';p.textContent=sub;container.append(p);}
 }
 function figures(rows){
  const dl=document.createElement('dl');dl.className='city-stats';
  for(const [label,value] of rows){
   if(value===null||value===undefined||value==='')continue;
   const dt=document.createElement('dt'),dd=document.createElement('dd');
   dt.textContent=label;dd.textContent=String(value);
   dl.append(dt,dd);
  }
  container.append(dl);
  return dl;
 }
 function actions(...buttons){
  const row=document.createElement('div');row.className='city-actions';
  row.append(...buttons.filter(Boolean));
  container.append(row);
 }
 const set=(collection,id,changes,label)=>editor.run({type:'intent.set',collection,id,changes},label);
 const remove=(collection,id,label)=>editor.run({type:'intent.remove',collection,id},label);
 /* A name is the city's (names.json, keyed by id), whatever is named: the labels on the
    map and the world's gazetteer read it there. Renaming never plans anything again. */
 const nameOf=id=>ctx.names()?.[id]||'';
 function nameField(id,label,fresh=null){
  const input=ui.text({value:nameOf(id),label,onChange:v=>editor.run({type:'feature.name',id,name:v},t('Rename'))});
  if(fresh&&ctx.newName){
   // New name: a fresh name in the city's tongue, one click; a typed name is never
   // replaced without it.
   const row=document.createElement('span');row.className='city-inline';
   const button=ui.button(t('New name'),async()=>{
    if(editor.busy)return;
    button.disabled=true;
    let name='';
    try{name=await ctx.newName({id,...fresh});}
    catch(error){ctx.say?.(t('A new name could not be made: {error}',{error:error.message||String(error)}));}
    button.disabled=false;
    if(name)await editor.run({type:'feature.name',id,name},t('Rename'));
   },{title:t('Make up a new name for it in the city’s own tongue')});
   button.disabled=!!editor.busy;
   row.append(input,button);
   container.append(ui.field(t('Name'),row));
  }else container.append(ui.field(t('Name'),input));
  if(nameOf(id))container.append(ui.check(t('Keep this name when the city’s names are drawn again'),ctx.lockedName(id),
   v=>editor.run({type:'feature.name',id,locked:v},v?t('Keep a name'):t('Free a name'))));
 }

 function district(header,intent,sel){
  const planned=header.plan.districts.find(d=>d.id===sel.id)||null;
  const authored=intent.districts.find(d=>d.id===sel.id)||null;
  const type=DISTRICT_TYPE[authored?.type]||null,plannedLabel=districtTypeLabel(planned);
  heading(nameOf(sel.id)||(type?t(type.label):plannedLabel?t(plannedLabel):t('District {id}',{id:sel.id})),
   planned?.place&&!authored?t('An open place of the plan'):planned?t('A district of the plan'):t('A painted district'));
  // Changing a planned district for the first time gives it an intent item of its own.
  const change=(changes,label)=>authored
   ?set('districts',sel.id,changes,label)
   :editor.run({type:'intent.add',collection:'districts',item:{id:sel.id,type:planned?.type&&planned.type!=='town'?planned.type:'residential',pattern:'auto',density:1,locked:false,...changes}},label);
  nameField(sel.id,t('District name'),{kind:'district',type:authored?.type||planned?.type||null});
  container.append(ui.field(t('Type'),ui.select([...(!authored?[{id:'',label:t('As planned')}]:[]),...DISTRICT_TYPES.map(x=>({id:x.id,label:t(x.label)}))],authored?.type||'',v=>{
   if(v)change({type:v,pattern:authored?.pattern||DISTRICT_TYPE[v].pattern},t('Make it {type}',{type:t(DISTRICT_TYPE[v].label)}));
  })));
  container.append(ui.field(t('Street pattern'),ui.select(PATTERNS.map(p=>({...p,label:t(p.label)})),authored?.pattern||'auto',v=>change({pattern:v},t('Change the street pattern')))));
  const density=authored?.density??type?.density??1;
  const out=document.createElement('output');out.textContent=decimalText(density.toFixed(2));
  const estimate=document.createElement('output');estimate.className='city-estimate';
  const showEstimate=value=>{
   if(authored?.polygon){const s=authoredDistrictStats(header,{...authored,density:value});estimate.textContent=t('About {people} {people|one:person|other:people}',{people:people(s.people)});}
  };
  showEstimate(density);
  const slider=ui.range({min:0,max:2,step:.05,value:density,label:t('Density'),
   // Live while dragging: the overlay and the estimate follow; the change is kept on release.
   onInput:v=>{out.textContent=decimalText(v.toFixed(2));showEstimate(v);ctx.overlay.setPreview({id:sel.id,density:v});},
   onChange:v=>{ctx.overlay.setPreview(null);change({density:v},t('Change a district’s density'));}});
  const row=document.createElement('span');row.className='city-range';row.append(slider,out);
  container.append(ui.field(t('Density'),row));
  if(authored?.polygon)container.append(estimate);
  container.append(ui.field(t('Era'),ui.select([{id:'',label:t('Any era')},...intent.eras.map(e=>({id:e.id,label:e.name}))],authored?.era||'',v=>change({era:v||null},t('Change a district’s era'))),{depth:'advanced'}));
  container.append(ui.check(t('Locked: keep it as it is when the city is replanned'),authored?.locked,v=>change({locked:v},v?t('Lock a district'):t('Unlock a district'))));
  const stats=planned?plannedDistrictStats(header,planned):authoredDistrictStats(header,authored);
  figures([
   [t('People'),people(stats.people)],
   [t('Area'),km2(stats.area)],
   [t('Density'),t('{people} a km²',{people:people(stats.density)})],
   [t('Buildings'),planned?ctx.number(planned.counts.buildings):null],
   [t('Streets'),planned?ctx.number(planned.counts.streets):null],
   [t('Built'),planned?t('{times} times',{times:planned.revision+1}):null],
  ]);
  actions(
   planned?ui.button(t('Regenerate district'),()=>ctx.regenerate(sel.id),{kind:'btn-secondary',title:t('Plan this district again with a new seed; the rest of the city stays as it is')}):null,
   authored?.polygon?ui.button(t('Delete'),()=>{remove('districts',sel.id,t('Delete a district'));},{kind:'btn-ghost city-danger'}):null,
   authored&&!authored.polygon?ui.button(t('Back to as planned'),()=>remove('districts',sel.id,t('Undo a district’s changes')),{kind:'btn-ghost'}):null,
  );
 }

 function arterial(item){
  heading(nameOf(item.id)||t('Arterial road'),t('{length} long',{length:metres(lineLength(item.points))}));
  container.append(ui.field(t('Road class'),ui.select(ROAD_CLASSES.map(c=>({id:c.id,label:t(c.label)})),item.class,v=>set('arterials',item.id,{class:v},t('Change a road’s class')))));
  container.append(ui.field(t('Crossing'),ui.select(CROSSINGS.map(c=>({...c,label:t(c.label)})),item.crossing||'none',v=>set('arterials',item.id,{crossing:v},t('Change a road’s crossing')))));
  nameField(item.id,t('Road name'));
  container.append(ui.check(t('Locked: keep it as drawn'),item.locked,v=>set('arterials',item.id,{locked:v},v?t('Lock a road'):t('Unlock a road'))));
  figures([[t('Points'),item.points.length]]);
  container.append(ui.note(t('Drag a point to move it.')));
  actions(ui.button(t('Delete'),()=>remove('arterials',item.id,t('Delete a road')),{kind:'btn-ghost city-danger'}));
 }

 function wall(item,intent){
  const era=intent.eras.find(e=>e.id===item.era);
  heading(era?t('Wall of the {era} city',{era:era.name}):t('City wall'),Array.isArray(item.circuit)?t('Drawn by hand'):t('Laid round the city by the planner'));
  container.append(ui.field(t('Era'),ui.select([{id:'',label:t('No era')},...intent.eras.map(e=>({id:e.id,label:e.name}))],item.era||'',v=>set('walls',item.id,{era:v||null},t('Change a wall’s era')))));
  container.append(ui.field(t('Towers every'),ui.number({min:0,max:500,step:5,value:item.towers_m??60,label:t('Towers every'),onChange:v=>set('walls',item.id,{towers_m:v},t('Change the towers'))}),{hint:t('metres; 0 for none')}));
  container.append(ui.field(t('Gates'),ui.select([{id:'auto',label:t('Where the roads cross it')},{id:'placed',label:t('Where I place them')}],item.gates==='auto'?'auto':'placed',v=>set('walls',item.id,{gates:v==='auto'?'auto':[]},t('Change how gates are placed')))));
  container.append(ui.check(t('Becomes a ring road when outgrown'),item.ringRoad!==false,v=>set('walls',item.id,{ringRoad:v},t('Change a wall’s ring road'))));
  container.append(ui.check(t('Demolished: leave a boulevard on its line'),item.demolished,v=>set('walls',item.id,{demolished:v},v?t('Demolish a wall'):t('Rebuild a wall'))));
  const planWall=editor.doc.header.plan?.walls?.find(row=>row.id===item.id);
  const s=wallStats(item,planWall);
  figures([[t('Length'),s.length?metres(s.length):null],[t('Gates'),s.gates??t('Where the roads cross it')],[t('Towers'),s.towers]]);
  // A bastioned enceinte's plan carries its own named works: the bastions at the
  // salients, the ravelins in the ditch and the glacis outside them.
  if(planWall?.trace==='bastioned'){
   figures([[t('Bastions'),planWall.bastions?.length||0],
    [t('Ravelins'),planWall.ravelins?.length||0],
    [t('Glacis'),planWall.glacis?t('Covered way and glacis'):null]]);
  }
  if(Array.isArray(item.circuit))container.append(ui.note(t('With the wall tool, click the wall’s line to place a gate, or a gate to remove it.')));
  actions(ui.button(t('Delete'),()=>remove('walls',item.id,t('Delete a wall')),{kind:'btn-ghost city-danger'}));
 }

 function plaza(item){
  const size=item.size||70;
  heading(nameOf(item.id)||t('Town square'),t('{side} m across',{side:size}));
  nameField(item.id,t('Square name'));
  container.append(ui.field(t('Shape'),ui.select(Object.entries(SQUARE_SHAPES).map(([id,label])=>({id,label:t(label)})),item.shape||'square',
   shape=>set('plazas',item.id,{shape,width:size,length:size},t('Reshape square')))));
  container.append(ui.field(t('Size'),ui.select(PLAZA_SIZES.map(s=>({id:String(s.size),label:t(s.label)})),String(size),v=>set('plazas',item.id,{size:Number(v),width:Number(v),length:Number(v)},t('Resize a square')))));
  figures([[t('Area'),t('{m} m²',{m:people(ringArea(intentSquareRing(item)))})]]);
  actions(ui.button(t('Delete'),()=>remove('plazas',item.id,t('Delete a square')),{kind:'btn-ghost city-danger'}));
 }

 function landmark(item){
  const kind=LANDMARK_KINDS.find(k=>k.id===item.kind);
  heading(nameOf(item.id)||t(kind?.label||'Landmark'),kind?t(kind.label):null);
  nameField(item.id,t('Landmark name'));
  container.append(ui.field(t('Landmark'),ui.select(LANDMARK_KINDS.map(k=>({id:k.id,label:t(k.label)})),item.kind,v=>set('landmarks',item.id,{kind:v},t('Change a landmark')))));
  layoutRow(item);
  actions(ui.button(t('Delete'),()=>remove('landmarks',item.id,t('Delete a landmark')),{kind:'btn-ghost city-danger'}));
 }

 /* A great house's or a temple's layout (cartovox-city-compounds.js): a row of icons,
    each drawn from the layout's own buildings, its name in its tooltip. */
 function layoutRow(item){
  const layouts=layoutsFor(item.kind);
  if(!layouts.length)return;
  const current=layouts.some(l=>l.id===item.layout)?item.layout:layouts[0].id;
  const row=document.createElement('div');
  row.className='city-layouts';row.setAttribute('role','group');row.setAttribute('aria-label',t('Layout'));
  for(const layout of layouts){
   const button=document.createElement('button');
   button.type='button';button.className='btn btn-ghost';button.dataset.layout=layout.id;
   button.title=t(layout.label);button.setAttribute('aria-label',t(layout.label));
   button.setAttribute('aria-pressed',String(layout.id===current));
   const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');
   svg.setAttribute('viewBox','0 0 24 24');svg.setAttribute('aria-hidden','true');
   for(const ring of layoutIcon(item.kind,layout.id)){
    const path=document.createElementNS('http://www.w3.org/2000/svg','path');
    path.setAttribute('d','M'+ring.map(p=>p.join(' ')).join('L')+'Z');
    svg.append(path);
   }
   button.append(svg);
   button.addEventListener('click',()=>{
    if(layout.id!==current)set('landmarks',item.id,{layout:layout.id},t('Change the layout'));
   });
   row.append(button);
  }
  const wrap=document.createElement('div');wrap.className='city-field';
  wrap.append(Object.assign(document.createElement('span'),{textContent:t('Layout')}),row);
  container.append(wrap);
 }

 /* What a terrain edit is called: drawn or filled water by its kind, else its tool. */
 const LIQUID_LAKES={lava:'Lava lake',acid:'Acid lake',magic:'Magic lake'};
 const waterKind=item=>t(LIQUID_LAKES[item.liquid]||WATER_KINDS.find(k=>k.id===item.kind)?.label||'Lake');
 const isStanding=item=>item.op==='water'||item.op==='fill';
 const editName=item=>nameOf(item.id)||(isStanding(item)?waterKind(item):t(TERRAIN_OP[item.op]?.label||'Terrain'));

 function terrain(item){
  const op=TERRAIN_OP[item.op];
  heading(editName(item),item.op==='fill'?t(op.label):item.op==='water'?null:t('A change to the ground'));
  const rows=[];
  if(item.polygon)rows.push([t('Area'),km2(ringArea(item.polygon))]);
  if(item.line)rows.push([t('Length'),metres(lineLength(item.line))]);
  if(item.width_m&&item.op!=='river'&&item.op!=='canal')rows.push([t('Width'),metres(item.width_m)]);
  if(item.radius)rows.push([t('Radius'),metres(item.radius)]);
  if(item.amount_m!==undefined)rows.push([item.op==='lower'?t('Depth'):t('Height'),metres(item.amount_m)]);
  if(item.drop_m!==undefined)rows.push([t('Height'),metres(item.drop_m)]);
  if(item.op==='fill')rows.push([t('Fill'),item.mode==='flood'?t('Flood from a point'):t('Sea level')]);
  if(item.level_m!==undefined&&item.op!=='fill')rows.push([t('Level'),metres(item.level_m)]);
  if(item.cols)rows.push([t('Image'),t('{cols} × {rows} pixels',{cols:item.cols,rows:item.rows})]);
  figures(rows);
  // Drawn or filled water can be another kind: a lake becomes a pond, a sea a salt flat.
  if(isStanding(item))container.append(ui.field(t('Water'),ui.select(WATER_KINDS.map(k=>({id:k.id,label:t(k.label)})),item.kind||'lake',
   v=>set('terrainEdits',item.id,{kind:v},t('Change the water')))));
  // A fill rises or falls again on the same ground.
  if(item.op==='fill')container.append(ui.field(t('Water height'),ui.number({min:-1000,max:3000,step:.1,value:item.level_m,label:t('Water height'),
   onChange:v=>set('terrainEdits',item.id,{level_m:Math.round(v*10)/10},t('Change the water height'))}),{hint:t('metres')}));
  if(item.op==='river'||item.op==='canal')container.append(ui.field(t('Width'),ui.number({min:1,max:2000,step:1,value:item.width_m,label:t('Width'),
   onChange:v=>set('terrainEdits',item.id,{width_m:Math.round(v*10)/10},item.op==='river'?t('Change a river’s width'):t('Change a canal’s width'))}),{hint:t('metres')}));
  if(movedTerrainEdit(item,0,0))container.append(ui.note(item.polygon||item.line
   ?t('Drag it on the map to move it, or drag a point to reshape it.')
   :t('Drag it on the map to move it.')));
  actions(ui.button(t('Delete'),()=>remove('terrainEdits',item.id,t('Delete a terrain change')),{kind:'btn-ghost city-danger'}));
 }

 /* Every terrain edit the author made, in the order drawn: water too small to click, or
    under a district, is picked here. Open until the author folds it. */
 let groundOpen=true;
 function groundList(intent,sel){
  const edits=intent.terrainEdits;
  if(!edits.length)return;
  const box=document.createElement('details');
  box.className='city-districts city-ground';box.open=groundOpen;
  box.addEventListener('toggle',()=>{groundOpen=box.open;});
  const summary=document.createElement('summary');summary.textContent=t('Ground you drew');
  const list=document.createElement('ul');list.className='city-district-list';
  edits.forEach((edit,index)=>{
   const li=document.createElement('li'),button=document.createElement('button');
   button.type='button';button.className='city-district-pick';button.dataset.groundEdit=edit.id;
   button.setAttribute('aria-pressed',String(sel?.kind==='terrainEdits'&&sel.id===edit.id));
   const name=document.createElement('span');name.textContent=t('{number}. {edit}',{number:index+1,edit:editName(edit)});
   const meta=document.createElement('small');
   meta.textContent=edit.op==='fill'?t(TERRAIN_OP[edit.op].label):edit.polygon?km2(ringArea(edit.polygon)):edit.line?metres(lineLength(edit.line)):edit.radius?metres(edit.radius):'';
   button.append(name,meta);
   button.addEventListener('click',()=>{
    editor.select({kind:'terrainEdits',id:edit.id});
    // The Inspector is drawn again for the selection: the keyboard stays on the entry.
    container.querySelector(`[data-ground-edit="${CSS.escape(edit.id)}"]`)?.focus();
   });
   li.append(button);list.append(li);
  });
  box.append(summary,list);
  container.append(box);
 }

 function feature(sel,intent){
  const info=ctx.featureDetails(sel.id);
  if(!info){heading(t('Nothing here'));return;}
  heading(info.title,info.districtName?t('In {district}',{district:info.districtName}):null);
  if(info.purpose)purposeFields(container,sel.id,info.purpose,ctx);
  figures(info.rows);
  nameField(info.nameId||sel.id,t('Name'));
  if(info.purpose)actions(occupantsButton(ctx,sel.id,info.title));
  if(info.openInn)actions(ui.button(t('Open the inn’s card'),info.openInn,
   {kind:'btn-secondary',title:t('Its bill of fare, rooms, prices, people and rumours')}));
  if(info.lockable){
   const locked=featureLocks(editor.doc.header).includes(sel.id);
   container.append(ui.check(info.cls==='streets'?t('Locked: keep this street when its district is planned again'):t('Locked: keep this building when its district is planned again'),locked,
    v=>editor.run({type:'feature.lock',ids:[sel.id],locked:v},v?t('Lock a feature'):t('Unlock a feature'))));
  }
  actions(ui.button(t('Select its district'),()=>{
   const id=info.district,authored=intent.districts.some(d=>d.id===id);
   editor.select({kind:authored?'districts':'planned',id});
  }),info.scenes?.plans?ui.button(t('Open floor plans'),()=>ctx.stepInside(sel.id),
   {kind:'btn-secondary',title:t('Open this building’s saved rooms and floors in Scene Studio.')}):
   info.cls==='buildings'&&ctx.stepInside?ui.button(t('Step inside a building'),()=>ctx.stepInside(sel.id),
   {kind:'btn-secondary',title:t('Make a Scene Studio scene of this building’s street, and of its rooms inside, furnished')}):null);
  if(info.cls==='buildings'){
   if(ctx.streetMap)actions(ui.button(info.scenes?.street?t('Open street map'):t('Street battle map here'),
    ()=>ctx.streetMap(sel.id),{kind:'btn-secondary',title:info.scenes?.street?
     t('Open this building’s saved street battle map in Scene Studio.'):
     t('Make an editable map of the surrounding 200 feet in Scene Studio, with walls and doors.')}));
   buildingEdits(sel,info);
  }
  if(info.cls==='lots')plotEdits(sel,info);
 }

 /* A building's own edits: pull it down, or go to its plot. */
 function buildingEdits(sel,info){
  const locked=featureLocks(editor.doc.header).includes(sel.id);
  actions(
   info.lot?ui.button(t('Select its plot'),()=>editor.select({kind:'feature',id:info.lot,point:sel.point})):null,
   ui.button(t('Pull down this building'),()=>editor.run({type:'plot.edit',edit:{type:'delete-building',id:sel.id}},t('Pull down a building')),
    {kind:'btn-ghost city-danger',title:locked?t('Unlock it first: a locked building stays standing'):t('The building goes and its people with it; Undo puts it back')}),
  );
 }

 /* A plot's edits: split it along a line, join it to the plot beside it, drag its corners,
    or stamp a landmark of the author's own on it. */
 function plotEdits(sel,info){
  const stamp=ctx.settings.stamp||(ctx.settings.stamp={shape:'rectangle',kind:'hall',name:'',size:20});
  container.append(ui.note(t('Drag a corner of the plot on the map to reshape it.')));
  actions(
   ui.button(t('Split along a line'),()=>ctx.plotMode({mode:'split',lot:sel.id}),{kind:'btn-secondary',title:t('Click two points on the map to cut the plot in two')}),
   ui.button(t('Join with the plot beside it'),()=>ctx.plotMode({mode:'merge',lot:sel.id}),{title:t('Then click the neighbouring plot')}),
  );
  const box=document.createElement('fieldset');box.className='city-stamp';
  const legend=document.createElement('legend');legend.textContent=t('Stamp a landmark');box.append(legend);
  box.append(ui.field(t('Shape'),ui.select([...STAMP_SHAPES,'draw'].map(id=>({id,label:t(STAMP_SHAPE_LABELS[id])})),stamp.shape,v=>{stamp.shape=v;render();})));
  box.append(ui.field(t('Landmark'),ui.select(STAMP_KINDS.map(id=>({id,label:t(STAMP_KIND_LABELS[id])})),stamp.kind,v=>{stamp.kind=v;})));
  box.append(ui.field(t('Name'),ui.text({value:stamp.name,label:t('Landmark name'),placeholder:t('The Guildhall of the Weavers'),onChange:v=>{stamp.name=v;}})));
  if(stamp.shape!=='draw')box.append(ui.field(t('Size'),ui.number({min:4,max:200,step:1,value:stamp.size,label:t('Size'),onChange:v=>{stamp.size=v;}}),{hint:t('metres across')}));
  const go=ui.button(stamp.shape==='draw'?t('Draw and stamp'):t('Stamp landmark'),()=>{
   const name=box.querySelector('input[type="text"]')?.value.trim()||stamp.name;
   stamp.name=name;
   if(stamp.shape==='draw'){ctx.plotMode({mode:'draw',lot:sel.id,kind:stamp.kind,name});return;}
   const shape=ctx.featureShape(sel.id);
   if(!shape)return;
   const ring=shape.ring,centre=[ring.reduce((s,p)=>s+p[0],0)/ring.length,ring.reduce((s,p)=>s+p[1],0)/ring.length];
   let angle=0,longest=0;
   for(let i=0;i<ring.length;i++){const p=ring[i],q=ring[(i+1)%ring.length],l=Math.hypot(q[0]-p[0],q[1]-p[1]);if(l>longest){longest=l;angle=Math.atan2(q[1]-p[1],q[0]-p[0]);}}
   editor.run({type:'plot.edit',edit:{type:'stamp-building',lot:sel.id,ring:stampFootprint(stamp.shape,centre,stamp.size,angle),kind:stamp.kind,shape:stamp.shape},...(name?{name}:{})},t('Stamp a landmark'))
    .then(result=>{const id=result?.created?.at(-1);if(id)editor.select({kind:'feature',id,point:centre});});
  },{kind:'btn-secondary'});
  box.append(go);
  container.append(box);
  if(info.people!==null&&info.people!==undefined)figures([[t('People on this plot'),people(info.people)]]);
 }

 function labelEdit(sel){
  const saved=docAuthor(sel.id);
  const role=saved.role||sel.role||(sel.labelKind==='water'?'water':sel.labelKind==='district'||sel.labelKind==='square'?'district':sel.labelKind==='landmark'||sel.labelKind==='gate'?'landmark':'street');
  const palette=editor.doc.header.style?.palette||'plan';
  const cap=roleCapMm(palette,role)||3.4;
  heading(t('Edit this name'));
  const box=document.createElement('div');box.className='city-fields';
  const commit=edit=>{
   const next={at:saved.at||sel.point,kind:saved.kind||sel.labelKind||role,role,...saved,...edit};
   if(!next.face)delete next.face;
   editor.run({type:'label.edit',id:sel.id,edit:next},t('Edit this name'));
  };
  // A name the map draws for a place (a sea, a gate, a church) is that place's name: the
  // key, the gazetteer and the world read it from names.json. The text is renamed there,
  // and a lettering-only text an earlier edit kept is let go in the same undo step.
  const feature=sel.feature||null;
  if(feature){
   const rename=value=>{
    const commands=[{type:'feature.name',id:feature,name:value}];
    if(saved.text!==undefined){
     const {text,...rest}=saved;
     const lettering=['face','sizeMm','along','hide'].some(key=>key in rest);
     commands.push({type:'label.edit',id:sel.id,edit:lettering?rest:null});
    }
    editor.run(commands.length>1?{type:'batch',commands}:commands[0],t('Rename'));
   };
   box.append(ui.field(t('Name'),ui.text({value:nameOf(feature)||saved.text||sel.text||'',label:t('Name'),onChange:rename}),
    {hint:t('Renames the place itself: on the map, in the key and in the gazetteer')}));
   if(nameOf(feature))box.append(ui.check(t('Keep this name when the city’s names are drawn again'),ctx.lockedName(feature),
    v=>editor.run({type:'feature.name',id:feature,locked:v},v?t('Keep a name'):t('Free a name'))));
  }else box.append(ui.field(t('Name'),ui.text({value:saved.text||sel.text||'',label:t('Name'),onChange:value=>commit({text:value})})));
  box.append(ui.field(t('Typeface'),ui.select([{id:'',label:t('The style\'s own face')},...LABEL_FACES.map(face=>({id:face.id,label:t(face.name)}))],saved.face||'',face=>commit({face}),{name:'label-face'}),{hint:t('The town\'s lettering: its face, halo, shadow and letter spacing')}));
  box.append(ui.field(t('Cap height'),ui.number({min:.5,max:40,step:.1,value:saved.sizeMm||Number(cap.toFixed(1)),label:t('Cap height'),onChange:sizeMm=>commit({...saved,sizeMm})}),{hint:t('How tall a capital prints, in millimetres')}));
  if(sel.curved||Number.isFinite(sel.along)||Number.isFinite(saved.along)){
   box.append(ui.field(t('Position on the line'),ui.range({min:0,max:100,step:1,value:Math.round((saved.along??sel.along??.5)*100),label:t('Position on the line'),onChange:value=>commit({...saved,along:value/100})}),{hint:t('Where the name sits along its street or river')}));
  }
  box.append(ui.check(t('Hide this name'),!!saved.hide,hide=>commit({hide})));
  if(saved.hide){const note=document.createElement('p');note.className='city-inspector-sub';note.textContent=t('The name is hidden until you show it again');container.append(note);}
  container.append(box);
 }
 function docAuthor(id){return editor.doc?.header?.author?.labels?.[id]||{};}
 /* Whether the Places key lists this place: left out, added, or as the key's own choice
    has it (cartovox-city-places.js keyChoice). Shown for places the key may list. */
 function keyRow(id){
  if(!id||!ctx.placeCandidates)return;
  const row=document.createElement('div');row.className='city-actions city-key-choice';
  row.setAttribute('role','group');row.setAttribute('aria-label',t('Places key'));
  container.append(row);
  const header=editor.doc.header;
  ctx.placeCandidates().then(list=>{
   const place=list?.find(p=>p.id===id);
   if(!place||!row.isConnected||editor.doc?.header!==header)return;
   const saved=header.author?.keyPlaces||{},has=name=>(saved[name]||[]).some(e=>e.id===id);
   const choose=name=>{
    const next={...saved};
    for(const list of ['omit','add'])next[list]=(saved[list]||[]).filter(e=>e.id!==id);
    if(name&&!has(name))next[name]=[...next[name],{id,kind:place.kind,at:place.at}];
    editor.run({type:'key.places',keyPlaces:next},name==='omit'?t('Leave out of the key'):t('Add to the key'));
   };
   const out=ui.button(t('Leave out of the key'),()=>choose('omit'),{title:t('The Places key and its numbers on the map leave this place out. Press again to let the key choose.')});
   const add=ui.button(t('Add to the key'),()=>choose('add'),{title:t('The Places key always lists this place, even when it keys only your landmarks. Press again to let the key choose.')});
   out.setAttribute('aria-pressed',String(has('omit')));add.setAttribute('aria-pressed',String(has('add')));
   const state=has('omit')?t('Left out of the Places key'):has('add')?t('Always listed in the Places key'):t('The Places key chooses whether to list it');
   row.append(ui.note(state),out,add);
  }).catch(()=>row.remove());
 }
 function render(){
  container.replaceChildren();
  const doc=editor.doc,sel=editor.selection;
  if(!doc){container.append(ui.note(t('Open or generate a city to edit it.')));return;}
  if(!sel){
   container.append(ui.note(t('Click anything on the map to see it here: a district, a road, a building, a wall. Pick a tool above to add to the plan.')));
   groundList(fullIntent(doc.header.intent),null);
   return;
  }
  const header=doc.header,intent=fullIntent(header.intent);
  const item=editor.selected();
  if(!item){container.append(ui.note(t('That is no longer in the city.')));return;}
  if(sel.kind==='planned'||sel.kind==='districts')district(header,intent,sel);
  else if(sel.kind==='arterials')arterial(item);
  else if(sel.kind==='walls')wall(item,intent);
  else if(sel.kind==='plazas')plaza(item);
  else if(sel.kind==='landmarks')landmark(item);
  else if(sel.kind==='terrainEdits')terrain(item);
  else if(sel.kind==='feature')feature(sel,intent);
  else if(sel.kind==='label')labelEdit(sel);
  if(['landmarks','plazas','feature'].includes(sel.kind))keyRow(String(sel.id));
  else if(sel.kind==='label'&&sel.feature)keyRow(sel.feature);
  if(sel.point){
   const ground=ctx.groundAt(sel.point);
   if(ground)figures([[t('Ground'),t('{height} m above the sea',{height:Math.round(ground.height)})],[t('Slope'),t('{grade}%',{grade:decimalText((ground.slope*100).toFixed(1))})],[t('Buildable'),ground.buildable?t('Yes'):t('No')]]);
   if(header.plan?.wealth)figures([[t('Wealth'),decimalText((wealthAt(header.plan.wealth,sel.point)*100).toFixed(0))+'%']]);
  }
  if(sel.kind==='terrainEdits')groundList(intent,sel);
 }
 editor.addEventListener('select',render);
 editor.addEventListener('change',render);
 return {render};
}
