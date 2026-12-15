/* G2 registers a catalogue beside the legacy symbol table, never over it. */
(function(root, factory) {
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  root.CartoVoxKit = api;
})(globalThis, function() {
  'use strict';
  let records = new Map(), legacy = new Map(), painters = {};
  function validate(row) {
    const f = row.footprint, light = row.light;
    if (!/^kit\.[a-z][\w-]*\.[a-z][\w-]*$/.test(row.id) ||
        !row.label || !row.family || !row.painter || !row.iso_role ||
        !Number.isInteger(row.variants) || row.variants < 1 || !Number.isFinite(row.height_ft) || row.height_ft<0 ||
        ['blocks_move','blocks_sight','against_wall'].some(k=>typeof row[k]!=='boolean') ||
        ['tags','purposes','culture','materials','legacy'].some(k=>!Array.isArray(row[k])) ||
        !['rect','round','poly'].includes(f.shape) || ![f.w_ft,f.d_ft].every(n=>Number.isFinite(n)&&n>0) ||
        (f.shape==='poly' && !(f.points?.length>=3 && f.points.every(p=>p.length===2 && p.every(Number.isFinite)))) ||
        (light!==null && !(light.bright_ft>=0 && light.dim_ft>=light.bright_ft && light.kelvin>0 &&
            light.flicker>=0 && light.flicker<=1 && /^#[0-9a-f]{6}$/i.test(light.color)))) throw TypeError(row.id);
    return row;
  }
  function register(rows, renderers={}) {
    const next = new Map(), aliases = new Map();
    for (const row of rows) {
      if (next.has(row.id) || aliases.has(row.id)) throw TypeError(row.id);
      next.set(row.id,validate(row));
      for (const id of row.legacy) {
        if (next.has(id) || aliases.has(id)) throw TypeError(id);
        aliases.set(id,row.id);
      }
    }
    records = next;
    legacy = aliases;
    painters = renderers;
  }
  const prop = id => records.get(legacy.get(id) ?? id);
  function forPurpose(purpose,culture) {
    return [...records.values()].filter(r=>r.purposes.includes(purpose) &&
      (r.culture.includes('*') || r.culture.includes(culture)));
  }
  function paint(id, ...args) {
    const row = prop(id);
    if (!row || !Object.hasOwn(painters,row.painter)) throw RangeError(id);
    return painters[row.painter](row,...args);
  }
  return {register,validate,prop,aliases:()=>Object.fromEntries(legacy),forPurpose,paint};
});
