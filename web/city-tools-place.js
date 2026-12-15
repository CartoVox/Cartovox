/* SPDX-License-Identifier: MIT
 * CartoVox city builder: squares and landmarks (Delta V15). Click to place; drag one with
 * the select tool to move it; name it in the inspector. The district round it is planned
 * around it, as civic reservations already are. Items: plazas {id, point, size, shape};
 * landmarks {id, kind, point}. Their names are the city's names (names.json).
 */
import {SQUARE_SHAPES} from './cartovox-city-layout.js';
import {PLAZA_SIZES,LANDMARK_KINDS,LANDMARK_KIND,nextId} from './city-editor.js';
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

export function createLandmarkTool(ctx){
 const {t,settings}=ctx;
 return {
  id:'landmark',
  draft(){return null;},
  async tap(p){
   const kind=LANDMARK_KIND[settings.landmarkKind];
   const id=nextId(ctx.editor.doc.header,'landmarks');
   await ctx.run({type:'intent.add',collection:'landmarks',item:{id,kind:kind.id,point:at(p)}},t('Place {landmark}',{landmark:t(kind.label).toLowerCase()}));
   ctx.editor.select({kind:'landmarks',id});
  },
  cancel(){return false;},
  options(){
   const box=document.createDocumentFragment();
   box.append(ui.choices(LANDMARK_KINDS.map(k=>({id:k.id,label:`${k.glyph} ${t(k.label)}`})),settings.landmarkKind,value=>{settings.landmarkKind=value;},{label:t('Landmark'),cls:'city-choices city-palette'}));
   return box;
  },
 };
}
