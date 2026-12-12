/* SPDX-License-Identifier: MIT
 * CartoVox city builder: the Underground view (1.0.2).
 *
 * Underground, over the map, shows the level beneath the city's streets
 * (cartovox-city-underground.js): the surface sinks into shadow and the vaulted sewers,
 * cisterns, catacombs and smugglers' tunnels are drawn over it in a map style of their
 * own, a dungeon plan of pale stone passages in dark rock, so every passage stands under
 * the street it follows. The panel beside the map counts each part, hides or shows it
 * (an undoable choice saved with the city), and saves the level as a Scene Studio scene
 * under the street scene of the same area: a dungeon level whose manholes, stairs and
 * trapdoors lead up and down between the two (world/scene_underground.py).
 *
 * The underground is laid out again whenever the plan it stands under changes, and kept
 * in the city's header (header.underground), so it is saved with the city.
 */
import {planUnderground,undergroundFresh,hiddenParts,shownUnderground,UNDERGROUND_FEATURES} from './cartovox-city-underground.js';
import {FrameLayer,svgNode,pathOf} from './city-layers.js';
import {squareBox,scenePercent,sceneSheetMetres} from './city-sheet.js';
import {isSketch,isCastleDoc} from './city-editor.js';
// A figure from toFixed in the reader's decimal mark (web/formatting.js).
const decimalText=figure=>globalThis.AtlasFormatting?.localDecimal?.(figure)??figure;

/* Map colours of the underground style (content, not chrome). */
const INK={rock:'#1b1814',grid:'#2a251f',ghost:'#d9cdb3',vault:'#c9b892',vaultEdge:'#3a3129',channel:'#5f8797',cistern:'#4f6f7c',
 cisternEdge:'#22343b',pier:'#2a2520',gallery:'#cbbd9c',galleryEdge:'#4a3e30',chamber:'#b9a885',tunnel:'#a0563a',tunnelEdge:'#3b1e14',
 manhole:'#e8dcc2',stair:'#e0c070',trapdoor:'#d07a4a',outfall:'#7fb3c8',edge:'#120f0c'};
/** Each part's swatch in the panel, and what it is called there. */
export const PART_LABELS={sewers:'Sewers',cisterns:'Cisterns',catacombs:'Catacombs',tunnels:'Smugglers’ tunnels'};
const PART_SWATCH={sewers:INK.vault,cisterns:INK.cistern,catacombs:INK.gallery,tunnels:INK.tunnel};
const LINK_LABELS={manhole:'Manhole',stair:'Stairs',trapdoor:'Trapdoor',outfall:'Outfall'};
/* Where an outfall drains, in the panel's words. */
const INTO_LABELS={sea:'the sea',river:'the river',lake:'the lake',ditch:'a ditch beyond the town'};
/* The street scene's ways down, at most (scene_hotspots MAX_PINS, with room to spare). */
const SCENE_LINKS=60;

