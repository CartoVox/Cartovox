/* SPDX-License-Identifier: MIT
 * "About this city" (City catch-up batch 3): the city's name and a few lines on it,
 * written in the City builder's settings column and kept with the city (author.about,
 * cartovox-city-doc.js). Both are edits like any other: undone and redone with the
 * rest, saved with Save city, and carried by its exports, its gazetteer and a Discover
 * share. A city saved before there was a description opens with an empty one.
 */
export const ABOUT_MAX=1000;

/** The city's own description: '' when it has none. */
export function cityAbout(header){
 const about=header?.author?.about;
 return typeof about==='string'?about:'';
}

/**
 * Wire the About section. `run(command, label)` makes an undoable change (city-builder.js
 * runCommand); `doc()` is the open document, or null.
 */
export function createAbout({node,t,run,doc}){
 const section=node('city-about'),name=node('city-about-name'),text=node('city-about-text'),count=node('city-about-count');
 const left=()=>{
  const used=text.value.length;
  const shown=n=>n.toLocaleString(document.documentElement.lang||undefined);
  count.textContent=t('{left} of {max} characters left',{left:shown(Math.max(0,ABOUT_MAX-used)),max:shown(ABOUT_MAX)});
 };
 text.maxLength=ABOUT_MAX;
 text.addEventListener('input',left);
 name.addEventListener('change',async()=>{
  const open=doc(),value=name.value.trim();
  if(!open)return;
  if(!value){name.value=open.header.name;return;}
  if(value!==open.header.name)await run({type:'city.set',changes:{name:value}},t('Rename the city'));
 });
 text.addEventListener('change',async()=>{
  const open=doc();
  if(!open)return;
  if(text.value.trim()!==cityAbout(open.header))await run({type:'city.set',changes:{about:text.value}},t('Write about the city'));
 });
 function render({planned=false,busy=false}={}){
  const open=doc();
  planned=planned&&!!open;
  section.hidden=!planned;
  name.disabled=text.disabled=busy||!planned;
  if(!planned)return;
  // A field the author is typing in keeps what they typed until they leave it.
  if(document.activeElement!==name)name.value=open.header.name;
  if(document.activeElement!==text)text.value=cityAbout(open.header);
  left();
 }
 addEventListener('atlas:interface-language-changed',()=>left());
 return {render};
}
