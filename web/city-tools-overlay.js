/* SPDX-License-Identifier: MIT
 * CartoVox city builder overlay (Delta V15): the author's plan drawn over the city view,
 * and the pointer routing every drawing tool shares.
 *
 * The overlay is one SVG over the tile canvas (city-view.js). Its shapes are in frame
 * metres inside one group whose transform follows the view, so a pan or a zoom changes
 * one attribute, however big the city: a million-person city and a village cost the
 * same per frame. Only intent (tens of shapes) and the selection are drawn here; the
 * city itself stays in the tiles. Markers that keep their size on screen (landmark
 * glyphs, labels) are re-scaled per frame, which is a loop over the few the author placed.
 *
 * Pointer routing: with the select tool the SVG lets the pointer through to the view
 * (drag pans, a click picks), except over the author's own shapes, which select and can
 * be dragged. With a drawing tool the SVG takes the pointer: a tap is the tool's, a drag
 * pans the view (unless the tool draws by dragging, as the lasso does), the wheel zooms.
 */
import {DISTRICT_TYPE,ROAD_CLASS,LANDMARK_KIND,TERRAIN_OP,fullIntent,featureLocks,districtRing,insideRing,nearestOnLine,movedTerrainEdit} from './city-editor.js';
import {wallOverWater} from './cartovox-city-art-works.js';
import {LIQUID_INKS} from './cartovox-city-art-ground.js';
import {openKeyholes} from './cartovox-city-terrain-edit.js';

import {intentSquareRing} from './cartovox-city-squares.js';
import {indexChunk,query} from './cartovox-city-index.js';
import {ringOf} from './cartovox-city-doc.js';

const SVG='http://www.w3.org/2000/svg';
const TAP_PX=4;

function el(name,attrs={},parent=null){
 const node=document.createElementNS(SVG,name);
 for(const [k,v] of Object.entries(attrs))if(v!==undefined&&v!==null)node.setAttribute(k,String(v));
 if(parent)parent.appendChild(node);
 return node;
}
const hasOutline=d=>(Array.isArray(d.boundary)&&d.boundary.length>=3)||(Array.isArray(d.polygon)&&d.polygon.length>=3);
const pathOf=(points,closed)=>points.length?'M'+points.map(p=>`${+p[0].toFixed(2)} ${+p[1].toFixed(2)}`).join('L')+(closed?'Z':''):'';

/* Map colours for what is not a district type (content, not chrome). */
const INK={wall:'#3b2f2a',gate:'#f3e7c9',arterial:'#f3e7c9',arterialCase:'#3b2f2a',plaza:'#e8d8a8',lock:'#e0a530',select:'#4fb3d9',land:'#7fa860',water:'#4a8fc0',hill:'#b0884f',cliff:'#5a4636',draft:'#4fb3d9'};

// Read the actual plan until the first edit. The existing intent commands
// then own the outline and its inverse, just as for a hand-drawn shape.
export function editRing(header,kind,id){
 const item=header.intent?.[kind]?.find(x=>x.id===id);
 if(kind==='planned'||kind==='districts'){
  const d=header.plan.districts.find(x=>x.id===id);
  return item?.polygon||(d&&hasOutline(d)?districtRing(d):null);
 }
 if(kind==='walls')return Array.isArray(item?.circuit)?item.circuit:header.plan.walls?.find(w=>w.id===id)?.ring;
 if(kind==='plazas'&&item)return intentSquareRing(item);
 return item?.polygon||item?.points||item?.line;
}

// A planner contour can have hundreds of samples a pixel apart. Expose
// more as we zoom, without simplifying the saved ring. Moving a grip
// carries the samples between it and its neighbours, tapering to zero.
function gripIndices(ring,kind,mpp){
 if(kind==='plazas'&&ring.length===40)return [0,10,20,30];
 if(ring.length<24)return ring.map((_,i)=>i);
 const result=[0],gap=24*mpp;
 const far=(a,b)=>Math.hypot(a[0]-b[0],a[1]-b[1])>=gap;
 for(let i=1;i<ring.length;i++)if(far(ring[i],ring[result.at(-1)])&&far(ring[i],ring[0]))result.push(i);
 return result.length>=3?result:[0,Math.floor(ring.length/3),Math.floor(2*ring.length/3)];
}

function movedRing(ring,kind,index,to,mpp){
 const grips=gripIndices(ring,kind,mpp);
 const moved=ring.slice(),slot=grips.indexOf(index);
 const round=n=>Math.round(n*100)/100;
 moved[index]=to.map(round);
 if(slot<0||grips.length===ring.length)return moved;
 for(const direction of [-1,1]){
  const end=grips[(slot+direction+grips.length)%grips.length];
  const count=((end-index)*direction+ring.length)%ring.length;
  for(let i=1;i<count;i++){
   const at=(index+i*direction+ring.length)%ring.length;
   moved[at]=ring[at].map((n,k)=>round(n+(to[k]-ring[index][k])*(1-i/count)));
  }
 }
 return moved;
}

export function vertexEdit(header,kind,id,index,to,mpp=0){
 const ring=editRing(header,kind,id);
 if(!ring?.[index])return null;
 const collection=kind==='planned'?'districts':kind;
 const item=header.intent?.[collection]?.find(x=>x.id===id);
 const rounded=p=>p.map(v=>Math.round(v*10)/10);
 let changes;
 if(kind==='plazas'){
  // Hold the opposite corner still. Keep rectangular plazas rectangular
  // in their own frame, and circular ones circular.
  const other=ring[(index+ring.length/2)%ring.length];
  const point=rounded(other.map((v,i)=>(v+to[i])/2));
  const dx=to[0]-other[0],dy=to[1]-other[1];
  const a=item.angle||0,c=Math.cos(a),s=Math.sin(a);
  if(['diamond','oval','octagon','rectangle'].includes(item.shape)){
   const span=Math.hypot(ring[index][0]-other[0],ring[index][1]-other[1]);
   changes={point,size:Math.max(20,Math.round((item.size||70)*Math.hypot(dx,dy)/span))};
  }else if(item.shape==='round')changes={point,size:Math.max(10,Math.round(Math.hypot(dx,dy)))};
  else{
   const length=Math.max(10,Math.round(Math.abs(dx*c+dy*s)));
   const width=Math.max(10,Math.round(Math.abs(dy*c-dx*s)));
   changes={point,size:Math.max(length,width),length:Math.max(length,width),width:Math.min(length,width),
    angle:length>=width?a:a+Math.PI/2};
  }
 }else{
  const key=collection==='districts'?'polygon':kind==='walls'?'circuit':item?.points?'points':item?.line?'line':'polygon';
  changes={[key]:['walls','planned','districts'].includes(kind)?movedRing(ring,kind,index,to,mpp)
   :ring.map((p,i)=>i===index?rounded(to):p)};
 }
 if(item)return {type:'intent.set',collection,id,changes};
 if(kind==='walls'){
  // The first hand-drawn circuit replaces the generated set. Keep the
  // other circuits in that same undoable command so none silently vanish.
  const walls=header.plan.walls.filter(w=>!w.citadel&&w.ring?.length);
  return {type:'batch',commands:walls.map(w=>({type:'intent.add',collection,item:{
   id:w.id,era:w.era,circuit:w.id===id?changes.circuit:w.ring,gates:'auto',ringRoad:true,towers_m:60,demolished:false
  }}))};
 }
 const d=header.plan.districts.find(x=>x.id===id);
 if(!d||kind!=='planned')return null;
 const type=DISTRICT_TYPE[d.type]||DISTRICT_TYPE.residential;
 return {type:'intent.add',collection,item:{id,type:type.id,pattern:type.pattern,density:type.density,locked:false,...changes}};
}

