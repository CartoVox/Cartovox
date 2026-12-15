/* Shared look resolver for classic pages and synchronous module workers. */
(function(root, factory) {
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  root.CartoVoxLook = api;
})(globalThis, function() {
  'use strict';
  const schemas = {looks:'look', cultures:'culture', moods:'mood'};
  const valid = id => typeof id === 'string' && /^[a-z][a-z0-9_-]*$/.test(id);
  const colour = /^#(?:[0-9a-f]{3}|[0-9a-f]{6})$|^rgba?\([0-9., ]+\)$/i;
  const core = ['paper','land','water','road','roof','ink'];
  const entries = (obj, fn) => Object.fromEntries(Object.entries(obj).map(([k,v]) => [k,fn(v,k)]));
  let catalogue, loading;
  const invalidStyle = id => TypeError((globalThis.AtlasInterfaceLanguage?.t?.('Invalid style') ?? 'Invalid style') + ' (' + id + ')');
  const record = v => v != null && typeof v === 'object' && !Array.isArray(v);
  function validateGroups(r) {
    for (const k of ['forms','trees','ink','paper','light','type','scene','world']) {
      if (k in r && !record(r[k])) throw TypeError(k);
    }
    for (const key of ['roofs','footprints']) {
      const dist = r.forms?.[key];
      if (dist === undefined) continue;
      if (!record(dist)) throw TypeError(key);
      const values = Object.values(dist);
      if (values.some(n => !Number.isFinite(n) || n < 0) ||
          (values.length && Math.abs(values.reduce((a,b)=>a+b,0)-1) > 1e-6)) throw TypeError(key);
    }
    const sizes = r.type?.sizes_mm;
    if (sizes !== undefined && (!record(sizes) || Object.values(sizes).some(n => !Number.isFinite(n) || n <= 0)))
      throw TypeError('sizes_mm');
    for (const [key,n] of Object.entries(r.ink || {})) {
      if (key.endsWith('_mm') && (!Number.isFinite(n) || n < 0)) throw TypeError(key);
    }
    const {sun, shadows} = r.light || {};
    if ((sun !== undefined && (!Number.isFinite(sun) || sun < 0 || sun >= 360)) ||
        (shadows !== undefined && typeof shadows !== 'boolean')) throw invalidStyle(r.id);
    for (const name of [...Object.values(r.trees || {}), r.paper?.texture, r.ink?.line, r.world?.map_style,
                        r.forms?.walls, r.forms?.towers, r.forms?.gates]) {
      if (name !== undefined && !valid(name)) throw invalidStyle(r.id);
    }
    for (const k of ['object_style','local']) {
      if (r.scene?.[k] !== undefined && !record(r.scene[k])) throw TypeError(k);
    }
  }
  function validate(row, group = 'looks') {
    if (!valid(row?.id) || row.schema !== 'cartovox-'+schemas[group]+'/1') throw TypeError(group);
    if (group === 'moods') {
      if (!Array.isArray(row.ops) || row.ops.some(o => o.op === 'mix' ? !colour.test(o.toward) ||
        !Array.isArray(o.keys) || !Number.isFinite(o.t) : o.op !== 'set' || !/^render\.[a-zA-Z_]+$/.test(o.path)))
        throw TypeError('ops');
      return row;
    }
    validateGroups(row);
    if (typeof row.label !== 'string' || !row.label.trim() ||
        (group === 'looks' && core.some(k => !row.palette?.[k])) ||
        !Object.values({...row.palette, ...row.wards, ...row.materials}).every(c => colour.test(c)) ||
        !Array.isArray(row.aliases ?? []) || row.aliases?.some(a => !valid(a))) throw TypeError(row.id);
    return row;
  }
  function register(data) {
    const next = {formulas:data.formulas, aliases:new Map()};
    for (const group of Object.keys(schemas)) {
      const rows = data[group] ?? [];
      next[group] = new Map(rows.map(r => [validate(r,group).id, structuredClone(r)]));
      if (rows.length !== next[group].size) throw TypeError(group);
    }
    for (const row of next.looks.values()) for (const a of row.aliases || []) {
      if (next.looks.has(a) || next.aliases.has(a)) throw TypeError(a);
      next.aliases.set(a,row.id);
    }
    catalogue = next;
  }
  async function load() {
    async function readJSON(path) {
      const res = await fetch('/looks/'+path);
      if (!res.ok) throw Error(path);
      return res.json();
    }
    const index = await readJSON('index.json'), data = {formulas:await readJSON('_formulas.json')};
    await Promise.all(Object.keys(schemas).map(async group => {
      data[group] = await Promise.all(index[group].map(id => {
        if (!valid(id)) throw TypeError(group);
        return readJSON((group === 'looks' ? '' : group+'/')+id+'.json');
      }));
    }));
    register(data);
  }
  function ready() {
    if (catalogue) return Promise.resolve();
    return loading ??= load().catch(error => { loading = null; throw error; });
  }
  function ids({featured = false} = {}) {
    const rank = r => (featured && r.featuredOrder != null) ? r.featuredOrder : r.order || 0;
    return [...catalogue.looks.values()].filter(r => !featured || r.featured)
      .sort((a,b) => rank(a)-rank(b)).map(r => r.id);
  }
  const alias = id => catalogue?.aliases.get(id) ?? id;
  function parseKey(text) {
    const m = /^([\w-]+)(?:@(summer|winter|spring|autumn))?(?:~([\w-]*)(?:~([\w-]+)(?::(\d+(?:\.\d+)?))?)?)?$/.exec(text);
    if (!m || !valid(m[1]) || (m[3] && !valid(m[3])) || (m[4] && !valid(m[4])) || Number(m[5])>1) throw TypeError('look');
    return {look:alias(m[1]), season:m[2]||'summer', culture:m[3]||null, mood:m[4]||null, amount:Number(m[5]||0)};
  }
  function key({look, season='summer', culture=null, mood=null, amount=0}) {
    const text = alias(look)+(season==='summer'?'':'@'+season)+(culture||mood?'~'+(culture||''):'')+(mood?'~'+mood+':'+amount:'');
    parseKey(text);
    return text;
  }
  function parseColour(s) {
    const hex = s.length === 4 ? s.slice(1).split('').map(c=>c+c).join('') : s.slice(1);
    return [0,2,4].map(i=>parseInt(hex.slice(i,i+2),16));
  }
  function mix(a,b,t) {
    const q=parseColour(b);
    return '#'+parseColour(a).map((v,i)=>Math.round(v+(q[i]-v)*t).toString(16).padStart(2,'0')).join('');
  }
  function formula(expr, p) {
    if (!Array.isArray(expr)) return p[expr] ?? expr;
    const [op,left,right,t] = expr, a = formula(left,p);
    if (op==='mix') return mix(a,formula(right,p),t);
    if (op==='rgba') return 'rgba('+parseColour(a).join(',')+','+right+')';
    if (op==='lighter' || op==='darker') return mix(a,op==='lighter'?'#ffffff':'#000000',right);
    throw TypeError(op);
  }
  function seasonal(style,season){
   const dark=parseColour(style.paper).slice(0,3).reduce((a,b)=>a+b,0)<300;
   const out={...style,id:`${style.id}@${season}`,season};
   const wards=(colour,t,only=GREEN_WARDS)=>Object.fromEntries(Object.entries(style.wards).map(([ward,c])=>[ward,only.includes(ward)?mix(c,colour,t):c]));
   if(season==='spring'){
    const leaf='#9cc46a',blossom=dark?'#b49aa8':'#f3d6df';
    return {...out,countryside:mix(style.countryside,'#c9dca0',.18),fields:style.fields.map((f,i)=>mix(f,i%2?leaf:'#c7d98c',.3)),
     green:mix(style.green,leaf,.3),tree:mix(style.tree,'#8fc05e',.35),treeDark:mix(style.treeDark,'#4f7a32',.2),hedge:mix(style.hedge,leaf,.25),
     wards:{...wards(leaf,.22),garden:mix(mix(style.wards.garden,leaf,.22),blossom,.25)},lot:mix(style.lot,leaf,.1),blossom,
     // A share of every stand of trees in flower, the yards' fruit trees among them.
     treeTints:[[mix(blossom,style.tree,.15),.22]]};
   }
   if(season==='autumn'){
    const gold=mix(style.tree,'#d2a23c',.6),russet=mix(style.tree,'#a8502a',.6);
    return {...out,countryside:mix(style.countryside,'#d2b57c',.22),fields:style.fields.map((f,i)=>mix(f,i%2?'#c79a52':'#d8b36a',.4)),
     green:mix(style.green,'#b39a55',.35),tree:mix(style.tree,'#b8742e',.55),treeDark:mix(style.treeDark,'#6b3d1c',.45),hedge:mix(style.hedge,'#8a6a3a',.4),
     wards:wards('#c29a5c',.3),lot:mix(style.lot,'#c9a66a',.12),
     // The leaves turn at their own pace: some trees gold, some russet, the rest still turning.
     treeTints:[[gold,.32],[russet,.28]]};
   }
   const sepia=!dark&&paletteGreen(style.land)<.5&&warmth(style.paper)>=SEPIA_WARMTH;
   const snow=dark?'#8a96a8':sepia?mix(style.paper,'#ffffff',.45):'#f1f4f7',k=dark?.45:.72;
   const roofs=Object.fromEntries(Object.entries(style.materials).map(([name,m])=>{const base=mix(m.base,snow,.6);return [name,{...m,base,shade:mix(m.shade,snow,.35),line:mix(m.line,snow,.15)}];}));
   return {...out,land:mix(style.land,snow,k),countryside:mix(style.countryside,snow,k),lot:mix(style.lot,snow,k*.85),block:mix(style.block,snow,k*.7),
    // The streets are trodden snow, a little greyer than the yards; their kerbs still show.
    road:mix(style.road,snow,k*.8),track:mix(style.track,snow,k*.55),bank:mix(style.bank,snow,k*.7),
    fields:style.fields.map(f=>mix(f,snow,k*1.05>1?1:k*1.05)),green:mix(style.green,snow,k),
    tree:mix(style.tree,dark?'#3a3430':'#7a6b5c',.65),treeDark:mix(style.treeDark,dark?'#1c1815':'#4a3e33',.5),hedge:mix(style.hedge,'#7a6e64',.5),
    wards:Object.fromEntries(Object.entries(style.wards).map(([ward,c])=>[ward,mix(c,snow,k*.75)])),
    roof:mix(style.roof,snow,.6),mass:mix(style.mass,snow,.45),materials:roofs,
    ice:mix(style.water,snow,.55),iceEdge:mix(style.waterEdge,snow,.3)};
  }
  /* The wards whose ground is grown: the season shows in them. */
  const GREEN_WARDS=['green','garden','park','cemetery','farm','toft'];
  /* How green a land colour is, 0 to 1 (paletteHue's reading). */
  const GREEN_FROM=8,GREEN_SPAN=20;
  function paletteGreen(land){const [r,g,b]=parseColour(land);return Math.min(1,Math.max(0,(g-(r+b)/2-GREEN_FROM)/GREEN_SPAN));}
  /* How much redder than blue a colour is, in 0-255 steps: a paper this warm is sepia's. */
  const warmth=colour=>{const [r,,b]=parseColour(colour);return r-b;};
  const SEPIA_WARMTH=20;
  function merge(base, overlay) {
    const result = {...base};
    for (const [k,v] of Object.entries(overlay)) {
      if (['constructor','prototype','__proto__'].includes(k)) throw TypeError(k);
      result[k] = v && typeof v==='object' && !Array.isArray(v) ? merge(base?.[k],v) : v;
    }
    return result;
  }
  function sourceFor(spec) {
    const {look,season,culture,mood,amount} = parseKey(typeof spec==='string'?spec:key(spec));
    const source = catalogue.looks.get(look);
    if (!source || (culture && !catalogue.cultures.has(culture)) || (mood && !catalogue.moods.has(mood))) throw TypeError(look);
    const {id,label,schema,plan,tongue_hint,...overlay} = catalogue.cultures.get(culture) || {};
    return {row:merge(source,overlay),look,season,culture,mood,amount};
  }
  // Group settings never replace flat ink/paper colours used by legacy painters.
  function groups(spec) {
    const source = sourceFor(spec), {row} = source;
    const style = paintStyle(source);
    const result = entries(catalogue.formulas.groups, (defaults,k) => merge(defaults,row[k] || {}));
    result.paper.texture ??= style.textures.paper;
    result.type.sizes_mm = {...entries(catalogue.formulas.type.roles, (_,role) => style.type[role].size * 25.4 / 96),
                            ...result.type.sizes_mm};
    result.materials = {...row.materials};
    for (const [k,v] of Object.entries(style.materials)) if (!k.includes('.')) result.materials['roof.'+k] = v.base;
    return structuredClone(result);
  }
  function resolve(spec) {
    return structuredClone(paintStyle(sourceFor(spec)));
  }
  function paintStyle({row,look,season,culture,mood,amount}) {
    const f = catalogue.formulas, p = {...row.palette}, evaluate = expr => formula(expr,p);
    for (const [k,v] of Object.entries(f.palette)) p[k] ??= evaluate(v);
    const flat = row.family==='flat', roofs = entries(f['@palette'][flat?'flat':'materials'],evaluate), flags = {};
    for (const [k,v] of Object.entries(row.materials || {})) roofs[k.replace(/^roof\./,'')] = v;
    if (mood && (amount || !['ruin','contours'].includes(mood))) for (const op of catalogue.moods.get(mood).ops) {
      if (op.op==='set') flags[op.path.slice(7)] = op.value==='$amount'?amount:op.value;
      else for (const path of op.keys) {
        const [group,k] = path.split('.'), target = group==='materials'?roofs:p;
        for (const name of Object.keys(target)) if ((name===k || k==='*') && target[name].startsWith('#'))
          target[name] = mix(target[name],op.toward,op.t*amount);
      }
    }
    const type = row.type || {};
    const style = {id:look,label:row.label,family:row.family||'painted', ...p,
      wards:{...entries(f.wards,evaluate),...row.wards}, fields:row.fields||f.fields.map(evaluate),
      materials:entries(roofs,(base,k)=>({base,shade:formula(f.material.shade,{base}),line:formula(f.material.line,{base}),
        texture:f.material.textures[k]||k})),
      relief:{...entries(f.relief,evaluate),...row.relief}, textures:{...f.textures,...row.textures},
      buildings:row.buildings||'roofs', border:row.border??null,night:row.night??null,
      type:{family:type.face||f.type.face,pdf:type.sans?'sans':'serif',...merge(f.type.roles,type.roles||{})}};
    for (const k of ['forms','trees','light','scene','world']) if (row[k]) style[k]=row[k];
    if (Object.keys(flags).length) style.render=flags;
    const out = season!=='summer' && row.seasons!==false && !['flat','survey'].includes(style.family) ? seasonal(style,season) : style;
    if (culture || mood) out.id=key({look,season,culture,mood,amount});
    return ['hue','brightness','saturation','contrast'].includes(mood) ? filterColours(out,mood,amount) : out;
  }

  // Filter the final inks (including seasonal colours), never source data.
  // Hue turns around the RGB hexagon in six equal sectors. Match world/looks.py.
  function filterColours(value,mode,t) {
    if (Array.isArray(value)) return value.map(v=>filterColours(v,mode,t));
    if (record(value)) return entries(value,v=>filterColours(v,mode,t));
    if (typeof value!=='string' || !colour.test(value)) return value;
    const hex=value.startsWith('#'), channels=hex?parseColour(value):value.match(/[0-9.]+/g);
    const [r,g,b]=channels.map(Number), rgb=[r,g,b], middle=(30*r+59*g+11*b)/100;
    const lo=Math.min(...rgb), hi=Math.max(...rgb), span=hi-lo;
    let hue=0;
    if (mode==='hue' && span) {
      hue=(6+6*t+(hi===r?(g-b)/span:hi===g?2+(b-r)/span:4+(r-g)/span))%6;
    }
    const result=rgb.map((v,i)=>{
      const d=Math.abs((hue+6-i*2)%6-3);
      const next=mode==='brightness'?v+(t-.5)*160:mode==='contrast'?128+(v-128)*2*t:
        mode==='saturation'?middle+(v-middle)*2*t:lo+span*Math.min(1,Math.max(0,d-1));
      return Math.min(255,Math.max(0,Math.round(next+1e-9)));
    });
    if (hex) return '#'+result.map(v=>v.toString(16).padStart(2,'0')).join('');
    return channels.length===4?'rgba('+result+','+channels[3]+')':'rgb('+result+')';
  }
  return {ready,register,validate,ids,alias,key,parseKey,resolve,groups};
});
