/* SPDX-License-Identifier: MIT
 * Optional defaults for a new city. A blank control writes no field. The
 * planner and the form use the same value lists, including in workers.
 */
export const SQUARE_SHAPES={
 square:'Square',round:'Round',rectangle:'Rectangle',oval:'Oval',octagon:'Octagon',diamond:'Diamond',
};
export const LAYOUT_FIELDS={
 square:['Town square','Choose the shape of the main square.',SQUARE_SHAPES],
};

export function layoutOf(recipe){
 return recipe?.settlement?.layoutOptions||{};
}

export function validLayout(value){
 return !!value&&typeof value==='object'&&!Array.isArray(value)&&Object.entries(value).every(([key,v])=>
  Object.hasOwn(LAYOUT_FIELDS,key)&&typeof v==='string'&&Object.hasOwn(LAYOUT_FIELDS[key][2],v));
}

// Only on first generation. A saved or edited square owns its own outline.
export function initialLayout({input,intent}){
 const {square}=layoutOf(input.recipe);
 if(!square||input.state?.districts||input.intent?.plazas?.length)return {input,intent};
 const [main,...rest]=intent.plazas;
 const place=main||{id:'layout-square',point:[0,0],size:70};
 const size=place.size||place.width||70;
 return {input,intent:{...intent,plazas:[{...place,size,width:size,length:size,shape:square},...rest]}};
}