export function snapVertex(p,previous,reach,targets){
 let best={point:p,kind:null,distance:reach};
 for(const {points,kind,closed} of targets){
  if(!points?.length)continue;
  const hit=nearestOnLine(p,points,closed);
  if(hit.distance<=best.distance)best={...hit,kind};
 }
 if(best.kind||!previous)return best;
 const dx=p[0]-previous[0],dy=p[1]-previous[1],step=Math.PI/12;
 const a=Math.round(Math.atan2(dy,dx)/step)*step,c=Math.cos(a),s=Math.sin(a),r=c*dx+s*dy;
 const distance=Math.abs(dx*s-dy*c);
 return distance<=Math.min(reach,.08*r)?{point:[previous[0]+c*r,previous[1]+s*r],kind:'angle'}:best;
}

const indexed=new WeakMap(),freePoints=new WeakSet();
export function* snapTargets(overlay,p,r,skip){
 const {header}=overlay.editor.doc;
 for(const wall of header.plan.walls||[])if(wall.id!==skip)yield {kind:'wall',points:wall.ring,closed:true};
 for(const wall of header.intent?.walls||[])if(wall.id!==skip&&Array.isArray(wall.circuit))yield {kind:'wall',points:wall.circuit,closed:true};
 const field=overlay.ground();
 for(const water of [...(field?.water||[]),...(field?.salt||[])])yield {kind:'shore',points:water.polygon,closed:true};
 for(const road of header.intent?.arterials||[])if(road.id!==skip)yield {kind:'street',points:road.points};
 for(const d of header.plan.districts){
  const [x,y]=p,[l,t,h,b]=d.bbox;
  if(x+r<l||x-r>h||y+r<t||y-r>b)continue;
  const chunk=overlay.chunkOf(d.id);
  if(!chunk?.streets.count)continue;
  if(!indexed.has(chunk))indexed.set(chunk,indexChunk(chunk));
  for(const i of query(indexed.get(chunk),'streets',x-r,y-r,x+r,y+r))
   yield {kind:'street',points:ringOf(chunk,'streets',i)};
 }
}

export class CityOverlay extends EventTarget{
 /**
  * host: the view's element; view: a CityView; editor: a CityEditor;
  * featureShape(id) → {cls, ring} | null, the geometry of a chunk feature (for locks and the selection);
  * nameOf(id) → the city's name for a thing (names.json), or '';
  * ground() → the city's terrain field, or null (a drawn wall stops at its water).
  */
 constructor(host,{view,editor,featureShape,chunkOf=()=>null,outline=()=>true,nameOf=()=>'',ground=()=>null}){
  super();
  this.outline=outline;this.chunkOf=chunkOf;this.host=host;this.view=view;this.editor=editor;this.featureShape=featureShape;this.nameOf=nameOf;this.ground=ground;
  this.wallSplits=new Map();// a circuit's dry runs and water gates, by its points and its ground
  this.svg=el('svg',{class:'city-overlay','aria-hidden':'true'});
  host.appendChild(this.svg);
  this.world=el('g',{class:'city-overlay-world'},this.svg);
  this.layers={};
  for(const name of ['planned','districts','terrain','walls','arterials','plazas','locks','landmarks','selection','draft'])this.layers[name]=el('g',{'data-layer':name},this.world);
  this.grips=[];
  this.markers=[];// [node, point] kept a constant size on screen
  this.tool=null;this.drag=null;this.preview=null;
  view.addEventListener('viewport',()=>this.place());
  this._listen();
 }

 /** The tool that owns the pointer, or null for selecting. */
 setTool(tool){
  this.snapped=null;this.tool=tool;
  this.svg.classList.toggle('is-drawing',!!tool);
  this.draw();
 }

 /* ---- drawing ---------------------------------------------------------- */

 place(){
  const {mpp}=this.view,[cw,ch]=this.view.size,[cx,cy]=this.view.centre,s=1/mpp;
  this.world.setAttribute('transform',`matrix(${s} 0 0 ${s} ${cw/2-cx*s} ${ch/2-cy*s})`);
  for(const group of this.grips){
   if(group.mpp===mpp)continue;
   group.mpp=mpp;
   const {node,ring,kind,id}=group;
   node.replaceChildren();
   for(const i of gripIndices(ring,kind,mpp)){
    const p=ring[i];
    const g=el('g',{class:'city-ov-handle','data-handle':kind+':'+id+':'+i,
     transform:`translate(${p[0]} ${p[1]}) scale(${mpp})`},node);
    el('circle',{r:5},g);
   }
  }
  for(const [node,p] of this.markers)node.setAttribute('transform',`translate(${p[0]} ${p[1]}) scale(${mpp})`);
 }

