/* Catalogue only. G supplies the painters without changing these call sites. */
(function(root, factory) {
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  root.CartoVoxMaterials = api;
})(globalThis, function() {
  'use strict';
  let records = new Map(), names = new Map(), painters = {}, loading;
  function validate(row) {
    if (!/^(ground|floor|wall|roof|water|paper|ink)\.[a-z][a-z-]*$/.test(row.id) ||
        row.family !== row.id.split('.')[0] || !row.label || !Number.isFinite(row.period_m) ||
        row.period_m <= 0 || !Array.isArray(row.tags) || !row.colours?.base) throw TypeError(row.id);
    return row;
  }
  function register(rows) {
    const next = new Map(), aliases = new Map();
    for (const row of rows) {
      validate(row);
      if (next.has(row.id)) throw TypeError(row.id);
      next.set(row.id, row);
      for (const [source,name] of Object.entries(row.legacy)) {
        const key = source+':'+name;
        if (aliases.has(key)) throw TypeError(key);
        aliases.set(key,row.id);
      }
      if (row.family === 'roof') aliases.set('roof:'+row.id.slice(5),row.id);
    }
    if (next.has('water.shallow')) {
      aliases.set('city:ripples','water.shallow#ripples');
      aliases.set('city:waterlines','water.shallow#lines');
    }
    records = next;
    names = aliases;
  }
  async function ready() {
    if (!records.size) await (loading ??= fetch('/materials/catalogue.json').then(r=>r.json()).then(register)
      .catch(e=>{loading=null;throw e;}));
  }
  function resolve(id, source='city') {
    const value = names.get(source+':'+id) ?? id;
    if (records.has(value) || (records.has('water.shallow') && /^water\.shallow#(lines|ripples)$/.test(value))) return value;
    throw RangeError(id);
  }
  function list({family,tags=[]}={}) {
    return [...records.values()].filter(r=>(!family || r.family===family) && tags.every(tag=>r.tags.includes(tag)));
  }
  function install(generators) {
    for (const name of ['raster','vector','variation','iso','bake'])
      if (typeof generators[name] !== 'function') throw TypeError(name);
    painters = generators;
  }
  function draw(name) {
    return (id,...args) => {
      if (!painters[name]) throw TypeError(name);
      return painters[name](resolve(id),...args);
    };
  }
  if (typeof module !== 'undefined' && module.exports) register(require('./materials/catalogue.json'));
  return {validate, register, ready, resolve, list, install, raster:draw('raster'), vector:draw('vector'),
    variation:draw('variation'), iso:draw('iso'), bake:draw('bake')};
});
