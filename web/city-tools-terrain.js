/* SPDX-License-Identifier: MIT
 * CartoVox city builder: terrain tools (Delta V15). Add land or cut water, draw a river
 * or canal, raise a hill or sink a valley, draw a cliff or a contour, flatten ground,
 * import a heightmap, or fill water to a height (a sea level, or a flood from a point). Each is one intent.terrainEdits item in workstream B's own form
 * (cartovox-city-terrain-edit.js): {id, op, polygon | line | centre, kind?, width_m?,
 * radius?, amount_m?, drop_m?, side?, level_m?}. What an edit does to the ground is B's;
 * the engine plans again the districts it reaches. On a blank sheet before the first
 * plan, the ground shows each edit as it is drawn.
 */
import {TERRAIN_OPS,TERRAIN_OP,WATER_KINDS,nextId,eraseDrawings} from './city-editor.js';
import {Pen,ui} from './city-tools-overlay.js';
import {siteTools} from './city-tools-sites.js';
import {BRUSHES,groundStroke,fillPreview,FILL_MIN_AREA_M2} from './cartovox-city-terrain-edit.js';

/* A heightmap is kept small in the plan: the engine resamples it to the city grid. */
const HEIGHTMAP_SIDE=256;
/* A picture is decoded straight to that size, never at its own: a full-size decode of
 * a large heightmap (16,384 pixels a side is a gigabyte) could take the window's page
 * down. Its size is read first without decoding it, and a picture past this many
 * pixels is turned away, since even a scaled decode may pass through full size. */
const HEIGHTMAP_MAX_PIXELS=100e6;
/* And no side past this, as the message says: a 16,000 × 5,000 picture is under the
 * pixel cap but not a heightmap of at most 10,000 pixels a side. */
const HEIGHTMAP_MAX_EDGE=10000;
async function pictureSize(file){
 const url=URL.createObjectURL(file);
 try{
  const img=new Image();
  await new Promise((resolve,reject)=>{img.onload=resolve;img.onerror=reject;img.src=url;});
  return {width:img.naturalWidth,height:img.naturalHeight};
 }finally{URL.revokeObjectURL(url);}
}
const at=p=>[Math.round(p[0]*10)/10,Math.round(p[1]*10)/10];
const tenth=v=>Math.round(v*10)/10;

/* The lowest and highest ground of a field, metres, read once a field. */
const ranges=new WeakMap();
function heightRange(field){
 let found=ranges.get(field);
 if(!found){
  let lo=Infinity,hi=-Infinity;
  for(const v of field.height){if(v<lo)lo=v;if(v>hi)hi=v;}
  found={low:lo/10,high:hi/10};
  ranges.set(field,found);
 }
 return found;
}

// Preview the sampled ground path, without queuing a city plan or a
// separate vertex handle for every dab. Only release commits a reground.
const brushNames={raise:'Raise',lower:'Lower',smooth:'Smooth',roughen:'Roughen',flatten:'Flatten',
 land:'Land',water:'Water',forest:'Forest',river:'River',marsh:'Marsh',farm:'Farms',erase:'Erase drawings'};