 /** Redraw the plan. Called after every change; it walks the intent, never the city. */
 draw(){
  const header=this.editor.showing;
  // Drawn ground is filled while it is the subject (a sketch, or the terrain tool in
  // hand); over a planned city it is an outline, so the city shows through.
  this.svg.classList.toggle('is-ground',!!this.editor.doc?.sketch||this.tool?.id==='terrain');
  // The engine's district outlines show while districts are being edited or picked.
  this.svg.classList.toggle('is-districts',this.tool?.id==='district'||this.editor.selection?.kind==='districts');
  for(const layer of Object.values(this.layers))if(layer!==this.layers.draft)layer.replaceChildren();
  this.layers.selection.removeAttribute('transform');
  this.grips=[];
  this.markers=[];
  if(!header){this.place();return;}
  const intent=fullIntent(header.intent);
  const later=this._laterEras(intent);
  const sel=this.editor.selection;
  const faded=item=>item&&item.era&&later.has(item.era);
  // A planned city's names are placed by the map's label engine, round landmarks, squares
  // and each other; only a sketch, which has no plan yet, letters its own intent here.
  const ownLabels=!header.plan?.districts?.length;

  // Planned districts: the engine's outlines, quiet, with their names.
  const authoredById=new Map(intent.districts.map(d=>[d.id,d]));
  for(const d of header.plan.districts){
   // The road network is a chunk of its own, not ground a district covers; a town
   // planned whole has no outline but its box, which would read as a frame on the map.
   if(d.type==='network'||!hasOutline(d)||String(d.id).startsWith('shanty'))continue;
   const authored=authoredById.get(d.id),type=DISTRICT_TYPE[authored?.type];
   const ring=districtRing(d);
   el('path',{d:pathOf(ring,true),class:'city-ov-planned','data-district':d.id,
    fill:type?type.colour:'none','fill-opacity':type?.18:0,stroke:type?type.colour:'currentColor'},this.layers.planned);
  }
  for(const d of intent.districts){
   if(!Array.isArray(d.polygon)||d.polygon.length<3)continue;
   const type=DISTRICT_TYPE[d.type]||DISTRICT_TYPE.residential;
   const density=Math.max(0,Math.min(2,this.preview?.id===d.id?this.preview.density:(d.density??type.density)));
   el('path',{d:pathOf(d.polygon,true),class:'city-ov-district'+(d.locked?' is-locked':''),'data-pick':`districts:${d.id}`,
    fill:type.colour,'fill-opacity':(.12+.16*Math.min(1,density)).toFixed(3),stroke:type.colour,opacity:faded(d)?.2:1},this.layers.districts);
   if(ownLabels&&this.nameOf(d.id))this._label(centroid(d.polygon),this.nameOf(d.id),'city-ov-label',this.layers.districts);
  }
  for(const edit of intent.terrainEdits)this._terrain(edit);
  // Walls: drawn circuits, and the engine's circuits once it plans them.
  for(const wall of intent.walls){
   if(later.has(wall.era))continue;
   const planWall=header.plan.walls?.find(w=>w.id===wall.id);
   const ring=Array.isArray(wall.circuit)?wall.circuit:planWall?.ring;
   if(!ring)continue;
   // A wall stops at a river on a tower each side, with a chain across a river or a narrow
   // neck of a lake (as the map draws it, cartovox-city-art-works.js): its outline here is its dry runs, so it does not
   // hide the gap. The whole circuit still picks it. A bastioned trace's own moat is not
   // a crossing: its one closed outline is the wall.
   const split=planWall?.trace==='bastioned'?null:this._wallRuns(ring);
   if(planWall?.kasbah)el('path',{d:pathOf(ring,true),class:'city-ov-kasbah',fill:INK.plaza,'data-wall':wall.id},this.layers.walls);
   const cls='city-ov-wall'+(wall.demolished?' is-demolished':'');
   if(split)for(const run of split.runs)el('path',{d:pathOf(run.points,false),class:cls,stroke:INK.wall,'data-wall':wall.id},this.layers.walls);
   else el('path',{d:pathOf(ring,true),class:cls,stroke:INK.wall,'data-wall':wall.id},this.layers.walls);
   for(const c of split?.crossings||[])if(c.chain)el('path',{d:pathOf([c.a,c.b],false),class:'city-ov-chain',stroke:INK.wall},this.layers.walls);
   if(planWall?.trace!=='bastioned')for(const end of split?.runs.flatMap(run=>run.boom||[])||[])el('circle',{r:6,fill:INK.gate,stroke:INK.wall},this._marker(end,'city-ov-tower',this.layers.walls));
   el('path',{d:pathOf(ring,true),class:'city-ov-hit','data-pick':`walls:${wall.id}`},this.layers.walls);
   const gateMarks=Array.isArray(wall.gates)?wall.gates
    :(planWall?.trace==='bastioned'||planWall?.kasbah)?(planWall.gates||[]).map(g=>g.point):[];
   for(const gate of gateMarks)el('rect',{x:-5,y:-5,width:10,height:10,fill:INK.gate,stroke:INK.wall},this._marker(gate,'city-ov-gate',this.layers.walls));
  }
  // A finished city already draws its roads from the plan. The intent arterial is a
  // control line, not the street the planner built, so it is shown only while the
  // arterial tool (or a selected arterial) is in hand; a style's own line is never
  // drawn over its winding streets.
  const showRoads=this.tool?.id==='arterial'||sel?.kind==='arterials';
  for(const road of intent.arterials){
   if(road.points.length<2||String(road.id).startsWith('style-'))continue;
   const cls=ROAD_CLASS[road.class]||ROAD_CLASS.street;
   const d=pathOf(road.points,false);
   if(showRoads){
    el('path',{d,class:`city-ov-road-case is-${cls.id}`,stroke:INK.arterialCase},this.layers.arterials);
    el('path',{d,class:`city-ov-road is-${cls.id}`+(road.crossing&&road.crossing!=='none'?' is-crossing':''),stroke:INK.arterial},this.layers.arterials);
    if(road.locked)el('path',{d,class:'city-ov-lockline',stroke:INK.lock},this.layers.arterials);
   }
   el('path',{d,class:'city-ov-hit','data-pick':`arterials:${road.id}`},this.layers.arterials);
  }
  for(const plaza of intent.plazas){
   const half=(plaza.size||70)/2,[x,y]=plaza.point;
   // The square the planner actually made: its ring is the editing handle. The tint is
   // light enough that roads, names and buildings stay readable through it.
   const made=(header.plan?.squares||[]).find(q=>String(q.id)===String(plaza.id));
   const shape=made&&Array.isArray(made.ring)&&made.ring.length>=3
    ?el('path',{d:pathOf(made.ring,true)},this.layers.plazas)
    :plaza.shape&&plaza.shape!=='round'&&plaza.shape!=='square'
     ?el('path',{d:pathOf(intentSquareRing(plaza),true)},this.layers.plazas)
    :plaza.shape==='round'
     ?el('circle',{cx:x,cy:y,r:half},this.layers.plazas)
     :el('rect',{x:x-half,y:y-half,width:2*half,height:2*half},this.layers.plazas);
   shape.setAttribute('class','city-ov-plaza');shape.setAttribute('data-pick',`plazas:${plaza.id}`);
   shape.setAttribute('data-plaza',plaza.id);shape.setAttribute('fill',INK.plaza);shape.setAttribute('fill-opacity','.16');shape.setAttribute('stroke',INK.wall);
   if(faded(plaza))shape.setAttribute('opacity','.2');
   if(ownLabels&&this.nameOf(plaza.id))this._label([x,y+half],this.nameOf(plaza.id),'city-ov-label',this.layers.plazas,14);
  }
  for(const mark of intent.landmarks){
   const kind=LANDMARK_KIND[mark.kind]||LANDMARK_KIND.monument;
   const g=this._marker(mark.point,'city-ov-landmark',this.layers.landmarks);
   g.setAttribute('data-pick',`landmarks:${mark.id}`);
   if(faded(mark))g.setAttribute('opacity','.2');
   el('circle',{r:11},g);
   const glyph=el('text',{y:5,'text-anchor':'middle'},g);glyph.textContent=kind.glyph;
   if(ownLabels&&this.nameOf(mark.id)){const name=el('text',{y:27,'text-anchor':'middle',class:'city-ov-name'},g);name.textContent=this.nameOf(mark.id);}
  }
  // Locked streets and buildings, from their chunks.
  for(const id of featureLocks(header)){
   const shape=this.featureShape(id);
   if(shape)el('path',{d:pathOf(shape.ring,shape.cls!=='streets'),class:'city-ov-locked',stroke:INK.lock,fill:'none'},this.layers.locks);
  }
  if(this.tool?.id==='walls'&&!intent.walls.length){
   for(const wall of header.plan.walls||[])if(!wall.citadel&&wall.ring?.length)
    this._selection(header,intent,{kind:'walls',id:wall.id});
  }else this._selection(header,intent,sel);
  this.drawDraft();
  this.place();
 }

