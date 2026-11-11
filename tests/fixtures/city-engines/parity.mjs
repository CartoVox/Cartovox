// SPDX-License-Identifier: MIT
// The same cities planned in whichever JavaScript engine runs this file, printed as one
// JSON line of fingerprints (tests/test_city_engine_parity.py runs it under Node, which is
// Chromium's V8, and under the macOS JavaScriptCore shell, which is the WebKit the desktop
// app plans in). The two lines must be equal: same seed, same city, building for building.
//
// The JavaScriptCore shell is a bare engine, so the few page globals the planner touches
// are stood in for here when they are missing; none of them does arithmetic.
const say=globalThis.console?.log?.bind(console)??globalThis.print;
globalThis.performance??={now:()=>Date.now()};
globalThis.structuredClone??=function clone(value){
 if(value===null||typeof value!=='object')return value;
 if(ArrayBuffer.isView(value))return value.slice();
 if(Array.isArray(value))return value.map(clone);
 if(value instanceof Map)return new Map([...value].map(([k,v])=>[k,clone(v)]));
 const out={};
 for(const [k,v] of Object.entries(value))out[k]=clone(v);
 return out;
};
globalThis.TextEncoder??=class{
 encode(text){
  const out=[];
  for(const ch of String(text)){
   const c=ch.codePointAt(0);
   if(c<0x80)out.push(c);
   else if(c<0x800)out.push(0xc0|c>>6,0x80|c&63);
   else if(c<0x10000)out.push(0xe0|c>>12,0x80|c>>6&63,0x80|c&63);
   else out.push(0xf0|c>>18,0x80|c>>12&63,0x80|c>>6&63,0x80|c&63);
  }
  return Uint8Array.from(out);
 }
};

const {planCity}=await import('../../../web/cartovox-city-plan.js');
const {fillDistrict}=await import('../../../web/cartovox-city-fill.js');
const {encodeChunk,canonicalJSON}=await import('../../../web/cartovox-city-doc.js');
const {generate}=await import('../../../web/cartovox-settlement.js');

/* FNV-1a over bytes, as hex. */
function fnv(bytes,h=0x811c9dc5){
 for(let i=0;i<bytes.length;i++){h^=bytes[i];h=Math.imul(h,0x01000193)>>>0;}
 return h.toString(16).padStart(8,'0');
}
const text=value=>fnv(new TextEncoder().encode(value));
/* A plan's JSON with its typed arrays as their fingerprints and its timing left out. */
const planText=plan=>canonicalJSON(JSON.parse(JSON.stringify(plan,(key,value)=>
 key==='plan_ms'?undefined:ArrayBuffer.isView(value)?fnv(new Uint8Array(value.buffer,value.byteOffset,value.byteLength)):value)));

const recipe=(seed,population,extra={})=>({version:1,engine:'auto',seed,settlement:{name:'Parity',population,temple:true,plaza:true},...extra});
const water=(surface,bearingDeg)=>({waterSystem:{version:1,basis:'authored',surface,bearingDeg,riverWidthM:40}});
const CITIES={
 'village-150':recipe(7,150),
 'town-4000-river':recipe(1,4000,water('river',30)),
 'town-9000-hilltop':recipe(3,9000,{layout:'hilltop',...water('river',30)}),
 'town-12000-coast':recipe(5,12000,water('coast',200)),
 // A realm's seat, so its citadel is sited and raised in both engines too.
 'city-60000-river':(r=>({...r,settlement:{...r.settlement,capital:true,citadel:true}}))(recipe(42,60000,water('river',30))),
};
const SETTLEMENTS={
 'castle-concentric':{version:1,engine:'castle',seed:6,settlement:{name:'Keep',population:800},castle:{style:'concentric',moat:'wet'}},
 'settlement-2500':recipe(9,2500,water('river',30)),
};

const only=globalThis.process?.argv?.slice(2)??globalThis.scriptArgs??[];
const out={};
for(const [name,r] of Object.entries(CITIES)){
 if(only.length&&!only.includes(name))continue;
 const plan=planCity({version:1,recipe:r});
 out[name]={plan:text(planText({...plan,input:undefined})),districts:plan.districts.map(spec=>fnv(encodeChunk(fillDistrict(spec).chunk)))};
}
for(const [name,r] of Object.entries(SETTLEMENTS)){
 if(only.length&&!only.includes(name))continue;
 const made=generate(r);
 delete made.source.geojson.metadata.generated_at;
 out[name]={source:text(JSON.stringify(made.source))};
}
say(JSON.stringify(out));