function brushTool(ctx){
 const {t,settings}=ctx;
 const config=settings.groundBrush??={brush:'raise',radius:50,strength:.6,hardness:.5,coastLock:true};
 let pen=null,hover=null;
 function preview(){
  if(!hover)return;
  const layer=ctx.overlay.layers.draft;
  const {brush,radius,hardness,strength}=config;
  const colour=brush==='water'||brush==='river'?'#2685bc':brush==='farm'||brush==='forest'||brush==='marsh'?'#3f884f':'currentColor';
  const el=(kind,attrs)=>{
   const shape=document.createElementNS('http://www.w3.org/2000/svg',kind);
   for(const [key,value] of Object.entries(attrs))shape.setAttribute(key,value);
   layer.append(shape);
  };
  if(pen){
   const d='M'+pen.line.join('L')+'L'+hover;
   for(const scale of [1,hardness])if(scale>0)el('path',{d,fill:'none',stroke:colour,
    'stroke-width':radius*2*scale,'stroke-linecap':'round','stroke-linejoin':'round',opacity:.13+.25*strength});
  }
  el('circle',{cx:hover[0],cy:hover[1],r:radius,stroke:colour,fill:'none','stroke-width':ctx.view.mpp*1.5});
 }
 const clear=()=>{pen=null;hover=null;};
 function options(box){
  box.append(ui.choices([...BRUSHES,'erase'].map(id=>({id,label:t(brushNames[id]),title:t(id==='erase'?'Erase drawings':'Drag on the map to paint. Undo removes the whole stroke.')})),
   config.brush,v=>{config.brush=v;ctx.refreshOptions();ctx.overlay.drawDraft();},{label:t('Brush'),cls:'city-choices city-palette'}));
  for(const [key,label,min,max,step,hint] of [
   ['radius',t('Radius'),10,500,5,t('Set the reach of each dab in metres.')],
   ['strength',t('Strength'),.05,1,.05,t('Set how much the brush changes the ground.')],
   ['hardness',t('Hardness'),0,1,.05,t('Move right for a firmer edge.')],
  ]){
   if(config.brush==='erase'&&key!=='radius')continue;
   const track=document.createElement('span'),value=document.createElement('output');
   track.className='city-fill-height';
   const change=v=>{
    config[key]=v;
    value.textContent=key==='radius'?ctx.number(v)+' m':ctx.number(Math.round(v*100))+'%';
   };
   change(config[key]);
   const range=ui.range({min,max,step,value:config[key],label,onInput:v=>{change(v);ctx.overlay.drawDraft();}});
   range.title=hint;track.append(range,value);box.append(ui.field(label,track));
  }
  if(config.brush==='erase'){
   box.append(ui.note(t('Drag across strokes, outlines or markers to erase them. Locked items stay. Undo restores the whole pass.')));
   return;
  }
  const lock=ui.check(t('Lock coast'),config.coastLock,v=>{config.coastLock=v;});
  lock.title=t('Protect the sea while painting near the shore.');
  box.append(lock,ui.note(t('Drag on the map to paint. Undo removes the whole stroke.')));
 }
 return {options,preview,clear,
  hover(p){hover=p;},
  start(p){hover=p;pen=groundStroke(p,config.radius);ctx.overlay.drawDraft();},
  move(p){hover=p;pen?.move(p);},
  async end(p){
   if(!pen)return;
   const line=pen.finish(p);clear();
   const header=ctx.editor.doc.header,id=nextId(header,'terrainEdits');
   if(config.brush==='erase'){
    const command=eraseDrawings(header.intent,line,config.radius);
    if(command.commands.length)await ctx.run(command,t('Erase drawings'));
    else ctx.say(t('No unlocked drawings here.'));
    return;
   }
   const item={id,op:'stroke',...config,line,seed:header.seed>>>0};
   await ctx.run({type:'intent.add',collection:'terrainEdits',item},t(brushNames[config.brush]));
  },
 };
}