 _laterEras(intent){
  const k=this.editor.eraView;
  if(k===null||k===undefined)return new Set();
  return new Set(intent.eras.slice(k+1).map(e=>e.id));
 }

 _terrain(edit){
  const op=TERRAIN_OP[edit.op],layer=this.layers.terrain,pick=`terrainEdits:${edit.id}`;
  // While the preview tiles settle, keep the painted footprint on
  // the sheet between strokes and after an undo, at its real metre width.
  if(edit.op==='stroke'&&this.editor.doc?.sketch&&edit.line?.length){
   const stroke=['water','river'].includes(edit.brush)?INK.water:
    edit.brush==='farm'?DISTRICT_TYPE.farm.colour:['land','forest','marsh'].includes(edit.brush)?INK.land:INK.hill;
   const line=edit.line.length===1?[edit.line[0],edit.line[0]]:edit.line;
   el('path',{d:pathOf(line,false),class:'city-ov-water','data-brush':edit.brush,
    stroke,'stroke-width':edit.radius*2,opacity:.5+.5*edit.strength},layer);
   return;
  }
  if(!op)return;
  if(edit.polygon){
   const colour=edit.op==='water'?(LIQUID_INKS[edit.liquid]?.deep||INK.water):edit.op==='flatten'?INK.hill:INK.land;
   el('path',{d:pathOf(edit.polygon,true),class:`city-ov-terrain is-${edit.op}`,fill:colour,stroke:colour,'data-pick':pick},layer);
  }else if(edit.line){
   const d=pathOf(edit.line,false);
   if(edit.op==='river'||edit.op==='canal')el('path',{d,class:`city-ov-water is-${edit.op}`,stroke:INK.water,'stroke-width':edit.width_m||op.width},layer);
   else el('path',{d,class:`city-ov-terrain-line is-${edit.op}`,stroke:edit.op==='cliff'?INK.cliff:INK.hill},layer);
   el('path',{d,class:'city-ov-hit','data-pick':pick},layer);
  }else if(edit.centre){
   el('circle',{cx:edit.centre[0],cy:edit.centre[1],r:edit.radius||op.radius,class:`city-ov-terrain is-${edit.op}`,fill:INK.hill,stroke:INK.hill,'data-pick':pick},layer);
   const g=this._marker(edit.centre,'city-ov-landmark',layer);
   const glyph=el('text',{y:5,'text-anchor':'middle'},g);glyph.textContent=edit.op==='lower'?'−':'+';
  }else if(edit.op==='fill'){
   // A fill's water is where its ground put it: the bodies it made, by its id.
   const rings=this._fillRings(edit);
   if(rings.length)el('path',{d:rings.map(ring=>pathOf(ring,true)).join(''),class:'city-ov-terrain is-fill',fill:INK.water,stroke:INK.water,'fill-rule':'evenodd'},layer);
  }else if(edit.op==='heightmap'&&edit.extent){
   const [x,y,w,h]=edit.extent;
   el('rect',{x,y,width:w,height:h,class:'city-ov-terrain is-heightmap',fill:'none',stroke:INK.hill,'data-pick':pick},layer);
  }
 }

 _fillRings(edit){
  const field=this.ground?.();
  if(!field)return [];
  const own=b=>b.polygon&&(b.id===edit.id||b.id.startsWith(edit.id+'.'));
  return [...field.water,...(field.salt||[])].filter(own).flatMap(b=>openKeyholes(b.polygon));
 }

 _selection(header,intent,sel){
  const layer=this.layers.selection;
  if(!sel)return;
  const outline=(points,closed)=>el('path',{d:pathOf(points,closed),class:'city-ov-selected',stroke:INK.select},layer);
  if(sel.kind==='feature'){
   const shape=this.featureShape(sel.id);
   if(shape)outline(shape.ring,shape.cls!=='streets');
   // A plot's corners: drag one to reshape it (city-builder.js, a reshape-lot edit).
   if(shape?.cls==='lots')shape.ring.forEach((p,i)=>{
    const g=this._marker(p,'city-ov-handle',layer);
    g.setAttribute('data-handle',`lot|${sel.id}|${i}`);
    el('circle',{r:5},g);
   });
   return;
  }
  if(['planned','districts','walls','plazas'].includes(sel.kind)){
   const ring=editRing(header,sel.kind,sel.id);
   if(!ring)return;
   outline(ring,true).setAttribute('data-outline',sel.id);
   this.grips.push({node:el('g',{},layer),ring,kind:sel.kind,id:sel.id});
   return;
  }
  const item=(intent[sel.kind]||[]).find(x=>x.id===sel.id);
  if(!item)return;
  if(sel.kind==='terrainEdits')this._editBody(item,`terrainEdits:${item.id}`);
  if(sel.kind==='terrainEdits'&&item.op==='fill'){
   for(const ring of this._fillRings(item))outline(ring,true);
   if(item.point)el('circle',{r:16,class:'city-ov-ring'},this._marker(item.point,'city-ov-handle',layer));
   return;
  }
  const ring=item.polygon||item.points||item.line||(Array.isArray(item.circuit)?item.circuit:null);
  // Drawn water's frame: resize from a corner, stretch from a side, turn from the knob.
  const framed=sel.kind==='terrainEdits'&&item.op==='water'&&Array.isArray(item.polygon);
  if(framed)this._frame(item);
  if(ring){
   const closed=sel.kind!=='arterials'&&!(sel.kind==='terrainEdits'&&item.line);
   outline(ring,closed);
   // A painted shore has too many points to hold one by one: its frame reshapes it.
   if(framed&&ring.length>24)return;
   // Handles: drag one to move that point.
   ring.forEach((p,i)=>{
    const g=this._marker(p,'city-ov-handle',layer);
    g.setAttribute('data-handle',`${sel.kind}:${item.id}:${i}`);
    el('circle',{r:6},g);
   });
  }else if(item.point||item.centre){
   if(item.centre&&item.radius)outline(circleRing(item.centre,item.radius),true);
   const g=this._marker(item.point||item.centre,'city-ov-handle',layer);
   el('circle',{r:16,class:'city-ov-ring'},g);
  }
 }

