/* SPDX-License-Identifier: MIT
 * CartoVox city styles (CB1, Phase A): named bundles over the city planner's own knobs.
 *
 * A style sets the street pattern, the walls and their ditch, the road count, the
 * citadel or castle, the eras (and so the suburbs and densities), the block and plot
 * mix, and the central places a town of that tradition puts first. It is a preset, not
 * a second planner: the city engine still plans and fills every street, wall, lot and
 * building. The style is saved as `recipe.cityStyle`; a city with no style is planned
 * exactly as it was before this module existed.
 *
 * The star fort's angled trace and outworks, the medina's fixed edge kasbah, the castle
 * town's retainer ring and edge temples, and the capital's walled palace precinct are
 * presets over the planner's own geometry; what a style cannot yet lay is approximated
 * and says so in the plan's notes.
 */

import catalogue from './looks/catalogue.js';
import {qid} from './cartovox-settlement-rng.js';
import {area,centroid,orientedBox,clipByLine,distToSegment,pointInRing} from './cartovox-settlement-geom.js';
import * as Det from './cartovox-settlement-math.js';

const freeze = value => Object.freeze(value);

/* The landmark kinds a style lays that are houses of prayer. */
const WORSHIP_KINDS = new Set(['cathedral', 'temple', 'church', 'abbey', 'chapel', 'shrine', 'mosque']);

const GRID_ROADS = freeze([0, 90, 180, 270]);

const COMMON_TOWN = Object.freeze({
  temple: true,
  plaza: true,
  shanty: false,
  buildingForms: true,
});

const style = (id, name, description, note, recipe, eras, wall, plazas, landmarks, arterials, palaceWalls) => freeze({
  id, name, description, note,
  recipe,
  eras,
  wall,
  plazas: plazas || freeze([]),
  landmarks: landmarks || freeze([]),
  arterials: arterials || freeze([]),
  palaceWalls: palaceWalls || freeze([]),
});

const oneEra = (density, walled) => freeze([Object.freeze({
  id: 'e1', share: 1, walled, industry: false, density,
})]);

/* A named square is sized for its people as for its tradition: a forum is about an
   insula, a medina courtyard stays small beside the mosque, a capital lays a parade,
   and a castle town widens its high street into a market. The three area anchors are
   for 3,000, 20,000 and 200,000 people; the points between interpolate in log measure. */
const STYLE_SQUARES = freeze({
  'star-fort': freeze({kind: 'place', shape: 'rect', areas: [2400, 6000, 12000], paving: 'cobbles'}),
  'walled-medina': freeze({kind: 'courtyard', shape: 'rect', areas: [900, 2000, 4000], paving: 'flags'}),
  'castle-town': freeze({kind: 'market', shape: 'market', areas: [1800, 4000, 8500], aspect: 4.5, market: true, paving: 'flags'}),
  'roman-castrum': freeze({kind: 'forum', shape: 'rect', areas: [2200, 4500, 9000], paving: 'cobbles'}),
  'grid-capital': freeze({kind: 'parade', shape: 'rect', areas: [4500, 10000, 22000], paving: 'flags'}),
});

function squareAreaFor(population, [small, middle, large]) {
  const people = Math.max(1, Number(population) || 3000);
  if (people <= 3000) return small;
  if (people >= 200000) return large;
  if (people <= 20000) return small * Det.pow(middle / small, Det.log(people / 3000) / Det.log(20000 / 3000));
  return middle * Det.pow(large / middle, Det.log(people / 20000) / Det.log(10));
}

function styleSquare(sizing, population) {
  if (!sizing) return {};
  const area = squareAreaFor(population, sizing.areas);
  const aspect = sizing.aspect || 1;
  const width = Math.sqrt(area / aspect), length = width * aspect;
  return {
    shape: sizing.shape, kind: sizing.kind, market: !!sizing.market, paving: sizing.paving,
    width: Math.round(width * 10) / 10, length: Math.round(length * 10) / 10,
    size: Math.round(Math.sqrt(area) * 10) / 10,
    area: Math.round(area), angle: 0,
  };
}