/** The underground style: the level drawn over the map's tiles. */
export class UndergroundLayer extends FrameLayer{
 constructor(view){
  super(view,'city-underground-layer');
  this.svg.dataset.mapStyle='underground';
 }
 /** Draw `underground` (its shown parts) under `ghost` (the streets above, as lines). */
 show(underground,{ghost=[],extent=null}={}){
  this.world.replaceChildren();this.marks=[];
  this.svg.hidden=!underground;
  if(!underground){return;}
  const g=(attrs)=>svgNode('g',attrs,this.world);
  // The rock: the whole sheet in shadow, the surface just showing through.
  if(extent){
   const [x,y,w,h]=extent;
   svgNode('rect',{x,y,width:w,height:h,fill:INK.rock,'fill-opacity':.86,'data-underground':'rock'},this.world);
  }
  if(ghost.length)svgNode('path',{d:pathOf(ghost,false),fill:'none',stroke:INK.ghost,'stroke-opacity':.14,'stroke-width':1,'vector-effect':'non-scaling-stroke','data-underground':'streets'},this.world);
  const line=(lines,{width,edge,fill,minPx,part,dash=null})=>{
   if(!lines.length)return;
   const d=pathOf(lines,false),group=g({'data-underground':part});
   // At a distance a passage keeps a line of a pixel or two; close to, it is its own width.
   svgNode('path',{d,fill:'none',stroke:fill,'stroke-width':minPx,'vector-effect':'non-scaling-stroke','stroke-linecap':'round','stroke-linejoin':'round'},group);
   svgNode('path',{d,fill:'none',stroke:edge,'stroke-width':width+.9,'stroke-linecap':'round','stroke-linejoin':'round'},group);
   svgNode('path',{d,fill:'none',stroke:fill,'stroke-width':width,'stroke-linecap':'round','stroke-linejoin':'round',...(dash?{'stroke-dasharray':dash}:{})},group);
  };
  const {sewers,cisterns,catacombs,tunnels}=underground;
  // Catacombs first: they are the deepest and the oldest.
  for(const c of catacombs){
   line(c.galleries,{width:1.6,edge:INK.galleryEdge,fill:INK.gallery,minPx:1.4,part:'catacombs'});
   if(c.chambers.length)svgNode('path',{d:pathOf(c.chambers),fill:INK.chamber,stroke:INK.galleryEdge,'stroke-width':.5,'data-underground':'chambers'},this.world);
  }
  const mains=sewers.filter(s=>s.kind==='main').map(s=>s.points),branches=sewers.filter(s=>s.kind!=='main').map(s=>s.points);
  line(branches,{width:1.2,edge:INK.vaultEdge,fill:INK.vault,minPx:1.6,part:'sewers'});
  line(mains,{width:2.4,edge:INK.vaultEdge,fill:INK.vault,minPx:3,part:'sewers'});
  // The channel down the middle of a main sewer.
  if(mains.length)svgNode('path',{d:pathOf(mains,false),fill:'none',stroke:INK.channel,'stroke-width':.6,'stroke-dasharray':'3 2','data-underground':'channel'},this.world);
  for(const c of cisterns){
   const group=g({'data-underground':'cisterns'});
   svgNode('path',{d:pathOf([c.ring]),fill:INK.cistern,stroke:INK.cisternEdge,'stroke-width':.8},group);
   for(const p of c.pillars)svgNode('circle',{cx:p[0],cy:p[1],r:.7,fill:INK.pier},group);
  }
  line(tunnels.map(t=>t.points),{width:1.2,edge:INK.tunnelEdge,fill:INK.tunnel,minPx:2,part:'tunnels',dash:'2.5 1.2'});
  // Where the levels meet: marks a fixed size on screen.
  for(const link of underground.links){
   const mark=this.mark(link.point,{'data-underground-link':link.kind,class:'city-underground-mark'});
   if(link.kind==='manhole'){svgNode('circle',{r:3.5,fill:INK.manhole,stroke:INK.edge,'stroke-width':1},mark);svgNode('path',{d:'M-2 0H2M0 -2V2',stroke:INK.edge,'stroke-width':1},mark);}
   else if(link.kind==='stair')svgNode('path',{d:'M-5 -5H5V5H-5Z M-5 -1.7H5 M-5 1.7H5',fill:INK.stair,stroke:INK.edge,'stroke-width':1},mark);
   else if(link.kind==='trapdoor')svgNode('path',{d:'M0 -5L5 0L0 5L-5 0Z',fill:INK.trapdoor,stroke:INK.edge,'stroke-width':1},mark);
   else svgNode('path',{d:'M-5 -4L5 -4L0 5Z',fill:INK.outfall,stroke:INK.edge,'stroke-width':1},mark);
   const title=svgNode('title',{},mark);title.dataset.kind=link.kind;
  }
  this.place();
 }
}

/* The streets above, as lines: the high roads and main streets of every chunk. */
function ghostStreets(doc,chunkOf){
 const out=[];
 for(const d of doc.header.plan.districts){
  const chunk=chunkOf(d.id);
  if(!chunk)continue;
  const t=chunk.streets,[ox,oy]=chunk.origin,cls=chunk.enums['streets.class'];
  for(let i=0;i<t.count&&out.length<40000;i++){
   if(cls[t.class[i]]==='alley'||cls[t.class[i]]==='trail')continue;
   const line=[];
   for(let v=t.offsets[i];v<t.offsets[i+1];v++)line.push([t.coords[2*v]+ox,t.coords[2*v+1]+oy]);
   out.push(line);
  }
 }
 return out;
}

/**
 * The underground panel and the map's Underground switch. ctx: {t, number, editor, view,
 * state, status, work, chunkOf, run (an undoable command), panels (makeScene, area)}.
 */