 /* A selected terrain edit's ground, under its outline and handles: a click on it keeps
    it selected and a drag moves it (where it moves), however small the line or wide the
    water. A river is held across its own width, and a few pixels either side. */
 _editBody(item,pick){
  const layer=this.layers.selection,moves=movedTerrainEdit(item,0,0)?' is-movable':'';
  if(item.op==='fill'){
   const rings=this._fillRings(item);
   if(rings.length)el('path',{d:rings.map(ring=>pathOf(ring,true)).join(''),class:'city-ov-body'+moves,'fill-rule':'evenodd','data-pick':pick},layer);
  }else if(item.polygon)el('path',{d:pathOf(item.polygon,true),class:'city-ov-body'+moves,'data-pick':pick},layer);
  else if(item.line){
   const d=pathOf(item.line,false);
   if(item.width_m)el('path',{d,class:'city-ov-body-line'+moves,'stroke-width':item.width_m,'data-pick':pick},layer);
   el('path',{d,class:'city-ov-hit'+moves,'data-pick':pick},layer);
  }else if(item.centre)el('circle',{cx:item.centre[0],cy:item.centre[1],r:item.radius||0,class:'city-ov-body'+moves,'data-pick':pick},layer);
 }

 /* The frame round selected water: eight resize grips and a turning knob above it. */
 _frame(item){
  const layer=this.layers.selection,[x0,y0,x1,y1]=ringBox(item.polygon),mx=(x0+x1)/2,my=(y0+y1)/2;
  el('path',{d:pathOf([[x0,y0],[x1,y0],[x1,y1],[x0,y1]],true),class:'city-ov-frame',stroke:INK.select,fill:'none'},layer);
  const knob=[mx,y0-28*this.view.mpp];
  el('path',{d:pathOf([[mx,y0],knob],false),class:'city-ov-frame',stroke:INK.select},layer);
  const grips={nw:[x0,y0],n:[mx,y0],ne:[x1,y0],e:[x1,my],se:[x1,y1],s:[mx,y1],sw:[x0,y1],w:[x0,my],rotate:knob};
  for(const [mode,p] of Object.entries(grips)){
   const g=this._marker(p,`city-ov-handle city-ov-grip is-${mode}`,layer);
   g.setAttribute('data-handle',`xform|${item.id}|${mode}`);
   if(mode==='rotate')el('circle',{r:6},g);
   else el('rect',{x:-5,y:-5,width:10,height:10},g);
  }
 }

 _marker(point,cls,parent){
  const g=el('g',{class:cls},parent);
  this.markers.push([g,point]);
  return g;
 }
 _label(point,text,cls,parent,dy=0){
  const g=this._marker(point,cls,parent);
  const node=el('text',{y:dy,'text-anchor':'middle'},g);
  node.textContent=text;
  return g;
 }

 /** The tool's half-drawn shape. */
 drawDraft(){
  const layer=this.layers.draft;
  layer.replaceChildren();
  const draft=this.tool?.draft?.();
  if(!draft)return;
  // A fill's preview: the water it would make, and the point a flood rises from.
  if(draft.rings?.length)el('path',{d:draft.rings.flatMap(openKeyholes).map(ring=>pathOf(ring,true)).join(''),class:'city-ov-draft city-ov-fill',stroke:INK.draft,fill:INK.draft,'fill-opacity':.18,'fill-rule':'evenodd'},layer);
  if(draft.mark){
   const g=el('g',{class:'city-ov-snap'},layer);
   g.setAttribute('transform',`translate(${draft.mark[0]} ${draft.mark[1]}) scale(${this.view.mpp})`);
   el('circle',{r:9},g);
  }
  // The Measure tool's line: along the streets and walls its points hold to.
  if(draft.line?.length>1)el('path',{d:pathOf(draft.line,false),class:'city-ov-measure',stroke:INK.draft,fill:'none'},layer);
  const pts=draft.line?[]:draft.hover?[...draft.points,draft.hover]:draft.points;
  if(pts.length>1)el('path',{d:pathOf(pts,draft.closed&&pts.length>2),class:'city-ov-draft',stroke:INK.draft,fill:draft.closed?INK.draft:'none','fill-opacity':draft.closed?.12:0,'stroke-width':draft.width||null},layer);
  for(const p of draft.points){
   const g=el('g',{class:'city-ov-handle'},layer);
   g.setAttribute('transform',`translate(${p[0]} ${p[1]}) scale(${this.view.mpp})`);
   el('circle',{r:4},g);
  }
  if(draft.radius&&draft.hover)el('circle',{cx:draft.hover[0],cy:draft.hover[1],r:draft.radius,class:'city-ov-draft',stroke:INK.draft,fill:'none'},layer);
  const snap=draft.snapped||this.snapped;
  if(snap){
   const g=el('g',{class:'city-ov-snap'},layer);
   g.setAttribute('transform',`translate(${snap[0]} ${snap[1]}) scale(${this.view.mpp})`);
   el('circle',{r:9},g);
  }
 }

 /** Show a district's density while its slider moves, before the change is kept. */
 setPreview(preview){this.preview=preview;this.draw();}

 /* ---- pointer ---------------------------------------------------------- */

