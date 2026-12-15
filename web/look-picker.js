/* The same worker snapshot as the map. No second city or thumbnail generator. */
import {seasonOf,FEATURED_STYLES,STYLE_IDS,SEASONS,styleFor,withSeason} from './cartovox-city-art-styles.js';
import catalogue from './looks/catalogue.js';

const width=160,height=100, cache=new WeakMap();
const tints=new Map(catalogue.looks.filter(r=>r.tintOf).map(r=>[r.id,r.tintOf]));
const effects={ruin:'Ruin',contours:'Contour labels',cliffs:'Cliff shading',slope:'Slope shading',
  hue:'Hue',brightness:'Brightness',saturation:'Saturation',contrast:'Contrast'};
const seasons={spring:'Spring',summer:'Summer',autumn:'Autumn',winter:'Winter'};

function element(tag,parent,cls,text){
 const el=document.createElement(tag);
 if(cls)el.className=cls;
 if(text)el.textContent=text;
 parent.append(el);
 return el;
}
function picture(parent){
 const el=element('canvas',parent);
 el.width=width;el.height=height;
 el.setAttribute('aria-hidden','true');
 return el;
}
function field(parent,id,label,help){
 const row=element('label',parent);
 element('span',row,'',label);
 const select=element('select',row);
 select.id=id;select.title=help;
 return select;
}

function thumbnail(view,key){
 // A change to geometry replaces the header. Only retain the last few
 // strips for this revision, even when the author scrubs through seasons.
 const header=view.header;
 if(!cache.has(header))cache.set(header,new Map());
 const images=cache.get(header),id=JSON.stringify([key,view.light]);
 if(images.has(id))return images.get(id);
 const [x,y,w,h]=header.frame.extent;
 const cx=x+w/2,cy=y+h/2;
 const half=Math.min(key.includes('~ruin:')?85:400,Math.max(w,h)*.24);
 const dy=half*height/width;
 const job=view.pool.run('render',{area:[cx-half,cy-dy,cx+half,cy+dy],width,height,
  style:key,part:[0,0,width,height],labels:false},{priority:-50})
  .then(({pixels})=>new ImageData(pixels,width,height))
  .catch(error=>{images.delete(id);throw error;});
 if(images.size>=40)images.delete(images.keys().next().value);
 images.set(id,job);
 return job;
}

