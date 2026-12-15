/* SPDX-License-Identifier: MIT */
import {LAYOUT_FIELDS,layoutOf} from './cartovox-city-layout.js';

export function layoutControls(box,t){
 const controls=new Map();
 for(const [key,[label,hint,choices]] of Object.entries(LAYOUT_FIELDS)){
  const row=document.createElement('label'),text=document.createElement('span');
  text.dataset.i18n=label;text.textContent=t(label);
  const select=document.createElement('select');
  select.id='city-layout-'+key;
  // Integer keys enumerate first in an object. Always put Automatic
  // before the explicit road count, including zero.
  for(const [value,name] of [['','Automatic'],...Object.entries(choices)]){
   const numeric=key==='roads'&&value!=='';
   const option=new Option(numeric?name:t(name),value);
   if(!numeric)option.dataset.i18n=name;
   select.append(option);
  }
  row.dataset.i18nAttrs='title';row.title=t(hint);
  row.append(text,select);box.append(row);
  controls.set(key,select);
 }
 return {
  restore(recipe){for(const [key,select] of controls)select.value=layoutOf(recipe)[key]||'';},
  apply(recipe){
   const choices={};
   for(const [key,select] of controls)if(select.value)choices[key]=select.value;
   if(Object.keys(choices).length)recipe.settlement.layoutOptions=choices;
   else delete recipe.settlement.layoutOptions;
  },
  sync(castle,busy){
   box.hidden=castle;
   for(const select of controls.values())select.disabled=busy;
  },
 };
}