 _snap(p,event,handle){
  this.snapped=null;
  if(event.altKey){freePoints.add(p);return p;}
  const [kind,id,index]=handle?.split(':')||[];
  if(handle&&!['planned','districts','walls','plazas','arterials'].includes(kind))return p;
  if(!handle&&!(this.tool?.id==='walls'||this.tool?.id==='arterial'||this.tool?.id==='district'&&this.outline()))return p;
  const ring=handle?editRing(this.editor.doc.header,kind,id):this.tool.draft()?.points;
  const previous=handle?ring?.[Number(index)-1]||ring?.at(-1):ring?.at(-1);
  const reach=6*this.view.mpp;
  const hit=snapVertex(p,previous,reach,snapTargets(this,p,reach,id));
  if(hit.kind)this.snapped=hit.point;
  return hit.point;
 }
 _point(event){
  const r=this.host.getBoundingClientRect();
  return {sx:event.clientX-r.left,sy:event.clientY-r.top};
 }
 _listen(){
  const svg=this.svg;
  svg.addEventListener('pointerdown',event=>{
   if(event.button!==0&&event.pointerType==='mouse')return;
   const {sx,sy}=this._point(event),p=this.view.toFrame(sx,sy);
   const handle=event.target.closest?.('[data-handle]')?.getAttribute('data-handle');
   const pick=event.target.closest?.('[data-pick]')?.getAttribute('data-pick');
   if(!this.tool&&!handle&&!pick)return;
   event.preventDefault();
   svg.setPointerCapture(event.pointerId);
   // A tool that keeps the selection in hand (the Lake and River tools) lets its handles
   // and its body be dragged as the Select tool does. Alt makes the drag a copy.
   this.drag={id:event.pointerId,sx,sy,lastX:sx,lastY:sy,moved:0,start:p,handle,pick,tool:!!this.tool&&!(this.tool.movesSelection&&(handle||pick&&this._movable(pick))),alt:event.altKey};
   if(this.tool&&this.tool.dragDraws?.(event))this.drag.drawing=this.tool.dragStart(p)!==false;
  });
  svg.addEventListener('pointermove',event=>{
   const {sx,sy}=this._point(event),p=this.view.toFrame(sx,sy),drag=this.drag;
   if(!drag||drag.id!==event.pointerId){
    if(this.tool?.hover){this.tool.hover(this._snap(p,event));this.drawDraft();}
    return;
   }
   drag.moved+=Math.abs(sx-drag.lastX)+Math.abs(sy-drag.lastY);
   const dx=sx-drag.lastX,dy=sy-drag.lastY;
   drag.lastX=sx;drag.lastY=sy;
   if(drag.drawing){this.tool.dragMove(p);this.drawDraft();return;}
   if(drag.moved<=TAP_PX)return;
   if(drag.handle||(!drag.tool&&drag.pick&&this._movable(drag.pick))){
    drag.moving=true;
    this.dispatchEvent(new CustomEvent('moving',{detail:{target:drag.handle?{handle:drag.handle}:{pick:drag.pick},from:drag.start,to:drag.handle?this._snap(p,event,drag.handle):p}}));
    return;
   }
   this.view.panBy(dx,dy);
  });
  const end=event=>{
   const drag=this.drag;
   if(!drag||drag.id!==event.pointerId)return;
   this.drag=null;
   const {sx,sy}=this._point(event),p=this.view.toFrame(sx,sy);
   if(event.type==='pointercancel'){if(drag.drawing)this.tool.dragCancel?.();this.draw();return;}
   // A press that never moved is a click, to a tool that paints by dragging and places by clicking.
   if(drag.drawing&&drag.moved<=TAP_PX&&this.tool.tapsWhenStill){this.tool.dragCancel?.();this.tool.tap(p,event);this.drawDraft();return;}
   if(drag.drawing){this.tool.dragEnd(p);this.drawDraft();return;}
   if(drag.moving){
    const copy=drag.alt&&!drag.handle;
    this.dispatchEvent(new CustomEvent(copy?'copied':'moved',{detail:{target:drag.handle?{handle:drag.handle}:{pick:drag.pick},from:drag.start,to:drag.handle?this._snap(p,event,drag.handle):p}}));
    return;
   }
   if(drag.moved>TAP_PX)return;
   if(this.tool&&drag.tool){this.tool.tap(this._snap(p,event),event);this.drawDraft();return;}
   if(drag.pick)this.dispatchEvent(new CustomEvent('choose',{detail:{pick:drag.pick,point:p}}));
  };
  svg.addEventListener('pointerup',end);
  svg.addEventListener('pointercancel',end);
  svg.addEventListener('dblclick',event=>{if(this.tool?.finish){event.preventDefault();this.tool.finish();this.drawDraft();}});
 }
 _movable(pick){
  if(/^(plazas|landmarks):/.test(pick))return true;
  // A terrain edit moves once it is selected: a drag across unselected water pans. So
  // does a district the author painted.
  const sel=this.editor.selection;
  if(sel?.kind==='districts'&&pick===`districts:${sel.id}`)return Array.isArray(this.editor.selected()?.polygon);
  return sel?.kind==='terrainEdits'&&pick===`terrainEdits:${sel.id}`&&!!movedTerrainEdit(this.editor.selected(),0,0);
 }

 /** Move a dragged marker on screen before the move is kept (no command yet). */
 showMove(target,to,from=null){
  // A selected terrain edit moves whole: its outline, its handles and its ground.
  if(target.handle?.startsWith('xform|')&&from){
   const [,id,mode]=target.handle.split('|'),item=this.editor.selected();
   if(!item?.polygon||item.id!==id)return;
   const ring=transformRing(item.polygon,mode,to);
   for(const path of this.layers.selection.querySelectorAll('.city-ov-selected,.city-ov-body'))path.setAttribute('d',pathOf(ring,true));
   for(const g of this.layers.selection.querySelectorAll('[data-handle^="xform|"]'))g.style.visibility='hidden';
   return;
  }
  if((target.pick?.startsWith('terrainEdits:')||target.pick?.startsWith('districts:'))&&from){
   this.layers.selection.setAttribute('transform',`translate(${to[0]-from[0]} ${to[1]-from[1]})`);
   return;
  }
  if(target.handle){
   const [kind,id,index]=target.handle.split(':');
   const ring=editRing(this.editor.doc.header,kind,id);
   if(ring){
    const points=kind==='plazas'?intentSquareRing({...this.editor.selected(),...vertexEdit(this.editor.doc.header,kind,id,+index,to).changes})
     :['walls','planned','districts'].includes(kind)?movedRing(ring,kind,+index,to,this.view.mpp)
     :ring.map((p,i)=>i===+index?to:p);
    const path=this.layers.selection.querySelector(`[data-outline="${CSS.escape(id)}"]`)||this.layers.selection.querySelector('path');
    path?.setAttribute('d',pathOf(points,kind!=='arterials'&&kind!=='terrainEdits'));
   }
   const node=this.svg.querySelector(`[data-handle="${CSS.escape(target.handle)}"]`);
   if(node)node.setAttribute('transform',`translate(${to[0]} ${to[1]}) scale(${this.view.mpp})`);
   return;
  }
  const node=this.svg.querySelector(`[data-pick="${CSS.escape(target.pick)}"]`);
  if(!node)return;
  const entry=this.markers.find(([n])=>n===node);
  if(entry){entry[1]=to;node.setAttribute('transform',`translate(${to[0]} ${to[1]}) scale(${this.view.mpp})`);}
  else if(node.tagName==='rect'){const w=Number(node.getAttribute('width'));node.setAttribute('x',to[0]-w/2);node.setAttribute('y',to[1]-w/2);}
  else if(node.tagName==='circle'){node.setAttribute('cx',to[0]);node.setAttribute('cy',to[1]);}
 }

