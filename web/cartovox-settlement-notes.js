/* SPDX-License-Identifier: MIT
 * CartoVox settlement and city plan notes (Delta V16).
 *
 * The planners' warnings ("Granaries: 2 of 4 could be sited beside the main roads.") are
 * saved with the plan, in English, so a plan reads the same whoever opens it. They are
 * made here from a template and its values (note), and said in the reader's language
 * where a page shows them (sayNote): the saved English is matched back to its template,
 * and the template, a catalogue message (tools/localisation/messages.tsv), is said with
 * the same values. Text that matches no template is shown as it is.
 */

/** Every template note() makes; each is a catalogue message. */
export const NOTES=[
 // Water (cartovox-settlement-water.js, -conduits.js, cartovox-settlement.js).
 'Public water: {sited} of {wanted} fountains or wells could be sited in the squares and street corners.',
 'Public water: {count} outlet could not be fed downhill from any source and the ground holds no water for a well.',
 'Public water: {count} outlets could not be fed downhill from any source and the ground holds no water for a well.',
 'Fossil or weakly recharged groundwater is marked as a long-term risk.',
 'No visible water source supports this settlement; add or author one before treating the plan as viable.',
 'The estimated groundwater capacity is below the planning demand; add storage, surface supply or more supported wells.',
 'No visible water source supports this settlement. Add a river, lake, pond, spring, well or cistern.',
 'Estimated groundwater capacity is below the settlement water-demand assumption.',
 'The saved aquifer is fossil or weakly recharged; long-term extraction is at risk.',
 'Water input has unknown units; it is not a measured survey.',
 'This shore uses the explicitly requested local straight-coast approximation.',
 'River position is an illustrative sketch from regional cells, not surveyed local banks.',
 'The requested port has no usable shoreline near the settlement.',
 // The town's plan (cartovox-settlement-town.js).
 'A {asked} plan cannot hold {people} people; this settlement uses a {alt} plan instead. Reduce the population to keep the {asked} plan.',
 'This plan draws {count} buildings, so roofs are drawn as simple masses. Generation stays quick, but a sheet this dense is slow to display and to open in other software. Reduce the population or raise occupancy for a lighter map.',
 // Its sites, buildings and land (cartovox-settlement.js).
 'The saved world cell is water. This local land plan is illustrative; check whether the settlement predates terrain changes.',
 '{name} crosses sea or lake on the world alignment; no local crossing is inferred.',
 '{name} keeps its world alignment through the fortified town; review wall crossings. No rail gate or station is inferred.',
 'No defensible site clear of the streets and the water could fit the castle.',
 'No dry site could fit the requested {kind}.',
 'No dry accessible site could fit {name}.',
 'No block was prominent enough to reserve for a temple.',
 'No block was prominent enough to reserve for a citadel.',
 'This sheet draws {drawn} ha of the {needed} ha annual land budget. The remaining fields lie beyond the map edge. Raise countryside depth to draw more of them.',
 'Granaries: {sited} of {wanted} could be sited beside the main roads.',
 'Building target: {placed} placed out of {target}; {missing} could not fit.',
 // The ground a town is laid on (cartovox-settlement-terrain.js, -overflow.js): the basis
 // its terrain records for where its slopes and valleys came from.
 'regional slope {percent}% from the saved relief and uphill direction',
 'a hill about {height} m high under the town',
 'valley sides rising from the river',
 'valley sides rising from the culvert',
 'ground rising from the shore',
 'the lake basin the shore was traced from',
 'level ground: the world records no slope here',
 "the ground of the city's site, read from its terrain field",
 // The city's plan (cartovox-city-plan.js).
 'The ground carries terrain edits the city no longer lists; open the city with its saved ground to remove them.',
 'The ground ran out: the land within reach holds about {placed} of {people} people.',
 'The ground you changed took homes for about {people} people that the districts round it had no room for.',
 // The city styles (cartovox-city-styles.js): what Phase A approximates.
 'The star fort uses a plain wall for now; angled bastions and outworks come in a later pass.',
 'The medina’s kasbah is sited near its old town; its fixed edge site comes with the richer quarters.',
 'The castle town lays its castle and merchant grid with ring roads for the retainers where space allows.',
 'The castle town lays its castle and merchant grid; its retainer quarters and edge temples are approximated by the castle, the market and the grid.',
 'The castrum’s wall is a rectangle round the built grid; its forum is the central square.',
 'The capital’s palace precinct is a walled rectangle with its own gate and is the capital’s stronghold; its wide avenues are the main roads.',
];

const fill=(template,values)=>template.replace(/\{(\w+)\}/g,(match,name)=>(name in values?String(values[name]):match));

/** A note as the plan saves it: `template` (one of NOTES) with its values, in English. */
export function note(template,values={}){
 return fill(template,values);
}

let patterns=null;
/* Each template as a pattern that reads its values back out of the saved English. */
function compiled(){
 if(patterns)return patterns;
 patterns=NOTES.map(template=>{
  const names=[];
  const source=template.split(/(\{\w+\})/).map(part=>{
   const name=/^\{(\w+)\}$/.exec(part);
   if(name){names.push(name[1]);return '(.+?)';}
   return part.replace(/[.*+?^${}()|[\]\\]/g,'\\$&');
  }).join('');
  return {template,names,re:new RegExp(`^${source}$`)};
 });
 return patterns;
}

/* A figure the note saved in English ("12,345", "2.5") as the reader writes it
   (web/formatting.js, so an English reader sees the saved text), or null for a value
   that is not a figure or a page without the formatter. */
const ENGLISH_FIGURE=/^-?(?:\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?$/;
function figure(text){
 const found=ENGLISH_FIGURE.exec(text),format=globalThis.AtlasFormatting?.localeString;
 if(!found||!format)return null;
 const digits=found[1]?found[1].length-1:0;
 return format(Number(text.replace(/,/g,'')),{minimumFractionDigits:digits,maximumFractionDigits:digits},'en');
}

/**
 * A saved note in the reader's language: `say` is the page's t(key, values). Its values
 * are said too: figures in the reader's decimal mark and groups, catalogue words (a
 * landmark's kind, "Railway") in their words. The saved note stays English.
 */
export function sayNote(text,say){
 const saved=String(text);
 for(const {template,names,re} of compiled()){
  const found=re.exec(saved);
  if(!found)continue;
  const values={};
  names.forEach((name,i)=>{values[name]=figure(found[i+1])??say(found[i+1]);});
  return say(template,values);
 }
 return saved;
}