export const CITY_STYLES = freeze([
  style(
    'as-grown', 'As grown',
    'Today’s plan, grown from the ground and the people.',
    '',
    null, null, 'none', [], [], [],
  ),
  style(
    'star-fort', 'Star fort',
    'A compact planned town inside a bastioned trace, with a wet moat and a citadel.',
    'The star fort’s bastioned trace, ravelins and glacis are its wall and outworks.',
    {
      layout: 'grid',
      shape: 'round',
      settlement: {
        ...COMMON_TOWN,
        walls: true,
        wallMoat: 'wet',
        wallTrace: 'bastioned',
        wealthField: true,
        shantyClusters: true,
        roadCount: 4,
        roadBearings: GRID_ROADS,
        citadel: true,
        capital: false,
        citadelMoat: 'auto',
        urbanDensity: 14,
        coreCapacity: 1.35,
      },
      townPlan: {
        blockScale: 0.75, lotScale: 0.8, coverage: 0.6,
        irregularity: 0.3, slumShare: 0,
      },
      worldContext: { design: { orientation_rad: 0 } },
    },
    oneEra(430, true), 'auto',
    [Object.freeze({ point: freeze([0, 0]), size: 90 })],
    [],
    [],
  ),
  style(
    'walled-medina', 'Walled medina',
    'Dense irregular lanes and cul-de-sacs, a stone wall with few gates, a central mosque and souk, and a kasbah at the edge.',
    'The medina’s kasbah is a walled precinct at the old town’s edge.',
    {
      layout: 'organic',
      shape: 'organic',
      settlement: {
        ...COMMON_TOWN,
        walls: true,
        wallMoat: 'none',
        wealthField: true,
        shantyClusters: true,
        flatRoofs: true,
        roadCount: 2,
        roadBearings: freeze([0, 180]),
        citadel: false,
        capital: false,
        citadelMoat: 'none',
        urbanDensity: 18,
        coreCapacity: 1.4,
      },
      townPlan: {
        blockScale: 0.95, lotScale: 0.65, coverage: 0.6,
        irregularity: 2.4, slumShare: 0.08,
      },
    },
    oneEra(510, true), 'auto',
    [Object.freeze({ point: freeze([0, 0]), size: 110 })],
    [Object.freeze({ point: freeze([0, 0]), kind: 'temple' }),
     Object.freeze({ point: freeze([-74, -126]), kind: 'castle' })],
    [Object.freeze({ points: freeze([freeze([-100, -21]), freeze([-60, -9]), freeze([-37, 16]), freeze([0, 0]), freeze([48, -14]), freeze([76, 9]), freeze([101, 12])]), class: 'street', width: 7 })],
    [Object.freeze({ id: 'kasbah-wall', circuit: 'kasbah', gates: 'auto' })],
  ),
  style(
    'castle-town', 'Castle town',
    'A castle on high ground with a wet moat, retainer quarters around it, a merchant grid on the high road, and temples at the edge.',
    'The castle town lays its castle and merchant grid with ring roads for the retainers where space allows.',
    {
      layout: 'grid',
      shape: 'auto',
      settlement: {
        ...COMMON_TOWN,
        walls: false,
        wallMoat: 'none',
        roadCount: 4,
        roadBearings: GRID_ROADS,
        citadel: true,
        capital: false,
        citadelMoat: 'wet',
        urbanDensity: 12,
        coreCapacity: 1.2,
      },
      townPlan: {
        blockScale: 0.85, lotScale: 0.9, coverage: 0.55,
        irregularity: 0.5, slumShare: 0.02,
      },
      worldContext: { design: { orientation_rad: 0 } },
    },
    oneEra(300, false), 'none',
    [Object.freeze({ point: freeze([0, 0]), size: 90 })],
    [
      Object.freeze({ point: freeze([0, 0]), kind: 'temple' }),
      Object.freeze({ point: freeze([0, 90]), kind: 'barracks' }),
    ],
    [],
  ),
  style(
    'roman-castrum', 'Roman castrum',
    'A rectangular walled grid, two main streets crossing at a forum, four gates, a dry ditch and no citadel.',
    'The castrum’s wall is a rectangle round the built grid; its forum is the central square.',
    {
      layout: 'grid',
      shape: 'rectangular',
      settlement: {
        ...COMMON_TOWN,
        walls: true,
        wallMoat: 'dry',
        roadCount: 4,
        roadBearings: GRID_ROADS,
        citadel: false,
        castle: false,
        capital: false,
        citadelMoat: 'none',
        urbanDensity: 10,
        coreCapacity: 1,
        districtPattern: 'grid',
      },
      townPlan: {
        blockScale: 0.7, lotScale: 0.8, coverage: 0.5,
        irregularity: 0, slumShare: 0,
      },
      worldContext: { design: { orientation_rad: 0 } },
    },
    oneEra(320, true), 'rect',
    [Object.freeze({ point: freeze([0, 0]), size: 100 })],
    [Object.freeze({ point: freeze([0, 0]), kind: 'temple' })],
    [],
  ),
  style(
    'grid-capital', 'Grid capital',
    'A large rectangular walled grid on the compass, a walled palace precinct on the north–south axis, wide avenues and a wet moat.',
    'The capital’s palace precinct is a walled rectangle with its own gate and is the capital’s stronghold; its wide avenues are the main roads.',
    {
      layout: 'grid',
      shape: 'rectangular',
      settlement: {
        ...COMMON_TOWN,
        walls: true,
        wallMoat: 'wet',
        roadCount: 4,
        roadBearings: GRID_ROADS,
        citadel: false,
        capital: false,
        urbanDensity: 10,
        coreCapacity: 1.2,
        districtPattern: 'grid',
      },
      townPlan: {
        blockScale: 1.1, lotScale: 1, coverage: 0.5,
        irregularity: 0, slumShare: 0.02,
      },
      worldContext: { design: { orientation_rad: 0 } },
    },
    oneEra(360, true), 'rect',
    [Object.freeze({ point: freeze([0, 70]), size: 100 })],
    [Object.freeze({ point: freeze([0, -105]), kind: 'palace' })],
    [
      Object.freeze({ points: freeze([freeze([-120, 0]), freeze([120, 0])]), class: 'high', width: 20 }),
      // The wide avenue runs from the south gate to the palace gate.
      Object.freeze({ points: freeze([freeze([0, 140]), freeze([0, -20])]), class: 'high', width: 20 }),
    ],
    [Object.freeze({ id: 'palace-wall', circuit: freeze([freeze([-110, -190]), freeze([110, -190]), freeze([110, -20]), freeze([-110, -20])]), gates: 'auto' })],
  ),
]);