 /** What of the author's plan lies under a frame point: an authored district first, then a planned one. */
 districtAt(p){
  const header=this.editor.doc?.header;
  if(!header)return null;
  const intent=fullIntent(header.intent);
  for(let i=intent.districts.length-1;i>=0;i--){
   const d=intent.districts[i];
   if(Array.isArray(d.polygon)&&d.polygon.length>=3&&insideRing(p,d.polygon))return {kind:'districts',id:d.id};
  }
  for(const d of header.plan.districts)if(d.type!=='network'&&insideRing(p,districtRing(d))){
   return intent.districts.some(x=>x.id===d.id)?{kind:'districts',id:d.id}:{kind:'planned',id:d.id};
  }
  return null;
 }
 /* A circuit's dry runs and the water it crosses, or null where it crosses none. Kept
    by the circuit's points and the ground, so a redraw (every edit) reads the water once. */
 _wallRuns(ring){
  const field=this.ground?.();
  if(!field?.water?.length)return null;
  const key=JSON.stringify(ring);
  let found=this.wallSplits.get(key);
  if(!found||found.field!==field){
   const split=wallOverWater({id:'overlay',points:ring,closed:true,width:4},field);
   found={field,split:split.runs.length===1&&split.runs[0].closed?null:split};
   if(this.wallSplits.size>64)this.wallSplits.clear();
   this.wallSplits.set(key,found);
  }
  return found.split;
 }

 /** The nearest point on a wall's drawn circuit, within `reach` metres. */
 wallPointNear(wall,p,reach){
  if(!Array.isArray(wall.circuit))return null;
  const near=nearestOnLine(p,wall.circuit,true);
  return near.distance<=reach?near.point:null;
 }
}

/* A circle as a ring of 48 points, for a hill's outline. */
function circleRing(centre,radius){
 return Array.from({length:48},(_,i)=>[centre[0]+radius*Math.cos(i*Math.PI/24),centre[1]+radius*Math.sin(i*Math.PI/24)]);
}

function centroid(ring){
 let x=0,y=0;
 for(const p of ring){x+=p[0];y+=p[1];}
 return [x/ring.length,y/ring.length];
}

/* ---- what every drawing tool shares ------------------------------------ */

/**
 * A pen: points placed by taps, a rubber band to the pointer, Backspace takes the last
 * point back. `closed` pens make polygons (a tap on the first point closes them).
 */
export class Pen{
 constructor({closed=false,min=closed?3:2,snap=null}={}){
  this.closed=closed;this.min=min;this.snap=snap;
  this.points=[];this.hover=null;this.snapped=null;
 }
 _snap(p){
  if(!this.snap||freePoints.has(p)){this.snapped=null;return p;}
  const hit=this.snap(p);
  this.snapped=hit.kind?hit.point:null;
  return hit.point;
 }
 /** Returns true when the tap closed the shape. */
 tap(p,closeReach){
  if(!freePoints.has(p)&&this.closed&&this.points.length>=this.min&&Math.hypot(p[0]-this.points[0][0],p[1]-this.points[0][1])<=closeReach)return true;
  this.points.push(this._snap(p));
  return false;
 }
 move(p){this.hover=this._snap(p);}
 back(){this.points.pop();}
 clear(){this.points=[];this.hover=null;this.snapped=null;}
 get ready(){return this.points.length>=this.min;}
 draft(extra={}){return this.points.length?{points:this.points,hover:this.hover,closed:this.closed,snapped:this.snapped,...extra}:null;}
}

/* ---- small form builders, shared by the tool options and the inspector --- */

export const ui={
 /** A labelled control. */
 field(label,control,{depth=null,hint=null}={}){
  const wrap=document.createElement('label');
  wrap.className='city-field';
  if(depth)wrap.dataset.depth=depth;
  const text=document.createElement('span');
  text.textContent=label;
  wrap.append(text,control);
  if(hint){const small=document.createElement('small');small.textContent=hint;wrap.append(small);}
  return wrap;
 },
 select(options,value,onChange,{name=null}={}){
  const node=document.createElement('select');
  if(name)node.name=name;
  for(const option of options){
   const o=document.createElement('option');
   o.value=option.id;o.textContent=option.label;
   if(option.advanced)o.dataset.depth='advanced';
   node.append(o);
  }
  node.value=value;
  node.addEventListener('change',()=>onChange(node.value));
  return node;
 },
 range({min,max,step,value,onInput,onChange,label}){
  const node=document.createElement('input');
  Object.assign(node,{type:'range',min,max,step,value});
  if(label)node.setAttribute('aria-label',label);
  node.addEventListener('input',()=>onInput?.(Number(node.value)));
  node.addEventListener('change',()=>onChange?.(Number(node.value)));
  return node;
 },
 number({min,max,step,value,onChange,label}){
  const node=document.createElement('input');
  Object.assign(node,{type:'number',min,max,step,value});
  if(label)node.setAttribute('aria-label',label);
  node.addEventListener('change',()=>{const v=Number(node.value);if(Number.isFinite(v))onChange(Math.max(min,Math.min(max,v)));});
  return node;
 },
 text({value,maxLength=80,onChange,label,placeholder=''}){
  const node=document.createElement('input');
  Object.assign(node,{type:'text',value:value||'',maxLength,placeholder});
  if(label)node.setAttribute('aria-label',label);
  node.addEventListener('change',()=>onChange(node.value.trim()));
  return node;
 },
 check(label,checked,onChange,{depth=null}={}){
  const wrap=document.createElement('label');
  wrap.className='city-check';
  if(depth)wrap.dataset.depth=depth;
  const box=document.createElement('input');
  box.type='checkbox';box.checked=!!checked;
  box.addEventListener('change',()=>onChange(box.checked));
  const text=document.createElement('span');text.textContent=label;
  wrap.append(box,text);
  return wrap;
 },
 button(label,onClick,{kind='btn-ghost',title=null,depth=null}={}){
  const node=document.createElement('button');
  node.type='button';node.className=`btn ${kind}`;node.textContent=label;
  if(title)node.title=title;
  if(depth)node.dataset.depth=depth;
  node.addEventListener('click',onClick);
  return node;
 },
 /** A row of toggle buttons, one pressed. options: [{id, label, swatch?, advanced?}]. */
 choices(options,value,onChange,{label,cls='city-choices'}={}){
  const group=document.createElement('div');
  group.className=cls;group.setAttribute('role','group');
  if(label)group.setAttribute('aria-label',label);
  for(const option of options){
   const node=document.createElement('button');
   node.type='button';node.className='city-choice';node.dataset.value=option.id;
   node.setAttribute('aria-pressed',String(option.id===value));
   if(option.advanced)node.dataset.depth='advanced';
   if(option.swatch){const dot=document.createElement('span');dot.className='city-swatch';dot.style.background=option.swatch;node.append(dot);}
   const text=document.createElement('span');text.textContent=option.label;node.append(text);
   if(option.title)node.title=option.title;
   node.addEventListener('click',()=>{
    for(const other of group.children)other.setAttribute('aria-pressed',String(other===node));
    onChange(option.id);
   });
   group.append(node);
  }
  return group;
 },
 note(text,cls='city-note'){
  const p=document.createElement('p');p.className=cls;p.textContent=text;return p;
 },
};

