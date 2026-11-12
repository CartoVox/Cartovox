/* SPDX-License-Identifier: MIT. Bread and water for a settlement (F-4i).

   A town eats grain it cannot grow in a week, so it keeps a store; the grain
   has to be ground, so it has mills; and in a dry land its fields drink from
   channels, not from the sky. The generator draws all three (granaries sized
   to the town's reserve, mills by the river or out in the fields, and
   irrigation channels from its water to its farms when the land is dry), and
   this reports them back, after any hand edit, in the same illustrative
   terms as the land budget: planning assumptions, not a food simulation. */
import {landPlan} from './cartovox-settlement-land.js';
// A figure from toFixed in the reader's decimal mark (web/formatting.js).
const decimalText = figure => globalThis.AtlasFormatting?.localDecimal?.(figure) ?? figure;
// A figure as the reader's language writes it (web/formatting.js): an
// English interface keeps the device's own, as toLocaleString() wrote it.
const deviceNumber = (value, options) => (globalThis.AtlasFormatting?.localeString
  ?? ((number, given) => number.toLocaleString(undefined, given)))(value, options, null);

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
// Its report in the reader's language (web/interface-language.js), English in a worker.
const t=(key,values={})=>globalThis.AtlasInterfaceLanguage?.t(key,values)??key.replace(/\{(\w+)\}/g,(match,name)=>name in values?String(values[name]):match);
export function foodSummary(report){
 if(!report||!report.population)return '';
 const parts=[];
 const grain={count:report.granaries,tonnes:deviceNumber(Math.round(report.storage_tonnes)),months:decimalText(report.months_stored.toFixed(1)),people:deviceNumber(report.population)};
 if(report.granaries)parts.push(report.granaries===1?t('1 granary holds about {tonnes} t of grain, {months} months of bread for {people} people',grain)
  :t('{count} granaries hold about {tonnes} t of grain, {months} months of bread for {people} people',grain));
 else parts.push(t('No granary stores the town’s grain'));
 const mills={count:report.mills_drawn,per:PEOPLE_PER_MILL,needed:deviceNumber(report.mills_needed)};
 if(report.mills_drawn)parts.push(report.mills_drawn===1?t('1 mill grinds it (a mill served about {per} people, so {needed} would stand across the whole catchment)',mills)
  :t('{count} mills grind it (a mill served about {per} people, so {needed} would stand across the whole catchment)',mills));
 const farms=report.irrigated_farms===1?t('1 farm'):t('{count} farms',{count:report.irrigated_farms});
 if(report.dry)parts.push(report.irrigation_channels?(report.irrigation_channels===1?t('1 irrigation channel waters {farms} in this dry land',{farms})
  :t('{count} irrigation channels water {farms} in this dry land',{count:report.irrigation_channels,farms})):t('the land is dry and no channel waters its fields'));
 return t('Food: {parts}. Planning assumptions, not measured yields.',{parts:parts.join('; ')});
}