export const CITY_STYLE_IDS = freeze(CITY_STYLES.map(row => row.id));

/** The style a recipe names, or null for none and As grown. */
export function cityStyleOf(recipe) {
  const id = recipe?.cityStyle;
  if (!id || id === 'as-grown') return null;
  return CITY_STYLES.find(row => row.id === id) || null;
}

/** Whether a recipe's cityStyle is one this app knows; As grown is always known. */
export function isCityStyle(value) {
  return value === undefined || value === null || value === '' || CITY_STYLE_IDS.includes(value);
}

/**
 * The recipe a style plans with: the style's settings laid over the author's recipe.
 * Name, people, seed, ground, water, climate and any world context stay the author's.
 * The explicit road bearings are used only when the recipe has none of its own, so a
 * world's approach roads are never replaced by a blank town's compass.
 */
export function styledRecipe(recipe) {
  const chosen = cityStyleOf(recipe);
  if (!chosen) return recipe;
  const base = recipe || {};
  const baseSettlement = base.settlement || {};
  const out = {
    ...base,
    cityStyle: chosen.id,
    layout: chosen.recipe.layout,
    shape: chosen.recipe.shape,
    settlement: { ...baseSettlement, ...chosen.recipe.settlement },
    townPlan: { ...(base.townPlan || {}), ...(chosen.recipe.townPlan || {}) },
  };
  if (!Array.isArray(baseSettlement.roadBearings) || !baseSettlement.roadBearings.length) {
    out.settlement = { ...out.settlement, roadBearings: chosen.recipe.settlement.roadBearings };
  } else if (chosen.recipe.settlement.roadBearings) {
    const { roadBearings, ...rest } = out.settlement;
    out.settlement = { ...rest, roadBearings: baseSettlement.roadBearings };
  }
  if (base.worldContext && chosen.recipe.worldContext) {
    out.worldContext = {
      ...(base.worldContext || {}),
      ...chosen.recipe.worldContext,
      design: {
        ...(base.worldContext?.design || {}),
        ...chosen.recipe.worldContext.design,
      },
    };
  }
  return out;
}

const STYLE_PREFIX = 'style-';

function stylePrefix(chosen) {
  return `${STYLE_PREFIX}${chosen.id}-`;
}

function hasStyleEntries(intent, prefix) {
  return ['eras', 'walls', 'plazas', 'landmarks', 'arterials'].some(key =>
    (intent[key] || []).some(row => String(row?.id || '').startsWith(prefix)));
}