export function createTerrainTool(ctx){
 const brush=brushTool(ctx);
 const {t,settings}=ctx;
 let pen=null;
 const op=()=>TERRAIN_OP[settings.terrainOp];
 function penFor(){
  const shape=op().shape;
  if(!pen||pen.shape!==shape){pen=shape==='polygon'?new Pen({closed:true}):shape==='line'?new Pen({closed:false}):null;if(pen)pen.shape=shape;}
  return pen;
 }
 /* The edit's own figures, in the terrain edit's form (cartovox-city-terrain-edit.js). */
 function params(){
  const o=op(),out={};
  if(o.id==='water')out.kind=settings.waterKind;
  if(o.id==='river'||o.id==='canal')out.width_m=settings.terrainWidth[o.id];
  if(o.radius){out.radius=settings.terrainRadius;out.amount_m=Math.abs(settings.terrainHeight);}
  if(o.id==='cliff'){
   // The high side is on the author's left as they draw, so the ground drops to the right.
   out.drop_m=Math.max(.5,Math.abs(settings.terrainHeight));
   out.side=settings.terrainHeight>=0?'right':'left';
  }
  if(o.id==='contour')out.level_m=settings.contourLevel;
  if(o.id==='fill')Object.assign(out,{mode:settings.fillMode,level_m:fillLevel(),kind:settings.fillKind[settings.fillMode]});
  return out;
 }

 /* Fill water: the height it rises to (the author's, else a little over the lowest
  * ground, so an imported heightmap's black sea fills at once), the point a flood
  * rises from, and the outline it would fill, kept while nothing it reads changes. */
 let floodPoint=null,fillShown=null,fillNote=null,fillButton=null,fillFrame=0;
 function fillLevel(){
  if(Number.isFinite(settings.fillLevel))return settings.fillLevel;
  const field=ctx.ground?.();
  if(!field)return 0;
  const {low,high}=heightRange(field);
  return tenth(low+(high-low)*.05);
 }
 function fillSpec(){
  const mode=settings.fillMode;
  return mode==='flood'?(floodPoint?{mode,level_m:fillLevel(),point:floodPoint}:null):{mode,level_m:fillLevel()};
 }
 function fillOutline(){
  const field=ctx.ground?.(),spec=fillSpec();
  if(!field||!spec)return null;
  const key=JSON.stringify(spec);
  if(fillShown?.field!==field||fillShown.key!==key)fillShown={field,key,...fillPreview(field,spec)};
  return fillShown;
 }
 /* What the fill would do, said under its controls, and the Fill button ready or not. */
 function fillSays(){
  const shown=fillOutline();
  if(fillButton)fillButton.disabled=!shown?.rings.length;
  if(!fillNote)return;
  if(settings.fillMode==='flood'&&!floodPoint)fillNote.textContent=t('Click where the water goes.');
  else if(!shown?.rings.length)fillNote.textContent=t('Nothing fills at this height.');
  else fillNote.textContent=t('About {share}% of the sheet fills.',{share:ctx.number(Math.max(1,Math.round(shown.share*100)))});
 }
 /* A slider is followed once a frame, however fast it moves. */
 function fillMoved(){
  if(fillFrame)return;
  fillFrame=requestAnimationFrame(()=>{fillFrame=0;ctx.overlay.drawDraft();fillSays();});
 }
 async function commitFill(){
  const spec=fillSpec();
  if(!spec||!fillOutline()?.rings.length)return;
  await add(spec.point?{point:at(spec.point)}:{});
  floodPoint=null;
  fillMoved();
 }
 function fillOptions(box){
  const mode=settings.fillMode,field=ctx.ground?.();
  box.append(ui.choices([{id:'sea',label:t('Sea level')},{id:'flood',label:t('Flood from a point')}],mode,value=>{
   settings.fillMode=value;floodPoint=null;ctx.refreshOptions();ctx.overlay.drawDraft();
  },{label:t('Fill water')}));
  box.append(ui.choices(WATER_KINDS.map(k=>({id:k.id,label:t(k.label)})),settings.fillKind[mode],value=>{settings.fillKind[mode]=value;},{label:t('Water')}));
  const {low,high}=field?heightRange(field):{low:0,high:100};
  const lo=Math.floor(low),hi=Math.max(lo+1,Math.ceil(high)),span=hi-lo;
  const set=v=>{settings.fillLevel=tenth(v);number.value=String(settings.fillLevel);slider.value=String(settings.fillLevel);fillMoved();};
  const number=ui.number({min:-1000,max:3000,step:.1,value:fillLevel(),label:t('Water height'),onChange:set});
  const slider=ui.range({min:lo,max:hi,step:span<=50?.1:span<=500?.5:1,value:fillLevel(),label:t('Water height'),onInput:set});
  const controls=document.createElement('span');
  controls.className='city-fill-height';
  controls.append(number,slider);
  box.append(ui.field(t('Water height'),controls,{hint:t('metres; the ground here runs {low} to {high} m',{low:ctx.number(tenth(low)),high:ctx.number(tenth(high))})}));
  box.append(ui.note(mode==='sea'
   ?t('Everything at or below this height that reaches the edge of the sheet becomes water; higher ground stays land, islands too.')
   :t('Click a hollow: the ground round it below this height fills, stopping at higher ground.')));
  box.append(ui.note(t('Pools and islands under {area} m² are left out.',{area:ctx.number(FILL_MIN_AREA_M2)})));
  fillNote=ui.note('','city-note city-fill-note');
  fillNote.setAttribute('role','status');
  box.append(fillNote);
  fillButton=ui.button(t('Fill'),()=>commitFill(),{kind:'btn-primary'});
  box.append(fillButton);
  fillSays();
  ctx.overlay.drawDraft();
 }
 async function add(geometry){
  const o=op(),id=nextId(ctx.editor.doc.header,'terrainEdits');
  await ctx.run({type:'intent.add',collection:'terrainEdits',item:{id,op:o.id,...geometry,...params()}},t(o.label));
  ctx.editor.select({kind:'terrainEdits',id});
 }
 /* What became of a heightmap: said under its own picker, where the author chose the
  * file (the city settings' status line is off screen on a phone, and on a desktop far
  * from the Inspector). A file turned away is cleared from the picker. */
 let heightmapNote=null,heightmapInput=null;
 function heightmapSays(text,{rejected=false}={}){
  if(heightmapNote)heightmapNote.textContent=text;
  if(rejected&&heightmapInput)heightmapInput.value='';
 }
 async function importHeightmap(file){
  if(!file)return;
  heightmapSays('');
  const unreadable=()=>heightmapSays(t('That file is not an image CartoVox can read.'),{rejected:true});
  let size;
  try{size=await pictureSize(file);}catch{unreadable();return;}
  if(!(size.width>0&&size.height>0)){unreadable();return;}
  if(size.width>HEIGHTMAP_MAX_EDGE||size.height>HEIGHTMAP_MAX_EDGE||size.width*size.height>HEIGHTMAP_MAX_PIXELS){
   heightmapSays(t('That picture is too large to read here ({width} × {height} pixels). Use a heightmap of at most 10,000 pixels a side.',
    {width:ctx.number(size.width),height:ctx.number(size.height)}),{rejected:true});
   return;
  }
  const scale=Math.min(1,HEIGHTMAP_SIDE/Math.max(size.width,size.height));
  const cols=Math.max(1,Math.round(size.width*scale)),rows=Math.max(1,Math.round(size.height*scale));
  let bitmap;
  try{bitmap=await createImageBitmap(file,{resizeWidth:cols,resizeHeight:rows,resizeQuality:'medium'});}catch{unreadable();return;}
  const canvas=new OffscreenCanvas(cols,rows),g=canvas.getContext('2d');
  g.drawImage(bitmap,0,0,cols,rows);
  bitmap.close();
  if(cols<2||rows<2){unreadable();return;}
  const rgba=g.getImageData(0,0,cols,rows).data,values=new Array(cols*rows);
  for(let i=0;i<values.length;i++)values[i]=Math.round(.299*rgba[4*i]+.587*rgba[4*i+1]+.114*rgba[4*i+2]);
  const extent=ctx.editor.doc.header.frame.extent;
  await add({name:String(file.name||'').slice(0,80),cols,rows,values,extent:[...extent],low_m:settings.heightmapLow,high_m:settings.heightmapHigh});
 }
 return {
  id:'terrain',
  dragDraws:()=>!!settings.paintGround,
  dragStart:brush.start,dragMove:brush.move,dragEnd:brush.end,dragCancel:brush.clear,
  draft(){
   if(settings.paintGround){brush.preview();return null;}
   const o=op();
   if(o.id==='fill'){
    const shown=fillOutline();
    return shown?.rings.length||floodPoint?{points:[],hover:null,rings:shown?.rings||[],mark:floodPoint}:null;
   }
   if(o.shape==='point')return {points:[],hover:null,radius:settings.terrainRadius,...(this._hover?{hover:this._hover}:{})};
   const p=penFor();
   return p?p.draft():null;
  },
  async tap(p){
   if(settings.paintGround)return;
   const o=op();
   if(o.id==='fill'){
    if(settings.fillMode!=='flood')return;
    floodPoint=at(p);
    // A height under the ground clicked fills nothing: it comes up to just over it.
    const field=ctx.ground?.();
    if(field&&fillLevel()<field.heightAt(floodPoint))settings.fillLevel=tenth(field.heightAt(floodPoint)+1);
    ctx.refreshOptions();
    return;
   }
   if(o.shape==='point'){await add({centre:at(p)});return;}
   const pen=penFor();
   if(!pen)return;
   if(pen.tap(p,10*ctx.view.mpp))await this.finish();
  },
  hover(p){
   if(settings.paintGround){brush.hover(p);return;}
   if(op().id==='fill')return;
   if(op().shape==='point'){this._hover=p;return;}
   penFor()?.move(p);
  },
  async finish(){
   if(settings.paintGround)return;
   if(op().id==='fill'){await commitFill();return;}
   const pen=penFor();
   if(!pen?.ready)return;
   const points=pen.points.map(at);
   pen.clear();
   await add(op().shape==='polygon'?{polygon:points}:{line:points});
  },
  /* A shape still open when the city is planned is closed and kept, as Enter would:
     Generate city used to plan without it, as if it had never been drawn. */
  async finishShape(){if(op().id!=='fill'&&penFor()?.ready)await this.finish();},
  back(){penFor()?.back();},
  cancel(){
   if(settings.paintGround){brush.clear();return false;}
   if(op().id==='fill'){const had=!!floodPoint;floodPoint=null;if(had)fillMoved();return had;}
   const p=penFor(),had=!!p?.points.length;p?.clear();return had;
  },
  options(){
   const box=document.createDocumentFragment(),o=op();
   box.append(siteTools(ctx));
   const toggle=ui.button(settings.paintGround?t('Draw shapes'):t('Paint terrain'),()=>{
    settings.paintGround=!settings.paintGround;
    brush.clear();ctx.refreshOptions();ctx.overlay.drawDraft();
   },{title:settings.paintGround?t('Draw terrain with points, lines and polygons.'):t('Drag on the map to paint. Undo removes the whole stroke.')});
   box.append(toggle);
   if(settings.paintGround){brush.options(box);return box;}
   box.append(ui.choices(TERRAIN_OPS.map(x=>({id:x.id,label:t(x.label),advanced:x.advanced})),o.id,value=>{settings.terrainOp=value;pen=null;ctx.refreshOptions();ctx.overlay.drawDraft();},{label:t('Terrain tool'),cls:'city-choices city-palette'}));
   fillNote=null;fillButton=null;
   if(o.id==='fill'){fillOptions(box);return box;}
   if(o.id==='water')box.append(ui.choices(WATER_KINDS.map(k=>({id:k.id,label:t(k.label)})),settings.waterKind,value=>{settings.waterKind=value;},{label:t('Water')}));
   if(o.id==='river'||o.id==='canal')box.append(ui.field(t('Width'),ui.number({min:2,max:600,step:1,value:settings.terrainWidth[o.id],label:t('Width'),onChange:v=>{settings.terrainWidth[o.id]=v;}}),{hint:t('metres')}));
   if(o.radius){
    box.append(ui.field(t('Radius'),ui.number({min:20,max:5000,step:10,value:settings.terrainRadius,label:t('Radius'),onChange:v=>{settings.terrainRadius=v;}}),{hint:t('metres')}));
    const label=o.id==='lower'||o.id==='valley'?t('Depth'):t('Height');
    box.append(ui.field(label,ui.number({min:1,max:1500,step:1,value:Math.abs(settings.terrainHeight),label,onChange:v=>{settings.terrainHeight=v;}}),{hint:t('metres')}));
   }
   if(o.id==='cliff')box.append(ui.field(t('Height'),ui.number({min:-500,max:500,step:1,value:settings.terrainHeight,label:t('Height'),onChange:v=>{settings.terrainHeight=v;}}),{hint:t('metres; the high side is on your left as you draw')}));
   if(o.id==='contour')box.append(ui.field(t('Level'),ui.number({min:-500,max:5000,step:1,value:settings.contourLevel,label:t('Level'),onChange:v=>{settings.contourLevel=v;}}),{hint:t('metres above the sea')}));
   if(o.id==='heightmap'){
    const file=document.createElement('input');
    file.type='file';file.accept='image/png,image/jpeg,image/webp';
    file.addEventListener('change',()=>importHeightmap(file.files?.[0]));
    box.append(ui.field(t('Lowest'),ui.number({min:-500,max:5000,step:1,value:settings.heightmapLow,label:t('Lowest'),onChange:v=>{settings.heightmapLow=v;}}),{hint:t('metres, for black')}));
    box.append(ui.field(t('Highest'),ui.number({min:-500,max:9000,step:1,value:settings.heightmapHigh,label:t('Highest'),onChange:v=>{settings.heightmapHigh=v;}}),{hint:t('metres, for white')}));
    box.append(ui.field(t('Image'),file,{hint:t('It covers the whole sheet.')}));
    heightmapInput=file;
    heightmapNote=ui.note('','city-note city-heightmap-note');
    heightmapNote.setAttribute('role','status');
    box.append(heightmapNote);
   }else if(o.shape==='point')box.append(ui.note(t('Click where it goes.')));
   else box.append(ui.note(o.shape==='polygon'?t('Click the corners; click the first corner or press Enter to close it.'):t('Click points along it; double-click or press Enter to finish.')));
   return box;
  },
 };
}
