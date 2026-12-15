/* SPDX-License-Identifier: MIT
 * A site sits under the author's drawings and is replaced in one undo step.
 * Both world cities and sketches keep the original terrain as their base.
 */
import {site,SITES} from './cartovox-city-sites.js';
import {ui} from './city-tools-overlay.js';
import {blankGround} from './city-editor.js';

const labels={
 coast:'Coast',bay:'Bay',peninsula:'Peninsula',island:'Island',archipelago:'Archipelago',
 lake:'Lake','river-crossing':'River crossing','river-island':'River island',confluence:'Confluence',
 valley:'Valley',hill:'Hill',spur:'Spur',pass:'Mountain pass',fjord:'Fjord',delta:'Delta',
 oasis:'Oasis','cliff-top':'Cliff top',plains:'Plains',highlands:'Highlands',mesas:'Mesas',volcano:'Volcano',
};

export function siteChoices(t){return SITES.map(id=>({id,label:t(labels[id])}));}
export const siteLabel=id=>labels[id];
/* The sites with a sea or lake shore: a town on one is planned as a port. */
export const COASTAL_SITES=Object.freeze(['coast','bay','peninsula','island','archipelago','fjord','delta','cliff-top']);
const WET_SITES=[...COASTAL_SITES,'lake','oasis'];
export const sitePort=id=>WET_SITES.includes(id);

/* The site edits a new town is planned on: its blank sheet's size and the recipe's seed,
   so the quick town and "Apply site" afterwards lay the same ground. */
export function siteEditsFor(recipe,id,options={}){
 const {population,elevation=0,targetAreaKm2=null}=recipe.settlement;
 const {cell_m:cellM,rows,cols}=blankGround(population,elevation,targetAreaKm2).meta;
 return site(id,{...options,seed:recipe.seed,cellM,extentM:cellM*Math.min(cols,rows)}).terrainEdits;
}
/* The site a document's ground was laid from ('site.<id>.<n>' edit ids), or null. */
export function siteOf(header){
 const id=(header?.intent?.terrainEdits||[]).find(e=>e.id?.startsWith('site.'))?.id.split('.')[1];
 return SITES.includes(id)?id:null;
}

export function siteCommand(header,id,options){
 const {cell_m:cellM,rows,cols}=header.terrain;
 const {terrainEdits}=site(id,{...options,seed:header.seed,cellM,extentM:cellM*Math.min(cols,rows)});
 const collection='terrainEdits';
 const previous=(header.intent[collection]||[]).filter(e=>e.id?.startsWith('site.'));
 return {type:'batch',commands:[
  ...previous.map(e=>({type:'intent.remove',collection,id:e.id})),
  ...terrainEdits.map((item,index)=>({type:'intent.add',collection,item,index})),
 ]};
}

export function siteTools(ctx){
 const {t,settings,editor}=ctx;
 const prefs=settings.townSite??={id:'coast',seaSide:'south',roughness:.45,river:false};
 const group=document.createElement('details'),summary=document.createElement('summary');
 group.dataset.townSite='';
 group.open=!!prefs.open;
 group.addEventListener('toggle',()=>{prefs.open=group.open;});
 const local=!!editor.doc.header.frame.site;
 const title=local?t('The ground changes only in this city. The world map stays as it is.'):
  t('Replace the previous site and keep your drawings. You can undo this in one step.');
 summary.textContent=t('Town site');summary.title=title;
 const pick=ui.select(siteChoices(t),prefs.id,value=>{prefs.id=value;update();},{name:'site'});
 pick.title=title;
 const side=ui.field(t('Sea side'),ui.select(['South','West','North','East'].map(key=>({id:key.toLowerCase(),label:t(key)})),
  prefs.seaSide,v=>{prefs.seaSide=v;},{name:'sea-side'}));
 const material=ui.field(t('Sea material'),ui.select(['Water','Ice','Lava'].map(k=>({id:k.toLowerCase(),label:t(k)})),
  prefs.sea||'water',v=>{prefs.sea=v;},{name:'sea-material'}));
 material.title=t('Change how the sea looks without moving the shore.');
 const track=document.createElement('span');track.className='city-fill-height';
 track.append(ui.range({min:0,max:1,step:.05,value:prefs.roughness,
  label:t('Coast roughness'),onInput:v=>{prefs.roughness=v;}}));
 const rough=ui.field(t('Coast roughness'),track);
 const river=ui.check(t('Add a river'),prefs.river,v=>{prefs.river=v;});
 side.title=t('Turn the site so the sea lies on this side.');
 rough.title=t('Move right for a more irregular shore.');
 river.title=t('Draw a river through the site as part of the same step.');
 const controls=document.createElement('div');controls.className='city-start';
 function update(){
  const coastal=COASTAL_SITES.includes(prefs.id);
  side.hidden=material.hidden=!coastal;
  rough.hidden=!coastal&&!['lake','oasis'].includes(prefs.id);
  river.hidden=['river-crossing','river-island','confluence','delta'].includes(prefs.id);
  controls.replaceChildren(...[side,material,rough,river].filter(el=>!el.hidden));
 }
 update();
 const apply=ui.button(local?t('Reshape this city only'):t('Apply site'),async()=>{
  apply.disabled=true;
  try{
   const options={sea:prefs.sea||'water',seaSide:side.hidden?'south':prefs.seaSide,roughness:prefs.roughness,river:!river.hidden&&prefs.river};
   await ctx.run(siteCommand(editor.doc.header,prefs.id,options),t(labels[prefs.id]));
  }finally{apply.disabled=false;}
 },{title});
 const fields=document.createElement('div');fields.className='city-start';
 fields.append(ui.field(t('Town site'),pick,{hint:local?title:null}),controls,apply);
 group.append(summary,fields);
 return group;
}