function styleEntries(chosen, population, faith = 'auto') {
  const prefix = stylePrefix(chosen);
  const eraId = `${prefix}e1`;
  const eras = (chosen.eras || []).map((era, i) => ({
    ...era, id: i ? `${prefix}e${i + 1}` : eraId,
  }));
  const walls = [
    ...(chosen.wall && chosen.wall !== 'none'
      ? [{ id: `${prefix}wall`, era: eraId, circuit: chosen.wall, gates: 'auto' }]
      : []),
    ...(chosen.palaceWalls || []).map(wall => ({
      ...wall, id: `${prefix}${wall.id}`, era: eraId,
    })),
  ];
  const sizing = STYLE_SQUARES[chosen.id];
  const plazas = (chosen.plazas || []).map((plaza, i) => ({
    ...plaza, ...styleSquare(sizing, population), id: `${prefix}plaza${i ? i + 1 : ''}`,
  }));
  // A town asked for no temples is laid without the style's mosque or temple
  // (recipe.settlement.faith, Temples and churches); the ids stay the style's own.
  const landmarks = (chosen.landmarks || []).map((mark, i) => ({
    ...mark, id: `${prefix}landmark${i ? i + 1 : ''}`,
  })).filter(mark => faith !== 'none' || !WORSHIP_KINDS.has(mark.kind));
  const arterials = (chosen.arterials || []).map((line, i) => ({
    ...line, id: `${prefix}arterial${i ? i + 1 : ''}`,
  }));
  return { eras, walls, plazas, landmarks, arterials };
}

/**
 * The input and intent a fresh style plan starts from. A style's own entries replace an
 * earlier style's entries; the author's own eras, walls, squares, landmarks and roads
 * stay. A saved city of the same style already carries its entries, so opening and
 * replanning it changes nothing.
 */
export function applyCityStyle(input, intent) {
  const chosen = cityStyleOf(input?.recipe);
  const culture=architecture(input?.recipe);
  if(culture){
    const [base,,mood]=String(input.style?.palette||'plan').split('~');
    const palette=base+'~'+culture.id+(mood?'~'+mood:'');
    input={...input,style:{...input.style,palette,forms:culture.forms}};
    if(!chosen)return culturalTown(input,intent,culture);
    input={...input,recipe:{...input.recipe,settlement:{...input.recipe.settlement,buildingForms:true}}};
  }
  if (!chosen) return { input, intent };
  const styled = { ...input, recipe: styledRecipe(input.recipe) };
  const prefix = stylePrefix(chosen);
  const faith = styled.recipe?.settlement?.faith === 'none' ? 'none' : 'auto';
  if (hasStyleEntries(intent, prefix)) {
    if (faith !== 'none') return { input: styled, intent };
    const landmarks = (intent.landmarks || []).filter(mark =>
      !(String(mark?.id || '').startsWith(prefix) && WORSHIP_KINDS.has(mark.kind)));
    return { input: styled, intent: landmarks.length === (intent.landmarks || []).length ? intent : { ...intent, landmarks } };
  }
  const next = { ...intent };
  for (const key of ['eras', 'walls', 'plazas', 'landmarks', 'arterials']) {
    next[key] = [...(intent[key] || [])].filter(row => !String(row?.id || '').startsWith(STYLE_PREFIX));
  }
  const entries = styleEntries(chosen, styled.recipe.settlement?.population, faith);
  for (const key of Object.keys(entries)) next[key] = [...next[key], ...entries[key]];
  return { input: styled, intent: next };
}

/** The style's note for the plan's notes, or ''. */
export function cityStyleNote(recipe) {
  return cityStyleOf(recipe)?.note || '';
}

/** City-wide axes and the local weave between them. Explicit plans win
 * over the architectural tradition. A route must fit on the actual site. */
const GRAMMARS = freeze({
  'walled-medina': {streets:'medina', pattern:'organic'},
  'roman-castrum': {streets:'castrum', pattern:'insulae'},
  'castle-town': {streets:'retainers', pattern:'grid'},
  'star-fort': {streets:'baroque', pattern:'grid'},
  'grid-capital': {streets:'avenues', pattern:'grid'},
});
const cultures = new Map(catalogue.cultures.map(c=>[c.id,c]));
export function architecture(recipe) {
  return cultures.get(recipe?.settlement?.culture);
}
export function streetGrammar(recipe) {
  const streets=architecture(recipe)?.plan?.streets;
  return GRAMMARS[recipe?.cityStyle] || Object.values(GRAMMARS).find(g=>g.streets===streets)
    || (streets ? {streets,pattern:streets} : null);
}

const along = (a,b,t,offset=0) => {
  const dx=b[0]-a[0], dy=b[1]-a[1], l=Det.hypot(dx,dy)||1;
  return [a[0]+dx*t-dy/l*offset,a[1]+dy*t+dx/l*offset];
};