export function openLookPicker(view,t){
 const dialog=element('dialog',document.body,'city-export look-picker');
 dialog.id='city-look-picker';
 const title=element('h2',dialog,'',t('Choose a look'));
 title.id='look-picker-title';dialog.setAttribute('aria-labelledby',title.id);
 const grid=element('div',dialog,'look-grid');
 const settings=element('div',dialog,'look-settings');
 const sample=picture(settings);
 const choices=element('div',settings,'look-choices');
 const more=field(choices,'city-style',t('More looks'),t('Choose another look, including earlier city palettes.'));
 const tint=field(choices,'city-tint',t('Tint'),t('Try a related colour palette.'));
 const season=field(choices,'look-season',t('Season'),t('The season the city is drawn in: snow and bare trees in winter, blossom in spring, russet woods in autumn'));
 const mood=field(choices,'look-mood',t('Mood'),t('Change the colours, expose ruins or show relief on this map.'));
 mood.add(new Option(t('None'),''));
 for(const id of Object.keys(effects))mood.add(new Option(t(effects[id]),id));
 const adjustment=element('label',choices,'look-adjust');
 const caption=element('span',adjustment);
 const slider=element('input',adjustment);
 slider.type='range';slider.id='look-strength';slider.min=0;slider.max=100;
 slider.title=t('Adjust the selected effect and preview it before applying.');
 const actions=element('div',dialog,'city-export-actions');
 const cancel=element('button',actions,'btn btn-ghost',t('Cancel'));
 cancel.title=t('Keep the current city look.');
 const apply=element('button',actions,'btn btn-primary',t('Apply'));
 apply.id='city-look-apply';apply.title=t('Apply this look to the city and its illustrated sheets.');
 const cards=new Map();
 const spec=globalThis.CartoVoxLook.parseKey(view.style);
 const key=look=>globalThis.CartoVoxLook.key({...spec,look,season:seasonOf(withSeason(look,spec.season))[1]});
 mood.value=spec.mood||'';
 function describe(){
  slider.disabled=!spec.mood;
  adjustment.title=slider.disabled?t('Choose a mood to adjust its strength.'):slider.title;
  slider.value=String(Math.round(spec.amount*100));
  const value=spec.mood==='hue'?Math.round(spec.amount*360)+'°':
   Math.round(spec.amount*(['ruin','contours'].includes(spec.mood)?100:200))+'%';
  slider.setAttribute('aria-valuetext',value);
  caption.textContent=t('Strength')+(spec.mood?' · '+value:'');
 }
 let timer;
 mood.onchange=()=>{
  spec.mood=mood.value||null;
  spec.amount=!spec.mood?0:spec.mood==='ruin'?.5:spec.mood==='hue'?.25:.75;
  refresh();
 };
 slider.oninput=()=>{
  spec.amount=Number(slider.value)/100;describe();
  clearTimeout(timer);
  timer=setTimeout(()=>draw(sample,key(spec.look)),65);
 };
 function choose(look){
  spec.look=look;refresh();
 }
 for(const id of FEATURED_STYLES){
  const button=element('button',grid,'look-card');
  button.dataset.look=id;
  const canvas=picture(button);
  const label=t(styleFor(id).label);
  element('span',button,'',label);
  button.title=t('Preview {look} before applying it to the city.',{look:label});
  button.addEventListener('click',()=>choose(id));
  cards.set(id,{button,canvas});
 }
 for(const id of [...FEATURED_STYLES,...STYLE_IDS.filter(k=>!cards.has(k))])more.add(new Option(t(styleFor(id).label),id));
 for(const id of SEASONS)season.add(new Option(t(seasons[id]),id));

 async function draw(canvas,key){
  if(canvas.dataset.key===key)return;
  canvas.dataset.key=key;delete canvas.dataset.ready;
  const ctx=canvas.getContext('2d');
  ctx.fillStyle=styleFor(key).paper;ctx.fillRect(0,0,width,height);
  try{
   const data=await thumbnail(view,key);
   if(canvas.dataset.key!==key||!dialog.open)return;
   ctx.putImageData(data,0,0);canvas.dataset.ready=key;
  }catch{
   if(canvas.dataset.key!==key)return;
   delete canvas.dataset.key;
   ctx.fillStyle=styleFor(key).ink;ctx.textAlign='center';
   ctx.fillText(t('Preview unavailable'),width/2,height/2,width);
  }
 }
 function refresh(){
  describe();
  const base=tints.get(spec.look)||spec.look;
  more.value=spec.look;
  tint.replaceChildren(new Option(t('Original'),base));
  for(const [id,parent] of tints)if(parent===base)tint.add(new Option(t(styleFor(id).label),id));
  tint.value=spec.look;tint.disabled=tint.length===1;
  tint.parentElement.title=tint.disabled?t('This look has no other tints.'):tint.title;
  season.disabled=withSeason(spec.look,'winter')===spec.look;
  season.parentElement.title=season.disabled?t('This look stays the same in every season.'):season.title;
  season.value=season.disabled?'summer':spec.season;
  for(const [id,{button,canvas}] of cards){
   button.setAttribute('aria-pressed',String(base===id));
   draw(canvas,withSeason(id,spec.season));
  }
  draw(sample,key(spec.look));
 }
 more.onchange=()=>choose(more.value);
 tint.onchange=()=>choose(tint.value);
 season.onchange=()=>{spec.season=season.value;refresh();};
 cancel.onclick=()=>dialog.close();
 apply.onclick=()=>{view.setStyle(key(spec.look));dialog.close();};
 dialog.onkeydown=e=>e.stopPropagation();
 dialog.onclose=()=>{clearTimeout(timer);dialog.remove();};
 dialog.showModal();refresh();
 (grid.querySelector('[aria-pressed=true]')||more).focus();
}
