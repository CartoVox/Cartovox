/* SPDX-License-Identifier: MIT
 * CartoVox city builder: layers drawn over the city's tiles (Delta V15).
 *
 * A FrameLayer is one SVG over the tile canvas, its shapes in frame metres inside a group
 * whose transform follows the view, as the author's plan is drawn (city-tools-overlay.js):
 * a pan or a zoom changes one attribute. It sits under the view's own furniture (scale
 * bar, compass) and the author's plan, and never takes the pointer.
 *
 * SupplyLayer draws the city's countryside fields (the land budget's, city-supply.js) and
 * its water network: conduits and aqueducts as lines, and the springs, wells, cisterns,
 * fountains and the water-wheel lift as marks of a fixed size on screen.
 */
const SVG='http://www.w3.org/2000/svg';

export const pathOf=(rings,closed=true)=>rings.filter(r=>r&&r.length>=2)
 .map(r=>'M'+r.map(p=>`${+p[0].toFixed(1)} ${+p[1].toFixed(1)}`).join('L')+(closed?'Z':'')).join('');

export function svgNode(name,attrs={},parent=null){
 const node=document.createElementNS(SVG,name);
 for(const [k,v] of Object.entries(attrs))if(v!==undefined&&v!==null)node.setAttribute(k,String(v));
 if(parent)parent.appendChild(node);
 return node;
}

export class FrameLayer{
 constructor(view,className){
  this.view=view;
  this.svg=svgNode('svg',{class:`city-frame-layer ${className}`,'aria-hidden':'true'});
  this.world=svgNode('g',{},this.svg);
  view.host.insertBefore(this.svg,view.overlay||null);
  // Marks a fixed size on screen: [node, point, pixels].
  this.marks=[];
  this.svg.hidden=true;
  view.addEventListener('viewport',()=>this.place());
 }
 place(){
  const {mpp}=this.view,[cw,ch]=this.view.size,[cx,cy]=this.view.centre,s=1/mpp;
  this.world.setAttribute('transform',`matrix(${s} 0 0 ${s} ${cw/2-cx*s} ${ch/2-cy*s})`);
  for(const [node,p] of this.marks)node.setAttribute('transform',`translate(${p[0]} ${p[1]}) scale(${mpp})`);
 }
 clear(){this.world.replaceChildren();this.marks=[];this.svg.hidden=true;}
 /** A group at `point` drawn in screen pixels. */
 mark(point,attrs={}){
  const g=svgNode('g',attrs,this.world);
  this.marks.push([g,point]);
  return g;
 }
}

/* Map colours for water and fields (content, not chrome). */
const INK={field:'#c9a227',fieldFill:'#e8cf6a',conduit:'#2f7fb5',aqueduct:'#5d6f7d',fountain:'#2f9fd0',well:'#30536b',spring:'#3aa37a',cistern:'#4c7d9c',lift:'#7a5a3a',edge:'#ffffff'};
const SOURCE_MARK={fountain:'circle',well:'circle',spring:'circle',cistern:'square'};

export class SupplyLayer extends FrameLayer{
 constructor(view){
  super(view,'city-supply-layer');
  this.fields=null;this.water=null;
 }
 /** Show the land budget's fields (rings), the water network's features, either or neither. */
 show({fields=this.fields,water=this.water}={}){
  this.fields=fields;this.water=water;
  this.world.replaceChildren();this.marks=[];
  this.svg.hidden=!fields&&!water;
  if(fields?.length){
   svgNode('path',{d:pathOf(fields.map(f=>f.ring)),fill:INK.fieldFill,'fill-opacity':'.35',stroke:INK.field,'stroke-width':'1.5',
    'vector-effect':'non-scaling-stroke','data-supply':'fields'},this.world);
  }
  if(water?.length){
   const lines=role=>water.filter(f=>f.geometry.type==='LineString'&&(f.properties.role==='aqueduct')===(role==='aqueduct')).map(f=>f.geometry.coordinates);
   const pipes=lines('conduit'),aqueducts=lines('aqueduct');
   if(aqueducts.length)svgNode('path',{d:pathOf(aqueducts,false),fill:'none',stroke:INK.aqueduct,'stroke-width':'5','vector-effect':'non-scaling-stroke','stroke-linecap':'round','data-supply':'aqueducts'},this.world);
   if(pipes.length)svgNode('path',{d:pathOf(pipes,false),fill:'none',stroke:INK.conduit,'stroke-width':'2.5','stroke-dasharray':'6 3','vector-effect':'non-scaling-stroke','data-supply':'conduits'},this.world);
   for(const f of water){
    if(f.geometry.type!=='Polygon')continue;
    const ring=f.geometry.coordinates[0],kind=f.properties.role==='conduit-head'?'lift':f.properties.kind;
    const at=[ring.reduce((s,p)=>s+p[0],0)/ring.length,ring.reduce((s,p)=>s+p[1],0)/ring.length];
    const g=this.mark(at,{'data-supply':kind,class:'city-supply-mark'});
    const colour=INK[kind]||INK.well;
    if((SOURCE_MARK[kind]||'square')==='circle')svgNode('circle',{r:kind==='fountain'?6:5,fill:colour,stroke:INK.edge,'stroke-width':'1.5'},g);
    else svgNode('rect',{x:-5,y:-5,width:10,height:10,fill:colour,stroke:INK.edge,'stroke-width':'1.5'},g);
    const title=svgNode('title',{},g);title.textContent=f.properties.name||kind;
   }
  }
  this.place();
 }
}
