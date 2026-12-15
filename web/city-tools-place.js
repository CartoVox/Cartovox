/* SPDX-License-Identifier: MIT
 * CartoVox city builder: squares and landmarks (Delta V15). Click to place; drag one with
 * the select tool to move it; name it in the inspector. The district round it is planned
 * around it, as civic reservations already are. Items: plazas {id, point, size, shape};
 * landmarks {id, kind, point}. Their names are the city's names (names.json).
 */
import {SQUARE_SHAPES} from './cartovox-city-layout.js';
import {PLAZA_SIZES,LANDMARK_KINDS,nextId} from './city-editor.js';
import {ui} from './city-tools-overlay.js';

const at=p=>[Math.round(p[0]*10)/10,Math.round(p[1]*10)/10];

export function createPlazaTool(ctx){
 const {t,settings}=ctx;
 return {
  id:'plaza',
  draft(){return null;},
  async tap(p){
   const size=PLAZA_SIZES.find(s=>s.id===settings.plazaSize)||PLAZA_SIZES[1];
   const id=nextId(ctx.editor.doc.header,'plazas');
   await ctx.run({type:'intent.add',collection:'plazas',item:{id,point:at(p),size:size.size,shape:settings.plazaShape}},t('Place {square}',{square:t(size.label).toLowerCase()}));
   ctx.editor.select({kind:'plazas',id});
  },
  cancel(){return false;},
  options(){
   const box=document.createDocumentFragment();
   box.append(ui.choices(PLAZA_SIZES.map(s=>({id:s.id,label:t(s.label),title:t('{side} m across',{side:s.size})})),settings.plazaSize,value=>{settings.plazaSize=value;},{label:t('Size')}));
   box.append(ui.field(t('Shape'),ui.select(Object.entries(SQUARE_SHAPES).map(([id,name])=>({id,label:t(name)})),settings.plazaShape,value=>{settings.plazaShape=value;},{label:t('Shape')})));
   box.append(ui.note(t('Click where the square goes. Drag it with the select tool to move it.')));
   return box;
  },
 };
}

const PLACES=[...LANDMARK_KINDS,
 {id:'market',label:'Market',glyph:'⚖'},
 {id:'stadium',label:'Stadium',glyph:'⬭'},
 {id:'town',label:'Town quarter',glyph:'▦'},
 {id:'village',label:'Village quarter',glyph:'⌂'},
];

// These are ordinary editable wards and squares. Their inspector, deletion
// and undo all follow the kind of item placed on the plan.
export function placeChoice(kind,point){
 if(kind==='market'||kind==='stadium'){
  const market=kind==='market';
  return {collection:'plazas',item:{kind,point,market,shape:market?'rectangle':'oval',size:market?84:116}};
 }
 if(kind==='town'||kind==='village'){
  const village=kind==='village',radius=village?95:130;
  const polygon=[[-1,-.6],[-.5,-1],[.8,-1],[1,.4],[.6,1],[-1,.8]]
   .map(([x,y])=>at([point[0]+x*radius,point[1]+y*radius]));
  return {collection:'districts',item:{polygon,type:village?'residential':'old-town',
   pattern:village?'organic':'mixed',density:village?.55:1.2,locked:false}};
 }
 return {collection:'landmarks',item:{kind,point}};
}

export function createLandmarkTool(ctx){
 const {t,settings}=ctx;
 return {
  id:'landmark',
  draft(){return null;},
  async tap(p){
   const kind=PLACES.find(k=>k.id===settings.landmarkKind);
   const {collection,item}=placeChoice(kind.id,at(p));
   const id=nextId(ctx.editor.doc.header,collection);
   await ctx.run({type:'intent.add',collection,item:{id,...item}},t('Place {landmark}',{landmark:t(kind.label).toLowerCase()}));
   ctx.editor.select({kind:collection,id});
  },
  cancel(){return false;},
  options(){
   const box=document.createDocumentFragment();
   box.append(ui.choices(PLACES.map(k=>({id:k.id,label:`${k.glyph} ${t(k.label)}`,
    title:t('Place {landmark}',{landmark:t(k.label)})})),settings.landmarkKind,value=>{settings.landmarkKind=value;},{label:t('Landmark'),cls:'city-choices city-palette'}));
   return box;
  },
 };
}
