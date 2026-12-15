/* SPDX-License-Identifier: MIT
 * Optional defaults for a new city. A blank control writes no field. The
 * planner and the form use the same value lists, including in workers.
 */
export const SQUARE_SHAPES={
 square:'Square',round:'Round',rectangle:'Rectangle',oval:'Oval',octagon:'Octagon',diamond:'Diamond',
};
export const STREET_PATTERNS={
 organic:'Organic',grid:'Grid',radial:'Radial',mixed:'Patchwork',avenues:'Avenues',
 contour:'Along the contours',linear:'Along a high street',insulae:'Courtyard blocks',suburb:'Frontage plots',
};
export const LAYOUT_FIELDS={
 buildings:['Building shapes','Choose house footprints. Landmarks keep their own shapes.',
  {varied:'Varied',long:'Narrow',rect:'Simple', 'round-hut':'Round huts',warped:'Warped',wing:'L-shaped',court:'Courtyards'}],
 roads:['Roads to edge','Number of main roads leaving town where terrain permits. Drawn roads stay.',Object.fromEntries(Array.from({length:13},(_,i)=>[i,String(i)]))],
 inside:['Inside streets','Street pattern inside the walls or in the original town.',STREET_PATTERNS],
 outside:['Outside streets','Street pattern beyond the walls or in later districts of an open town.',STREET_PATTERNS],
 blocks:['Block size','Small blocks have more streets between them.',{small:'Small',large:'Large'}],
 density:['Building density','Change how much of each plot is built on.',{loose:'Sparse',tight:'Dense'}],
 gardens:['Edge gardens','Reserve more or less land for gardens at the edge.',{off:'None',more:'More'}],
 greenery:['Yard trees','Change the number of trees in private yards.',{off:'None',few:'Few',more:'More'}],
 paving:['Street surface','Choose a surface for streets in town.',{dirt:'Earth',cobbles:'Cobbles'}],
 steps:['Steps on slopes','Use ramps instead of steps on steep streets.',{off:'Ramps only'}],
 scenery:['Street furniture','Space lamps and benches along main roads.',{off:'None',few:'Few',more:'More'}],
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
 const {square,buildings}=layoutOf(input.recipe);
 if(buildings)input={...input,recipe:{...input.recipe,settlement:{...input.recipe.settlement,buildingForms:true}}};
 if(!square||input.state?.districts||input.intent?.plazas?.length)return {input,intent};
 const [main,...rest]=intent.plazas;
 const place=main||{id:'layout-square',point:[0,0],size:70};
 const size=place.size||place.width||70;
 return {input,intent:{...intent,plazas:[{...place,size,width:size,length:size,shape:square},...rest]}};
}

// A form override changes the footprint alone. Keep the culture's choice of
// roofs and materials, or use the usual local material on an unstyled plan.
export function houseTradition(recipe,culture){
 const {buildings}=layoutOf(recipe);
 if(!buildings)return culture;
 const footprints=buildings==='varied'?{rect:.4,long:.2,wing:.2,court:.2}:{[buildings]:1};
 return {materials:{},...culture,forms:{...culture?.forms,footprints}};
}

// Objects move and undo like other placed points, with no building or ward.
export const isObjectMark=mark=>['tree','pond','well'].includes(mark?.kind);
