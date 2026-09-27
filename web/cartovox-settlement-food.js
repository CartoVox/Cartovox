/* SPDX-License-Identifier: MIT. Bread and water for a settlement (F-4i).

   A town eats grain it cannot grow in a week, so it keeps a store; the grain
   has to be ground, so it has mills; and in a dry land its fields drink from
   channels, not from the sky. The generator draws all three (granaries sized
   to the town's reserve, mills by the river or out in the fields, and
   irrigation channels from its water to its farms when the land is dry), and
   this reports them back, after any hand edit, in the same illustrative
   terms as the land budget: planning assumptions, not a food simulation. */
import {landPlan} from './cartovox-settlement-land.js';

/* About 700 g of grain a day: 0.25 tonnes a person a year. */
export const GRAIN_T_PER_PERSON_YEAR=.25;
/* A town that could not hold half a year's bread was one bad harvest from famine. */
export const RESERVE_MONTHS=6;
/* What one drawn store holds: a raised granary or tithe barn, or a city's
   great granary. */
export const GRANARY_T={small:150,great:400};
export const GREAT_GRANARY_FROM=5000;
/* Domesday England had about six thousand mills for a million and a half people. */
export const PEOPLE_PER_MILL=250;
/* Dry enough that fields are watered by hand: under this much rain a year. */
export const DRY_MM=450;

/** Whether the settlement's fields need water brought to them. */
export function isDry(recipe){
 const rain=Number(recipe?.worldContext?.evidence?.precip_annual);
 if(Number.isFinite(rain))return rain<DRY_MM;
 return ['desert','steppe'].includes(landPlan(recipe).biome);
}

/** What the generator sets out to draw for this recipe. */
export function foodPlan(recipe,{village=false}={}){
 const population=Number(recipe?.settlement?.population)||0;
 if(population<100)return {population,granaries:0,granarySize:'small',mills:0,dry:isDry(recipe),reserveTonnes:0};
 const great=!village&&population>=GREAT_GRANARY_FROM,capacity=GRANARY_T[great?'great':'small'];
 const reserveTonnes=population*GRAIN_T_PER_PERSON_YEAR*RESERVE_MONTHS/12;
 return {
  population,reserveTonnes,granarySize:great?'great':'small',
  granaries:Math.max(1,Math.min(12,Math.ceil(reserveTonnes/capacity))),
  // The sheet draws the nearer mills, as it draws the nearer fields.
  mills:Math.max(1,Math.min(6,Math.ceil(population/1500))),
  dry:isDry(recipe),
 };
}

/** The settlement's stores, mills and channels as they stand, after any edits. */
export function foodReport(recipe,features){
 const population=Number(recipe?.settlement?.population)||0;
 const shown=(features||[]).filter(f=>f?.properties&&!f.properties.hidden);
 const granaries=shown.filter(f=>f.properties.kind==='granary');
 const capacity=granaries.reduce((sum,f)=>sum+(GRANARY_T[f.properties.store_size]||GRANARY_T.small),0);
 const monthly=population*GRAIN_T_PER_PERSON_YEAR/12;
 const windmills=shown.filter(f=>f.properties.kind==='windmill').length,watermills=shown.filter(f=>f.properties.kind==='watermill').length;
 const channels=shown.filter(f=>f.properties.kind==='channel');
 const farms=new Set(channels.map(f=>f.properties.farm_id).filter(Boolean));
 const mills=windmills+watermills;
 return {
  model:'illustrative-food-v1',population,
  granaries:granaries.length,storage_tonnes:capacity,reserve_tonnes:population*GRAIN_T_PER_PERSON_YEAR*RESERVE_MONTHS/12,
  months_stored:monthly>0?capacity/monthly:0,
  windmills,watermills,mills_drawn:mills,mills_needed:Math.ceil(population/PEOPLE_PER_MILL),
  people_per_drawn_mill:mills?Math.round(population/mills):null,
  dry:isDry(recipe),irrigation_channels:channels.length,irrigated_farms:farms.size,
 };
}

/** One sentence for the Settlement Studio, or '' when there is nothing to say. */
export function foodSummary(report){
 if(!report||!report.population)return '';
 const parts=[];
 if(report.granaries)parts.push(`${report.granaries} granar${report.granaries===1?'y holds':'ies hold'} about ${Math.round(report.storage_tonnes).toLocaleString()} t of grain, ${report.months_stored.toFixed(1)} months of bread for ${report.population.toLocaleString()} people`);
 else parts.push('No granary stores the town’s grain');
 if(report.mills_drawn)parts.push(`${report.mills_drawn} mill${report.mills_drawn===1?'':'s'} grind${report.mills_drawn===1?'s':''} it (a mill served about ${PEOPLE_PER_MILL} people, so ${report.mills_needed.toLocaleString()} would stand across the whole catchment)`);
 if(report.dry)parts.push(report.irrigation_channels?`${report.irrigation_channels} irrigation channel${report.irrigation_channels===1?' waters':'s water'} ${report.irrigated_farms} farm${report.irrigated_farms===1?'':'s'} in this dry land`:'the land is dry and no channel waters its fields');
 return `Food: ${parts.join('; ')}. Planning assumptions, not measured yields.`;
}
