/* SPDX-License-Identifier: MIT
 * CartoVox city builder: the arterial pen (Delta V15). Click the points of a main road,
 * double-click or Enter to finish. Points snap to gates, bridge ends and other arterials,
 * so roads meet where they look as if they meet. An arterial is an intent item:
 * {id, points, class, crossing, locked}; a locked one is kept exactly as drawn when the
 * city is replanned.
 */
import {ROAD_CLASSES,CROSSINGS,ROAD_CLASS,nextId,snapPoint} from './city-editor.js';
import {Pen,ui} from './city-tools-overlay.js';

const SNAP_PX=12;

export function createArterialTool(ctx){
 const {t,settings}=ctx;
 const pen=new Pen({closed:false,snap:p=>snapPoint(p,ctx.editor.doc?.header,SNAP_PX*ctx.view.mpp)});
 return {
  id:'arterial',
  draft(){return pen.draft();},
  tap(p){pen.tap(p);},
  hover(p){pen.move(p);},
  async finish(){
   if(!pen.ready)return;
   const points=pen.points.map(p=>[Math.round(p[0]*10)/10,Math.round(p[1]*10)/10]);
   pen.clear();
   const id=nextId(ctx.editor.doc.header,'arterials'),cls=ROAD_CLASS[settings.roadClass];
   await ctx.run({type:'intent.add',collection:'arterials',item:{id,points,class:cls.id,crossing:settings.crossing,locked:settings.roadLocked}},
    t('Draw {road}',{road:t(cls.label).toLowerCase()}));
   ctx.editor.select({kind:'arterials',id});
  },
  back(){pen.back();},
  cancel(){const had=pen.points.length>0;pen.clear();return had;},
  options(){
   const box=document.createDocumentFragment();
   box.append(ui.choices(ROAD_CLASSES.map(c=>({id:c.id,label:t(c.label)})),settings.roadClass,value=>{settings.roadClass=value;},{label:t('Road class')}));
   box.append(ui.choices(CROSSINGS.map(c=>({...c,label:t(c.label),title:c.id==='bridge'?t('For a bridge, draw from bank to bank.'):t(c.label)})),settings.crossing,value=>{settings.crossing=value;},{label:t('Crossing')}));
   box.append(ui.note(t('For a bridge, draw from bank to bank.')));
   box.append(ui.check(t('Lock it as drawn'),settings.roadLocked,value=>{settings.roadLocked=value;}));
   box.append(ui.note(t('Click points along the road; double-click or press Enter to finish. Points snap to gates, bridges and other roads.')));
   return box;
  },
 };
}
