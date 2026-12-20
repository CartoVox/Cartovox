/* The blank map and its settings edit the same form. A look submits that
   form once, with the selected palette on the submitter. */
import {FEATURED_STYLES,styleFor} from './cartovox-city-art-styles.js';
import {SITES} from './cartovox-city-sites.js';
import {siteLabel} from './city-tools-sites.js';

/* The quick sites: open ground and a salt flat are the form's own water; every other is
   a town site (cartovox-city-sites.js) laid as editable terrain under the new town. */
const QUICK_SITES=[{id:'none',water:'none',label:'Inland'},
 ...SITES.filter(id=>id!=='plains').map(id=>({id,label:siteLabel(id)})),
 {id:'salt',water:'salt',label:'Salt flat'}];

function swatch(style){
 const canvas=document.createElement('canvas');
 canvas.width=120;canvas.height=32;canvas.setAttribute('aria-hidden','true');
 const ctx=canvas.getContext('2d');
 ctx.fillStyle=style.land;ctx.fillRect(0,0,120,32);
 ctx.transform(1,0,-.35,1,0,0);
 ctx.fillStyle=style.road;ctx.fillRect(0,12,130,7);ctx.fillRect(49,0,6,32);
 ctx.fillStyle=style.water;ctx.fillRect(100,0,40,32);
 ctx.lineWidth=1.5;ctx.strokeStyle=style.ink;ctx.fillStyle=style.roof;
 for(const [x,y,w] of [[6,1,19],[28,1,17],[60,1,29],[16,22,26],[62,22,13],[79,22,13]]){
  ctx.fillRect(x,y,w,8);ctx.strokeRect(x,y,w,8);
 }
 return canvas;
}

export function quickTown(node,t,showSettings){
 const card=node('city-quick'),water=node('city-water'),sites=node('city-quick-sites');
 const again=node('city-another'),reopen=node('city-quick-return');
 const quickHeaders=new WeakSet();
 let dismissed=false;
 function showQuick(show){
  card.hidden=!show;
  card.closest('.city-stage')?.classList.toggle('quick-open',show);
 }
 function dismiss(){
  dismissed=true;showQuick(false);reopen.hidden=false;
  node('city-empty').hidden=false;
  showSettings(true);node('city-name').focus();
 }
 node('city-quick-close').onclick=dismiss;
 reopen.onclick=()=>{
  dismissed=false;showSettings(false);showQuick(true);reopen.hidden=true;
  node('city-empty').hidden=true;
  sites.querySelector('[aria-pressed=true]').focus();
 };
 let chosen=null,own=false;
 const mark=()=>{
  for(const button of sites.children)button.setAttribute('aria-pressed',String(chosen?button.dataset.site===chosen:water.value===button.dataset.site));
 };
 for(const choice of QUICK_SITES){
  const button=document.createElement('button');
  button.type='button';button.className='city-choice';button.dataset.site=choice.id;
  button.dataset.i18n=choice.label;
  button.textContent=t(choice.label);
  button.onclick=()=>{
   chosen=choice.water?null:choice.id;
   water.value=choice.water||'none';
   own=true;try{water.dispatchEvent(new Event('change',{bubbles:true}));}finally{own=false;}
  };
  sites.append(button);
 }
 // The settings form's water is the author's own choice: a town site gives way to it.
 water.addEventListener('change',()=>{if(!own)chosen=null;mark();});
 mark();
 for(const id of FEATURED_STYLES){
  const button=document.createElement('button'),label=document.createElement('span');
  button.className='city-choice';button.type='submit';button.setAttribute('form','city-new');
  button.dataset.palette=id;
  const style=styleFor(id);
  label.dataset.i18n=style.label;label.textContent=t(style.label);
  button.append(swatch(style),label);
  node('city-quick-looks').append(button);
 }
 function tips(){
  for(const button of sites.children)button.title=t('Plan the town here.');
  for(const button of node('city-quick-looks').children){
   button.title=t('Draw this town in {look}.',{look:t(styleFor(button.dataset.palette).label)});
  }
 }
 tips();addEventListener('atlas:interface-language-changed',tips);

 return {
  dismiss,
  /** The town site the quick town is planned on, or null for the form's own water. */
  site:()=>chosen,
  remember:header=>quickHeaders.add(header),
  update(state,busy){
   const blank=!state.doc&&!state.worldId&&node('city-kind').value==='city'&&!node('city-start-world').checked;
   showQuick(blank&&!dismissed&&!busy);
   reopen.hidden=!blank||!dismissed||busy;
   node('city-empty').hidden=!!state.doc||busy||!card.hidden;
   for(const button of card.querySelectorAll('[data-palette]'))button.disabled=!!state.nameBusy;
   again.hidden=busy||state.saved||!quickHeaders.has(state.doc?.header);
  }
 };
}
