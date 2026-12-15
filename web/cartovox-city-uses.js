/* CB1 optional columns are chunk.extra triples. No new mandatory v1 fields. */
(function(root, factory) {
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  root.CartoVoxCityUses = api;
})(globalThis, function() {
  'use strict';
  const columns = {use:'u8',trade:'u8',anchor:'u32',use_flags:'u8',people:'u16'};
  const types = {u8:Uint8Array,u16:Uint16Array,u32:Uint32Array};
  const rates = {PEOPLE_PER_INN:900,PEOPLE_PER_SMITH:1500,PEOPLE_PER_SHRINE:600,
    PEOPLE_PER_TEMPLE:6000,PEOPLE_PER_HEALER:2000};
  const record = x=>x && typeof x==='object' && !Array.isArray(x);
  const point = p=>Array.isArray(p) && p.length===2 && p.every(Number.isFinite);
  const uses = [], trades = [];
  let loading;
  function register(data) {
    const ids = new Set();
    for (const row of data.uses) {
      const [lo,hi] = row.storeys;
      if (ids.has(row.id) || !/^[a-z_]+$/.test(row.id) || !row.label || !row.kind || !row.class ||
          !row.roof || !row.footprint.length || !row.floorplan || !/^#[0-9a-f]{6}$/i.test(row.layerColour) ||
          !Number.isInteger(lo) || !Number.isInteger(hi) || lo<1 || hi<lo ||
          !['household','workshop','inn','temple','guild','garrison','none'].includes(row.occupants)) throw TypeError(row.id);
      ids.add(row.id);
    }
    if (new Set(data.trades).size!==data.trades.length || data.trades.some(t=>!/^[a-z_]+$/.test(t))) throw TypeError('trade');
    uses.splice(0,uses.length,...data.uses);
    trades.splice(0,trades.length,...data.trades);
  }
  async function ready() {
    if (!uses.length) await (loading ??= fetch('/city-uses.json').then(r=>r.json()).then(register)
      .catch(e=>{loading=null;throw e;}));
  }
  // Same integer operations as city-art-styles.hash32, with frame coordinates.
  function anchor(at) {
    if (!point(at)) throw TypeError('at');
    let h = 0x811c9dc5;
    for (const coord of at) {
      h = Math.imul(h ^ Math.round(coord/2), 0x01000193);
      h ^= h>>>15;
      h = Math.imul(h, 0x2c1b3c6d);
      h ^= h>>>12;
    }
    return h>>>0;
  }
  function validateChunk(chunk) {
    const seen = new Set();
    for (const [name,type,values] of chunk.extra || []) {
      if (!name.startsWith('buildings.')) continue;
      const field = name.slice(10);
      if (!Object.hasOwn(columns,field)) continue;
      if (seen.has(name) || type!==columns[field] || !(values instanceof types[type]) ||
          values.length!==chunk.buildings.count) throw TypeError(name);
      seen.add(name);
      if (field==='use_flags' && values.some(v=>v>15)) throw RangeError(name);
      if (field==='use' || field==='trade') {
        const table = chunk.enums[name], allowed = field==='use'?uses.map(u=>u.id):['',...trades];
        if (!Array.isArray(table) || table.length>256 || new Set(table).size!==table.length ||
            table.some(v=>!allowed.includes(v)) || values.some(v=>v>=table.length)) throw RangeError(name);
      }
    }
    return chunk;
  }
  function validateBuildings(data) {
    if (!record(data)) throw TypeError('buildings');
    for (const [id,r] of Object.entries(data)) {
      if (!/^[0-9a-f]{8}$/.test(id) || !record(r) || !point(r.at) ||
          ('use' in r && !uses.some(u=>u.id===r.use)) || (r.trade!=null && !trades.includes(r.trade)) ||
          ('name' in r && typeof r.name!=='string') ||
          ('people' in r && (!Number.isInteger(r.people) || r.people<0 || r.people>65535)) ||
          ('scenes' in r && (!record(r.scenes) || Object.values(r.scenes).some(s=>!/^scene_[0-9a-f]{32}$/.test(s)))) ||
          ('occupants' in r && (!record(r.occupants) || Object.values(r.occupants).some(p=>!record(p) ||
            typeof p.keep!=='boolean' || ('name' in p && typeof p.name!=='string') || ('edits' in p && !record(p.edits))))))
        throw TypeError(id);
    }
    return data;
  }
  if (typeof module !== 'undefined' && module.exports) register(require('./city-uses.json'));
  return {BUILDING_USES:uses, TRADES:trades, ...rates, columns, ready, register, anchor, validateChunk, validateBuildings};
});