export function createUnderground(ctx){
 const {t,number,editor,view,state}=ctx;
 const node=id=>document.getElementById(id);
 const layer=new UndergroundLayer(view);
 const toggle=node('city-underground-toggle'),panel=node('city-underground');
 let shown=false,ghost=null;

 /* The open city's underground, laid out again when its plan has moved on. */
 function current(){
  const doc=editor.doc;
  if(!doc||isSketch(doc)||isCastleDoc(doc))return null;
  if(undergroundFresh(doc.header))return doc.header.underground;
  const underground=planUnderground({...doc,decoded:{get:ctx.chunkOf}});
  // Kept in the header so it is saved with the city; laid again, it changes the city.
  editor.doc={...editor.doc,header:{...editor.doc.header,underground}};
  state.doc=editor.doc;
  state.saved=false;
  ghost=null;
  return underground;
 }
 function draw(){
  const doc=editor.doc;
  const underground=shown?current():null;
  if(!underground){layer.show(null);render(null);return;}
  if(!ghost)ghost=ghostStreets(doc,ctx.chunkOf);
  layer.show(shownUnderground(underground,hiddenParts(doc.header)),{ghost,extent:doc.header.frame.extent});
  render(underground);
 }
 function setShown(on){
  shown=!!on&&!!editor.doc&&!isSketch(editor.doc)&&!isCastleDoc(editor.doc);
  toggle.setAttribute('aria-pressed',String(shown));
  view.host.classList.toggle('is-underground',shown);
  draw();
 }

 const metres=m=>m>=1000?t('{km} km',{km:decimalText((m/1000).toFixed(1))}):t('{m} m',{m:number(Math.round(m))});
 function render(underground){
  const list=node('city-underground-parts'),stats=node('city-underground-stats');
  panel.hidden=!shown;
  list.replaceChildren();stats.replaceChildren();
  if(!underground)return;
  const hidden=hiddenParts(editor.doc.header),s=underground.stats;
  const counts={sewers:t('{length} of sewers, {outfalls} {outfalls|one:outfall|other:outfalls}',{length:metres(s.sewer_m),outfalls:number(s.outfalls)}),
   cisterns:t('{count} under squares and temples',{count:number(s.cisterns)}),
   catacombs:t('{count}, {length} of galleries',{count:number(s.catacombs),length:metres(s.galleries_m)}),
   tunnels:t('{count}, {length} long',{count:number(s.tunnels),length:metres(s.tunnel_m)})};
  for(const part of UNDERGROUND_FEATURES){
   const li=document.createElement('li'),label=document.createElement('label'),box=document.createElement('input');
   label.className='city-check city-underground-part';
   box.type='checkbox';box.checked=!hidden.has(part);box.dataset.undergroundPart=part;
   box.addEventListener('change',()=>ctx.run({type:'underground.show',parts:{[part]:box.checked}},box.checked?t('Show the {part}',{part:t(PART_LABELS[part])}):t('Hide the {part}',{part:t(PART_LABELS[part])})));
   const swatch=document.createElement('span');swatch.className='city-swatch';swatch.style.background=PART_SWATCH[part];
   const text=document.createElement('span');text.textContent=t(PART_LABELS[part]);
   const small=document.createElement('small');small.textContent=counts[part];
   label.append(box,swatch,text);li.append(label,small);list.append(li);
  }
  const rows=[[t('Manholes'),number(s.manholes)],
   [t('Outfalls'),[...new Set(underground.outfalls.map(o=>t(INTO_LABELS[o.into]||o.into)))].join(', ')||t('None')],
   [t('Main sewers'),metres(s.main_m)]];
  for(const [label,value] of rows){const dt=document.createElement('dt'),dd=document.createElement('dd');dt.textContent=label;dd.textContent=value;stats.append(dt,dd);}
 }

 /* The level of `box` as the scene endpoint takes it, in per cent of the street scene's
    canvas, which is `sheet` metres across. */
 function scenePlan(underground,box,name){
  const square=squareBox(box),side=square[2]-square[0],sheet=sceneSheetMetres(side);
  const at=p=>scenePercent(p,square,sheet).map(v=>Math.round(v*1e4)/1e4);
  const margin=40,inside=p=>p[0]>=square[0]-margin&&p[0]<=square[2]+margin&&p[1]>=square[1]-margin&&p[1]<=square[3]+margin;
  const lines=[],polygons=[],water=[],marks=[],links=[];
  const keep=points=>points.some(inside);
  for(const s of underground.sewers)if(keep(s.points)){
   lines.push({points:s.points.map(at),width_m:s.width});
   if(s.kind==='main')water.push(...ribbon(s.points,.5).map(r=>({points:r.map(at)})));
  }
  for(const c of underground.cisterns)if(inside(c.centre)){
   polygons.push({points:c.ring.map(at)});water.push({points:c.ring.map(at)});
   for(const p of c.pillars)marks.push({kind:'pillar',...xy(at(p)),size_m:1.4,name:t('Pillar')});
  }
  for(const c of underground.catacombs)if(inside(c.centre)){
   for(const g of c.galleries)lines.push({points:g.map(at),width_m:1.6});
   for(const ring of c.chambers)polygons.push({points:ring.map(at)});
  }
  for(const tunnel of underground.tunnels)if(keep(tunnel.points))lines.push({points:tunnel.points.map(at),width_m:tunnel.width});
  for(const o of underground.outfalls)if(inside(o.point))lines.push({points:[o.point,o.point].map(at),width_m:3});
  // The ways between the levels: stairs and trapdoors first, then the manholes.
  const order=[...underground.links].sort((p,q)=>(p.kind==='manhole')-(q.kind==='manhole'));
  for(const link of order){
   const p=link.point;
   if(p[0]<square[0]||p[0]>square[2]||p[1]<square[1]||p[1]>square[3])continue;
   const [x,y]=at(p),label=t(LINK_LABELS[link.kind]||'Way down');
   if(link.kind!=='outfall')marks.push({kind:link.kind==='stair'?'stairs':'trapdoor',x,y,size_m:link.kind==='stair'?3:1.6,name:label});
   if(links.length<SCENE_LINKS&&link.kind!=='outfall')links.push({x,y,label});
  }
  // A crowded level gives up its standing water before any passage.
  const room=Math.max(0,18000-lines.length-polygons.length);
  return {name:String(name).slice(0,80),sheet_m:sheet,lines:lines.slice(0,18000),polygons:polygons.slice(0,Math.max(0,18000-lines.length)),water:water.slice(0,room),marks:marks.slice(0,1200),links};
 }
 const xy=([x,y])=>({x,y});

 async function saveScene(){
  const doc=editor.doc,note=node('city-underground-note'),open=node('city-underground-open');
  if(!doc||!shown)return;
  open.hidden=true;
  await ctx.work(async()=>{
   try{
    note.textContent=t('Saving the street scene and the level beneath it…');
    const underground=shownUnderground(current(),hiddenParts(editor.doc.header));
    const box=squareBox(ctx.panels.area());
    const street=await ctx.panels.makeScene(box,doc.header.name);
    const plan=scenePlan(underground,box,t('{name} · underground',{name:doc.header.name}));
    const response=await fetch(`/api/scenes/${encodeURIComponent(street.id)}/underground`,{method:'POST',
     headers:{'Content-Type':'application/json','X-Atlas-Session':document.querySelector('meta[name="atlas-session-token"]')?.content||''},body:JSON.stringify(plan)});
    const answer=await response.json().catch(()=>({}));
    if(!response.ok)throw Error(answer.error||t('The underground could not be saved.'));
    open.href='/scene-studio.html?scene='+encodeURIComponent(answer.scene.id);
    open.hidden=false;
    state.lastUnderground={scene:answer.scene.id,street:street.id,walls:answer.walls,links:answer.links};
    note.textContent=t('Saved {name} under {street}, with {count} {count|one:way down|other:ways down}. Open it in Scene Studio, or export it from there for Foundry VTT.',
     {name:answer.scene.name,street:street.name,count:number(answer.links)});
   }catch(error){note.textContent=error.message||String(error);}
  });
 }

 toggle.addEventListener('click',()=>setShown(!shown));
 node('city-underground-save').addEventListener('click',saveScene);
 return {
  get shown(){return shown;},
  setShown,
  /** After every change to the city: the level is laid again under a new plan. */
  refresh(){ghost=null;if(!editor.doc||isSketch(editor.doc)||isCastleDoc(editor.doc))setShown(false);else if(shown)draw();toggle.disabled=!editor.doc||isSketch(editor.doc)||isCastleDoc(editor.doc);},
  current,
  scenePlan,
 };
}

/* The middle third of a line widened to `half` metres either side: a sewer's channel of
   standing water, as rings (one per segment). */
function ribbon(points,half){
 const out=[];
 for(let k=1;k<points.length;k++){
  const a=points[k-1],b=points[k],dx=b[0]-a[0],dy=b[1]-a[1],l=Math.hypot(dx,dy);
  if(l<.5)continue;
  const nx=-dy/l*half,ny=dx/l*half;
  out.push([[a[0]+nx,a[1]+ny],[b[0]+nx,b[1]+ny],[b[0]-nx,b[1]-ny],[a[0]-nx,a[1]-ny]]);
 }
 return out;
}