export function styleRoads(lines, recipe, centre, reach, fits) {
  const grammar = streetGrammar(recipe)?.streets;
  if (!grammar) return;
  const radial=lines.filter(l=>l.kind==='radial');
  const add=(id,points,width,kind='avenue')=>{
    if(fits(points)) lines.push({id:'style-road-'+id,kind,points,class:'main',width});
  };
  const loop=(id,at,r,n,width)=>{
    const points=Array.from({length:n},(_,i)=>{
      const angle=i*2*Math.PI/n;
      return [at[0]+r*Det.cos(angle),at[1]+r*Det.sin(angle)];
    });
    add(id,[...points,points[0]],width,'ring');
  };
  // The short turns of the souk keep the gates and bridge landings fixed.
  if(grammar==='medina'){
    for(const road of radial){
      const a=road.points[0], b=road.points.at(-1);
      const length=Det.hypot(a[0]-b[0],a[1]-b[1]);
      if(length<45) continue;
      const n=Math.max(3,Math.ceil(length/64)), d=Math.min(22,length/n*.32);
      const turns=[a,...Array.from({length:n-1},(_,k)=>along(a,b,(k+1)/n,k%2?-d:d)),b];
      if(fits(turns)) road.points=turns;
      road.width=6;
    }
  } else if(grammar==='castrum'){
    for(const road of radial) road.width=14;
  } else if(grammar==='retainers'){
    // Two circuits around the inner town, inside the high-road approaches.
    // Below the room needed for a keep and two circuits, put the
    // retainer quarter to one side of the market, leaving the keep a site.
    const small=reach<280;
    const keep=small?centre.map(v=>v-reach*.27):centre;
    let radius=reach*(small?.45:.92);
    while(radius>60){
      const before=lines.length;
      loop('retainer-outer',keep,radius,16,8);
      if(lines.length>before){loop('retainer-inner',keep,radius-Math.max(28,radius*.17),16,8);break;}
      radius*=.95;
    }
  } else if(grammar==='baroque'){
    // The diagonal streets run from the parade ground to a diamond
    // connecting the four main approaches, short of the glacis.
    let diamond;
    for(let r=reach*.8;r>=60;r*=.91){
      diamond=Array.from({length:4},(_,i)=>[centre[0]+r*Det.cos(i*Math.PI/2),centre[1]+r*Det.sin(i*Math.PI/2)]);
      if(fits([...diamond,diamond[0]]))break;
    }
    if(!diamond)return;
    for(let i=0;i<4;i++){
      // Leave the north-west quadrant intact for the citadel.
      if(i===2||recipe.settlement.population<5000&&i===1)continue;
      const a=diamond[i], b=diamond[(i+1)%4];
      add('parade-'+i,[centre,along(a,b,.5)],11);
      add('diagonal-'+i,[a,b],9);
    }
  } else if(grammar==='avenues'){
    for(const road of radial)road.width=18;
    const x=Math.max(110,reach*.43),y=70,r=Math.min(29,x*.17);
    for(const sign of [-1,1]){
      const at=[sign*x,y];
      const before=lines.length;
      loop('round-'+sign,at,r,24,10);
      if(lines.length>before)add('boulevard-'+sign,[[0,y],[sign*(x-r),y]],18);
    }
  }
}