// Transform the native intent geometry, including hand-placed wall gates.
// A point landmark has no orientation, and a round square has no corners.
export function transformIntent(item, dx, dy, degrees=0){
 const rad=degrees*Math.PI/180,c=Math.cos(rad),s=Math.sin(rad);
 const key=item.polygon?'polygon':item.points?'points':item.line?'line':'circuit';
 const points=item[key];
 const [cx,cy]=item.point||item.centre||centroid(points);
 const round=n=>Math.round(n*100)/100;
 const move=([x,y])=>[round(cx+dx+(x-cx)*c-(y-cy)*s),round(cy+dy+(x-cx)*s+(y-cy)*c)];
 if(item.point)return {point:move(item.point),...(degrees?{angle:(item.angle||0)+rad}:{})};
 if(item.centre&&!points)return {centre:move(item.centre)};
 return {[key]:points.map(move),...(Array.isArray(item.gates)?{gates:item.gates.map(move)}:{})};
}

export function authorCommands({editor,view,run,nextId,t}){
 let clipboard=null,pastes=0;
 function authored(){
  const kind=editor.selection?.kind,item=editor.selected();
  if(!item||!['districts','plazas','arterials','walls','landmarks','terrainEdits'].includes(kind))return null;
  if(kind==='districts'&&!item.polygon)return null;
  // Drawn ground that is a shape, a line or a point copies; a fill or a heightmap is
  // the sheet's, not a place.
  if(kind==='terrainEdits'&&!(item.polygon||item.line||item.centre))return null;
  if(kind==='walls'&&!Array.isArray(item.circuit)){
   const circuit=editRing(editor.doc.header,kind,item.id);
   return circuit?{kind,item:{...item,circuit}}:null;
  }
  return {kind,item};
 }
 function copy(){
  const source=authored();
  if(!source)return false;
  clipboard=structuredClone(source);
  pastes=0;
  return true;
 }
 async function insert(source,count,label){
  if(!source||!editor.doc)return;
  const {kind,item}=source,id=nextId(editor.doc.header,kind);
  // A copy of a lake or a district lands beside it, clear of it.
  const shape=item.polygon||item.line;
  const across=shape?(([x0,y0,x1,y1])=>Math.min(x1-x0,y1-y0)*.6)(ringBox(shape)):0;
  const offset=Math.max(12*view.mpp,item.size||0,across)*count;
  const moved=transformIntent(item,offset,offset);
  const result=await run({type:'intent.add',collection:kind,item:{...item,...moved,id}},label);
  if(result)editor.select({kind,id});
 }
 function remove(){
  const source=authored();
  if(source)return run({type:'intent.remove',collection:source.kind,id:source.item.id},t('Delete'));
 }
 function change(dx,dy,degrees){
  const source=authored();
  if(!source)return;
  const {kind,item}=source;
  if(degrees&&(kind==='landmarks'||item.shape==='round'))return;
  return run({type:'intent.set',collection:kind,id:item.id,changes:transformIntent(item,dx,dy,degrees)},
   t(degrees?'Rotate selection':'Move'));
 }
 /* A copy of `source` (the selection) moved to where an Alt+drag dropped it. */
 async function copyTo(kind,item,changes){
  if(!editor.doc)return;
  const id=nextId(editor.doc.header,kind);
  const result=await run({type:'intent.add',collection:kind,item:{...structuredClone(item),...changes,id}},t('Copy a place'));
  if(result)editor.select({kind,id});
 }
 const commands={copy,remove,cut:()=>{if(copy())return remove();},paste:()=>insert(clipboard,++pastes,t('Paste')),
  duplicate:()=>insert(authored(),1,t('Duplicate')),rotate:degrees=>change(0,0,degrees),nudge:(dx,dy)=>change(dx,dy,0)};
 // Not canvas commands (cartovox-canvas.js holds that list): the page's own.
 Object.defineProperties(commands,{canPaste:{value:()=>!!clipboard},copyTo:{value:copyTo}});
 return commands;
}

/* A ring's box: [x0, y0, x1, y1]. */
export function ringBox(ring){
 let a=Infinity,b=Infinity,c=-Infinity,d=-Infinity;
 for(const p of ring){if(p[0]<a)a=p[0];if(p[1]<b)b=p[1];if(p[0]>c)c=p[0];if(p[1]>d)d=p[1];}
 return [a,b,c,d];
}

/**
 * A ring resized, stretched or turned by one of its frame's grips dragged to `to`
 * (frame metres): a corner scales from the opposite corner, a side stretches from the
 * opposite side, `rotate` turns it about its middle. Never thinner than a metre, never
 * turned inside out. Rounded to a tenth of a metre.
 */
export function transformRing(ring,mode,to){
 const [x0,y0,x1,y1]=ringBox(ring),mx=(x0+x1)/2,my=(y0+y1)/2,r=v=>Math.round(v*10)/10;
 if(mode==='rotate'){
  const a=Math.atan2(to[1]-my,to[0]-mx)+Math.PI/2,c=Math.cos(a),s=Math.sin(a);
  return ring.map(([x,y])=>[r(mx+(x-mx)*c-(y-my)*s),r(my+(x-mx)*s+(y-my)*c)]);
 }
 const west=mode.includes('w'),east=mode.includes('e'),north=mode.includes('n'),south=mode.includes('s');
 const ax=west?x1:x0,ay=north?y1:y0;
 const span=(lo,hi,v,fromHigh)=>Math.max(1,fromHigh?v-lo:hi-v);
 const sx=west||east?span(ax,ax,to[0],east)/Math.max(1e-6,x1-x0):1;
 const sy=north||south?span(ay,ay,to[1],south)/Math.max(1e-6,y1-y0):1;
 return ring.map(([x,y])=>[r(ax+(x-ax)*sx),r(ay+(y-ay)*sy)]);
}