// A cul-de-sac starts on a public frontage, then forks inside the block.
// Cut three buildable plots around it before subdivision, so the lanes
// have real front doors and no house is erased to make room for them.
export function medinaCourts(blocks,graph) {
  const alleys=[], mouths=new Map();
  const parts=blocks.flatMap(block=>{
    const {ring,streets,centroid:c}=block;
    if(block.area<250 || !pointInRing(c,ring))return [block];
    let k=-1,span=0;
    for(const [i,a] of ring.entries()){
      if(!['lane','street',''].includes(streets[i].role)) continue;
      const b=ring[(i+1)%ring.length],l=Det.hypot(b[0]-a[0],b[1]-a[1]);
      if(l>span){span=l;k=i;}
    }
    if(span<13)return [block];
    const a=ring[k], b=ring[(k+1)%ring.length], edge=streets[k].edge;
    const u=[(b[0]-a[0])/span,(b[1]-a[1])/span],v=[-u[1],u[0]];
    const project=(p,d)=>d[0]*(p[0]-c[0])+d[1]*(p[1]-c[1]);
    if(project(a,v)>0){v[0]*=-1;v[1]*=-1;}
    const at=(d,s)=>[c[0]+d[0]*s,c[1]+d[1]*s];
    const front=at(v,project(a,v)-streets[k].width/2-1.5);
    if(project(a,v)>-5 || distToSegment(front,graph.point(graph.ea[edge]),graph.point(graph.eb[edge]))>.1)return [block];
    const clear=Math.min(...ring.map((p,i)=>distToSegment(c,p,ring[(i+1)%ring.length])));
    if(clear<4)return [block];
    const rear=clipByLine(ring,{p:at(v,1.4),n:v})[0];
    const fore=clipByLine(ring,{p:at(v,-1.4),n:v})[1];
    if(!fore||!rear)return [block];
    let plots=[rear,clipByLine(fore,{p:at(u,-1.4),n:u})[1],clipByLine(fore,{p:at(u,1.4),n:u})[0]];
    if(plots.some(p=>!p||area(p)<38||!pointInRing(centroid(p),ring)))return [block];
    const back=at(v,clear*.78);
    const split=[clipByLine(rear,{p:at(u,-1.4),n:u})[1],clipByLine(rear,{p:at(u,1.4),n:u})[0]];
    const fourth=clear>7&&split.every(p=>p&&area(p)>40&&pointInRing(centroid(p),ring));
    if(fourth)plots=[...plots.slice(1),...split];
    const lane={role:'lane',cls:2,width:2.8};
    if(!mouths.has(edge))mouths.set(edge,[]);
    mouths.get(edge).push(front);
    for(const end of [front,at(u,clear*.8),at(u,-clear*.8),...(fourth?[back]:[])])alleys.push({points:[c,end],cls:'alley',role:'lane',width:2.8,flags:0});
    return plots.map(points=>({...block,id:qid(...centroid(points)),ring:points,
      centroid:centroid(points),area:area(points),box:orientedBox(points),
      streets:points.map((p,i)=>{
        const m=along(p,points[(i+1)%points.length],.5);
        return streets[ring.findIndex((q,t)=>distToSegment(m,q,ring[(t+1)%ring.length])<.01)]||lane;
      })}));
  });
  return {parts,alleys,mouths};
}

// A culture supplies a plan only when no explicit city style was requested.
// A saved plan already owns its intent: do not restore a deleted square or wall.
export const CITY_CULTURES = freeze(catalogue.cultures.map(({id,label,tongue_hint})=>
  freeze({id,label,tongue:tongue_hint})));

function culturalTown(input,intent,culture) {
  const {plan,forms,id}=culture;
  const rect=['castrum','avenues','insulae'].includes(plan.streets);
  const town=input.recipe.settlement;
  const walled=town.walls??(forms.walls!=='open');
  const settlement={...town,buildingForms:true,walls:walled,
    citadel:town.citadel??(plan.streets==='retainers'),
    ...(rect&&!town.roadBearings?.length?{roadBearings:GRID_ROADS,roadCount:4}:{})};
  const recipe={...input.recipe,settlement,...(rect?{layout:'grid',shape:'rectangular'}:{})};
  const next={...input,recipe};
  const prefix='style-'+id+'-';
  if(input.state?.districts||hasStyleEntries(intent,prefix))return {input:next,intent};
  const era=intent.eras[0]||{...oneEra(310,walled)[0],id:prefix+'era'};
  const additions={...intent,eras:intent.eras.length?intent.eras:[era]};
  // Squaring the circuit fills the corners outside the requested area.
  // With an area budget keep the surveyed streets and follow the footprint.
  if(walled&&!intent.walls.length)additions.walls=[{id:prefix+'wall',era:era.id,circuit:rect&&!town.targetAreaKm2?'rect':'auto',gates:'auto'}];
  const size=Object.values(STYLE_SQUARES).find(s=>s.kind===plan.squares)||
    {...STYLE_SQUARES['star-fort'],kind:plan.squares,shape:'round'};
  const point=plan.streets==='avenues'?[0,70]:[0,0];
  const square=styleSquare(size,town.population);
  if(town.plaza!==false&&!intent.plazas.length)additions.plazas=[{id:prefix+'plaza',point,...square}];
  if(plan.landmark&&!intent.landmarks.length&&!(WORSHIP_KINDS.has(plan.landmark)&&(town.faith==='none'||town.temple===false))){
    additions.landmarks=[{id:prefix+'landmark',point:[point[0],point[1]-square.width/2-20],kind:plan.landmark}];
  }
  return {input:next,intent:additions};
}
