/* Original vector decorations, with bounded per-composition undo history. */
(function (root, factory) {
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasRenderObjects = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';
  // A figure from toFixed in the reader's decimal mark (web/formatting.js).
  const decimalText = figure => globalThis.AtlasFormatting?.localDecimal?.(figure) ?? figure;
  // A figure as the reader's language writes it (web/formatting.js): an
  // English interface keeps the device's own, as toLocaleString() wrote it.
  const deviceNumber = (value, options) => (globalThis.AtlasFormatting?.localeString
    ?? ((number, given) => number.toLocaleString(undefined, given)))(value, options, null);
  const Helpers = typeof module !== 'undefined' && module.exports
    ? require('./shared-helpers.js') : globalThis.AtlasHelpers;

  // Copies share strings (artwork is megabytes of text); looked up when used,
  // because the history module may load after this one.
  const historyTools = () => (typeof module !== 'undefined' && module.exports ? require('./render-command-history.js') : globalThis.AtlasRenderCommandHistory);
  const clone = value => historyTools()?.copy ? historyTools().copy(value) : JSON.parse(JSON.stringify(value));
  const MAX_OBJECTS = 50000, PAGE_SIZE = 200;
  // Keep ordinary pickers small. At the ceiling a page of 500 caps
  // travel at 100 pages while the filter still searches the whole map.
  const pageSize = length => length > 5000 ? 500 : PAGE_SIZE;

  // Use the same sparse representation as map_documents._pack for large
  // requests. Leave live objects and shared undo snapshots untouched.
  function packSettings(settings, defaults) {
    const rows = settings?.appearance?.objects;
    if (!defaults || !rows || rows.length <= 5000) return settings;
    const objects = rows.map(row => {
      const packed = {id:row.id};
      for (const key of Object.keys(row)) {
        const value = row[key], base = defaults[key];
        if (value === base || (Array.isArray(value) && !value.length && Array.isArray(base) && !base.length)) continue;
        packed[key] = value;
      }
      return packed;
    });
    return {...settings, appearance:{...settings.appearance, objects}};
  }
  /* Above this many drawable objects the canvas draws only around the view;
     at or below it, the whole sheet, as it always has. */
  const CULL_FROM = 1000;
  // Two successive selections of this size still fit one 32-change patch.
  const LIVE_SELECTION = 16;
  const drawings = new WeakMap();
  const currentSheet = () => drawings.get(globalThis.document?.getElementById('render-object-canvas'));
  // Read-only probes for journeys. Coordinates are SVG sheet units, in
  // paint order for drawnIds and front to back for objectsAt.
  const debug = Object.freeze({
    drawnIds: () => currentSheet()?.ids() || [],
    selectedIds: () => currentSheet()?.selectedIds() || [],
    objectsAt: (x,y) => currentSheet()?.at(x,y).map(item => item.id) || [],
    inkBoxes: () => currentSheet()?.inkBoxes() || [],
    inkOf: id => currentSheet()?.ink(id) ?? null,
    sheetPoint: (id,x=0,y=0) => currentSheet()?.point(id,[x,y]) ?? null,
    layerOf: id => currentSheet()?.layer(id) ?? null
  });
  function pick(stage, x, y) {
    return drawings.get(stage)?.pick(x,y);
  }
  const NS = 'http://www.w3.org/2000/svg';
  const isNode = typeof module !== 'undefined' && module.exports;
  const sceneTools = isNode ? require('./render-scenes.js') : globalThis.AtlasRenderScenes;
  const lightingTools = isNode ? require('./render-lighting.js') : globalThis.AtlasRenderLighting;
  const artTools = isNode ? require('./render-art.js') : globalThis.AtlasRenderArt;
  const paintTools = isNode ? require('./render-paint.js') : globalThis.AtlasRenderPaint;
  const transforms = isNode ? require('./render-transforms.js') : globalThis.AtlasRenderTransforms;
  const referenceTools = isNode ? require('./render-reference.js') : globalThis.AtlasRenderReference;
  const styleTools = isNode ? require('./render-object-style.js') : globalThis.AtlasObjectStyle;
  const groupTools = isNode ? require('./render-groups.js') : globalThis.AtlasRenderGroups;
  const curves = isNode ? require('./render-curves.js') : globalThis.AtlasRenderCurves;
  const sightTools = isNode ? require('./render-sight.js') : globalThis.AtlasRenderSight;
  const paintingTools = isNode ? require('./render-painting.js') : globalThis.AtlasRenderPainting;
  const clipTools = isNode ? require('./render-clips.js') : globalThis.AtlasRenderClips;
  const treeTools = isNode ? require('./render-layer-tree.js') : globalThis.AtlasLayerTree;
  const referenceSnap = isNode ? require('./render-reference-snap.js') : globalThis.AtlasReferenceSnap;
  const warpTools = isNode ? require('./render-reference-warp.js') : globalThis.AtlasReferenceWarp;
  const spatialTools = isNode ? require('./render-spatial.js') : globalThis.AtlasRenderSpatial;
  const retainedTools = isNode ? require('./render-retained.js') : globalThis.AtlasRenderRetained;
  const linkTools = isNode ? require('./render-structure-links.js') : globalThis.AtlasStructureLinks;
  const numericKeys = ['name', 'x', 'y', 'size', 'aspect', 'angle', 'opacity', 'width', 'stroke',
    'shadow', 'shadow_blur', 'shadow_x', 'shadow_y', 'shadow_color', 'blur', 'height', 'shear_x', 'shear_y', 'texture_tile'];
  const NUMERIC_LIMITS = [['x', 0, 100], ['y', 0, 100], ['size', .25, 100], ['aspect', .25, 4],
    ['angle', -180, 180], ['opacity', 0, 1], ['width', .25, 40], ['shadow', 0, 1],
    ['shadow_blur', 0, 20], ['shadow_x', -30, 30], ['shadow_y', -30, 30], ['blur', 0, 20],
    ['height', 0, 500], ['shear_x', -60, 60], ['shear_y', -60, 60], ['texture_tile', 0, 100]];
  /* world/map_objects.py MIN_TEXTURE_TILE. */
  const MIN_TEXTURE_TILE = .5;
  const DRAWING_KINDS = ['path', 'polygon'];
  const STAIR_KINDS = ['stairs', 'trapdoor'];
  const CAPTION_PATH_KINDS = ['path', 'polygon', 'line', 'ellipse'];
  const clamp = Helpers.clamp;
  const clampUnit = value => clamp(value, -1, 1);
  const isNumeric = value => ['number', 'string'].includes(typeof value) && String(value).trim() !== '' && Number.isFinite(Number(value));

  function paths(item, catalog) {
    if(item.rings?.length)return curves.ringSamples(item).map(points=>({points,closed:true,fill:true}));
    if (DRAWING_KINDS.includes(item.kind) && item.points.length) {
      return [{points: item.points, closed: item.kind === 'polygon', fill: item.kind === 'polygon'}];
    }
    return catalog.object_symbols[item.kind].paths;
  }

  /* `kept(raw)` answers, for an object already validated and unchanged, the
     validated object to use (usually `raw` itself); it is returned as it is,
     checked only against the rest of the sheet, so it keeps its identity. */
  function validate(value, catalog, assets, kept = null) {
    if (!Array.isArray(value) || value.length > MAX_OBJECTS) throw new Error(uiText('Use at most {count} map objects.', {count: MAX_OBJECTS}));
    if(value.reduce((n,item)=>n+(Array.isArray(item?.rings)?item.rings.reduce((n,r)=>n+(Array.isArray(r)?r.length:0),0):0),0)>8192)throw Error(uiText('Composition compound polygons are limited to 8192 anchors.'));
    const ids = new Set(), known = assets ? new Set(assets.map(a => a.id)) : null;
    const reused = new Set();
    const result = value.map(raw => {
      const same = kept?.(raw);
      if (same) {
        if (ids.has(same.id)) throw new Error(uiText('Invalid or duplicate map object ID.'));
        ids.add(same.id);
        if (known && ((same.kind === 'art' && !known.has(same.asset)) || (same.texture && !known.has(same.texture)))) {
          throw Error(uiText('Drawing references missing custom artwork.'));
        }
        reused.add(same);
        return same;
      }
      if (!raw || typeof raw !== 'object' || Array.isArray(raw)
          || Object.keys(raw).some(k => !['id', 'linked_handles', 'rings', 'ring_handles', 'ring_linked_handles'].includes(k) && !Object.hasOwn(catalog.object_defaults, k))) {
        throw new Error(uiText('Unknown map object option.'));
      }
      const item = {...catalog.object_defaults, ...raw};
      // Its own list, not the one it was read from (a shared copy or a default).
      if (Array.isArray(item.group_path)) item.group_path = [...item.group_path];
      if (typeof item.id !== 'string' || !/^[a-zA-Z0-9_-]{1,80}$/.test(item.id) || ids.has(item.id)) {
        throw new Error(uiText('Invalid or duplicate map object ID.'));
      }
      ids.add(item.id);
      if (!Object.hasOwn(catalog.object_symbols, item.kind)) throw new Error(uiText('Unknown map symbol.'));
      if (typeof item.name !== 'string' || !item.name.trim() || item.name.length > 80 || /[\x00-\x1f]/.test(item.name)) {
        throw new Error(uiText('Objects need a printable name of 1–80 characters.'));
      }
      item.name = item.name.trim();
      for (const key of ['visible', 'locked', 'flip']) {
        if (typeof item[key] !== 'boolean') throw new Error(uiText('Object flags must be true or false.'));
      }
      for (const [key, lo, hi] of NUMERIC_LIMITS) {
        const number = item[key];
        if (!isNumeric(number) || Number(number) < lo || Number(number) > hi) throw new Error(uiText('Invalid object {field}.', {field: key}));
        item[key] = Number(number);
      }
      if (item.texture_tile > 0 && item.texture_tile < MIN_TEXTURE_TILE) {
        throw Error(uiText('A texture tile is 0 (stretched) or at least {size}% of the width.', {size: MIN_TEXTURE_TILE}));
      }
      for (const key of ['stroke', 'fill', 'shadow_color']) {
        if (key === 'fill' && item[key] === 'none') continue;
        if (typeof item[key] !== 'string' || !/^#[a-f0-9]{6}$/i.test(item[key])) {
          throw new Error(uiText('Object colours need six-digit hex values.'));
        }
        item[key] = item[key].toLowerCase();
      }
      for (const key of ['asset', 'texture', 'group', 'layer', 'clip']) {
        if (typeof item[key] !== 'string' || (item[key] && !/^[a-zA-Z0-9_-]{1,80}$/.test(item[key]))) {
          throw Error(uiText('Invalid object {field}.', {field: key}));
        }
      }
      if (typeof item.origin !== 'string'
          || (item.origin && !/^[A-Za-z0-9_.-]{1,40}\/[a-z]{1,16}\/[a-z]{1,16}\/[a-f0-9]{16}$/.test(item.origin))) {
        throw Error(uiText('Invalid origin for a vector made from saved terrain.'));
      }
      if (!['solid', 'dashed', 'dotted'].includes(item.dash)) throw Error(uiText('Unknown line pattern.'));
      if (!['auto', 'round', 'butt', 'square'].includes(item.cap)) throw Error(uiText('Unknown line end.'));
      if (!['round', 'miter', 'bevel'].includes(item.join)) throw Error(uiText('Unknown line corner.'));
      if (!['closed', 'open', 'locked', 'secret'].includes(item.door_state)) throw Error(uiText('Unknown door state.'));
      /* world/map_objects.py STAIR_KINDS: a stair names its partner on another floor. */
      if (typeof item.stair_to !== 'string' || (item.stair_to && !/^[a-zA-Z0-9_-]{1,80}$/.test(item.stair_to))) throw Error(uiText('Invalid stair link.'));
      if (item.stair_to && !STAIR_KINDS.includes(item.kind)) throw Error(uiText('Only stairs and trapdoors lead to another floor.'));
      if (!Array.isArray(item.points) || item.points.length > 256) throw Error(uiText('Use at most 256 points per drawing.'));
      item.points = item.points.map(point => {
        if (!Array.isArray(point) || point.length !== 2 || point.some(v => !isNumeric(v) || Math.abs(Number(v)) > 1)) {
          throw Error(uiText('Invalid drawing point.'));
        }
        return point.map(Number);
      });
      if (DRAWING_KINDS.includes(item.kind) && item.points.length && item.points.length < (item.kind === 'polygon' ? 3 : 2)) {
        throw Error(uiText('The drawing needs more points.'));
      }
      item.handles = curves.validate(item.handles, item.kind, item.points);
      if(Object.hasOwn(item,'rings')){
        if(Array.isArray(item.rings)&&!item.rings.length)delete item.rings;
        else item.rings=curves.validateRings(item.rings,item.kind,item.points,item.handles);
      }
      const ringHandles = curves.validateRingHandles(Object.hasOwn(item,'ring_handles')?item.ring_handles:[],item.rings||[]);
      const ringLinks = curves.validateRingLinks(Object.hasOwn(item,'ring_linked_handles')?item.ring_linked_handles:[],ringHandles,item.rings||[]);
      for(const [key,value] of [['ring_handles',ringHandles],['ring_linked_handles',ringLinks]])if(value.length)item[key]=value;else delete item[key];
      const links = curves.validateLinks(Object.hasOwn(item, 'linked_handles') ? item.linked_handles : [], item.handles, item.points);
      if (links.length) item.linked_handles = links;
      else delete item.linked_handles;
      if (assets) {
        if ((item.kind === 'art' && !known.has(item.asset)) || (item.texture && !known.has(item.texture))) {
          throw Error(uiText('Drawing references missing custom artwork.'));
        }
      }
      if (!paintTools.blends.includes(item.blend)) throw Error(uiText('Unknown artwork blend mode.'));
      item.masks = paintTools.validateMasks(item.masks);
      return item;
    });
    // Group names are shared by a group's members; an object whose names
    // follow a rename elsewhere becomes a new object like any edited one.
    const grouped = item => item.group || item.group_path?.length || item.group_names?.length;
    const names = result.map(item => grouped(item) ? JSON.stringify(item.group_names ?? []) : '');
    groupTools.validate(result);
    result.forEach((item, i) => {
      if (reused.has(item) && names[i] && JSON.stringify(item.group_names) !== names[i]) {
        const renamed = item.group_names;
        item.group_names = JSON.parse(names[i]);
        result[i] = {...item, group_names: renamed};
      }
    });
    paintTools.checkLimits(result);
    return result;
  }

  const LAYER_DEFAULT = {id: 'base', name: 'Base', visible: true, locked: false, opacity: 1, blend: 'normal', masks: [], level: 0};
  // Pair a newly placed or moved flight, never two untouched stamps (not
  // even after "Nowhere", reload or a floor switch). As in floorplan/stairs.py,
  // use physical squares and reserve reciprocal links, including overrides.
  function pairEditedStairs(items, layers, before, columns, rows) {
    const stairs = items.filter(item => STAIR_KINDS.includes(item.kind));
    if (!stairs.length) return;
    const levels = list => new Map(list.map(layer => [layer.id, Number(layer.level || 0)]));
    const now = levels(layers), then = levels(before.objectLayers);
    const level = item => now.get(item.layer || 'base') || 0;
    const previous = new Map(before.objects.filter(item => STAIR_KINDS.includes(item.kind)).map(item => [item.id,item]));
    const byId = new Map(stairs.map(item => [item.id,item]));
    const links = new Map(), free = new Map(), changed = [];
    for (const item of stairs) {
      const other = byId.get(item.stair_to);
      if (other && other.stair_to === item.id && level(other) !== level(item)) {
        links.set(item.id,other.id);
        continue;
      }
      const old = previous.get(item.id);
      const floor = level(item);
      if (!free.has(floor)) free.set(floor,[]);
      free.get(floor).push(item);
      if (!old || (!old.stair_to && (item.x !== old.x || item.y !== old.y ||
          floor !== (then.get(old.layer || 'base') || 0)))) changed.push(item);
    }
    // Only edited endpoints need a search. Never materialise all possible
    // pairs on a crowded sheet. Prefer the nearer landing on either side.
    for (const item of changed) {
      if (links.has(item.id)) continue;
      let best = 1 + 1e-9, partner;
      for (const floor of [level(item)-1,level(item)+1]) {
        for (const other of free.get(floor) || []) {
          if (links.has(other.id)) continue;
          const dx = (other.x-item.x)*columns/100, dy = (other.y-item.y)*rows/100;
          const distance = dx*dx + dy*dy;
          if (distance < best) { best = distance; partner = other; }
        }
      }
      if (partner) {
        links.set(item.id,partner.id);
        links.set(partner.id,item.id);
      }
    }
    // Replace both rows so history and retained artwork see the same edit.
    items.forEach((item,index) => {
      const stair_to = links.get(item.id) || '';
      if (stair_to !== (item.stair_to || '')) items[index] = {...item, stair_to};
    });
  }

  /* A drawing layer's floor in a scene (world/map_objects.py MIN_LEVEL..MAX_LEVEL). */
  const MIN_LEVEL = -5, MAX_LEVEL = 10;
  const floorName = level => level === 0 ? say('Ground floor')
    : level > 0 ? say('floor {level}', {level}) : say('cellar {level}', {level:-level});
  const DEFAULT_LAYERS = [LAYER_DEFAULT];
  const MAX_LAYERS = 32;
  function validateLayers(value, items = []) {
    if (!Array.isArray(value) || value.length < 1 || value.length > MAX_LAYERS) throw Error(uiText('Use 1–32 drawing layers.'));
    const ids = new Set();
    const result = value.map(raw => {
      if (!raw || typeof raw !== 'object' || Array.isArray(raw)
          || !['id','name','visible','locked'].every(key => Object.hasOwn(raw, key))
          || Object.keys(raw).some(key => !Object.hasOwn(LAYER_DEFAULT, key))) throw Error(uiText('Unknown drawing layer option.'));
      const layer = {...LAYER_DEFAULT, ...raw,
        masks: Object.hasOwn(raw, 'masks') ? raw.masks : []};
      if (typeof layer.id !== 'string' || !/^[a-zA-Z0-9_-]{1,80}$/.test(layer.id) || ids.has(layer.id)) throw Error(uiText('Invalid or duplicate drawing layer ID.'));
      if (typeof layer.name !== 'string' || !layer.name.trim() || layer.name.length > 80 || /[\x00-\x1f]/.test(layer.name)) throw Error(uiText('Drawing layers need a printable name of 1–80 characters.'));
      if (typeof layer.visible !== 'boolean' || typeof layer.locked !== 'boolean') throw Error(uiText('Drawing layer flags must be true or false.'));
      if (!isNumeric(layer.opacity) || Number(layer.opacity) < 0 || Number(layer.opacity) > 1) throw Error(uiText('Drawing layer opacity must be from 0 to 1.'));
      if (!paintTools.layerBlends.includes(layer.blend)) throw Error(uiText('Unknown drawing layer blend mode.'));
      layer.opacity = Number(layer.opacity);
      if (!isNumeric(layer.level) || !Number.isInteger(Number(layer.level)) || Number(layer.level) < MIN_LEVEL || Number(layer.level) > MAX_LEVEL) throw Error(uiText('A drawing layer\'s floor is a whole number from {min} to {max}.', {min: MIN_LEVEL, max: MAX_LEVEL}));
      layer.level = Number(layer.level);
      layer.masks = paintTools.validateLayerMasks(layer.masks);
      ids.add(layer.id);
      return {...layer, name: layer.name.trim()};
    });
    if (!ids.has('base') || items.some(item => !ids.has(item.layer ?? 'base'))) throw Error(uiText('Drawing references a missing layer.'));
    paintTools.checkLayerLimits(result);
    return result;
  }
  /* Hide and Lock set on a whole group, mirroring clean_groups in
     world/map_objects.py: kept only for groups some object still belongs to,
     and only when different from shown and unlocked. Members' own flags are
     never rewritten. */
  const MAX_GROUP_FLAGS = 256;
  const chainOf = item => Array.isArray(item.group_path) && item.group_path.length ? item.group_path : (item.group ? [item.group] : []);
  /* An empty group made on purpose keeps its own name, parents and layer
     (CONTAINER_KEYS in map_objects.py) until something is put in it. */
  const CONTAINER_KEYS = ['name', 'parents', 'layer'], MAX_EMPTY_GROUPS = 64;
  const IDENTIFIER = /^[a-zA-Z0-9_-]{1,80}$/;
  function cleanContainer(id, flags, layers) {
    const name = flags.name ?? '', parents = flags.parents ?? [], layer = flags.layer;
    if (!IDENTIFIER.test(id)) throw Error(uiText('Invalid empty group ID.'));
    if (typeof name !== 'string' || name.length > 80 || /[\x00-\x1f]/.test(name)) throw Error(uiText('Empty groups need a printable name up to 80 characters.'));
    if (!Array.isArray(parents) || parents.length > 7 || parents.includes(id) || new Set(parents).size !== parents.length
        || parents.some(part => typeof part !== 'string' || !IDENTIFIER.test(part))) throw Error(uiText('Invalid empty group parents. Use at most seven outer groups.'));
    if (typeof layer !== 'string' || !IDENTIFIER.test(layer) || (layers && !layers.includes(layer))) throw Error(uiText('An empty group names a missing drawing layer.'));
    return {name: name.trim(), parents: [...parents], layer};
  }
  function validateGroups(value = {}, items = [], layers = null) {
    if (!value || typeof value !== 'object' || Array.isArray(value) || Object.keys(value).length > MAX_GROUP_FLAGS) throw Error(uiText('Use at most {count} group visibility and lock settings.', {count: MAX_GROUP_FLAGS}));
    const present = new Set(items.flatMap(chainOf)), result = {};
    for (const [id, flags] of Object.entries(value)) {
      if (!flags || typeof flags !== 'object' || Object.keys(flags).some(key => !['visible', 'locked', 'opacity', 'blend', 'clip', ...CONTAINER_KEYS].includes(key))
          || ('visible' in flags && typeof flags.visible !== 'boolean') || ('locked' in flags && typeof flags.locked !== 'boolean')) throw Error(uiText('Group visibility and lock must be true or false.'));
      const opacity = flags.opacity ?? 1, blend = flags.blend ?? 'normal';
      if (typeof opacity !== 'number' || !Number.isFinite(opacity) || opacity < 0 || opacity > 1) throw Error(uiText('Group opacity must be a number from 0 to 1.'));
      if (!paintTools.layerBlends.includes(blend)) throw Error(uiText('Unknown group blend mode.'));
      const clean = {visible: flags.visible ?? true, locked: flags.locked ?? false};
      if (opacity !== 1) clean.opacity = opacity;
      if (blend !== 'normal') clean.blend = blend;
      const clip = flags.clip ?? '';
      if (typeof clip !== 'string' || (clip && !/^[a-zA-Z0-9_-]{1,80}$/.test(clip))) throw Error(uiText('Invalid group clipping mask.'));
      if (clip) clean.clip = clip;
      if (present.has(id)) { if (!clean.visible || clean.locked || 'opacity' in clean || 'blend' in clean || 'clip' in clean) result[id] = clean; }
      else if ('layer' in flags) result[id] = {...clean, ...cleanContainer(id, flags, layers)};
    }
    if (Object.values(result).filter(flags => 'layer' in flags).length > MAX_EMPTY_GROUPS) throw Error(uiText('Use at most {count} empty groups.', {count: MAX_EMPTY_GROUPS}));
    return result;
  }
  /* The enclosing groups drawn as one picture, outermost first: only those
     with their own opacity, blend or clip (composite_chain in map_objects.py). */
  function compositeChain(item, groups = {}) {
    return chainOf(item).filter(id => (groups[id]?.opacity ?? 1) !== 1 || (groups[id]?.blend ?? 'normal') !== 'normal' || !!groups[id]?.clip);
  }
  function groupState(item, groups = {}) {
    const chain = chainOf(item);
    return {hidden: chain.some(id => groups[id]?.visible === false), locked: chain.some(id => groups[id]?.locked === true)};
  }
  function layeredObjects(items, layers = DEFAULT_LAYERS, groups = {}) {
    const index = new Map(layers.map((layer, i) => [layer.id, {layer, i}]));
    return items.map(item => {
      const {layer, i} = index.get(item.layer ?? 'base');
      const group = groupState(item, groups);
      return {item: {...item, visible: item.visible && layer.visible && !group.hidden, locked: item.locked || layer.locked || group.locked}, i};
    }).sort((a, b) => a.i - b.i).map(value => value.item);
  }

  // A figure that rounds to nothing has no sign: -0.0 reads 0.0 (web/formatting.js).
  const unsignedZero = text => (/^-[0.]+$/.test(text) ? text.slice(1) : text);
  const say = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => Object.hasOwn(values, name) ? String(values[name]) : match);
  // The same, under the name the catalogue checker reads (tools/update_interface_languages.py).
  const uiText = say;
  function openDisc(){
    const disc=globalThis.AtlasContinentMaps?.instance?.disc?.()||null;
    return disc&&Number(disc.globe_radius_km)>0?disc:null;
  }
  function flatSheet(){
    return globalThis.AtlasMapGeometry?.flatSheet?.()||null;
  }
  function shapedPlace(lat,lon){
    return globalThis.AtlasMapGeometry?.shapedPointText?.({lat:Number(lat),lon:Number(lon)})||null;
  }
  function discKm(lat,lon){
    const disc=openDisc();if(!disc)return null;
    const plane=globalThis.AtlasContinentMaps?.discPlane;
    if(plane?.reading){
      const at=plane.reading(disc,lat,lon);
      return {distance:at.distance_km,bearing:Math.round(at.bearing_deg)%360};
    }
    const back=disc.face==='back';
    const arc=back?90+Number(lat):90-Number(lat);
    const rho=2*Number(disc.globe_radius_km)*Math.sin(arc*Math.PI/360);
    const turn=Number(lon)*Math.PI/180;
    const x=back?-rho*Math.sin(turn):rho*Math.sin(turn);
    const y=back?-rho*Math.cos(turn):-rho*Math.cos(turn);
    return {distance:Math.hypot(x,y),bearing:Math.round((Math.atan2(x,y)*180/Math.PI+360)%360)%360};
  }
  function discLatLon(distance,bearing){
    const disc=openDisc();if(!disc)return null;
    const turn=Number(bearing)*Math.PI/180,far=Math.max(0,Number(distance));
    const x=far*Math.sin(turn),y=far*Math.cos(turn);
    const plane=globalThis.AtlasContinentMaps?.discPlane;
    if(plane?.inverse)return plane.inverse(disc,x,y);
    const back=disc.face==='back',rho=Math.hypot(x,y);
    const arc=2*Math.asin(Math.min(1,rho/(2*Number(disc.globe_radius_km))));
    return {lat:back?arc*180/Math.PI-90:90-arc*180/Math.PI,
      lon:Math.atan2(back?-x:x,back?y:-y)*180/Math.PI};
  }
  function sheetKm(lat,lon){
    return globalThis.AtlasMapGeometry?.sheetPointKm?.({lat:Number(lat),lon:Number(lon)},flatSheet())||null;
  }
  function sheetLatLon(east,north){
    const sheet=flatSheet();if(!sheet)return null;
    return {lon:(Number(east)+sheet.width_km/2)/sheet.width_km*360-180,
      lat:Number(north)/(sheet.height_km/2)*90};
  }

  /* Why one object field cannot be applied, in words, or '' when it can.
     The browser's own refusal is a bubble the desktop window may never
     show, so Apply used to do nothing at all: a height of 0.2 stayed in
     the field, looked accepted, and was never saved. */
  function fieldRefusal(input) {
    const validity = input?.validity;
    if (!validity || validity.valid) return '';
    const label = input.closest?.('label');
    const named = [...(label?.childNodes || [])].filter(child => child.nodeType === 3)
      .map(child => child.textContent).join(' ').replace(/\s+/g, ' ').trim();
    const field = named || input.getAttribute?.('aria-label') || input.id || 'This field';
    if (input.type !== 'number') return say('{field} needs a value.', {field});
    const min = input.getAttribute('min'), max = input.getAttribute('max');
    const step = input.getAttribute('step');
    const range = min !== null && max !== null ? {field, min, max} : null;
    if (validity.stepMismatch && step && step !== 'any' && range) {
      return say('{field} takes steps of {step}, from {min} to {max}. Nothing was applied.', {...range, step});
    }
    if (range) return say('{field} must be a number from {min} to {max}. Nothing was applied.', range);
    return say('{field} must be a number. Nothing was applied.', {field});
  }

  function create({document: doc, studio, state, changed, renderLayers, message,
                   request, requestConfirmation, settings, history, selectionChanged, URL: urls}) {
    const structureTools = isNode ? require('./render-structures.js') : globalThis.AtlasRenderStructures;
    const node = id => doc.getElementById(id);
    const listeners = [], undo = [], redo = [];
    // The selection counts its changes, so what it picks out of a crowded
    // sheet is found once per change rather than on every question.
    const selection = new (class extends Set {
      add(value) { if (!this.has(value)) this.version = (this.version || 0) + 1; return super.add(value); }
      delete(value) { if (this.has(value)) this.version = (this.version || 0) + 1; return super.delete(value); }
      clear() { if (this.size) this.version = (this.version || 0) + 1; return super.clear(); }
    })();
    let chosenMemo = null, liftedSelection = -1;
    let artId = '', draft = [], draftKind = 'path', drawing = false, draftBrush = false, draftErase = false;
    let transformDrag = null, copiedStyle = null, stylePreview = null;
    let referenceLoad = 0, placingReference = false, referenceAlignment = null, activeReference = 0;
    let groupScope = [], groupOwner = null, groupPage = 0, groupFocus = '';
    const collapsedGroups = new Set();
    let groupMoveDrag=null, groupParentSource='';
    let customPivot = null, pickingPivot = false, pivotScope = '', pivotOwner = null;
    let maskDrag = null, layerMaskDrag = null, lightDrag = null, resizeObserver = null, wholeSheetObserver = null, activeVertex = 0, activeRing = 0, draftCurve = false;
    // Where the line-of-sight check looks from, in canvas units, while that tool is chosen.
    let sightOrigin = null;
    let selected = '', world = null, signature = null, background = null, backgroundSettings = '';
    let loading = 0, alive = true, drag = null, listPage = 0, frame = null;
    let terrainRequest = 0, terrainBusy = false, terrainOwner = '', terrainTracked = null, terrainNotice = 0;
    const view = doc.defaultView;
    const drawn = new Map();
    // The canvas between redraws: kept elements, what each object looked
    // like when drawn, where objects lie, and the part of the sheet drawn.
    const sheet = retainedTools.create(doc), spatial = spatialTools.tracker({cell: 50}), boxIndex = spatialTools.tracker({cell: 50});
    const tiles = globalThis.AtlasRenderTiles?.create(doc, scheduleDraw);
    let picks = null, pickScale = 1;
    function objectsAt(x,y) {
      const ink = item => paths(item, studio.catalog);
      if (picks) return spatialTools.inkAt(spatial.index, picks, x, y, 3 / pickScale, ink);
      const lookup = new Map(objects().map(item => [item.id,item]));
      return [...drawn.keys()].reverse().map(id => lookup.get(id)).filter(item =>
        item && spatialTools.hitInk(item,x,y,canvasHeight(),3 / pickScale,ink));
    }
    const searchText = new WeakMap();
    let artListKey = '', listMemo = null;
    const layerMemos = new Map(), texts = new WeakMap();
    /* What an object looks like apart from where it is, for an object drawn
       wholly in its own frame (points and handles are; masks, shadows,
       softening and erasers are laid on the sheet, so they depend on its
       place), else null. Values and text, not references: an object edited
       in place cannot change them. */
    let plainKeys = null;
    function plainOf(item) {
      if (item.masks?.length || item.shadow || item.blur || item.blend === 'erase') return null;
      plainKeys ||= ['id', ...Object.keys(studio.catalog.object_defaults).filter(key => key !== 'x' && key !== 'y')];
      return plainKeys.map(key => { const value = item[key]; return value && typeof value === 'object' ? JSON.stringify(value) : value; });
    }
    // Every edit validates the layers and group flags into new objects;
    // they are compared by what they say, read once per object.
    const textOf = value => { let text = texts.get(value); if (text === undefined) { text = JSON.stringify(value); texts.set(value, text); } return text; };
    let wantedRatio = '', shownRatio = '', shownSelection = new Set(), layout = null, drawContext = '', placed = new WeakMap(), contentKeys = new WeakMap(), culled = null, redraws = 0, boxSelect = null, roomDrag = null, committing = false;
    let structure = null, structureLoad = 0, activeLayer = 'base', activeLight = '', structureLibrary = null, artworkLibrary = null, symbolPacks = null, authorFonts = null, authorFontsShared = false, styleLibrary = null, clipPanel = null, paintingPanel = null, layerTree = null;
    // The library entry the loaded structure came from, so a copy can stay linked to it.
    let structureSource = null, structureLinks = null;
    const objects = () => studio.appearance?.objects || [];
    // Set when an edit drew the room tool's walls itself (rebuildRooms).
    let roomsRedrawn = false;
    const assets = () => studio.appearance?.assets || [];
    const lighting = () => studio.appearance?.lighting || lightingTools.defaults;
    // Artwork in use: by stamps and textures, and by painted artwork stamps.
    const usedArt = () => new Set([...artTools.usedIds(objects()), ...(studio.appearance?.painting || []).map(stroke => stroke.asset).filter(Boolean)]);
    const sceneSun = () => ({...studio.catalog.scene_sun_defaults,
                             ...(studio.appearance?.scene_sun || {})});
    /* A window is a pale blue by day. In the evening or night it takes the
       hearth-light colour, and its soft halo is painted after the darkness
       below, so it reads as a lamp rather than a tinted hole in the wall. */
    function windowsGlow() {
      const time = node('scene-time-of-day')?.value;
      if (time === 'evening' || time === 'night') return true;
      const spec = lighting();
      return spec.enabled && spec.darkness >= .3 && spec.lights.length > 0;
    }
    const currentLight = () => lighting().lights.find(item => item.id === activeLight);
    const chosen = () => {
      const items = objects();
      if (chosenMemo?.items !== items || chosenMemo.version !== selection.version || chosenMemo.length !== items.length) {
        chosenMemo = {items, version: selection.version, length: items.length, result: items.filter(item => selection.has(item.id))};
      }
      return [...chosenMemo.result];
    };
    const drawingLayers = () => studio.appearance?.object_layers || DEFAULT_LAYERS;
    // The floor the scene shows; every layer says which floor it is on.
    const shownFloor = () => Number(studio.appearance?.scene?.level || 0);
    const onShownFloor = layer => Number(layer?.level || 0) === shownFloor();
    const floors = () => [...new Set([0, shownFloor(), ...drawingLayers().map(layer => Number(layer.level || 0))])].sort((a, b) => b - a);
    const layerOf = item => drawingLayers().find(layer => layer.id === (item?.layer ?? 'base'));
    const groupFlags = () => studio.appearance?.object_groups || {};
    const clipMasks = () => studio.appearance?.clip_masks || [];
    const groupHidden = item => groupState(item, groupFlags()).hidden;
    const locked = item => item?.locked || layerOf(item)?.locked || (item ? groupState(item, groupFlags()).locked : false);
    const visible = item => item.visible && layerOf(item)?.visible && !groupHidden(item);
    const ordered = () => layeredObjects(objects(), drawingLayers());
    const blocked = () => chosen().some(locked);
    const current = () => objects().find(item => item.id === selected);
    const mode = () => node('render-object-mode').value;
    const canvas = () => node('render-object-canvas');
    // Scroll the canvas's frame, not the <svg> itself: macOS WebKit measures
    // the svg root taller than it is, so centring it pushed the drawing out of
    // its panel at laptop and minimum sizes and clicks fell on the task tabs.
    const revealCanvas = (options = {block: 'center'}) => {
      const svg = canvas();
      (svg?.closest('#render-object-viewport') || svg)?.scrollIntoView?.(options);
    };
    const geographic = () => studio.appearance?.scene?.space !== 'local'
      && !studio.layers.some(id => id === 'scene' || id === 'scene_grid');
    const canvasHeight = () => (studio.appearance.scene.space === 'local' || studio.layers.includes('scene') || studio.layers.includes('scene_grid'))
      ? 1000 / sceneTools.aspect(studio.appearance.scene) : 500;
    const yScale = () => canvasHeight() / 100;
    const snapStep = () => {
      const value = Number(node('render-object-snap').value);
      return Number.isFinite(value) && value >= .5 && value <= 10 ? value : 0;
    };
    /* Snapping to the scene grid (render-scenes.js snapToGrid), for a scene
       with a grid only; remembered on this device for the next scene. */
    const SCENE_EDITOR_KEY = 'cartovox.sceneEditor.v1';
    const sceneSpec = () => sceneTools.validate(studio.appearance.scene, studio.catalog.scene_defaults);
    const gridSnapping = () => !!node('render-object-grid-snap')?.checked && !geographic() && sceneSpec().grid !== 'none';
    function snapAt(at, event) {
      return gridSnapping() && !event?.altKey ? sceneTools.snapToGrid(sceneSpec(), canvasHeight(), at) : at;
    }
    function rememberSceneEditor(values) {
      try {
        const saved = JSON.parse(globalThis.localStorage?.getItem(SCENE_EDITOR_KEY) || '{}');
        globalThis.localStorage?.setItem(SCENE_EDITOR_KEY, JSON.stringify({...saved, ...values}));
      } catch { /* A private window keeps the choice for this page only. */ }
    }
    function sceneEditorChoices() {
      try { return JSON.parse(globalThis.localStorage?.getItem(SCENE_EDITOR_KEY) || '{}') || {}; } catch { return {}; }
    }
    const snapshot = () => ownObjects({
      document: documentNow(),
      objects: null, reference: studio.appearance.reference ? {...studio.appearance.reference} : null, extraReferences: (studio.appearance.extra_references || []).map(spec => ({...spec})), activeReference, assets: assets().map(asset => ({...asset})), scene: clone(studio.appearance.scene), lighting: clone(lighting()),
      objectLayers: clone(drawingLayers()), objectGroups: clone(groupFlags()), clipMasks: clone(clipMasks()), structureLinks: clone(studio.appearance.structure_links || []), activeLayer, activeLight, layers: [...studio.layers], order: [...studio.layerOrder], selected, selection: [...selection], groupScope: [...groupScope],
    });
    /* The objects a snapshot restores are the document's own copies, which
       are shared with the history, so restoring one takes copies of them. */
    function ownObjects(value) {
      value.objects = value.document?.appearance?.objects || clone(objects());
      return value;
    }
    /* One copy of each object, made once and shared by every snapshot until
       the object changes: edits replace the objects they change, and an
       object changed in place is `touched` so its copy is made again. Nobody
       edits these copies. */
    const copies = new WeakMap();
    function objectCopies() {
      const shared = historyTools()?.SHARED;
      return objects().map(item => {
        let copy = copies.get(item);
        if (!copy) {
          copy = clone(item);
          // Marked, so a document store keeps it rather than copying it again.
          if (shared) Object.defineProperty(copy, shared, {value: true});
          copies.set(item, copy);
        }
        return copy;
      });
    }
    function touched(items) {
      for (const item of items) { copies.delete(item); contentKeys.delete(item); searchText.delete(item); placed.delete(item); }
    }
    /* For a sheet read back from history: an incoming object equal to one the
       editor holds is that object, so what was remembered about it (how it
       was drawn, where it lies) still holds. The shared copy of an unchanged
       object is recognised without comparing it. */
    function keeper() {
      const byId = new Map(objects().map(item => [item.id, item])), same = historyTools()?.same;
      if (!same) return null;
      return raw => {
        const held = raw && byId.get(raw.id);
        return held && (copies.get(held) === raw || same(raw, held)) ? held : null;
      };
    }
    function documentNow() {
      const value = settings();
      // Render Studio already takes the shared copies in appearanceCopy.
      // Other settings providers may still hold the live editor rows.
      if (value?.appearance?.objects !== undefined &&
          !value.appearance.objects?.[0]?.[historyTools()?.SHARED]) value.appearance.objects = objectCopies();
      return value;
    }
    /* What each object looks like, as text, remembered per object: edits
       replace the objects they change, so unchanged ones are not read again. */
    function contentOf(item) {
      let key = contentKeys.get(item);
      if (key == null) { key = JSON.stringify(item); contentKeys.set(item, key); }
      return key;
    }
    /* Objects `fn` left as they were keep their identity through validation,
       so what is remembered about them stays true. */
    function unchangedSince(before, prior, touches = null) {
      const copies = new Map(before.objects.map(item => [item.id, item])), same = historyTools()?.same;
      if (!same) return null;
      // Every validated object has exactly the catalogue's fields and an id,
      // so they are compared field by field rather than by a general walk.
      const keys = ['id', ...Object.keys(studio.catalog.object_defaults)];
      const unchanged = (a, b) => {
        if (!b) return false;
        for (let i = 0; i < keys.length; i++) {
          const x = a[keys[i]], y = b[keys[i]];
          if (x === y || (x?.length === 0 && y?.length === 0 && Array.isArray(x) && Array.isArray(y))) continue;
          if (typeof x !== 'object' || typeof y !== 'object' || !same(x, y)) return false;
        }
        if (!same(a.linked_handles, b.linked_handles)) return false;
        if (!same(a.rings, b.rings) || !same(a.ring_handles,b.ring_handles) || !same(a.ring_linked_handles,b.ring_linked_handles)) return false;
        let count = 0;
        for (const key in a) count += 1;
        return count === keys.length + (Object.hasOwn(a, 'linked_handles') ? 1 : 0) + (Object.hasOwn(a, 'rings') ? 1 : 0) + (Object.hasOwn(a,'ring_handles') ? 1 : 0) + (Object.hasOwn(a,'ring_linked_handles') ? 1 : 0);
      };
      // An edit that says which objects it touches leaves the rest as they
      // were without their being compared.
      return raw => prior.has(raw) && ((touches && !touches.has(raw.id)) || unchanged(raw, copies.get(raw.id))) && raw;
    }
    const editorContext = value => ({activeLayer: value.activeLayer, activeLight: value.activeLight, selected: value.selected,
      selection: [...value.selection], groupScope: [...value.groupScope]});
    // Keep the exact cached keys in drawing order. Joining them copied the
    // entire scene's JSON into a new string on every edit and history step.
    const fingerprint = () => ({
      objects: objects().map(contentOf),
      visibleLayers: JSON.stringify([studio.layers, studio.layerOrder]),
      settings: JSON.stringify([assets().map(artTools.fingerprint), studio.appearance.scene, lighting(), drawingLayers(), groupFlags(), referenceFingerprint(), clipMasks(), studio.appearance.structure_links || []]),
    });
    const sameFingerprint = (before, after, compareLayers = true) => before === after
      || (before?.settings === after.settings && (!compareLayers || before.visibleLayers === after.visibleLayers)
        && before.objects.length === after.objects.length
        && before.objects.every((key, index) => key === after.objects[index]));
    function referenceFingerprint(){const list=referenceList();return list.length?list.map(ref=>[ref.name,ref.width,ref.height,ref.source_format,ref.x,ref.y,ref.width_percent,ref.rotation||0,ref.opacity,ref.visible,ref.export,artTools.fingerprint(ref).at(-1),ref.calibration||null,!!ref.locked]):null;}

    function listen(id, type, fn) {
      const el = node(id);
      if (!el) return;
      el.addEventListener(type, fn);
      listeners.push([el, type, fn]);
    }
    function remember(before, label = 'edit artwork') {
      const columns = Number(studio.appearance.scene?.columns);
      if (columns && before.objects) pairEditedStairs(objects(), drawingLayers(), before, columns, columns * canvasHeight()/1000);
      if (history) {
        history.record(label, before.document, documentNow(),
          {before: editorContext(before), after: editorContext({activeLayer, activeLight, selected,
            selection, groupScope})});
        return;
      }
      undo.push(before);
      if (undo.length > (globalThis.AtlasUndoDepth?.steps?.(40) ?? 40)) undo.shift();
      redo.length = 0;
    }
    function commit(includeObjects = true, moved = false) {
      stylePreview=null;
      referenceAlignment=null;
      if (node('render-arrange-status')) node('render-arrange-status').textContent='';
      if (transformDrag) finishTransform(true);
      if (includeObjects && !studio.layers.includes('objects')) studio.layers.push('objects');
      const previousLayers = signature?.visibleLayers;
      signature = fingerprint();
      // The recipe editor asks this editor to refresh when told of a change;
      // it has just been drawn, so that request is already met.
      committing = true;
      try {
        if (moved && previousLayers === signature.visibleLayers) {
          // Position alone cannot change the catalogue, sidebar or selection.
          fields();
          draw();
        } else {
          render(signature, false);
          revealSelected();
        }
        // Adding artwork can enable layers, but moving it leaves the stack alone.
        if (previousLayers !== signature.visibleLayers) renderLayers();
        changed();
      } finally { committing = false; }
    }
    function restore(value) {
      studio.appearance.scene = value.scene;
      studio.appearance.lighting = value.lighting;
      studio.appearance.object_layers = value.objectLayers; activeLayer = value.activeLayer;
      studio.appearance.object_groups = value.objectGroups || {};
      studio.appearance.clip_masks = value.clipMasks || [];
      studio.appearance.structure_links = value.structureLinks || [];
      activeLight = value.activeLight || '';
      studio.layers = value.layers;
      studio.layerOrder = value.order;
      studio.appearance.reference = value.reference;
      studio.appearance.extra_references = value.extraReferences || [];
      activeReference = value.activeReference || 0;
      studio.appearance.objects = value.objects.map(clone);
      studio.appearance.assets = value.assets;
      groupScope = value.groupScope || [];
      selected = value.selected;
      selection.clear();
      value.selection.forEach(id => selection.add(id));
    }
    /* `touches`, when given, names every object `fn` may change: the others
       are known unchanged, which a crowded sheet would otherwise check. */
    function change(fn, label = 'edit artwork', includeObjects = true, touches = null) {
      if(drag)endDrag({pointerId:drag.id,stopPropagation(){}},true);
      const before = snapshot(), prior = new Set(objects());
      try {
        roomsRedrawn = false;
        fn();
        if (!roomsRedrawn) followDoors(before.objects);
        studio.appearance.objects = validate(objects(), studio.catalog, assets(), unchangedSince(before, prior, touches));
        referenceTools.validate(studio.appearance.reference);
        studio.appearance.extra_references = referenceTools.validateList(studio.appearance.extra_references || [], studio.appearance.reference);
        studio.appearance.lighting = lightingTools.validate(lighting());
        studio.appearance.object_layers = validateLayers(drawingLayers(), objects());
        studio.appearance.object_groups = validateGroups(groupFlags(), objects(), drawingLayers().map(layer => layer.id));
        studio.appearance.clip_masks = clipTools.validate(clipMasks());
        // Parts deleted by hand leave their linked copy; a copy with none left goes.
        studio.appearance.structure_links = linkTools.validate(linkTools.prune(studio.appearance.structure_links, objects()), objects());
        clipTools.checkUses(objects(), groupFlags(), clipMasks());
        const existing = new Set(before.objects.map(item => item.id));
        if (objects().some(item => !existing.has(item.id) && (!layerOf(item).visible || layerOf(item).locked))) {
          throw Error(uiText('Choose a visible, unlocked drawing layer before adding objects.'));
        }
      } catch (error) {
        restore(before);
        signature = fingerprint();
        render();
        message(error.message);
        return false;
      }
      remember(before, label);
      commit(includeObjects);
      return true;
    }
    function svg(tag, attrs, parent) {
      const element = doc.createElementNS(NS, tag);
      Object.entries(attrs).forEach(([key, value]) => element.setAttribute(key, String(value)));
      parent?.append(element);
      return element;
    }
    function selectNewObject(item) {
      groupTools.assign(item,groupScope);
      objects().push(item);
      selected = item.id;
      selection.clear();
      selection.add(selected);
      // Once it is drawn, the newest object is shown where it went.
      if (!newlyShown) doc.defaultView?.requestAnimationFrame?.(() => { showOnCanvas(newlyShown); newlyShown = null; });
      newlyShown = item;
    }
    let newlyShown = null;
    /* Bring an object into the canvas window if it is outside it. "Add at
       center" on a square sheet taller than its window put the new object
       below the fold, as if nothing had been added (hands-on report). */
    function showOnCanvas(item) {
      const stage = canvas(), port = node('render-object-viewport');
      if (!item || !stage || !port || port.hidden || !port.clientHeight) return;
      const sheet = stage.getBoundingClientRect(), view = port.getBoundingClientRect();
      const x = sheet.left + sheet.width * Number(item.x) / 100;
      const y = sheet.top + sheet.height * Number(item.y) / 100;
      if (!Number.isFinite(x) || !Number.isFinite(y)) return;
      const margin = Math.min(48, view.width / 4, view.height / 4);
      if (x >= view.left + margin && x <= view.right - margin && y >= view.top + margin && y <= view.bottom - margin) return;
      port.scrollBy({left: x - (view.left + view.width / 2), top: y - (view.top + view.height / 2)});
    }
    function newObject(kind, extra = {}) {
      return {...clone(studio.catalog.object_defaults), id: crypto.randomUUID(), kind, layer: activeLayer, ...extra};
    }
    function backdropOptions() {
      // The backdrop never shows objects or artwork, so they are left out
      // before the settings are copied rather than copied and dropped.
      const full = studio.appearance;
      let value;
      studio.appearance = {...full, objects: [], assets: []};
      try { value = settings(); } finally { studio.appearance = full; }
      value.layers = (value.layers || []).filter(id => !['objects', 'scene_grid'].includes(id));
      value.layer_order = (value.layer_order || []).filter(id => !['objects', 'scene_grid'].includes(id));
      value.appearance.objects = [];
      value.appearance.object_layers = clone(DEFAULT_LAYERS);
      value.appearance.assets = [];
      return value;
    }

    function drawScene(stage, background = false) {
      const spec = sceneTools.validate(studio.appearance.scene, studio.catalog.scene_defaults);
      const step = 1000 / spec.columns, height = canvasHeight();
      if (background) {
        svg('rect', {width: 1000, height: canvasHeight(), fill: spec.background}, stage);
        return;
      }
      const grid = svg('g', {'pointer-events': 'none', stroke: spec.color, 'stroke-opacity': spec.opacity, 'stroke-width': 1, fill: 'none'}, stage);
      if (spec.grid === 'square') {
        for (let x = 0; x <= 1000; x += step) svg('line', {x1: x, x2: x, y1: 0, y2: canvasHeight()}, grid);
        for (let y = 0; y <= canvasHeight(); y += step) svg('line', {x1: 0, x2: 1000, y1: y, y2: y}, grid);
      } else if (spec.grid === 'hex') {
        const radius = step / Math.sqrt(3);
        for (let row = -1; row < Math.ceil(height / (radius * 1.5)) + 2; row++) {
          for (let col = -1; col < spec.columns + 2; col++) {
            const x = (col + ((row % 2 + 2) % 2) * .5) * step, y = row * radius * 1.5;
            const points = Array.from({length: 6}, (_, i) => {
              const angle = (60 * i - 30) * Math.PI / 180;
              return `${x + radius * Math.cos(angle)},${y + radius * Math.sin(angle)}`;
            });
            svg('polygon', {points: points.join(' ')}, grid);
          }
        }
      }
      if (spec.grid !== 'none') {
        svg('text', {x: 12, y: height - 12, fill: spec.color, stroke: spec.background, 'stroke-width': 3, 'paint-order': 'stroke',
          'font-size': 12, 'font-family': 'serif', 'pointer-events': 'none'}, stage).textContent = sceneTools.scaleLabel(spec);
      }
    }

    /* The SVG matrix taking sheet units into an object's own frame: the
       inverse of the transform it is drawn with. */
    function sheetToLocal(item) {
      const [[a, c], [b, d]] = transforms.linear(item), det = a * d - c * b;
      const tx = item.x * 10, ty = item.y * canvasHeight() / 100;
      const ia = d / det, ic = -c / det, ib = -b / det, id = a / det;
      return `matrix(${ia} ${ib} ${ic} ${id} ${-(ia * tx + ic * ty)} ${-(ib * tx + id * ty)})`;
    }

    function artImage(asset) {
      return asset && svg('image', {id:'editor-art-' + asset.id, href:asset.data,
        x:-1, y:-1, width:2, height:2, preserveAspectRatio:'none'});
    }
    function drawObject(item, group, defs, spec, pixelScale, staticInk = false, library = null) {
      const scale = 5 * item.size;
      const outer = svg('g', {'data-object-id': item.id}, group);
      if (!staticInk) drawn.set(item.id, {element: outer, x: item.x, y: item.y});
      const art = svg('g', {opacity: item.opacity}, outer);
      // Cut to its saved mask, which stays put on the sheet; the hit target
      // below is not cut, so the whole object can still be picked.
      if (item.clip) art.setAttribute('clip-path', `url(#editor-clip-${item.clip})`);
      const transform = transforms.svgTransform(item, canvasHeight());
      const painted = maskDrag?.item.id === item.id ? {...item, masks: [...item.masks, maskDrag.stroke]} : item;
      // Plain artwork and its pick rectangle share one transform. Keeping a
      // second transformed group per object slows down compositing on
      // a crowded sheet. Effects must still leave the pick rectangle alone.
      const shared = item.opacity === 1 && item.blend === 'normal' && !item.clip
        && !item.shadow && !item.blur && !painted.masks.length && !item.rings?.length;
      const g = shared ? art : svg('g', {}, paintTools.content(svg, defs, art, painted, canvasHeight()));
      g.setAttribute('transform', transform);
      svg('title', {}, g).textContent = item.name;
      const strokeWidth = item.width * pixelScale;
      let ink = spec.color || item.stroke, fill = spec.color || item.fill;
      const warmWindow = item.kind === 'window' && windowsGlow();
      if (warmWindow) {
        fill = spec.color || '#ffd48a'; ink = spec.color || '#7b4b28';
        const id = `window-warm-${item.id}`, glow = svg('radialGradient', {id}, defs);
        svg('stop', {offset: 0, 'stop-color': '#ffe2a3', 'stop-opacity': .78}, glow);
        svg('stop', {offset: .42, 'stop-color': '#ffc86e', 'stop-opacity': .46}, glow);
        svg('stop', {offset: 1, 'stop-color': '#ffb84d', 'stop-opacity': 0}, glow);
        const halo = svg('circle', {cx: 0, cy: 0, r: 3.4, fill: `url(#${id})`, 'pointer-events': 'none'});
        g.insertBefore(halo, g.firstChild);
      }
      const lookup = id => id && (library ? library.get(id) : assets().find(a => a.id === id));
      const asset = lookup(item.asset), texture = lookup(item.texture);
      if (texture && item.kind !== 'art' && item.texture_tile > 0) {
        // Tiled on the sheet's own grid (world/map_objects.py tiled_art): the
        // pattern's space is the sheet, carried into the object's frame.
        const [across, down] = artTools.dimensions(texture), tile = item.texture_tile * 10, tileHeight = tile * down / across;
        const pattern = svg('pattern', {id: `object-texture-${item.id}`, patternUnits: 'userSpaceOnUse', x: 0, y: 0,
          width: tile, height: tileHeight, patternTransform: sheetToLocal(item)}, defs);
        svg('use', {href: '#editor-art-' + texture.id, transform: `translate(${tile / 2} ${tileHeight / 2}) scale(${tile / 2} ${tileHeight / 2})`}, pattern);
        // WebKit rasterises non-scaling strokes in screen space. Sharing
        // the same pattern with the fill can reuse that tiny stroke tile
        // over the whole floor. Keep the PNG shared, but not its sampler.
        const stroke = pattern.cloneNode(true);
        stroke.id = `object-stroke-${item.id}`;
        defs.appendChild(stroke);
        ink = `url(#${stroke.id})`;
        fill = `url(#${pattern.id})`;
      } else if (texture && item.kind !== 'art') {
        const pattern = svg('pattern', {id: `object-texture-${item.id}`, patternUnits: 'userSpaceOnUse', x: -1, y: -1, width: 2, height: 2}, defs);
        svg('use', {href: '#editor-art-' + texture.id}, pattern);
        ink = fill = `url(#object-texture-${item.id})`;
      }
      if (item.kind === 'art' && asset) {
        svg('use', {href: '#editor-art-' + asset.id}, g);
      } else {
        for (const path of (item.rings?.length?[{closed:true,fill:true}]:paths(item, studio.catalog))) {
          const geometry = item.rings?.length ? {d:curves.ringsPath(item.rings,item.ring_handles),'fill-rule':'evenodd'} : item.handles.length ? {d: curves.path(item)} : {points: path.points.map(p => p.join(',')).join(' ')};
          const dash = item.dash === 'solid' ? 'none' : item.dash === 'dashed' ? `${strokeWidth * 5} ${strokeWidth * 3}` : `${strokeWidth} ${strokeWidth * 2}`;
          svg(item.rings?.length || item.handles.length ? 'path' : path.closed ? 'polygon' : 'polyline', {
            ...geometry, 'data-object-ink': '',
            fill: path.fill && item.fill !== 'none' ? fill : 'none', stroke: ink, 'stroke-dasharray': dash,
            // Ends and corners as world/map_objects.py draws them; "auto" is
            // round for a solid freeform path and flat otherwise.
            'stroke-linecap': item.cap !== 'auto' ? item.cap
              : item.kind === 'path' && item.dash === 'solid' ? 'round' : 'butt',
            'stroke-width': strokeWidth, 'vector-effect': 'non-scaling-stroke', 'stroke-linejoin': item.join,
            'stroke-miterlimit': 4,
          }, g);
        }
      }
      if (item.blend === 'erase') {
        outer.remove();
        paintTools.erase(svg, defs, group, art, item);
        group.append(outer);
      }
      if (staticInk) return;
      const hit = shared ? art : svg('g', {transform}, outer);
      // An invisible hit target makes thin lines and small stamps selectable.
      if(item.rings?.length)svg('path',{d:curves.ringsPath(item.rings,item.ring_handles),'fill-rule':'evenodd',fill:'transparent',stroke:'transparent','stroke-width':1.5,'vector-effect':'non-scaling-stroke'},hit);
      svg('rect', {x: -1.1, y: -1.1, width: 2.2, height: 2.2, fill: item.rings?.length ? 'none' : 'transparent',
        ...(item.rings?.length ? {'pointer-events':'none'}:{}),
        stroke: selection.has(item.id) ? '#2879cd' : 'none', 'stroke-width': 1.5, 'stroke-dasharray': '4 3',
        'vector-effect': 'non-scaling-stroke'}, hit);
      if (item.id !== selected || locked(item) || mode() !== 'vertices') return;
      const ringDrawing = item.rings?.length ? curves.ringView(item,activeRing) : item;
      ringDrawing.handles.forEach((pair, index) => pair.forEach((point, handle) => {
        const openEnd = item.kind === 'path' && ((index === 0 && handle === 0) || (index === item.points.length - 1 && handle === 1));
        if (openEnd) return;
        svg('line', {x1: ringDrawing.points[index][0], y1: ringDrawing.points[index][1], x2: point[0], y2: point[1], stroke: '#a846ae',
          'stroke-width': 1, 'vector-effect': 'non-scaling-stroke', 'pointer-events': 'none'}, hit);
        svg('circle', {'data-curve-anchor': index, 'data-curve-handle': handle, ...(item.rings?.length ? {'data-ring':activeRing} : {}), cx: point[0], cy: point[1],
          r: 4 / (scale * pixelScale), fill: '#f7cbfa', stroke: '#862a90', 'stroke-width': 1, 'vector-effect': 'non-scaling-stroke'}, hit);
      }));
      const anchorPoints = item.rings?.length ? item.rings[activeRing] || item.rings[0] : item.points;
      anchorPoints.forEach((point, index) => svg('circle', {'data-vertex': index, ...(item.rings?.length ? {'data-ring':activeRing} : {}), cx: point[0], cy: point[1],
        r: 5 / (scale * pixelScale), fill: index === activeVertex ? '#80baff' : '#ffffff', stroke: '#2879cd',
        'stroke-width': 1, 'vector-effect': 'non-scaling-stroke'}, hit));
    }

    /* A drawing point in the object's own frame to and from percent of the
       sheet, the same transform the renderer and a pointer drag use. */
    function anchorOnSheet(item, point) {
      const at = transforms.toSheet(item, point, canvasHeight());
      return {x: at.x / 10, y: at.y / yScale()};
    }
    function anchorFromSheet(item, x, y) {
      return transforms.toLocal(item, {x: x * 10, y: y * yScale()}, canvasHeight());
    }
    function moveAnchorTo() {
      const item = current(), x = Number(node('render-anchor-x').value), y = Number(node('render-anchor-y').value);
      if (!item || locked(item) || !DRAWING_KINDS.includes(item.kind) || !(item.rings?.length ? item.rings[activeRing]?.[activeVertex] : item.points[activeVertex])) return;
      if (item.rings?.length) {
        const raw = [node('render-anchor-x').value, node('render-anchor-y').value];
        if (raw.some(v => !/^[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?$/.test(v.trim())) || !Number.isFinite(x) || !Number.isFinite(y) || x < 0 || x > 100 || y < 0 || y > 100) {
          node('render-curve-status').textContent = uiText('Give the ring anchor finite decimal coordinates from 0 to 100% across and down the sheet.'); return;
        }
        const edited = clone(item);
        try { curves.setRingAnchor(edited, activeRing, activeVertex, anchorFromSheet(item, x, y)); }
        catch (error) { node('render-curve-status').textContent = error.message; return; }
        if (change(() => { curves.commitRings(item,edited); }, 'move ring anchor')) {
          fields(); draw(); node('render-curve-status').textContent = uiText('Ring {ring} anchor {anchor} moved. Undo puts it back.', {ring: activeRing + 1, anchor: activeVertex + 1});
        }
        return;
      }
      if (!Number.isFinite(x) || !Number.isFinite(y) || x < 0 || x > 100 || y < 0 || y > 100) {
        node('render-curve-status').textContent = uiText('Give the anchor a place from 0 to 100% across and down the sheet.');
        return;
      }
      const wanted = anchorFromSheet(item, x, y), target = wanted.map(clampUnit);
      const kept = wanted.some((v, k) => Math.abs(v - target[k]) > 1e-9);
      const index = activeVertex;
      if (change(() => {
        const delta = target.map((v, k) => v - item.points[index][k]);
        item.points[index] = target;
        if (item.handles.length) item.handles[index] = item.handles[index].map(pair => pair.map((v, k) => clampUnit(v + delta[k])));
      }, 'move drawing point')) {
        fields(); draw();
        node('render-curve-status').textContent = kept
          ? uiText('Anchor moved as far as the drawing’s own frame allows. Resize the drawing to reach farther.')
          : uiText('Anchor {anchor} moved. Undo puts it back.', {anchor: index + 1});
      }
    }

    function initCurveHandleFields() {
      const anchor = node('render-curve-anchor'), host = anchor?.closest('label');
      if (!host || node('render-curve-handle-fields')) return;
      const ringLabel = doc.createElement('label');
      ringLabel.id = 'render-curve-ring-label'; ringLabel.hidden = true;
      ringLabel.innerHTML = '<span data-i18n="Active ring">Active ring</span> <select id="render-curve-ring" aria-label="Active ring" data-i18n-attrs="aria-label"></select>';
      host.insertAdjacentElement('beforebegin', ringLabel);
      const panel = doc.createElement('fieldset');
      panel.id = 'render-curve-handle-fields';
      panel.className = 'render-curve-handle-fields';
      panel.innerHTML = `<legend data-i18n="Cubic handles · local coordinates">Cubic handles · local coordinates</legend>
        <div class="render-curve-handle-pair">
          <label data-i18n="Incoming X">Incoming X <input id="render-handle-in-x" aria-label="Incoming handle X" type="number" min="-1" max="1" step="0.001" data-i18n-attrs="aria-label"></label>
          <label data-i18n="Incoming Y">Incoming Y <input id="render-handle-in-y" aria-label="Incoming handle Y" type="number" min="-1" max="1" step="0.001" data-i18n-attrs="aria-label"></label>
          <button id="btn-handle-in-apply" type="button" class="btn btn-ghost btn-sm" data-i18n="Apply incoming">Apply incoming</button>
        </div>
        <div class="render-curve-handle-pair">
          <label data-i18n="Outgoing X">Outgoing X <input id="render-handle-out-x" aria-label="Outgoing handle X" type="number" min="-1" max="1" step="0.001" data-i18n-attrs="aria-label"></label>
          <label data-i18n="Outgoing Y">Outgoing Y <input id="render-handle-out-y" aria-label="Outgoing handle Y" type="number" min="-1" max="1" step="0.001" data-i18n-attrs="aria-label"></label>
          <button id="btn-handle-out-apply" type="button" class="btn btn-ghost btn-sm" data-i18n="Apply outgoing">Apply outgoing</button>
        </div>
        <label class="render-curve-link" data-i18n="Link future handle moves"><input id="render-handle-link" type="checkbox">Link future handle moves</label>
        <small data-i18n="Coordinates −1 to 1 in this drawing’s own frame. Linking keeps the opposite handle’s length. Zero-length moves leave the opposite handle unchanged. Open paths do not use their first incoming or last outgoing handle.">Coordinates −1 to 1 in this drawing’s own frame. Linking keeps the opposite handle’s length. Zero-length moves leave the opposite handle unchanged. Open paths do not use their first incoming or last outgoing handle.</small>`;
      host.insertAdjacentElement('afterend', panel);
    }

    function moveHandleTo(side) {
      const item = current(), prefix = side === 0 ? 'in' : 'out';
      if (!item || locked(item) || !(item.rings?.length ? item.ring_handles?.[activeRing]?.length : item.handles?.length)) return;
      const target = [node(`render-handle-${prefix}-x`).value, node(`render-handle-${prefix}-y`).value];
      // Validate on a detached copy first, so an invalid numeric entry leaves
      // geometry, history and the author's typed correction untouched.
      const edited = clone(item);
      try { if(item.rings?.length)curves.setRingHandle(edited,activeRing,activeVertex,side,target);else curves.setHandle(edited, activeVertex, side, target); }
      catch (error) { node('render-curve-status').textContent = error.message; return; }
      if (change(() => { if(item.rings?.length)curves.commitRings(item,edited);else item.handles[activeVertex] = edited.handles[activeVertex]; }, 'move cubic handle')) {
        fields(); draw();
        node('render-curve-status').textContent = side === 0 ? uiText('Incoming handle moved. Undo puts it back.') : uiText('Outgoing handle moved. Undo puts it back.');
      }
    }

    function cancelFrame() {
      if (frame !== null) view?.cancelAnimationFrame(frame);
      frame = null;
    }

    function scheduleDraw() {
      if (frame !== null || !alive) return;
      if (!view?.requestAnimationFrame) { draw(); return; }
      frame = view.requestAnimationFrame(() => {
        frame = null;
        if (!alive) return;
        if (drag?.translateOnly) {
          // Geometry stays in place; only selected outer groups travel. Masks
          // and erasers use absolute coordinates and take the full draw path.
          for (const item of drag.items.values()) {
            const entry = drawn.get(item.id);
            if (entry) entry.element.setAttribute('transform',
              `translate(${(item.x - entry.x) * 10} ${(item.y - entry.y) * yScale()})`);
          }
          const overlay = canvas().querySelector('[data-transform-overlay]');
          const first = drag.originals[0], item = drag.items.get(first.id);
          overlay?.setAttribute('transform', `translate(${(item.x-(drag.overlayOrigin?.x??first.x))*10} ${(item.y-(drag.overlayOrigin?.y??first.y))*yScale()})`);
          drawSnapGuides(canvas());
        } else draw();
      });
    }

    function drawSnapGuides(stage){
      stage.querySelector('[data-snap-guides]')?.remove();
      const guides=drag?.guides||transformDrag?.guides||[];if(!guides.length)return;
      const overlay=svg('g',{'data-snap-guides':'','pointer-events':'none','aria-hidden':'true'},stage);
      for(const guide of guides){
        if(guide.kind==='point'){svg('circle',{cx:guide.x,cy:guide.y,r:7,fill:'none',stroke:'#b33fa6','stroke-width':2,'vector-effect':'non-scaling-stroke'},overlay);continue;}
        const vertical=guide.axis==='x';svg('line',{x1:vertical?guide.at:guide.from,y1:vertical?guide.from:guide.at,x2:vertical?guide.at:guide.to,y2:vertical?guide.to:guide.at,stroke:'#b33fa6','stroke-width':1.5,'stroke-dasharray':'5 3','vector-effect':'non-scaling-stroke'},overlay);}
    }
    /* A vertex's position on the sheet (1000 units wide): the inverse of the
       local mapping a vertex drag uses. */
    function sheetVertex(item,local){return transforms.toSheet(item,local,canvasHeight());}
    /* What a dragged vertex may settle on: every visible vertex of every other
       drawn shape, the shape's own other vertices (so a polygon can close on
       its first point), and other items' frames. */
    function vertexTargets(item,index){
      const points=[];
      for(const other of objects()){
        if(!visible(other)||other.blend==='erase'||!Array.isArray(other.points))continue;
        other.points.forEach((local,k)=>{if(other.id!==item.id||k!==index)points.push(sheetVertex(other,local));});
      }
      return {points,frames:snapTargets()};
    }
    function snapTargets(){
      const groups=new Map();
      for(const item of objects()){
        if(selection.has(item.id)||!visible(item)||item.blend==='erase')continue;
        const depth=groupTools.inside(item,groupScope)?groupScope.length:0,key=groupTools.key(item,depth);
        const id=key?'group:'+key:'object:'+item.id;
        if(!groups.has(id))groups.set(id,[]);groups.get(id).push(item);
      }
      return [...groups.values()].map(items=>transforms.bounds(items,canvasHeight()));
    }
    /* Where the canvas and its viewport sit, measured when the page is
       laid out (a resize, a scroll, a zoom) rather than in every redraw,
       which would make the browser lay out a changed page mid-edit. */
    function measure(stage) {
      layout = {rect: stage.getBoundingClientRect(), port: stage.parentElement?.getBoundingClientRect() || null};
      return layout;
    }
    /* Which part of the sheet the viewport shows, in sheet units, or null
       when the canvas is not laid out (then everything is drawn). */
    function viewWindow(stage, rect, height, box = layout?.port) {
      if (!box || !rect.width || !rect.height) return null;
      const x = value => (value - rect.left) / rect.width * 1000, y = value => (value - rect.top) / rect.height * height;
      return {left: x(Math.max(rect.left, box.left)), right: x(Math.min(rect.right, box.right)),
        top: y(Math.max(rect.top, box.top)), bottom: y(Math.min(rect.bottom, box.bottom))};
    }
    /* Scrolling past what was drawn around the view draws the sheet again. */
    function viewMoved() {
      const stage = canvas();
      if (!culled || !stage) return;
      const {rect, port} = measure(stage);
      const now = viewWindow(stage, rect, canvasHeight(), port);
      if (!now) return;
      if (tiles?.active) { tiles.move(now); return; }
      const inside = (a, b, pad) => a.left >= b.left + pad.x && a.right <= b.right - pad.x && a.top >= b.top + pad.y && a.bottom <= b.bottom - pad.y;
      if (!inside(now, culled.window, {x: culled.pad.x / 2, y: culled.pad.y / 2})) scheduleDraw();
    }
    function draw() {
      cancelFrame();
      drawn.clear();
      const stage = canvas();
      if (!stage || !studio.catalog) return;
      syncStyle();
      const height = canvasHeight();
      sheet.setAttributes(stage, {viewBox: `0 0 1000 ${height}`});
      // Set only when it changes: an inline style set again still restyles the sheet.
      const ratio = String(1000 / height);
      if (ratio !== wantedRatio || stage.style.aspectRatio !== shownRatio) {
        stage.style.aspectRatio = wantedRatio = ratio;
        shownRatio = stage.style.aspectRatio;
      }
      const rect = (layout?.rect.width ? layout : measure(stage)).rect;
      const pixelScale = (rect.width || 1000) / 1000;
      const {defs, composition} = sheet.begin(stage);
      // Every shown reference, bottom first; the one being aligned shows its
      // preview, and canvas alignment works on its plain placement.
      const aligning=index=>referenceAlignment?.index===index;
      const refs=referenceList().map((spec,index)=>({index,ref:aligning(index)&&(referenceAlignment.preview||(!referenceAlignment.geographic&&referenceTools.uncalibrated(spec)))||spec})).filter(({ref})=>ref.visible)
        .map(({index,ref})=>({index,...referenceDrawing(ref,height)})).filter(item=>item.href);
      const sceneBack = studio.layers.includes('scene');
      sheet.section('head', JSON.stringify([height, sceneBack && studio.appearance.scene, !sceneBack && background,
        refs.map(({href,key,...attrs})=>[attrs,key])]), head => {
        svg('rect', {width: 1000, height, fill: '#e8e3d6'}, head);
        if (sceneBack) drawScene(head, true);
        else if (background) svg('image', {href: background, width: 1000, height, preserveAspectRatio: 'none'}, head);
        for(const {index,key,...attrs} of refs)svg('image',{...attrs,'data-reference-map':'','data-reference-index':index,'pointer-events':'none'},head);
      });
      const spec = studio.appearance.layer_styles.objects || {};
      // visible() and locked(), answered from tables made once per redraw:
      // they are asked of every object on a crowded sheet.
      const flags = groupFlags(), layerFlags = new Map(drawingLayers().map(layer => [layer.id, layer]));
      const groupFlagged = key => Object.values(flags).some(value => value[key] === (key === 'locked'));
      const hideGroups = groupFlagged('visible'), lockGroups = groupFlagged('locked');
      const shownItem = item => item.visible && layerFlags.get(item.layer ?? 'base')?.visible && !(hideGroups && groupState(item, flags).hidden);
      const heldItem = item => item.locked || layerFlags.get(item.layer ?? 'base')?.locked || (lockGroups && groupState(item, flags).locked);
      const composites = Object.values(flags).some(value => (value.opacity ?? 1) !== 1 || (value.blend ?? 'normal') !== 'normal' || value.clip);
      // Artwork images, clipping outlines and the layer tint: shared by every
      // object, made again only when what they show changes.
      const clipUses = clipTools.uses(objects(), groupFlags());
      sheet.container('shared-defs', JSON.stringify([clipMasks(), [...clipUses], height, spec.color || '']), own => {
        clipTools.defs(svg, own, clipMasks(), clipUses, height);
        if (spec.color) {
          const filter = svg('filter', {id: 'object-layer-tint', 'color-interpolation-filters': 'sRGB'}, own);
          svg('feFlood', {'flood-color': spec.color, result: 'ink'}, filter);
          svg('feComposite', {in: 'ink', in2: 'SourceGraphic', operator: 'in'}, filter);
        }
        return null;
      });
      sheet.setAttributes(composition, {opacity: spec.opacity ?? 1, style: 'isolation:isolate'});
      if (spec.color) sheet.setAttributes(composition, {filter: 'url(#object-layer-tint)'});
      else composition.removeAttribute('filter');
      const step = snapStep();
      sheet.section('mid', JSON.stringify([step, height]), mid => {
        if (step <= 0) return;
        const guide = {stroke: '#668099', 'stroke-opacity': .25, 'stroke-width': .5};
        for (let x = 0; x <= 1000; x += step * 10) svg('line', {x1: x, x2: x, y1: 0, y2: height, ...guide}, mid);
        for (let y = 0; y <= height; y += step * 10) svg('line', {x1: 0, x2: 1000, y1: y, y2: y, ...guide}, mid);
      });
      // What stands on the shown floor and the floor below, layer by layer.
      const below = drawingLayers().filter(layer => layer.visible && Number(layer.level || 0) === shownFloor() - 1);
      const shownLayers = drawingLayers().filter(layer => layer.visible && onShownFloor(layer));
      const belowIds = new Set(below.map(layer => layer.id)), byLayer = new Map(shownLayers.map(layer => [layer.id, []]));
      const ghostItems = [];
      for (const item of objects()) {
        if (!item.visible || (hideGroups && groupHidden(item))) continue;
        const id = item.layer ?? 'base';
        if (byLayer.has(id)) byLayer.get(id).push(item);
        else if (belowIds.has(id)) ghostItems.push(item);
      }
      // Objects changed in place (a point being dragged) or shown as a
      // preview are always measured and drawn afresh.
      const fresh = new Set([...(drag?.items?.keys() || []), ...(transformDrag?.preview?.keys() || []),
        ...(stylePreview?.items?.keys() || []), ...(maskDrag ? [maskDrag.item.id] : [])]);
      // A crowded sheet is drawn only around what the viewport shows, one
      // view's width and height beyond it on every side.
      const count = ghostItems.length + [...byLayer.values()].reduce((sum, list) => sum + list.length, 0);
      picks = null;
      pickScale = pixelScale;
      const view = count > CULL_FROM ? viewWindow(stage, rect, height) : null;
      culled = null;
      let near = null;
      if (view && view.right > view.left && view.bottom > view.top) {
        const pad = {x: view.right - view.left, y: view.bottom - view.top};
        const window = {left: view.left - pad.x, right: view.right + pad.x, top: view.top - pad.y, bottom: view.bottom + pad.y};
        spatial.sync(ghostItems.concat(...byLayer.values()), height, fresh);
        culled = {window, pad};
      }
      const drawable = item => !near || near.has(item.id) || selection.has(item.id) || fresh.has(item.id);
      // What every object's look depends on besides itself; kept as one
      // string between redraws so comparing it is comparing a reference.
      const appearanceContext = `${height}|${spec.color || ''}|${assets().map(asset => asset.id).join(',')}`;
      const context = `${pixelScale}|${appearanceContext}`;
      if (context !== drawContext) drawContext = context;
      const shownOf = item => drag?.ringPreview?.get(item.id) || stylePreview?.items.get(item.id) || transformDrag?.preview.get(item.id) || (drag?.vertex===null?drag.items.get(item.id):null) || item;
      const place = (space, item) => {
        const shown = shownOf(item), id = `${space}:${item.id}`, volatile = fresh.has(item.id);
        // Its points can be edited only when it is the chosen, unlocked
        // shape in the points tool; that draws handles, so it is part of the key.
        const vertex = item.id === selected && tool === 'vertices' && !heldItem(item) ? (item.rings?.length ? `${activeRing}:${activeVertex}` : activeVertex) : -1;
        // The same object, looking the same way, as last time: its elements stand.
        let entry = volatile ? null : placed.get(shown);
        // Zoom changes the screen-space stroke and dashes. Keep the geometry,
        // texture definitions and hit target of a retained object in place.
        if (entry && entry.context !== drawContext && entry.appearanceContext === appearanceContext
            && entry.key[0] === contentKeys.get(shown)
            && entry.space === space && entry.vertex === vertex && entry === sheet.entry(id)
            && !(tool === 'vertices' && item.id === selected)) {
          const width = shown.width * pixelScale;
          entry.ink ??= entry.outer.querySelectorAll('[data-object-ink]');
          for (const path of entry.ink) {
            path.setAttribute('stroke-width', width);
            if (shown.dash !== 'solid') path.setAttribute('stroke-dasharray',
              shown.dash === 'dashed' ? `${width * 5} ${width * 3}` : `${width} ${width * 2}`);
          }
          entry.context = drawContext;
          entry.key = [entry.key[0], vertex, drawContext];
        }
        if (entry && !(entry.space === space && entry.vertex === vertex
            && entry.context === drawContext && sheet.keep(id, entry))) entry = null;
        if (!entry) {
          let content = volatile ? null : contentKeys.get(shown);
          if (content == null) {
            content = JSON.stringify(shown) + (maskDrag?.item.id === item.id ? JSON.stringify(maskDrag.stroke) : '');
            if (volatile) contentKeys.delete(shown); else contentKeys.set(shown, content);
          }
          // Only moved: reposition the artwork and its pick target together.
          const plain = volatile ? null : plainOf(shown), held = sheet.entry(id);
          if (plain && held?.plain && held.vertex === vertex && held.context === drawContext && held.frames
              && plain.every((value, i) => value === held.plain[i])) {
            const transform = transforms.svgTransform(shown, height);
            for (const frame of held.frames) frame.setAttribute('transform', transform);
            held.key = [content, vertex, drawContext];
            sheet.keep(id, held);
            entry = held;
            entry.at = {x: shown.x, y: shown.y};
          } else {
            entry = sheet.object(id, [content, vertex, drawContext], (holder, own) => drawObject(shown, holder, own, spec, pixelScale));
            // Drawn afresh, or its elements took new attributes: where it was
            // drawn, its pick outline and its framed groups are read again.
            const art = entry.outer.firstElementChild, hit = entry.outer.lastElementChild;
            const frames = art === hit ? [hit] : [art.firstElementChild, hit];
            const pick = art === hit ? hit.querySelector('rect') : hit.firstElementChild;
            Object.assign(entry, {space, vertex, context: drawContext, appearanceContext, ink: null,
              at: {x: shown.x, y: shown.y}, pick, outline: pick?.getAttribute('stroke'), plain,
              frames: plain && frames.every(frame => frame?.hasAttribute('transform')) ? frames : null});
          }
          if (volatile) placed.delete(shown); else placed.set(shown, entry);
        }
        // Selection only changes the outline of the pick target: an attribute,
        // which a browser repaints without re-sorting the whole sheet.
        const outline = selection.has(item.id) ? '#2879cd' : 'none';
        if (entry.pick && entry.outline !== outline) { entry.pick.setAttribute('stroke', outline); entry.outline = outline; }
        // A drag that was called off leaves its travel on the element.
        if (entry.outer.hasAttribute('transform')) entry.outer.removeAttribute('transform');
        drawn.set(item.id, {element: entry.outer, x: entry.at.x, y: entry.at.y});
        return entry.outer;
      };
      // A group with its own opacity or blend is one <g>, so its members are
      // flattened before it is laid down, as in export. Each run of members
      // keeps its element while the run and its look stay the same.
      const tool = mode();
      const runsOf = (space, items) => {
        const top = [], open = [], turns = new Map();
        for (const item of items) {
          const chain = composites && (item.group || item.group_path?.length) ? compositeChain(item, flags) : [];
          let depth = 0;
          while (depth < Math.min(open.length, chain.length) && open[depth].id === chain[depth]) depth += 1;
          open.length = depth;
          for (const id of chain.slice(depth)) {
            const attrs = {'data-composite-group': id, opacity: flags[id].opacity ?? 1, style: 'isolation:isolate'};
            if ((flags[id].blend ?? 'normal') !== 'normal') attrs.style += `;mix-blend-mode:${flags[id].blend}`;
            if (flags[id].clip) attrs['clip-path'] = `url(#editor-clip-${flags[id].clip})`;
            const path = [...open.map(run => run.id), id].join('/'), turn = (turns.get(path) || 0) + 1;
            turns.set(path, turn);
            const run = {id, attrs, name: `run:${space}:${path}#${turn}`, children: []};
            (open.length ? open[open.length - 1].children : top).push({run});
            open.push(run);
          }
          (open.length ? open[open.length - 1].children : top).push({item});
        }
        return top;
      };
      // Kept elements, placed where they belong, touching only what moved.
      // What a layer placed is noted, so an unchanged layer can be passed over.
      let noted = null;
      const keep = (space, parent, rows) => sheet.reconcile(parent, rows.map(row => {
        if (row.node) return row.node;
        if (row.item) {
          const outer = place(space, row.item);
          if (noted) {
            noted.ids.push(`${space}:${row.item.id}`);
            noted.drawn.set(row.item.id, drawn.get(row.item.id));
            noted.outers.set(row.item.id, outer);
          }
          return outer;
        }
        const group = sheet.container(row.run.name, JSON.stringify(row.run.attrs), () => svg('g', row.run.attrs));
        noted?.runs.push(row.run.name);
        keep(space, group, row.run.children);
        return group;
      }));
      /* A layer holding the very same objects as last time, drawn the same
         way, keeps everything it placed without asking each object again:
         a click or an edit elsewhere costs the other layers nothing. */
      const cull = culled ? JSON.stringify(culled.window) : '';
      // Chosen objects are drawn even outside the view, so on a culled sheet
      // choosing (or letting go of) one out there changes what a layer holds.
      const flipped = [...new Set([...selection, ...shownSelection])].filter(id => selection.has(id) !== shownSelection.has(id));
      // The positions whose object was replaced (an edit), or null when the
      // layer changed in a way that needs it laid out again.
      const chainKey = item => composites && (item.group || item.group_path?.length) ? compositeChain(item, flags).join('/') : '';
      const settled = (name, items, extra) => {
        const memo = layerMemos.get(name);
        if (!memo || memo.context !== drawContext || memo.tool !== tool || memo.cull !== cull || memo.flags !== textOf(flags)
            || memo.layers !== textOf(drawingLayers()) || memo.extra.some((value, i) => value !== extra[i]) || memo.items.length !== items.length
            || (tool === 'vertices' && (memo.selected !== selected || memo.vertex !== activeVertex || memo.ring !== activeRing))) return null;
        if (near && flipped.some(id => !near.has(id))) return null;
        const changed = [];
        for (let i = 0; i < items.length; i++) {
          const item = items[i], was = memo.items[i];
          if (item === was && !(fresh.size && fresh.has(item.id))) continue;
          if (item.id !== was.id || changed.length >= 64 || chainKey(item) !== chainKey(was)
              || memo.outers.has(item.id) !== Boolean(drawable(item))) return null;
          changed.push(i);
        }
        return {memo, changed};
      };
      const settle = (name, space, items, extra, run) => {
        const found = settled(name, items, extra);
        if (found) {
          const {memo, changed} = found;
          sheet.touch(memo.ids, memo.runs);
          for (const [id, value] of memo.drawn) drawn.set(id, value);
          // A replaced object whose elements took its new look in place
          // leaves the layer as it stands; anything else lays it out again.
          let whole = false;
          for (const i of changed) {
            const item = items[i];
            memo.items[i] = item;
            if (!memo.outers.has(item.id)) continue;
            if (place(space, item) !== memo.outers.get(item.id)) whole = true;
            memo.drawn.set(item.id, drawn.get(item.id));
          }
          if (!whole) return;
        }
        noted = {ids: [], runs: [], drawn: new Map(), outers: new Map()};
        run();
        layerMemos.set(name, {...noted, items: [...items], context: drawContext, tool, cull, flags: textOf(flags), extra,
          layers: textOf(drawingLayers()), selected, vertex: activeVertex, ring:activeRing});
        noted = null;
      };
      // An eraser cuts what lies under it in its own group, so a layer that
      // holds one is drawn afresh each time, as before, with its own defs.
      const fresco = (parent, own, rows) => {
        for (const row of rows) {
          if (row.node) parent.append(row.node);
          else if (row.item) drawObject(shownOf(row.item), parent, own, spec, pixelScale);
          else fresco(svg('g', row.run.attrs, parent), own, row.run.children);
        }
      };
      const layerInk = (layer, own) => {
        const attrs = {'data-drawing-layer': layer.id, opacity: layer.opacity, style: 'isolation:isolate'};
        if (layer.blend !== 'normal') attrs.style += `;mix-blend-mode:${layer.blend}`;
        const group = svg('g', attrs);
        paintTools.layerMask(svg, own, group, layer, height);
        return group;
      };
      // A single transparent composite per tile. Blending the layers once
      // here saves blending the entire viewport again on every scroll.
      // A box or group can select hundreds of stamps. Keep the inactive
      // members in paint order on their tiles until a real move starts.
      // A single path draws their frames without hundreds of masks and
      // images in the live DOM. The active item's handles stay editable.
      const grouped = selection.size > LIVE_SELECTION && liftedSelection !== selection.version;
      const liveStamp = id => fresh.has(id) || (grouped ? id === selected : selection.has(id));
      const outlines = [];
      function rasterLayer() {
        if (!view || !culled || !tiles || tiles.failed || paintingPanel?.isPainting() || layerMaskDrag) return null;
        // A live eraser cuts the previous ink in its own group. Keep
        // that group in the same SVG until the edit has finished.
        if ((selection.size || fresh.size) && objects().some(item => item.blend === 'erase')) return null;
        // Keep HTML canvas tiles outside the SVG. WebKit paints a canvas
        // in a foreignObject over its siblings and ignores the SVG border.
        const ratio = doc.defaultView.devicePixelRatio || 1;
        const port = stage.parentElement, portBox = port.getBoundingClientRect();
        const matrix = stage.getScreenCTM();
        if (!matrix || !matrix.a) return null;
        pickScale = matrix.a;
        const scale = matrix.a * ratio;
        const left = matrix.e - portBox.left - port.clientLeft + port.scrollLeft;
        const top = matrix.f - portBox.top - port.clientTop + port.scrollTop;
        const surface = sheet.container('tiles', '', () => {
          const plane = doc.createElement('div');
          plane.dataset.tiles = '';
          plane.setAttribute('aria-hidden', 'true');
          const holder = doc.createElement('div');
          plane.append(svg('svg', {width:'100%',height:'100%'}), holder);
          return plane;
        });
        if (surface.nextSibling !== stage) stage.before(surface);
        const geometry = `position:absolute;pointer-events:none;overflow:hidden;left:${left}px;` +
          `top:${top}px;width:${matrix.a * 1000}px;height:${matrix.d * height}px`;
        if (surface.tileGeometry !== geometry) surface.style.cssText = surface.tileGeometry = geometry;
        const holder = surface.lastChild;
        const presentation = `position:absolute;left:0;top:0;transform-origin:0 0;transform:scale(${1/ratio});opacity:${spec.opacity ?? 1}`
          + (spec.color ? ';filter:url(#object-layer-tint)' : '');
        if (holder.tileStyle !== presentation) holder.style.cssText = holder.tileStyle = presentation;
        const viewBox = `0 0 1000 ${height}`;
        if (surface.firstChild.getAttribute('viewBox') !== viewBox) surface.firstChild.setAttribute('viewBox', viewBox);
        sheet.backdrop(surface.firstChild);
        const fixed = new Map(), rank = new Map(), paint = new Map(), live = [];
        picks = new Map();
        for (const item of ghostItems) { fixed.set(item.id, item); rank.set(item.id, rank.size); }
        for (const layer of shownLayers) {
          const ink = paintingPanel?.layerHolder?.(svg, layer)?.firstChild;
          if (ink) paint.set(layer.id, ink);
          const moving = [];
          for (const item of byLayer.get(layer.id)) {
            picks.set(item.id, {item, order:picks.size});
            if (liveStamp(item.id)) moving.push(item);
            else {
              if (selection.has(item.id)) outlines.push('M' + spatialTools.corners(item, height).join('L') + 'Z');
              fixed.set(item.id,item);
              rank.set(item.id, rank.size);
            }
          }
          if (!moving.length) continue;
          const group = sheet.container('active:' + layer.id, textOf(layer) + height, own => layerInk(layer, own));
          keep('layer', group, runsOf(layer.id, moving));
          live.push(group);
        }
        const library = new Map(assets().map(asset => [asset.id, asset]));
        tiles.start({
          stage, height, scale, floor:shownFloor(), moving: Boolean(drag?.before || transformDrag),
          grid: spatial.index, reach: spatialTools.reach, rank, fixed, paint, holder,
          context: JSON.stringify([pixelScale, flags, shownLayers, clipMasks(), spec.color, windowsGlow(), assets().map(artTools.fingerprint)]),
          artImage: id => artImage(library.get(id)),
          build(root, defs, items, paintImage) {
            clipTools.defs(svg, defs, clipMasks(), clipUses, height);
            const ink = (parent, rows) => {
              for (const row of rows) {
                if (row.item) drawObject(row.item, parent, defs, spec, pixelScale * ratio, true, library);
                else ink(svg('g', row.run.attrs, parent), row.run.children);
              }
            };
            const rows = new Map();
            for (const item of items) {
              const id = item.layer || 'base';
              if (!rows.has(id)) rows.set(id, []);
              rows.get(id).push(item);
            }
            if (below.length) {
              const ghost = svg('g', {opacity:.22}, root);
              for (const layer of below) for (const item of rows.get(layer.id) || []) {
                drawObject(item, ghost, defs, spec, pixelScale * ratio, true, library);
              }
            }
            for (const layer of shownLayers) {
              if (!rows.has(layer.id) && !paint.has(layer.id)) continue;
              const group = layerInk(layer, defs);
              if (paint.has(layer.id)) paintImage(group, paint.get(layer.id));
              ink(group, runsOf(layer.id, rows.get(layer.id) || []));
              root.append(group);
            }
          }
        });
        return live;
      }
      const raster = rasterLayer();
      // Only live ink needs SVG definitions on the page. A thousand noisy
      // PNGs under <defs> made WebKit re-check them even on a box drag.
      // Static stamps get their resources directly in the tile serializer.
      const used = new Set();
      for (const item of objects()) {
        if (raster && !liveStamp(item.id)) continue;
        if (!(item.asset || item.texture) || !shownItem(item)) continue;
        if (item.asset) used.add(item.asset);
        if (item.texture) used.add(item.texture);
      }
      const artDefs = sheet.container('art-defs', '', () => svg('g', {}));
      if (artDefs.parentNode !== defs) defs.prepend(artDefs);
      sheet.reconcile(artDefs, assets().filter(asset => used.has(asset.id)).map(asset =>
        sheet.container('art:' + asset.id, String(artTools.fingerprint(asset).at(-1)), () => artImage(asset))));
      // Tiles already query their own bounds. Only the all-SVG path
      // needs a second set of every object within the padded viewport.
      if (!raster && culled) near = spatial.index.search(culled.window);
      if (!raster && tiles) {
        sheet.backdrop(null);
        if (tiles.active) tiles.park();
        delete stage.dataset.tileState;
      }
      const erasing = items => items.some(item => item.blend === 'erase');
      /* On a crowded sheet each layer is drawn in a sheet of its own (an
         inner <svg> in a <foreignObject>, scaled so its pixels are the
         screen's): a browser keeps what an unchanged sheet painted, so a
         change to one layer, or to the handles over them all, repaints that
         alone rather than every object. A layer's blend then applies to its
         frame, where it meets the layers below. */
      // In Scene Studio the SVG fallback must also work in WebKit, where
      // nesting the brush canvas in a second foreignObject displaces it.
      const framed = count > CULL_FROM && !doc.body.classList.contains('scene-page');
      const frame = (group, blend) => {
        if (!framed) return group;
        const scale = pixelScale, outer = svg('foreignObject', {x: 0, y: 0, width: 1000 * scale, height: height * scale,
          transform: `scale(${1 / scale})`, 'data-layer-frame': ''});
        if (blend && blend !== 'normal') outer.style.mixBlendMode = blend;
        const inner = svg('svg', {viewBox: `0 0 1000 ${height}`, width: 1000 * scale, height: height * scale}, outer);
        inner.style.cssText = 'display:block;overflow:visible';
        inner.append(group);
        outer.drawnGroup = group;
        return outer;
      };
      const layerNodes = raster || [];
      if (raster) layerMemos.clear();
      if (!raster && below.length) {
        const rows = () => ghostItems.filter(drawable).map(item => ({item})), again = erasing(ghostItems);
        const ghostFrame = sheet.container('ghost', JSON.stringify([again && ++redraws, framed && pixelScale, height]), own => {
          const group = svg('g', {'data-floor-below': '', opacity: .22, 'pointer-events': 'none'});
          if (again) fresco(group, own, rows());
          return frame(group, 'normal');
        });
        const ghost = ghostFrame.drawnGroup || ghostFrame;
        if (!again) settle('below', 'below', ghostItems, [ghost], () => keep('below', ghost, rows()));
        else layerMemos.delete('below');
        // The ghost is a guide, never a hit target on the floor above.
        // Match the tiled path, which records only the current floor in picks.
        drawn.clear();
        layerNodes.push(ghostFrame);
      }
      if (!raster) for (const layer of shownLayers) {
        const items = byLayer.get(layer.id), again = erasing(items);
        const paintedLayer = layerMaskDrag?.layer.id === layer.id
          ? {...layer, masks: [...layer.masks, layerMaskDrag.stroke]} : layer;
        let painting = paintingPanel?.layerHolder?.(svg, layer);
        // The direct-vector fallback needs the paint at its actual place
        // in the stack too. The live brush still needs its own canvas.
        if (painting && !framed && count > CULL_FROM && !paintingPanel.isPainting()) {
          const ink = painting.firstChild;
          painting = sheet.container('brush:' + layer.id, ink.paintRevision, () =>
            svg('image', {width:1000, height, href:ink.toDataURL(), preserveAspectRatio:'none'}));
        }
        const rows = () => [...(painting ? [{node: painting}] : []), ...runsOf(layer.id, again ? items : items.filter(drawable))];
        const layerFrame = sheet.container('layer:' + layer.id, JSON.stringify([paintedLayer, height, again && ++redraws, framed && pixelScale]), own => {
          const group = layerInk(paintedLayer, own);
          if (again) fresco(group, own, rows());
          return frame(group, layer.blend);
        });
        const layerGroup = layerFrame.drawnGroup || layerFrame;
        if (!again) settle('layer:' + layer.id, 'layer', items, [layerGroup, painting], () => keep('layer', layerGroup, rows()));
        else layerMemos.delete('layer:' + layer.id);
        layerNodes.push(layerFrame);
      }
      // Objects passed over with their layer still show whether they are chosen.
      for (const id of flipped) {
        for (const space of ['layer', 'below']) {
          const entry = sheet.entry(`${space}:${id}`);
          if (!entry?.pick) continue;
          const outline = selection.has(id) ? '#2879cd' : 'none';
          if (entry.outline !== outline) { entry.pick.setAttribute('stroke', outline); entry.outline = outline; }
        }
      }
      shownSelection = new Set(selection);
      sheet.reconcile(composition, layerNodes);
      if (raster) tiles.move(view);
      // Lights stop at the walls and closed doors that block sight.
      const lit = studio.layers.includes('lighting') && lighting().enabled && lighting().lights.length;
      const walls = lit ? sightBlockers() : [];
      const windowGlows = windowsGlow() ? objects().filter(item => item.kind === 'window' && item.visible) : [];
      sheet.section('tail', JSON.stringify([studio.layers.includes('lighting') && lighting(), studio.layers.includes('scene_grid') && studio.appearance.scene, height, wallsKey(walls), windowGlows.map(item => [item.x, item.y, item.size]).join(';')]), tail => {
        if (studio.layers.includes('lighting')) lightingTools.render(svg, svg('defs', {}, tail), tail, lighting(), height,
          {reach: (x, y, radius) => sightTools.lit(x, y, radius, walls, 1000, height),
           windows: windowGlows.map(item => ({x: item.x, y: item.y, size: item.size, color: '#ffd48a'}))});
        if (studio.layers.includes('scene_grid')) drawScene(tail);
      });
      sheet.overlays(stage => {
        if (mode() === 'light') lightingTools.handles(svg, stage, lighting(), activeLight, height);
        if (mode() === 'sight' && sightOrigin) drawSight(stage);
        if (draft.length) {
          svg(draftKind === 'polygon' ? 'polygon' : 'polyline', {points: draft.map(p => `${p.x * 10},${p.y * yScale()}`).join(' '),
            fill: draftKind === 'polygon' ? '#2879cd33' : 'none', stroke: '#2879cd', 'stroke-width': 2, 'stroke-dasharray': '4 3'}, stage);
        }
        clipPanel?.overlay(svg, stage, height);
        if (outlines.length) svg('path', {'data-selection-frames':'', d:outlines.join(''), fill:'none',
          stroke:'#2879cd', 'stroke-width':1.5, 'stroke-dasharray':'4 3', 'vector-effect':'non-scaling-stroke',
          'pointer-events':'none'}, stage);
        drawTransformHandles(stage, pixelScale);
        drawReferenceAlignment(stage,pixelScale);
        drawSelectionBox(stage);
        drawRoomBox(stage);
        drawSnapGuides(stage);
      });
      sheet.end();
      drawings.set(stage, {
        ids() {
          if (!picks) return [...drawn.keys()];
          const onPaper = tiles.drawnIds();
          return [...picks.keys()].filter(id => onPaper.has(id) || drawn.has(id));
        },
        selectedIds: () => [...selection],
        at: objectsAt,
        // Extents in sheet units of the paths used by both renderers,
        // excluding the enlarged pick rectangle, stroke and shadow.
        inkBoxes() {
          const byId = new Map(objects().map(item => [item.id,item]));
          return this.ids().map(id => {
            const item = shownOf(byId.get(id));
            const points = item.kind === 'art' ? spatialTools.corners(item,height,1)
              : paths(item,studio.catalog).flatMap(path => {
                const line = item.handles?.length ? curves.sample(item,2049) : path.points;
                return line.map(point => {
                  const {x,y} = sheetVertex(item,point);
                  return [x,y];
                });
              });
            return {id, name:item.name, ...spatialTools.boxOf(points)};
          });
        },
        // Read the actual live preview. Static stamps have no live nodes:
        // replay just that stamp through the tile painter at sheet scale.
        // Neither case exposes mutable artwork to callers.
        ink(id) {
          let root = drawn.get(id)?.element;
          if (!root) {
            const pick = picks?.get(id);
            if (!pick || !tiles.drawnIds().has(id)) return null;
            const holder = svg('g', {});
            drawObject(pick.item, holder, svg('defs', {}), spec, pixelScale, true);
            root = holder.firstElementChild;
          }
          const art = root?.firstElementChild;
          const part = art?.querySelector('[data-object-ink],use');
          if (!part) return null;
          return {
            name: art.querySelector('title')?.textContent,
            transform: part.closest('[transform]')?.getAttribute('transform'),
            opacity: Number(art.getAttribute('opacity')), clip: art.getAttribute('clip-path'),
            path: part.getAttribute('d'), rule: part.getAttribute('fill-rule'),
            fill: part.getAttribute('fill'), strokeWidth: Number(part.getAttribute('stroke-width'))
          };
        },
        point(id,local) {
          const item = objects().find(item => item.id === id);
          return item && sheetVertex(item,local);
        },
        layer: id => objects().find(item => item.id === id)?.layer,
        pick(x,y) {
          const item = picks && objectsAt(x,y)[0];
          if (item) return {id:item.id, name:item.name, outline:spatialTools.corners(item,height)};
        }
      });
      if(drag?.vertex===null)drag.overlayOrigin={...drag.items.values().next().value};
      if (background && backgroundSettings !== JSON.stringify(backdropOptions())) {
        node('render-object-bg-status').textContent = uiText('Map settings changed. Reload the background to update it.');
      }
    }

    /* Shade what cannot be seen from the marked point, as a tabletop given
       this scene's walls and doors would (render-sight.js). */
    function sightBlockers() {
      return sightTools.blockers(objects(), {height: canvasHeight(), unit: studio.appearance.scene?.unit || 'ft',
        sample: item => curves.sample(item), paths: item => paths(item, studio.catalog), hidden: item => {
          const layer = drawingLayers().find(value => value.id === (item.layer ?? 'base'));
          return groupHidden(item) || !(layer?.visible ?? true) || !onShownFloor(layer);
        }});
    }
    /* A short fingerprint of the sight blockers, so the lighting redraws
       when a wall or door moves and not otherwise. */
    function wallsKey(walls) {
      let hash = 2166136261;
      for (const [[x1, y1], [x2, y2]] of walls) {
        for (const value of [x1, y1, x2, y2]) hash = Math.imul(hash ^ Math.round(value * 100), 16777619);
      }
      return `${walls.length}:${hash >>> 0}`;
    }
    function drawSight(stage) {
      const width = 1000, height = canvasHeight(), blockers = sightBlockers();
      const polygon = sightTools.visible(sightOrigin.x, sightOrigin.y, blockers, width, height);
      const ring = polygon.map(([x, y]) => `${x.toFixed(2)},${y.toFixed(2)}`).join(' L');
      svg('path', {'data-sight-shade': '', d: `M0,0 H${width} V${height} H0 Z M${ring} Z`, 'fill-rule': 'evenodd',
        fill: '#0d1320', 'fill-opacity': .62, 'pointer-events': 'none'}, stage);
      svg('circle', {'data-sight-origin': '', cx: sightOrigin.x, cy: sightOrigin.y, r: 7, fill: '#ffd58a',
        stroke: '#172033', 'stroke-width': 2, 'pointer-events': 'none'}, stage);
      const share = Math.round(sightTools.area(polygon) / (width * height) * 100);
      node('render-drawing-status').textContent = uiText('{share}% of the scene is in view from the marked point. {count} wall and door segments block sight: shapes at least {height} m tall and every door that is not open. Click elsewhere to look from there.',
        {share, count: blockers.length, height: sightTools.EYE_LEVEL_M});
    }
    function sightModeChanged() {
      if (mode() === 'sight') {
        node('render-drawing-status').textContent = uiText('Click the scene to see what can be seen from there: shapes at least {height} m tall and doors that are not open block sight, as a virtual tabletop reads this scene.',
          {height: sightTools.EYE_LEVEL_M});
      } else sightOrigin = null;
    }

    /* groupTools.complete, asked often of a crowded sheet: the group each
       object belongs to at the current depth is read without building its
       ancestry, and the cheap tests come first. */
    function completeGroups() {
      const picked = chosen(), depth = groupScope.length;
      if (!picked.length || picked.some(item => !groupTools.inside(item, groupScope))) return false;
      const groupAt = item => (item.group_path?.length ? item.group_path[depth] : depth === 0 ? item.group : '') || '';
      const groups = new Set(picked.map(groupAt).filter(Boolean));
      if (!groups.size) return true;
      const ids = new Set(picked.map(item => item.id));
      return objects().every(item => ids.has(item.id) || !groups.has(groupAt(item)) || !groupTools.inside(item, groupScope));
    }
    function syncGroups(){
      if(groupScope.length&&!objects().some(o=>groupTools.inside(o,groupScope)))groupScope=[];
      const items=chosen(),keys=new Set(items.map(o=>groupTools.key(o,groupScope.length)));
      const canEnter=completeGroups()&&keys.size===1&&!![...keys][0];
      node('btn-group-enter').disabled=!canEnter;
      node('btn-group-parent').disabled=!groupScope.length;
      node('btn-group-root').disabled=!groupScope.length;
      renderGroupNavigator();
      const trail=groupTools.catalogue(objects()).find(row=>row.id===groupScope.at(-1))?.breadcrumb||'';
      node('render-group-status').textContent=groupScope.length?uiText('Editing group contents · level {level} of 8 · {trail}. Select an object outside this group to return to the whole map.',{level:groupScope.length,trail}):uiText('Whole map. Selecting an object also selects its outer group.');
    }
    function selectedGroupId(){
      const keys=new Set(chosen().map(o=>groupTools.key(o,groupScope.length)));
      return completeGroups()&&keys.size===1?[...keys][0]||'':'';
    }
    function groupTreeView(){return groupTools.navigation(objects(),collapsedGroups,node('render-group-search').value);}
    function focusGroupRow(id){
      const list=node('render-group-tree'),row=[...list.children].find(el=>el.dataset.groupId===id);
      if(!row)return;
      groupFocus=id;for(const el of list.children)el.tabIndex=el===row?0:-1;
      row.focus({preventScroll:true});row.scrollIntoView({block:'nearest'});
    }
    function renderGroupNavigator(){
      const {rows,visible:matches}=groupTreeView(),id=selectedGroupId(),search=!!node('render-group-search').value.trim();
      const list=node('render-group-tree'),hadFocus=list.contains(doc.activeElement),oldFocus=rows.find(row=>row.id===groupFocus);
      groupPage=clamp(groupPage,0,Math.max(0,Math.ceil(matches.length/100)-1));
      const page=matches.slice(groupPage*100,groupPage*100+100);
      if(!page.some(row=>row.id===groupFocus))groupFocus=[...(oldFocus?.path||[])].reverse().find(id=>page.some(row=>row.id===id))||page.find(row=>row.id===id)?.id||page[0]?.id||'';
      list.replaceChildren();list.tabIndex=page.length?-1:0;
      for(const row of page){
        const el=doc.createElement('div');el.dataset.groupId=row.id;el.draggable=true;el.setAttribute('role','treeitem');el.tabIndex=row.id===groupFocus?0:-1;
        el.setAttribute('aria-level',search?1:row.path.length);el.setAttribute('aria-posinset',search?matches.indexOf(row)+1:row.position);el.setAttribute('aria-setsize',search?matches.length:row.siblings);
        el.setAttribute('aria-selected',String(row.id===id));
        if(row.children&&!search)el.setAttribute('aria-expanded',String(!collapsedGroups.has(row.id)));
        el.style.paddingInlineStart=(8+(search?0:row.path.length-1)*12)+'px';
        const toggle=doc.createElement('span');toggle.className='group-disclosure';toggle.setAttribute('aria-hidden','true');
        toggle.textContent=row.children&&!search?(collapsedGroups.has(row.id)?'▸':'▾'):'·';
        if(row.children&&!search){toggle.dataset.groupToggle='';toggle.title=collapsedGroups.has(row.id)?uiText('Expand {group}',{group:row.title}):uiText('Collapse {group}',{group:row.title});}
        const label=doc.createElement('span'),title=doc.createElement('strong'),detail=doc.createElement('span');
        title.textContent=search?`${row.index}. ${row.breadcrumb}`:row.name?`${row.index}. ${row.title}`:row.title;
        const hidden=row.items.filter(o=>!visible(o)).length,locks=row.items.filter(locked).length;
        detail.textContent=uiText('{count} objects',{count:row.items.length})+(hidden?' · '+uiText('{count} hidden',{count:hidden}):'')+(locks?' · '+uiText('{count} locked',{count:locks}):'');
        detail.className='group-row-detail';label.append(title,detail);el.append(toggle,label);el.title=row.breadcrumb;list.append(el);
      }
      node('btn-group-prev').disabled=groupPage===0;node('btn-group-next').disabled=(groupPage+1)*100>=matches.length;
      node('btn-group-expand').disabled=search||!rows.some(row=>row.children&&collapsedGroups.has(row.id));
      node('btn-group-collapse').disabled=search||!rows.some(row=>row.children&&!collapsedGroups.has(row.id));
      node('btn-group-reveal').disabled=!id;
      node('render-group-list-status').textContent=matches.length?uiText(search?'{first}–{last} of {count} matching groups · {total} total.':'{first}–{last} of {count} shown groups · {total} total.',{first:groupPage*100+1,last:Math.min((groupPage+1)*100,matches.length),count:matches.length,total:rows.length})+' '+(search?uiText('Search shows matching paths regardless of collapsed branches.'):uiText('Collapsing branches changes this list only.')):rows.length?uiText('No matching groups. Clear the search to see all groups.'):uiText('No artwork groups yet. Select two objects and use Group selection.');
      const row=rows.find(row=>row.id===id);node('render-group-name').disabled=!row;node('btn-group-name').disabled=!row;
      node('render-group-name').value=row?.name||'';
      const flags=row?groupFlags()[row.id]||{}:{};
      for(const [control,on]of [['render-group-hidden',flags.visible===false],['render-group-locked',flags.locked===true]]){const box=node(control);if(box){box.checked=!!on;box.disabled=!row;}}
      const opacityBox=node('render-group-opacity'),blendBox=node('render-group-blend');
      if(opacityBox){opacityBox.value=String(Math.round((flags.opacity??1)*100));opacityBox.disabled=!row;}
      if(blendBox){blendBox.value=flags.blend??'normal';blendBox.disabled=!row;}
      node('render-group-selection-status').textContent=row?uiText('Selected: {group} · {count} objects · {hidden} hidden · {locked} locked.',{group:row.breadcrumb,count:row.items.length,hidden:row.items.filter(o=>!visible(o)).length,locked:row.items.filter(locked).length})+(page.some(r=>r.id===id)?'':' '+uiText('Use Show selected group to reveal this selection.')):uiText('Select one complete group to rename it.');
      renderGroupParents(rows,id);
      if(hadFocus){if(groupFocus)focusGroupRow(groupFocus);else list.focus({preventScroll:true});}
    }
    /* Hide or lock the selected group as a whole; its members keep their own
       flags, so showing it again shows exactly what was shown before. */
    /* Opacity and blend for the selected group, drawn as one picture. */
    function setGroupLook(key,raw){
      const id=selectedGroupId();if(!id)return;
      const value=key==='opacity'?Math.min(1,Math.max(0,Number(raw)/100)):String(raw);
      if(key==='opacity'&&!Number.isFinite(value))return;
      const row=groupTools.catalogue(objects()).find(r=>r.id===id);
      const done=change(()=>{const flags={...groupFlags()},entry={visible:true,locked:false,...(flags[id]||{})};
        entry[key]=value;flags[id]=entry;studio.appearance.object_groups=validateGroups(flags,objects());},
        key==='opacity'?'set artwork group opacity':'set artwork group blend');
      if(done)node('render-group-name-status').textContent=key==='opacity'?uiText('{group} drawn at {percent}% opacity as one picture, so its own objects do not darken where they overlap. Undo takes it back.',{group:row?.breadcrumb||uiText('Group'),percent:Math.round(value*100)}):uiText('{group} blended by {mode} as one picture, so its own objects do not darken where they overlap. Undo takes it back.',{group:row?.breadcrumb||uiText('Group'),mode:value});
    }
    function setGroupFlag(key,on){
      const id=selectedGroupId();if(!id)return;
      const row=groupTools.catalogue(objects()).find(r=>r.id===id);
      const done=change(()=>{const flags={...groupFlags()},entry={visible:true,locked:false,...(flags[id]||{})};
        entry[key]=key==='visible'?!on:on;flags[id]=entry;studio.appearance.object_groups=flags;},
        key==='visible'?(on?'hide artwork group':'show artwork group'):(on?'lock artwork group':'unlock artwork group'));
      if(done)node('render-group-name-status').textContent=uiText(key==='visible'?(on?'{group} hidden as a whole. Its objects keep their own visibility and locks; Undo takes it back.':'{group} shown as a whole. Its objects keep their own visibility and locks; Undo takes it back.'):(on?'{group} locked as a whole. Its objects keep their own visibility and locks; Undo takes it back.':'{group} unlocked as a whole. Its objects keep their own visibility and locks; Undo takes it back.'),{group:row?.breadcrumb||uiText('Group')});
    }
    function renderGroupParents(rows=groupTools.catalogue(objects()),id=selectedGroupId()){
      const list=node('render-group-parent'),source=rows.find(row=>row.id===id);
      if(groupParentSource!==id){groupParentSource=id;node('render-group-parent-search').value='';list.value='';node('render-group-move-status').textContent='';}
      const previous=list.value,query=node('render-group-parent-search').value.trim().toLowerCase();
      const candidates=rows.filter(row=>!row.path.includes(id)&&row.breadcrumb.toLowerCase().includes(query));
      list.replaceChildren();
      for(const [value,label]of [['','Choose a destination'],['root:','Top level (no parent)']]){const option=doc.createElement('option');option.value=value;option.textContent=uiText(label);list.append(option);}
      for(const row of candidates.slice(0,100)){const option=doc.createElement('option');option.value='group:'+row.id;option.textContent=`${row.index}. ${row.breadcrumb}`;list.append(option);}
      list.value=[...list.options].some(o=>o.value===previous)?previous:'';list.disabled=!source;
      node('render-group-parent-search').disabled=!source;
      node('btn-group-move').disabled=!source||!list.value;
      node('render-group-parent-status').textContent=source?uiText('{shown} of {count} parent choices. Search to find other groups. Moving changes ancestry only; object positions and layers stay fixed.',{shown:Math.min(100,candidates.length),count:candidates.length}):uiText('Select a complete group to choose its parent.');
    }
    function groupMoveValue(id,parent){
      const rows=groupTools.catalogue(objects()),source=rows.find(row=>row.id===id),target=rows.find(row=>row.id===parent);
      if(source?.items.some(locked)||target?.items.some(locked))throw Error(uiText('Unlock the source and destination artwork or drawing layers before moving groups.'));
      return groupTools.reparent(objects(),id,parent);
    }
    function moveArtworkGroup(id,parent){
      try{
        const value=groupMoveValue(id,parent);
        if(JSON.stringify(value)===JSON.stringify(objects())){node('render-group-move-status').textContent=uiText('Group already has that parent. No artwork changed.');return;}
        const members=value.filter(o=>groupTools.path(o).includes(id)),path=groupTools.path(members[0]);
        if(change(()=>{studio.appearance.objects=value;groupScope=path.slice(0,path.indexOf(id));selection.clear();members.forEach(o=>selection.add(o.id));selected=members[0].id;},'move artwork group')){
          node('render-group-parent').value='';revealGroupRow(id);
          node('render-group-move-status').textContent=uiText('Group moved. Positions, layers and inner groups are unchanged. Undo restores the previous parent.');
        }
      }catch(error){node('render-group-move-status').textContent=error.message;}
    }
    function clearGroupDrop(){for(const el of node('render-group-controls').querySelectorAll('[data-group-drop]'))el.removeAttribute('data-group-drop');}
    function startGroupMove(event){
      const row=event.target.closest('[data-group-id]');
      if(!row||event.target.closest('[data-group-toggle]')){event.preventDefault();return;}
      const source=groupTools.catalogue(objects()).find(r=>r.id===row.dataset.groupId);
      if(!source||source.items.some(locked)){event.preventDefault();node('render-group-move-status').textContent=uiText('Unlock the source artwork or drawing layer before moving this group.');return;}
      groupMoveDrag={id:source.id,owner:studio.appearance,signature:fingerprint(),checks:new Map()};
      event.dataTransfer.effectAllowed='move';event.dataTransfer.setData('application/x-atlas-artwork-group',source.id);
      node('render-group-move-status').textContent=uiText('Drop on a group to make it the parent, or on Top level. Escape cancels.');
    }
    function groupDropTarget(event){return event.target.closest('[data-group-id],#render-group-root-drop');}
    function inspectGroupDrop(event){
      const target=groupDropTarget(event);if(!groupMoveDrag||!target)return null;
      const parent=target.dataset.groupId||'';
      let error='';
      if(groupMoveDrag.owner!==studio.appearance||!sameFingerprint(groupMoveDrag.signature,fingerprint()))error=uiText('Artwork changed during this drag. Start the move again.');
      else{
        if(!groupMoveDrag.checks.has(parent)){try{groupMoveValue(groupMoveDrag.id,parent);groupMoveDrag.checks.set(parent,'');}catch(e){groupMoveDrag.checks.set(parent,e.message);}}
        error=groupMoveDrag.checks.get(parent);
      }
      return {target,parent,error};
    }
    function overGroupDrop(event){const result=inspectGroupDrop(event);if(!result)return;event.preventDefault();event.stopPropagation();event.dataTransfer.dropEffect=result.error?'none':'move';groupMoveDrag.lastError=result.error;clearGroupDrop();result.target.dataset.groupDrop=result.error?'invalid':'ready';node('render-group-move-status').textContent=result.error||(result.parent?uiText('Release to move this group inside the highlighted parent.'):uiText('Release to move this group to the top level.'));}
    function finishGroupDrop(event){const result=inspectGroupDrop(event);if(!result)return;event.preventDefault();event.stopPropagation();const id=groupMoveDrag.id;groupMoveDrag=null;clearGroupDrop();if(result.error)node('render-group-move-status').textContent=result.error;else moveArtworkGroup(id,result.parent);}
    function toggleGroupRow(id){
      const row=groupTreeView().rows.find(row=>row.id===id);
      if(!row?.children||node('render-group-search').value.trim())return;
      if(collapsedGroups.has(id))collapsedGroups.delete(id);else collapsedGroups.add(id);
      groupFocus=id;renderGroupNavigator();focusGroupRow(id);
    }
    function revealGroupRow(id){
      const row=groupTreeView().rows.find(row=>row.id===id);if(!row)return;
      node('render-group-search').value='';row.path.slice(0,-1).forEach(id=>collapsedGroups.delete(id));
      groupPage=Math.floor(groupTreeView().visible.findIndex(row=>row.id===id)/100);groupFocus=id;renderGroupNavigator();focusGroupRow(id);
    }
    function groupTreeKey(event){
      const row=event.target.closest('[data-group-id]');if(!row)return;
      const keys=['ArrowDown','ArrowUp','ArrowLeft','ArrowRight','Home','End','Enter',' '];if(!keys.includes(event.key))return;
      event.preventDefault();event.stopPropagation();
      const {rows,visible:matches}=groupTreeView(),id=row.dataset.groupId,entry=rows.find(row=>row.id===id),page=matches.slice(groupPage*100,groupPage*100+100),index=page.findIndex(row=>row.id===id);
      if(event.key==='Enter'||event.key===' '){selectNamedGroup(id);focusGroupRow(id);return;}
      if(event.key==='ArrowDown')focusGroupRow(page[Math.min(index+1,page.length-1)].id);
      if(event.key==='ArrowUp')focusGroupRow(page[Math.max(index-1,0)].id);
      if(event.key==='Home')focusGroupRow(page[0].id);
      if(event.key==='End')focusGroupRow(page.at(-1).id);
      if(node('render-group-search').value.trim())return;
      if(event.key==='ArrowRight'&&entry.children){if(collapsedGroups.has(id))toggleGroupRow(id);else revealGroupRow(rows.find(row=>row.path.at(-2)===id).id);}
      if(event.key==='ArrowLeft'){if(entry.children&&!collapsedGroups.has(id))toggleGroupRow(id);else if(entry.path.length>1)revealGroupRow(entry.path.at(-2));}
    }
    function selectNamedGroup(id){
      const row=groupTools.catalogue(objects()).find(row=>row.id===id);if(!row)return;
      cancelReferenceAlignment(false);groupScope=row.path.slice(0,-1);select(row.items[0].id);render();
      node('render-group-name-status').textContent=uiText('Selected {group}.',{group:row.breadcrumb});
    }
    function renameSelectedGroup(){
      const id=selectedGroupId();if(!id)return;
      try{
        const value=groupTools.rename(objects(),id,node('render-group-name').value);
        if(JSON.stringify(value)===JSON.stringify(objects())){node('render-group-name-status').textContent=uiText('Group name unchanged.');return;}
        if(change(()=>{studio.appearance.objects=value;},'rename artwork group'))node('render-group-name-status').textContent=uiText('Group renamed. Undo restores its previous name.');
      }catch(error){node('render-group-name-status').textContent=error.message;}
    }
    function enterGroup(){
      if(!completeGroups())return;
      const keys=new Set(chosen().map(o=>groupTools.key(o,groupScope.length)));
      if(keys.size!==1||![...keys][0])return;
      groupScope.push([...keys][0]);select(selected);render();
    }
    function leaveGroup(all=false){
      if(!groupScope.length)return;
      groupScope=all?[]:groupScope.slice(0,-1);select(selected);render();
    }
    function transformable() {
      return completeGroups() && !!selection.size && chosen().length === selection.size && chosen().every(item => visible(item) && !locked(item));
    }
    function transformStatus(text) {
      if (node('render-transform-status')) node('render-transform-status').textContent = text;
    }
    function pivotStatus(text){if(node('render-pivot-status'))node('render-pivot-status').textContent=text;}
    function syncPivot(){
      // Kept, the pivot outlives the selection; it still goes with the map or canvas shape.
      const keep=!!node('render-pivot-keep')?.checked&&!!customPivot;
      const key=JSON.stringify([state.activeWorldId,keep?'kept':[...selection].sort(),keep?'':groupScope,canvasHeight()]);
      if(key!==pivotScope || pivotOwner!==studio.appearance){
        customPivot=null;pickingPivot=false;pivotScope=key;pivotOwner=studio.appearance;
        pivotStatus(uiText('Automatic origins. Choose a complete visible, unlocked selection to set a pivot.'));
      }
      const ready=transformable()&&mode()==='select';
      if(!ready)pickingPivot=false;
      for(const id of ['btn-pivot-pick','btn-pivot-selection','btn-pivot-canvas','btn-pivot-apply','render-pivot-x','render-pivot-y'])if(node(id))node(id).disabled=!ready;
      if(node('btn-pivot-reset'))node('btn-pivot-reset').disabled=!customPivot&&!pickingPivot;
      canvas().style.cursor=pickingPivot||placingReference||referenceAlignment?'crosshair':'';
    }
    function pivotPoint(){return customPivot?{x:customPivot.x*10,y:customPivot.y*yScale()}:null;}
    function setPivot(point){
      if(!transformable()||mode()!=='select'){pivotStatus(uiText('Select a complete visible, unlocked selection first.'));return;}
      try{transforms.checkPivot({x:point.x*10,y:point.y*yScale()},canvasHeight());}
      catch(error){pivotStatus(error.message);return;}
      if(transformDrag)finishTransform(true);
      customPivot={...point};pickingPivot=false;
      node('render-pivot-x').value=point.x;node('render-pivot-y').value=point.y;
      const off=point.x<0||point.x>100||point.y<0||point.y>100;
      pivotStatus(off?uiText('Fixed pivot: {x}% from left, {y}% from top, off the canvas (its marker waits at the nearest edge). Reset pivot restores automatic origins.',{x:decimalText(unsignedZero(point.x.toFixed(2))),y:decimalText(unsignedZero(point.y.toFixed(2)))}):uiText('Fixed pivot: {x}% from left, {y}% from top. Reset pivot restores automatic origins.',{x:decimalText(unsignedZero(point.x.toFixed(2))),y:decimalText(unsignedZero(point.y.toFixed(2)))}));
      pivotScope=JSON.stringify([state.activeWorldId,node('render-pivot-keep')?.checked?'kept':[...selection].sort(),node('render-pivot-keep')?.checked?'':groupScope,canvasHeight()]);
      draw();
    }
    function pickPivot(){
      cancelStylePreview();
      if(!transformable()||mode()!=='select')return;
      if(transformDrag)finishTransform(true);
      cancelReferenceAlignment(false);placingReference=false;pickingPivot=true;syncPivot();pivotStatus(uiText('Click a point on the canvas to set the pivot. Escape cancels; the current pivot stays unchanged.'));
      canvas().focus?.({preventScroll:true});revealCanvas();
    }
    function drawTransformHandles(stage, pixelScale) {
      syncPivot();
      if(node('render-side-handle-help'))node('render-side-handle-help').textContent='';
      if (stylePreview || referenceAlignment || mode() !== 'select' || !transformable() || maskDrag || drawing) return;
      const values = chosen().map(item => transformDrag?.preview.get(item.id) || (drag?.vertex===null?drag.items.get(item.id):null) || item);
      const frame = transforms.frame(values, canvasHeight());
      const geometry = {...frame};
      const pad = 28 / pixelScale;
      // Keep small objects operable without changing their stored geometry.
      frame.left = Math.min(frame.left, frame.cx-pad); frame.right = Math.max(frame.right, frame.cx+pad);
      frame.top = Math.min(frame.top, frame.cy-pad); frame.bottom = Math.max(frame.bottom, frame.cy+pad);
      const overlay = svg('g', {'data-transform-overlay': '', 'pointer-events': 'none'}, stage);
      const corners=[[frame.left,frame.top],[frame.right,frame.top],[frame.right,frame.bottom],[frame.left,frame.bottom]];
      svg('polygon', {points:corners.map(([x,y])=>{const point=transforms.worldPoint(frame,{x,y});return `${point.x},${point.y}`;}).join(' '),
        fill:'none',stroke:'#2879cd','stroke-width':1.5,'stroke-dasharray':'5 3','vector-effect':'non-scaling-stroke'},overlay);
      const inset = 13/pixelScale, fitX = x => clamp(x,inset,1000-inset), fitY = y => clamp(y,inset,canvasHeight()-inset);
      const anchor=transforms.worldPoint(frame,{x:frame.cx,y:frame.top});
      const rotation=transforms.worldPoint(frame,{x:frame.cx,y:frame.top-34/pixelScale});
      svg('line',{x1:fitX(anchor.x),y1:fitY(anchor.y),x2:fitX(rotation.x),y2:fitY(rotation.y),stroke:'#2879cd','stroke-width':1.5,'vector-effect':'non-scaling-stroke'},overlay);
      const handles=[['nw',frame.left,frame.top,'Resize selection upper-left'],['ne',frame.right,frame.top,'Resize selection upper-right'],
        ['sw',frame.left,frame.bottom,'Resize selection lower-left'],['se',frame.right,frame.bottom,'Resize selection lower-right']];
      if(frame.stretchable)handles.push(['n',frame.cx,frame.top,'Resize selection height from top'],['s',frame.cx,frame.bottom,'Resize selection height from bottom'],
        ['w',frame.left,frame.cy,'Resize selection width from left'],['e',frame.right,frame.cy,'Resize selection width from right']);
      handles.push(['rotate',frame.cx,frame.top-34/pixelScale,'rotation']);
      if(node('render-side-handle-help'))node('render-side-handle-help').textContent=frame.stretchable?
        (customPivot?uiText('Side handles stretch along an axis through the fixed pivot.'):uiText('Side handles change width or height along the selection axes. Opposite edges stay fixed.')):
        values.some(transforms.sheared)?uiText('This selection includes a sheared object. Corner handles resize it whole; set its shear with Shear across and Shear down.'):
        uiText('This selection mixes rotations. Corner handles keep its proportions; side handles appear when objects share axes (including quarter turns).');
      for (const [handle,x,y,label] of handles) {
        const point=transforms.worldPoint(frame,{x,y});
        const grip=svg('g', {'data-transform-handle':handle,transform:`translate(${fitX(point.x)} ${fitY(point.y)})`,
          'pointer-events':'all',tabindex:'0',role:'button','aria-label':handle==='rotate'?uiText('Rotate selection'):uiText(label),
          style:`cursor:${handle==='rotate'?'grab':['n','s'].includes(handle)?'ns-resize':['e','w'].includes(handle)?'ew-resize':handle==='nw'||handle==='se'?'nwse-resize':'nesw-resize'}`},overlay);
        svg('circle',{r:13/pixelScale,fill:'transparent'},grip);
        svg(handle==='rotate'?'circle':'rect',handle==='rotate'?{r:6/pixelScale,fill:'#2879cd',stroke:'#ffffff','stroke-width':1.5,'vector-effect':'non-scaling-stroke'}:
          {x:-5/pixelScale,y:-5/pixelScale,width:10/pixelScale,height:10/pixelScale,rx:1/pixelScale,fill:'#ffffff',stroke:'#2879cd','stroke-width':1.5,'vector-effect':'non-scaling-stroke'},grip);
        grip.dataset.frame=JSON.stringify(['n','s','e','w'].includes(handle)?geometry:frame);
      }
      if(customPivot){
        const point=pivotPoint(),outside=point.x<0||point.x>1000||point.y<0||point.y>canvasHeight();
        const marker=svg('g',{'data-transform-pivot':'',transform:`translate(${fitX(point.x)} ${fitY(point.y)})`,
          role:'button',tabindex:'0','aria-label':outside?uiText('Custom transform pivot, off the canvas'):uiText('Custom transform pivot'),'pointer-events':'all',style:'cursor:crosshair'},stage);
        if(outside)marker.setAttribute('data-off-canvas','');
        svg('circle',{r:12/pixelScale,fill:'#ffcc66',stroke:'#332b20','stroke-width':1.5,'vector-effect':'non-scaling-stroke'},marker);
        svg('path',{d:`M ${-8/pixelScale} 0 H ${8/pixelScale} M 0 ${-8/pixelScale} V ${8/pixelScale}`,stroke:'#332b20','stroke-width':1.5,'vector-effect':'non-scaling-stroke'},marker);
      }
    }
    function transformPoint(event) {
      // Pick in the same coordinates as the drawn handles. The bounding
      // rectangle includes the border and any letterboxing around the SVG.
      const stage = canvas();
      const cursor = stage.createSVGPoint();
      cursor.x = event.clientX;
      cursor.y = event.clientY;
      const {x, y} = cursor.matrixTransform(stage.getScreenCTM().inverse());
      return {x, y};
    }
    function roomPoint(event) {
      const {x, y} = transformPoint(event);
      return {x: clamp(x, 0, 1000), y: clamp(y, 0, canvasHeight())};
    }
    function startTransform(event,grip) {
      if (!transformable()) return;
      const originals=clone(chosen());
      transformDrag={id:event.pointerId,handle:grip.dataset.transformHandle,frame:JSON.parse(grip.dataset.frame),
        start:transformPoint(event),pivot:pivotPoint(),originals,owner:studio.appearance,signature:fingerprint(),
        selection:[...selection].sort().join(','),preview:new Map(originals.map(item=>[item.id,item]))};
      canvas().setPointerCapture(event.pointerId);
      transformStatus(uiText('Drag to transform. Shift snaps rotation to 15°. Escape cancels.'));
    }
    function moveTransform(event) {
      if (transformDrag.id !== event.pointerId) return;
      try {
        // With Snap to artwork on, a side handle's edge settles on other
        // items' edges and centres; Alt bypasses it, as it does for moving.
        const snapping=node('render-object-art-snap')?.checked&&!event.altKey&&!transformDrag.pivot;
        const snapped=snapping?transforms.snapHandle(transformDrag.frame,transformDrag.handle,transformDrag.start,transformPoint(event),
          transformDrag.targets||(transformDrag.targets=snapTargets()),6000/canvas().getBoundingClientRect().width)
          :{point:transformPoint(event),guides:[]};
        transformDrag.guides=snapped.guides;
        const result=transforms.gesture(transformDrag.originals,transformDrag.frame,transformDrag.handle,
          transformDrag.start,snapped.point,canvasHeight(),event.shiftKey,transformDrag.pivot);
        const clean=validate(result.objects,studio.catalog,assets());
        transformDrag.preview=new Map(clean.map(item=>[item.id,item]));
        transformStatus(result.degrees!==undefined?uiText('Rotate selection: {degrees}°',{degrees:decimalText(unsignedZero(result.degrees.toFixed(1)))}):
          uiText(result.limited?'{label}: {percent}% · size, aspect or canvas limit reached':'{label}: {percent}%',{label:uiText(result.axis||'Selection size'),percent:decimalText((result.scale*100).toFixed(1))}));
        scheduleDraw();
      } catch(error) { transformStatus(uiText('{reason} Last valid preview kept.',{reason:error.message})); }
    }
    function finishTransform(cancel=false) {
      if (!transformDrag) return;
      const held=transformDrag;transformDrag=null;
      if (canvas().hasPointerCapture?.(held.id)) canvas().releasePointerCapture(held.id);
      if (cancel) { draw();transformStatus(uiText('Transform cancelled. Map unchanged.'));return; }
      if (held.owner!==studio.appearance || !sameFingerprint(held.signature,fingerprint()) || held.selection!==[...selection].sort().join(',') || !transformable()) {
        draw();transformStatus(uiText('Map or selection changed during the gesture. Transform cancelled.'));return;
      }
      const values=[...held.preview.values()];
      if (JSON.stringify(values)===JSON.stringify(held.originals)) { draw();transformStatus(uiText('No transform applied.'));return; }
      const applied=change(()=>values.forEach(value=>Object.assign(objects().find(item=>item.id===value.id),value)),'transform selection');
      transformStatus(applied?uiText('Selection transformed. Undo restores the previous map.'):uiText('Transform could not be applied.'));
    }

    function fields() {
      const item = current();
      const host = node('render-object-fields');
      if (!host) return;
      host.disabled = !item || locked(item);
      node('render-object-lock').disabled = !item || chosen().some(o => layerOf(o)?.locked);
      node('render-object-lock').checked = !!item?.locked;
      for (const id of ['btn-object-delete', 'btn-object-copy', 'btn-object-up', 'btn-object-down']) node(id).disabled = !item || blocked();
      node('render-mask-status').textContent = item ? uiText('{count} / 32 mask strokes on {name}', {count: item.masks.length, name: item.name}) : uiText('Select an object to paint its mask.');
      node('btn-mask-clear').disabled = !item || locked(item) || !item.masks.length;
      const compound = !!item?.rings?.length;
      activeRing = Math.min(activeRing, Math.max(0, (item?.rings?.length || 1) - 1));
      const anchorPoints = compound ? item.rings[activeRing] : item?.points || [];
      const isDrawing = item && DRAWING_KINDS.includes(item.kind) && anchorPoints.length >= 2;
      activeVertex = Math.min(activeVertex, Math.max(0, anchorPoints.length - 1));
      const rings = node('render-curve-ring');
      if (rings) {
        node('render-curve-ring-label').hidden = !compound; rings.replaceChildren();
        if (compound) item.rings.forEach((ring, i) => {
          const option = doc.createElement('option'); option.value = i;
          const depth = item.rings.filter((other, j) => i !== j && curves.insideRing(ring[0], other)).length;
          option.textContent = uiText(depth % 2 ? 'Ring {ring} · Hole · {count} anchors' : depth ? 'Ring {ring} · Island · {count} anchors' : 'Ring {ring} · Outer · {count} anchors', {ring: i + 1, count: ring.length}); rings.append(option);
        });
        rings.value = activeRing; rings.disabled = !compound || locked(item);
      }
      const anchors = node('render-curve-anchor');
      anchors.replaceChildren();
      if (isDrawing) {
        anchorPoints.forEach((_, i) => {
          const option = doc.createElement('option');
          option.value = i;
          option.textContent = uiText('Anchor {anchor}', {anchor: i + 1});
          anchors.append(option);
        });
      }
      anchors.value = activeVertex;
      anchors.disabled = !isDrawing || locked(item);
      // The active anchor's place on the sheet, exactly.
      const at = isDrawing ? anchorOnSheet(item, anchorPoints[activeVertex]) : null;
      for (const [id, value] of [['render-anchor-x', at?.x], ['render-anchor-y', at?.y]]) {
        const input = node(id); if (!input) continue;
        input.value = Number.isFinite(value) ? compound ? String(value) : String(Math.round(value * 100) / 100) : '';
        input.disabled = !isDrawing || locked(item);
      }
      if (node('btn-anchor-move')) node('btn-anchor-move').disabled = !isDrawing || locked(item);
      const activeDrawing = compound ? curves.ringView(item,activeRing) : item;
      const curvedCompound = compound && !!item.ring_handles?.some(h=>h.length);
      const handleFields = node('render-curve-handle-fields');
      if (handleFields) {
        const editable = isDrawing && !!activeDrawing.handles.length && !locked(item);
        handleFields.disabled = !editable;
        const pair = isDrawing && activeDrawing.handles.length ? activeDrawing.handles[activeVertex] : null;
        for (const [side, prefix] of [[0, 'in'], [1, 'out']]) {
          for (const [coordinate, suffix] of [[0, 'x'], [1, 'y']]) {
            writeField(node(`render-handle-${prefix}-${suffix}`), pair ? pair[side][coordinate] : '');
          }
        }
        node('render-handle-link').checked = !!activeDrawing?.linked_handles?.[activeVertex];
      }
      node('btn-curve-smooth').disabled = !isDrawing || locked(item) || anchorPoints.length > 64;
      node('btn-curve-straight').disabled = !isDrawing || locked(item) || !activeDrawing.handles.length;
      const ringAnchors = value => (value.rings || []).reduce((n, ring) => n + ring.length, 0);
      // A curved ring holds at most 64 anchors, and a polygon 256 curved ones.
      const curvedFull = curvedCompound && activeDrawing.handles.length && (anchorPoints.length >= 64 || item.ring_handles.reduce((n, h) => n + h.length, 0) >= 256);
      const ringSplitFull = compound && (anchorPoints.length >= 256 || ringAnchors(item) >= 1024 || objects().reduce((n, value) => n + ringAnchors(value), 0) >= 8192 || curvedFull);
      node('btn-curve-split').disabled = !isDrawing || locked(item) || (compound ? ringSplitFull : item.points.length >= (item.handles.length ? 64 : 256))
        || (item.kind === 'path' && activeVertex === item.points.length - 1);
      node('btn-curve-remove').disabled = !isDrawing || locked(item) || anchorPoints.length <= (item.kind === 'polygon' ? 3 : 2);
      node('render-curve-status').textContent = item?.rings?.length
        ? uiText(activeDrawing.handles.length
          ? 'Compound polygon · {rings} rings · Ring {ring}: bounded Bézier handles. Smooth applies to the active ring. Curves preserve holes and islands; Split and Remove keep them curved, while Boolean and clipping copies trace them as straight edges.'
          : 'Compound polygon · {rings} rings · Ring {ring}: straight anchors. Smooth applies to the active ring. Curves preserve holes and islands; Split and Remove keep them curved, while Boolean and clipping copies trace them as straight edges.',
        {rings: item.rings.length, ring: activeRing + 1})
          + (ringSplitFull ? ' ' + (curvedFull ? uiText('Split limit reached (64 per curved ring, 256 curved anchors per polygon).') : uiText('Split limit reached (256 per ring, 1024 per polygon, 8192 per composition).')) : '') : isDrawing
        ? uiText(item.handles.length ? '{count} anchors · Bézier curve' : '{count} anchors · Straight segments', {count: item.points.length})
        : uiText('Select a drawn path or polygon.');
      selectionChanged?.();
      if (!item) return;
      for (const key of numericKeys) writeField(node(`render-object-${key}`), item[key]);
      for (const key of ['dash', 'cap', 'join', 'door_state', 'texture', 'blend']) node(`render-object-${key}`).value = item[key];
      // Only a Door says whether it is open; a tabletop export reads it.
      const doorLabel = node('render-object-door_state')?.closest('label');
      if (doorLabel) doorLabel.hidden = item.kind !== 'door';
      showStairLink(item);
      node('render-object-fill').value = item.fill === 'none' ? '#eee0bb' : item.fill;
      node('render-object-no-fill').checked = item.fill === 'none';
      for (const key of ['visible', 'flip']) node(`render-object-${key}`).checked = item[key];
      showSceneSize();
    }

    /* A stair or trapdoor leads to one on another floor. Its partner names
       it back, and a tabletop token that steps onto either comes out at
       the other (world/map_objects.py link_stairs, world/tabletop.py). */
    const floorOf = value => Number((studio.appearance?.object_layers || DEFAULT_LAYERS)
      .find(layer => layer.id === (value.layer || 'base'))?.level || 0);
    function showStairLink(item) {
      const select = node('render-object-stair_to');
      if (!select) return;
      const stair = STAIR_KINDS.includes(item.kind);
      const label = select.closest('label');
      if (label) label.hidden = !stair;
      if (!stair) return;
      const here = floorOf(item);
      const choices = [['', say('Nowhere')]];
      for (const other of objects()) {
        if (other.id === item.id || !STAIR_KINDS.includes(other.kind) || floorOf(other) === here) continue;
        choices.push([other.id, `${other.name} · ${floorName(floorOf(other))}`]);
      }
      select.replaceChildren(...choices.map(([value, text]) => {
        const option = doc.createElement('option');
        option.value = value;
        option.textContent = text;
        return option;
      }));
      select.value = choices.some(([value]) => value === item.stair_to) ? item.stair_to : '';
    }

    /* After `item` was linked to `partner` (or to nothing, ''): its old
       partner lets go of it, and the new one lets go of its own old partner
       and names `item` back. */
    function relinkStairs(item, previous) {
      const byId = new Map(objects().map(value => [value.id, value]));
      const before = byId.get(previous);
      if (before && before.stair_to === item.id) before.stair_to = '';
      if (before) touched([before]);
      const partner = byId.get(item.stair_to);
      if (!partner) return;
      const theirs = byId.get(partner.stair_to);
      if (theirs && theirs !== item && theirs.stair_to === partner.id) theirs.stair_to = '';
      partner.stair_to = item.id;
      touched([partner,theirs].filter(Boolean));
    }

    /* A scene's object in the scene's own units, beside its share of the
       sheet: a five-foot door and an eighteen-foot wall, not "3% of sheet
       width" and a stretch (hands-on report, 2026-10-24). The sheet is the
       scene grid's columns times its distance per cell; Size is the object's
       depth on the sheet and Width stretch its width over that depth. */
    function sceneSize() {
      const scene = studio.appearance?.scene;
      if (scene?.space !== 'local') return null;
      const sheet = Number(scene.columns) * Number(scene.cell_size);
      return sheet > 0 ? {sheet, unit: scene.unit} : null;
    }
    const roundSize = value => String(Math.round(value * 100) / 100);
    function showSceneSize() {
      const units = sceneSize();
      for (const id of ['render-object-across', 'render-object-down']) {
        const label = node(id)?.closest('label');
        if (label) label.hidden = !units;
      }
      // Both unit labels live in the inspector. A document-wide query also
      // walks every path and handle on the drawing for each selection or move.
      const inspector = node('render-object-fields');
      for (const mark of inspector.querySelectorAll('[data-scene-size-unit-suffix]')) {
        mark.hidden = !units;
        mark.textContent = units ? ` (${units.unit})` : '';
      }
      if (!units || !node('render-object-across')) return;
      for (const mark of inspector.querySelectorAll('[data-scene-size-unit]')) mark.textContent = units.unit;
      const size = Number(node('render-object-size').value), aspect = Number(node('render-object-aspect').value);
      if (!(size > 0) || !(aspect > 0)) return;
      // Size keeps its exact share; the measures it gives drop the float's
      // last-digit noise, so an 18 by 5 ft shape reads back 18 by 5, not
      // 17.999999999999996 by 4.999999999999999.
      const measure = value => Number(value.toPrecision(12));
      writeField(node('render-object-down'), measure(size / 100 * units.sheet));
      writeField(node('render-object-across'), measure(size / 100 * units.sheet * aspect));
    }
    // Typing a width or depth in feet sets Size and Width stretch; the other
    // measure keeps its value. The stretch runs from a quarter to four times.
    function sizeFromUnits(changed) {
      const units = sceneSize();
      const across = Number(node('render-object-across').value), down = Number(node('render-object-down').value);
      if (!units || !(across > 0) || !(down > 0)) return;
      writeField(node('render-object-size'), clamp(down / units.sheet * 100, .25, 100));
      const aspect = clamp(across / down, .25, 4);
      writeField(node('render-object-aspect'), aspect);
      if (aspect !== across / down) {
        message(uiText('A shape is at most four times as wide as it is deep. This one is now {size} {unit} wide.', {size: roundSize(down * aspect), unit: units.unit}));
        if (changed === 'across') writeField(node('render-object-across'), down * aspect);
      }
    }

    function renderDrawingLayers() {
      const list = node('render-drawing-layer');
      if (!list) return;
      if (!drawingLayers().some(layer => layer.id === activeLayer)) activeLayer = 'base';
      list.replaceChildren();
      for (const layer of [...drawingLayers()].reverse()) {
        const option = doc.createElement('option'); option.value = layer.id;
        const count = objects().filter(item => item.layer === layer.id).length;
        option.textContent = `${layer.name} · ${count}${layer.visible ? '' : ' ' + uiText('(hidden)')}${layer.locked ? ' ' + uiText('(locked)') : ''}`
          + (Number(layer.level || 0) ? ` · ${floorName(Number(layer.level))}` : '');
        list.append(option);
      }
      list.value = activeLayer;
      const layer = drawingLayers().find(layer => layer.id === activeLayer), index = drawingLayers().indexOf(layer);
      node('render-layer-name').value = layer.name;
      if (node('render-layer-level')) node('render-layer-level').value = layer.level ?? 0;
      node('render-layer-visible').checked = layer.visible;
      node('render-layer-locked').checked = layer.locked;
      node('render-layer-opacity').value = layer.opacity;
      node('render-layer-blend').value = layer.blend;
      node('btn-layer-add').disabled = drawingLayers().length >= MAX_LAYERS;
      node('btn-layer-up').disabled = index === drawingLayers().length - 1;
      node('btn-layer-down').disabled = index === 0;
      node('btn-layer-remove').disabled = layer.id === 'base' || layer.locked || drawingLayers().find(l => l.id === 'base').locked;
      node('btn-layer-move').disabled = !selection.size || blocked() || layer.locked;
      node('btn-layer-mask-clear').disabled = layer.locked || !layer.masks.length;
      node('render-layer-mask-status').textContent = uiText('{count} / 32 mask strokes on {name}. Erasers and masks affect only this layer.', {count: layer.masks.length, name: layer.name});
      node('render-layer-status').textContent = uiText('{count} / {max} drawing layers. New artwork goes on {name}.', {count: drawingLayers().length, max: MAX_LAYERS, name: layer.name})
        + (!layer.visible || layer.locked ? ' ' + uiText('Show and unlock this layer to add artwork.') : '');
    }

    function editLayer(fn, label = 'edit drawing layer') {
      cancelDrawing();
      change(() => fn(drawingLayers().find(layer => layer.id === activeLayer)), label);
    }

    function chooseFloor(level) {
      studio.appearance.scene = {...studio.appearance.scene, level};
      selected = ''; selection.clear(); groupScope = [];
      activeLayer = layerOnFloor(level);
    }

    function layerOnFloor(level) {
      const here = drawingLayers().filter(layer => Number(layer.level || 0) === level);
      const usable = here.filter(layer => layer.visible && !layer.locked);
      return usable.find(layer => layer.id === activeLayer)?.id
        || usable.at(-1)?.id || here.at(-1)?.id || 'base';
    }

    function renderFloorChoices() {
      const floorList = node('render-scene-level');
      if (floorList) {
        floorList.replaceChildren(...floors().map(level => {
          const option = doc.createElement('option'); option.value = String(level);
          const count = drawingLayers().filter(layer => Number(layer.level || 0) === level).length;
          option.textContent = `${floorName(level)}${count ? '' : ' ' + uiText('(empty)')}`;
          return option;
        }));
        const picker = floorList.closest('.scene-floor-picker');
        if (picker) picker.hidden = floorList.options.length < 2;
        floorList.value = String(shownFloor());
      }
    }

    function initDrawingLayers() {
      const languageChanged = () => {
        if (!studio.appearance) return;
        renderFloorChoices();
        if (current()) showStairLink(current());
      };
      if (doc.defaultView) {
        doc.defaultView.addEventListener('atlas:interface-language-changed', languageChanged);
        listeners.push([doc.defaultView, 'atlas:interface-language-changed', languageChanged]);
      }
      listen('render-drawing-layer', 'change', event => { cancelDrawing(); activeLayer = event.target.value; render(); });
      listen('btn-layer-add', 'click', () => editLayer(() => {
        const id = crypto.randomUUID();
        // A new layer joins the floor the scene shows.
        studio.appearance.object_layers = [...drawingLayers(), {id, name: `Layer ${drawingLayers().length + 1}`, visible: true, locked: false, opacity: 1, blend: 'normal', masks: [], level: shownFloor()}];
        activeLayer = id;
      }, 'add drawing layer'));
      listen('render-layer-level', 'change', event => {
        const level = Math.round(Number(event.target.value));
        if (!Number.isFinite(level) || level < MIN_LEVEL || level > MAX_LEVEL) { renderDrawingLayers(); return; }
        editLayer(layer => { layer.level = level; }, 'move drawing layer to another floor');
      });
      listen('btn-floor-add', 'click', () => {
        const top = Math.max(...drawingLayers().map(layer => Number(layer.level || 0)));
        if (top >= MAX_LEVEL || drawingLayers().length >= MAX_LAYERS) return;
        cancelDrawing();
        change(() => {
          const id = crypto.randomUUID(), level = top + 1;
          studio.appearance.object_layers = [...drawingLayers(), {id, name: floorName(level), visible: true, locked: false, opacity: 1, blend: 'normal', masks: [], level}];
          chooseFloor(level);
        }, 'add a floor above');
      });
      listen('render-scene-level', 'change', event => {
        const level = Number(event.target.value);
        cancelDrawing();
        change(() => chooseFloor(level), 'show another floor');
      });
      listen('btn-layer-rename', 'click', () => editLayer(layer => { layer.name = node('render-layer-name').value; }, 'rename drawing layer'));
      for (const key of ['visible', 'locked']) listen(`render-layer-${key}`, 'change', event => editLayer(
        layer => { layer[key] = event.target.checked; },
        key === 'visible' ? `${event.target.checked ? 'show' : 'hide'} drawing layer` : `${event.target.checked ? 'lock' : 'unlock'} drawing layer`));
      listen('render-layer-opacity', 'change', event => editLayer(layer => { layer.opacity = event.target.value; }, 'change drawing layer opacity'));
      listen('render-layer-blend', 'change', event => editLayer(layer => { layer.blend = event.target.value; }, 'change drawing layer blend'));
      listen('btn-layer-mask-clear', 'click', () => {
        const layer = drawingLayers().find(value => value.id === activeLayer);
        if (!layer || layer.locked || !layer.masks.length) return;
        confirmThen({eyebrow: 'Render Studio', title: layer.masks.length === 1 ? uiText('Clear 1 mask stroke on “{name}”?', {name: layer.name}) : uiText('Clear {count} mask strokes on “{name}”?', {count: layer.masks.length, name: layer.name}),
          description: 'The whole layer becomes visible again. Undo restores its mask.', confirmLabel: 'Clear layer mask'},
        () => editLayer(value => { value.masks = []; }, 'clear drawing layer mask'));
      });
      for (const [id, delta] of [['btn-layer-up', 1], ['btn-layer-down', -1]]) listen(id, 'click', () => editLayer(layer => {
        const layers = drawingLayers(), from = layers.indexOf(layer), to = from + delta;
        if (to >= 0 && to < layers.length) [layers[from], layers[to]] = [layers[to], layers[from]];
      }, delta > 0 ? 'raise drawing layer' : 'lower drawing layer'));
      listen('btn-layer-move', 'click', () => {
        if (!selection.size || blocked()) return;
        editLayer(layer => {
          if (layer.locked) throw Error(uiText('Unlock the destination layer first.'));
          chosen().forEach(item => { item.layer = activeLayer; });
        }, 'move selection to drawing layer');
      });
      listen('btn-layer-remove', 'click', () => editLayer(layer => {
        if (layer.id === 'base' || layer.locked || drawingLayers().find(l => l.id === 'base').locked) return;
        objects().filter(item => item.layer === activeLayer).forEach(item => { item.layer = 'base'; });
        // Paint cannot move: an eraser would start rubbing out the Base layer.
        studio.appearance.painting = (studio.appearance.painting || []).filter(stroke => stroke.layer !== activeLayer);
        studio.appearance.object_layers = drawingLayers().filter(l => l.id !== activeLayer);
        activeLayer = 'base';
      }, 'remove drawing layer'));
    }

    const lightingPresets = {
      warm: {enabled: true, darkness: .55, shade: '#21171a', color: '#ffc36b', radius: 18, intensity: .85, softness: .72},
      moon: {enabled: true, darkness: .68, shade: '#10192c', color: '#9ec5ff', radius: 24, intensity: .65, softness: .85},
      dusk: {enabled: true, darkness: .32, shade: '#34233f', color: '#ffad82', radius: 30, intensity: .5, softness: .9},
      cave: {enabled: true, darkness: .82, shade: '#0b0e14', color: '#ffb35c', radius: 10, intensity: .85, softness: .6},
      off: {enabled: false},
    };
    /* A time of day is the scene's sun and its ambience together: a writer
       asking for dawn gets both without having to find two panels. The lamps
       already placed stay; a day turns the ambience off, the others deepen it. */
    const timePresets = {
      morning: {sun: {enabled: true, azimuth: 95, altitude: 12, strength: .65, shade: '#5a5360'},
        lighting: {enabled: true, darkness: .25, shade: '#3c3144'}},
      day: {sun: {enabled: true, azimuth: 180, altitude: 55, strength: .8, shade: '#66707a'},
        lighting: {enabled: false, darkness: .12, shade: '#172033'}},
      evening: {sun: {enabled: true, azimuth: 270, altitude: 10, strength: .6, shade: '#4b3b48'},
        lighting: {enabled: true, darkness: .34, shade: '#34233f'}},
      night: {sun: {enabled: true, azimuth: 330, altitude: 30, strength: .2, shade: '#202838'},
        lighting: {enabled: true, darkness: .64, shade: '#10192c'}},
    };
    /* Kinds of light a scene's light tool places, as tabletops know them
       (Foundry's torch is 20 ft bright and 20 dim; a hooded lantern 30 and
       30): the reach in feet, read in the scene's own grid. */
    const LIGHT_KINDS = {
      torch: {name: 'Torch', feet: 40, color: '#ffb35c', intensity: .85, softness: .6},
      lantern: {name: 'Lantern', feet: 60, color: '#ffdca8', intensity: .8, softness: .5},
      candle: {name: 'Candle', feet: 10, color: '#ffd08a', intensity: .7, softness: .75},
      campfire: {name: 'Campfire', feet: 40, color: '#ff9a4d', intensity: .9, softness: .65},
      brazier: {name: 'Brazier', feet: 30, color: '#ff8a3d', intensity: .85, softness: .6},
      magic: {name: 'Magical glow', feet: 30, color: '#9fc6ff', intensity: .7, softness: .8},
      daylight: {name: 'Daylight through a window', feet: 25, color: '#fff4dc', intensity: .9, softness: .9},
    };
    /* A distance in feet as a light radius: a percentage of the canvas's
       width, through the scene's grid. A world map has no feet; its lights
       keep the plain default. */
    function feetToRadius(feet) {
      if (geographic()) return null;
      const spec = sceneSpec(), unitFeet = {ft: 1, m: 3.2808, squares: 5, mi: 5280, km: 3280.8}[spec.unit] || 1;
      return Math.round(clamp(feet / unitFeet / spec.cell_size / spec.columns * 100, .5, 100) * 10) / 10;
    }
    function radiusInScene(radius) {
      if (geographic()) return '';
      const spec = sceneSpec(), distance = radius / 100 * spec.columns * spec.cell_size;
      return spec.unit === 'squares' ? `${Math.round(distance * 10) / 10} ${say('squares')}` : `${Math.round(distance)} ${spec.unit}`;
    }
    function lightOfKind() {
      const kind = LIGHT_KINDS[node('render-light-kind')?.value];
      const radius = kind && feetToRadius(kind.feet);
      if (!kind || radius === null) return null;
      return {name: say(kind.name), color: kind.color, radius, intensity: kind.intensity, softness: kind.softness};
    }

    function ensureLightingLayer() {
      if (!studio.layers.includes('lighting')) studio.layers.push('lighting');
      if (!studio.layerOrder.includes('lighting')) {
        const grid = studio.layerOrder.indexOf('scene_grid');
        studio.layerOrder.splice(grid < 0 ? studio.layerOrder.length : grid, 0, 'lighting');
      }
    }

    // Height and shadow. Kept beside the lighting rig because they look alike
    // and are not: the rig is the lamps in the room, this is the light
    // everything stands in, and only this one knows how tall anything is.
    function ensureSceneReliefLayer() {
      if (!studio.layers.includes('scene_relief')) studio.layers.push('scene_relief');
      if (!studio.layerOrder.includes('scene_relief')) {
        const lighting = studio.layerOrder.indexOf('lighting');
        const grid = studio.layerOrder.indexOf('scene_grid');
        const at = lighting >= 0 ? lighting : grid;
        studio.layerOrder.splice(at < 0 ? studio.layerOrder.length : at, 0, 'scene_relief');
      }
    }

    function renderSceneSunControls() {
      if (!node('render-scene-sun-enabled')) return;
      const sun = sceneSun();
      node('render-scene-sun-enabled').checked = !!sun.enabled;
      for (const key of ['azimuth', 'altitude', 'strength', 'quality', 'shade']) {
        node(`render-scene-sun-${key}`).value = sun[key];
      }
      const scene = sceneTools.validate(studio.appearance.scene, studio.catalog.scene_defaults);
      const standing = objects().filter(item => item.visible && Number(item.height) > 0);
      const tallest = standing.reduce((best, item) => Math.max(best, Number(item.height)), 0);
      // A shape has one height, and what was drawn is what stands. A floor
      // and its outer walls drawn as a single filled rectangle turn the whole
      // room into a solid block with everything in it buried once it has a
      // height. Said here, where it is fixable.
      const block = standing.find(item => item.fill !== 'none' && Number(item.size) >= 25);
      node('render-scene-sun-status').textContent = !standing.length
        ? uiText('No shape has a height yet. Give one a height in {unit} under Draw and arrange, and it will cast a shadow.', {unit: scene.unit})
        : uiText(standing.length === 1
          ? (sun.enabled ? 'On · 1 shape with a height, the tallest {height} {unit}.' : 'Off · 1 shape with a height, the tallest {height} {unit}.')
          : (sun.enabled ? 'On · {count} shapes with a height, the tallest {height} {unit}.' : 'Off · {count} shapes with a height, the tallest {height} {unit}.'),
        {count: standing.length, height: tallest, unit: scene.unit})
          + (sun.enabled ? '' : ' ' + uiText('Turn it on to see them stand up.'))
          + (block ? ' ' + uiText('{name} is filled and covers most of the sheet, so it stands as one solid block {height} {unit} high and hides whatever sits on it. Draw its walls as their own unfilled shape to have them cast alone.', {name: block.name, height: block.height, unit: scene.unit}) : '');
    }

    function editSceneSun(fn, label) {
      cancelDrawing();
      return change(() => {
        const sun = {...sceneSun()};
        fn(sun);
        studio.appearance.scene_sun = sun;
        if (sun.enabled) ensureSceneReliefLayer();
      }, label, false);
    }

    function initSceneSun() {
      if (!node('render-scene-sun-enabled')) return;
      listen('render-scene-sun-enabled', 'change', event => editSceneSun(
        sun => { sun.enabled = event.target.checked; },
        event.target.checked ? 'turn on height and shadow' : 'turn off height and shadow'));
      for (const key of ['azimuth', 'altitude', 'strength', 'quality', 'shade']) {
        listen(`render-scene-sun-${key}`, 'change', event => editSceneSun(
          sun => { sun[key] = event.target.type === 'number' ? Number(event.target.value) : event.target.value; },
          'change the scene sun'));
      }
    }

    /** Set a ready-made time of day: the sun and the ambience in one undo step. */
    /* The preset the scene's sun stands at now, or 'custom': the Time of day
       picker reads it after an Undo or Redo, so it never names a time the
       scene has been taken back from. */
    function timeOfDayNow() {
      if (!studio.catalog) return 'custom';   // asked before the studio has loaded
      const sun = sceneSun();
      return Object.keys(timePresets).find(name => ['azimuth', 'altitude', 'strength']
        .every(key => Number(sun[key]) === timePresets[name].sun[key])) || 'custom';
    }
    function applyTimeOfDay(name) {
      const preset = timePresets[name];
      if (!preset) return false;
      cancelDrawing();
      return change(() => {
        studio.appearance.scene_sun = {...sceneSun(), ...preset.sun};
        const spec = lightingTools.validate({...lightingTools.validate(lighting()), ...preset.lighting});
        // A dark room with no lamp in it is not an evening: only turn the
        // ambience on where the scene has a light to carry it.
        if (!spec.lights.length) spec.enabled = false;
        studio.appearance.lighting = spec;
        if (spec.enabled) ensureLightingLayer();
        ensureSceneReliefLayer();
      }, 'change the scene sun');
    }

    function renderLightingControls() {
      if (!node('render-light-list')) return;
      const spec = lightingTools.validate(lighting());
      if (!spec.lights.some(item => item.id === activeLight)) activeLight = spec.lights[0]?.id || '';
      node('render-lighting-enabled').checked = spec.enabled;
      node('render-lighting-darkness').value = spec.darkness;
      node('render-lighting-shade').value = spec.shade;
      const list = node('render-light-list'); list.replaceChildren();
      for (const item of spec.lights) {
        const option = doc.createElement('option'); option.value = item.id;
        const reach = radiusInScene(item.radius);
        option.textContent = reach ? `${item.name} · ${reach}` : `${item.name} · ${uiText('{percent}% radius', {percent: item.radius})}`;
        list.append(option);
      }
      list.value = activeLight;
      const item = currentLight(), keys = ['name', 'color', 'x', 'y', 'radius', 'intensity', 'softness'];
      for (const key of keys) {
        const control = node(`render-light-${key}`); control.disabled = !item;
        if (item) control.value = item[key];
      }
      node('btn-light-duplicate').disabled = !item || spec.lights.length >= lightingTools.maxLights;
      node('btn-light-remove').disabled = !item;
      node('btn-light-apply').disabled = !item;
      node('btn-light-add').disabled = spec.lights.length >= lightingTools.maxLights;
      const reach = item ? radiusInScene(item.radius) : '';
      node('render-lighting-status').textContent = uiText(spec.enabled ? 'Lighting is on · {count} / {max} light sources.' : 'Lighting is off · {count} / {max} light sources.', {count: spec.lights.length, max: lightingTools.maxLights})
        + ' ' + (item ? (reach ? uiText('Selected: {name}, reaching {reach}.', {name: item.name, reach}) : uiText('Selected: {name}.', {name: item.name})) : uiText('Add a light, or choose a mood that starts one for you.'))
        + ' ' + uiText('Choose Place or move a light under All canvas tools to work directly on the map.');
      if (node('render-light-kind-row')) node('render-light-kind-row').hidden = geographic();
      renderObjectLights();
    }

    function editLighting(fn, label) {
      cancelDrawing();
      return change(() => {
        const spec = clone(lightingTools.validate(lighting()));
        fn(spec);
        studio.appearance.lighting = lightingTools.validate(spec);
        if (studio.appearance.lighting.enabled) ensureLightingLayer();
      }, label, false);
    }

    /* Every fire on a scene lit at once: a campfire, brazier, hearth or
       candle stamp gets a light of its own kind where none shines yet. */
    const FIRE_LIGHTS = {campfire: 'campfire', brazier: 'brazier', fireplace: 'campfire'};
    function lightTheFires() {
      if (geographic()) return;
      const spec = sceneSpec(), cell = 100 / spec.columns, near = (a, b) => Math.hypot(a.x - b.x, (a.y - b.y) * yScale() / 10) < cell;
      const fires = objects().filter(item => FIRE_LIGHTS[item.kind] && item.visible && onShownFloor(layerOf(item)));
      const lit = fires.filter(item => !lighting().lights.some(light => near(light, item)));
      const room = lightingTools.maxLights - lighting().lights.length;
      if (!lit.length) { message(say(fires.length ? 'Every fire already has its light.' : 'Place a campfire, brazier or fireplace first.')); return; }
      editLighting(spec => {
        // A fire is still placed at dawn or day, but the room stays brighter
        // than its light: only a dim time of day carries a fire's glow.
        if (!['day', 'morning'].includes(node('scene-time-of-day')?.value)) spec.enabled = true;
        for (const item of lit.slice(0, room)) {
          const kind = LIGHT_KINDS[FIRE_LIGHTS[item.kind]];
          spec.lights.push({...lightingTools.lightDefaults, id: crypto.randomUUID(), name: item.name,
            color: kind.color, radius: feetToRadius(kind.feet), intensity: kind.intensity, softness: kind.softness,
            x: Math.round(item.x * 10) / 10, y: Math.round(item.y * 10) / 10});
        }
      }, 'light the fires');
      message(say(lit.length > room ? 'Lit {count} fires; the rest wait for room among the lights.' : 'Lit {count} fires.', {count: Math.min(lit.length, room)}));
    }
    function addLightAt(x = 50, y = 50, label = 'add light source') {
      if (lighting().lights.length >= lightingTools.maxLights) {
        message(uiText('A lighting rig can contain up to {count} light sources.', {count: lightingTools.maxLights}));
        return;
      }
      const id = crypto.randomUUID(), kind = lightOfKind();
      let name = '';
      const placed = editLighting(spec => {
        spec.enabled = true;
        const count = spec.lights.length + 1;
        name = kind ? `${kind.name} ${count}` : `Light ${count}`;
        spec.lights.push({...lightingTools.lightDefaults, id, name: `Light ${count}`, ...kind,
          ...(kind ? {name} : {}), x: Math.round(x * 10) / 10, y: Math.round(y * 10) / 10});
        activeLight = id;
      }, label);
      // A light is not an object, so the object count does not move: say
      // where it went and where it is listed.
      if (placed) message(say('{name} placed. It is listed under Lights in Objects; drag it on the map to move it.', {name}));
    }
    /* The scene's lights, listed in the Objects panel beside its objects:
       choosing one picks the light tool with that light selected. */
    function renderObjectLights() {
      const list = node('render-object-lights');
      if (!list) return;
      const lights = geographic() ? [] : lighting().lights || [];
      node('render-object-lights-row').hidden = !lights.length;
      while (list.options.length > lights.length) list.lastChild.remove();
      lights.forEach((item, index) => {
        const option = list.options[index] || list.appendChild(doc.createElement('option'));
        const reach = radiusInScene(item.radius), text = reach ? `${item.name} · ${reach}` : item.name;
        if (option.value !== item.id) option.value = item.id;
        if (option.textContent !== text) option.textContent = text;
      });
      list.value = mode() === 'light' ? activeLight : '';
    }

    function initLighting() {
      listen('render-light-list', 'change', event => { activeLight = event.target.value; renderLightingControls(); draw(); });
      listen('render-object-lights', 'change', event => {
        if (!event.target.value) return;
        activeLight = event.target.value;
        const tool = node('render-object-mode');
        if (tool.value !== 'light') { tool.value = 'light'; tool.dispatchEvent(new Event('change', {bubbles: true})); }
        renderLightingControls(); draw();
      });
      listen('render-lighting-enabled', 'change', event => editLighting(spec => { spec.enabled = event.target.checked; },
        event.target.checked ? 'turn on scene lighting' : 'turn off scene lighting'));
      for (const key of ['darkness', 'shade']) listen(`render-lighting-${key}`, 'change', event => editLighting(
        spec => { spec[key] = event.target.type === 'number' ? Number(event.target.value) : event.target.value; },
        'change scene atmosphere'));
      listen('btn-lighting-preset', 'click', () => {
        const preset = lightingPresets[node('render-lighting-preset').value];
        editLighting(spec => {
          spec.enabled = preset.enabled;
          if (!preset.enabled) return;
          spec.darkness = preset.darkness; spec.shade = preset.shade;
          if (!spec.lights.length) {
            const id = crypto.randomUUID(); activeLight = id;
            spec.lights.push({...lightingTools.lightDefaults, id, name: 'Key light', color: preset.color,
              radius: preset.radius, intensity: preset.intensity, softness: preset.softness});
          }
        }, preset.enabled ? `apply ${node('render-lighting-preset').selectedOptions[0].textContent.toLowerCase()} lighting` : 'turn off scene lighting');
      });
      listen('btn-light-add', 'click', () => addLightAt());
      listen('btn-light-fires', 'click', lightTheFires);
      listen('btn-light-duplicate', 'click', () => {
        const item = currentLight(); if (!item || lighting().lights.length >= lightingTools.maxLights) return;
        const id = crypto.randomUUID();
        editLighting(spec => {
          const source = spec.lights.find(value => value.id === item.id);
          spec.lights.push({...source, id, name: `${source.name} copy`, x: clamp(source.x + 3, 0, 100), y: clamp(source.y + 3, 0, 100)});
          activeLight = id;
        }, 'duplicate light source');
      });
      listen('btn-light-remove', 'click', () => {
        const item = currentLight(); if (!item) return;
        editLighting(spec => { spec.lights = spec.lights.filter(value => value.id !== item.id); activeLight = spec.lights[0]?.id || ''; }, 'remove light source');
      });
      listen('btn-light-apply', 'click', () => {
        const item = currentLight(); if (!item) return;
        editLighting(spec => {
          const target = spec.lights.find(value => value.id === item.id);
          for (const key of ['name', 'color', 'x', 'y', 'radius', 'intensity', 'softness']) {
            const control = node(`render-light-${key}`);
            target[key] = control.type === 'number' ? Number(control.value) : control.value;
          }
        }, 'edit light source');
      });
    }

    function renderArt() {
      const list = node('render-art-list'), search = node('render-art-search').value.toLowerCase();
      const used = usedArt();
      const pack = node('render-art-pack-filter'), selectedPack = pack?.value || '';
      // A thousand artworks are listed twice (library and texture); both
      // lists are made again only when what they show has changed.
      const listKey = JSON.stringify([assets().map(artTools.fingerprint), search, selectedPack,
        node('render-art-usage')?.value || 'all', [...used].sort(), artId, node('render-object-texture').value]);
      if (listKey !== artListKey) {
        artListKey = listKey;
        if (pack) {
          pack.replaceChildren();
          for (const name of ['', ...new Set(assets().map(asset => asset.pack).filter(Boolean))]) {
            const option = doc.createElement('option'); option.value = name; option.textContent = name || uiText('All packs'); pack.append(option);
          }
          pack.value = [...pack.options].some(option => option.value === selectedPack) ? selectedPack : '';
        }
        const usage = node('render-art-usage')?.value || 'all';
        list.replaceChildren();
        for (const art of assets().filter(a => `${a.name} ${a.pack} ${a.tags}`.toLowerCase().includes(search)
          && (!pack?.value || a.pack === pack.value) && (usage === 'all' || used.has(a.id) === (usage === 'used')))) {
          const option = doc.createElement('option');
          option.value = art.id;
          option.textContent = (art.pack ? `${art.pack} / ${art.name}` : art.name) + (used.has(art.id) ? ' · ' + uiText('used') : '');
          list.append(option);
        }
        if (![...list.options].some(o => o.value === artId)) artId = list.options[0]?.value || '';
        list.value = artId;
        const texture = node('render-object-texture'), previous = texture.value;
        texture.replaceChildren();
        for (const art of [{id: '', name: 'None'}, ...assets()]) {
          const option = doc.createElement('option');
          option.value = art.id;
          option.textContent = art.name;
          texture.append(option);
        }
        texture.value = previous;
      }
      const art = assets().find(a => a.id === artId);
      const preview = node('render-art-preview');
      preview.hidden = !art;
      if (art) { if (preview.getAttribute('src') !== art.data) preview.src = art.data; }
      else preview.removeAttribute('src');
      for (const key of ['name', 'pack', 'tags']) {
        node(`render-art-${key}`).value = art?.[key] || '';
        node(`render-art-${key}`).disabled = !art;
      }
      for (const id of ['btn-art-update', 'btn-art-place', 'btn-art-delete']) node(id).disabled = !art;
      if (node('render-art-capacity')) node('render-art-capacity').textContent = uiText('{count} / {max} assets · {size} / 8 MiB · {shown} shown', {count: assets().length, max: artTools.LIMITS.assets, size: decimalText((artTools.bytes(assets()) / 1048576).toFixed(2)), shown: list.options.length});
      artworkLibrary?.sync();
      if (node('btn-art-prune')) node('btn-art-prune').disabled = !assets().some(asset => !used.has(asset.id));
    }

    function canTextureArtwork() {
      return !!selection.size && chosen().every(item => visible(item) && !locked(item)
        && item.kind !== 'art' && !['line','arrow','path'].includes(item.kind) && item.fill !== 'none' && item.blend !== 'erase');
    }

    function useLibraryArtwork(asset, action) {
      if (action === 'texture' && !canTextureArtwork()) throw Error(uiText('Select visible, unlocked, filled shapes first.'));
      if (action === 'stamp' && objects().length >= MAX_OBJECTS) throw Error(uiText('A composition can contain up to {count} objects.', {count: MAX_OBJECTS}));
      const previous = assets().find(value => value.data === asset.data);
      const incoming = previous || {...asset, id: crypto.randomUUID()};
      const next = previous ? assets() : [...assets(), incoming];
      artTools.validate(next);
      if (action === 'scatter') {
        if (!previous && !change(() => { studio.appearance.assets = next; artId = incoming.id; }, 'add artwork to scatter'))
          throw Error(uiText('Artwork was not added. Check the map limits.'));
        renderArt(); paintingPanel?.scatterArtwork(incoming.id);
        return `${previous ? 'This image is already in this map.' : 'Added the artwork to this map.'} Paint on the canvas to scatter it; Painting shows its size, spacing and scatter.`;
      }
      if (action === 'add' && previous) {
        artId = previous.id; node('render-art-search').value = ''; node('render-art-pack-filter').value = ''; node('render-art-usage').value = 'all'; renderArt();
        return 'This image is already in this map. Its existing name, pack and tags were kept.';
      }
      const applied = change(() => {
        studio.appearance.assets = next; artId = incoming.id;
        if (action === 'stamp') selectNewObject(newObject('art', {asset: incoming.id, name: incoming.name, size: 8}));
        if (action === 'texture') chosen().forEach(item => { item.texture = incoming.id; });
      });
      if (!applied) throw Error(uiText('Artwork was not added. Check the map limits and choose a visible, unlocked drawing layer.'));
      node('render-art-search').value = ''; node('render-art-pack-filter').value = ''; node('render-art-usage').value = 'all'; artId = incoming.id; renderArt();
      return `${action === 'stamp' ? 'Placed saved artwork at center.' : action === 'texture' ? 'Textured selected shapes.' : 'Added artwork to this map.'} ${previous ? 'Existing image and details reused. ' : ''}Undo restores the previous map.`;
    }

    /* The list's objects, top first: layer by layer, each layer in drawing
       order. What an object is searched by is remembered with the object. */
    function listOrder() {
      const items = objects(), layers = drawingLayers();
      if (listMemo?.items === items && listMemo.layers === layers && listMemo.length === items.length) return listMemo.order;
      // An edit replaces the list but seldom moves anything in it: the same
      // ids on the same layers keep the order, read afresh by position.
      const same = listMemo && listMemo.length === items.length
        && layers.length === listMemo.layers.length && layers.every((layer,i) => layer.id === listMemo.layers[i].id)
        && items.every((item, i) => item.id === listMemo.ids[i] && (item.layer ?? 'base') === listMemo.on[i]);
      let positions = listMemo?.positions;
      if (!same) {
        const rank = new Map(layers.map((layer, i) => [layer.id, i]));
        positions = items.map((item, index) => ({index, rank: rank.get(item.layer ?? 'base') ?? 0}))
          .sort((a, b) => a.rank - b.rank || a.index - b.index).map(row => row.index).reverse();
      }
      listMemo = {items, layers, length: items.length, positions, order: positions.map(i => items[i]),
        ids: items.map(item => item.id), on: items.map(item => item.layer ?? 'base')};
      return listMemo.order;
    }
    function filteredObjects() {
      const search = (node('render-object-search')?.value || '').trim().toLowerCase();
      const visibility = node('render-object-filter')?.value || 'all';
      if (!search && visibility === 'all') return listOrder();
      return listOrder().filter(item => {
        const layer = layerOf(item), shown = item.visible && layer?.visible !== false;
        let text = searchText.get(item);
        if (text === undefined) { text = `${item.name} ${item.kind} ${item.group} ${groupTools.names(item).join(" ")} `.toLowerCase(); searchText.set(item, text); }
        if (search && !(text + (layer?.name || '').toLowerCase()).includes(search)) return false;
        return visibility === 'all' || (visibility === 'hidden' ? !shown : visibility === 'locked' ? locked(item) : shown);
      });
    }

    function revealSelected() {
      let matches = filteredObjects();
      if (selected && !matches.some(item => item.id === selected)) {
        if (node('render-object-search')) node('render-object-search').value = '';
        if (node('render-object-filter')) node('render-object-filter').value = 'all';
        matches = filteredObjects();
      }
      listPage = Math.floor(Math.max(0, matches.findIndex(item => item.id === selected)) / pageSize(matches.length));
      renderObjectList();
    }

    const optionState = new WeakMap();
    function renderObjectList() {
      syncGroups();
      const list = node('render-object-list'), matches = filteredObjects();
      const span = pageSize(matches.length);
      listPage = clamp(listPage, 0, Math.max(0, Math.ceil(matches.length / span) - 1));
      const start = listPage * span;
      // The page's options are reused and only changed where their text is:
      // selecting an object ticks one line instead of rebuilding two hundred.
      const page = matches.slice(start, start + span);
      while (list.options.length > page.length) list.lastChild.remove();
      const context = JSON.stringify([doc.documentElement?.lang, drawingLayers(), groupFlags()]);
      const options = Array.from(list.options);
      page.forEach((item, index) => {
        const option = options[index] || list.appendChild(doc.createElement('option'));
        const state = optionState.get(option), tick = selection.has(item.id);
        if (state?.item === item && state.tick === tick && state.context === context) return;
        optionState.set(option, {item, tick, context});
        if (option.value !== item.id) option.value = item.id;
        const groupNames = item.group ? groupTools.names(item).filter(Boolean).join(' / ') || uiText('group') : '';
        const depth = item.group ? groupTools.path(item).length : 0;
        const grouped = !item.group ? '' : depth > 1
          ? ` [${uiText('{names} · {count} levels', { names: groupNames, count: depth })}]` : ` [${groupNames}]`;
        const flags = `${locked(item) ? ` ${uiText('(locked)')}` : ''}${item.visible && layerOf(item)?.visible !== false ? '' : ` ${uiText('(hidden)')}`}`;
        const text = `${selection.has(item.id) ? '✓ ' : ''}${item.name}${grouped} [${layerOf(item)?.name || uiText('Base')}]${flags}`;
        if (option.textContent !== text) option.textContent = text;
      });
      if (list.value !== selected) list.value = selected;
      const range = matches.length
        ? uiText('{first}–{last} of {count} matches · top object first', {first: start + 1, last: Math.min(start + span, matches.length), count: matches.length})
        : uiText('No matching objects');
      const pageLabel = node('render-object-page');
      if (pageLabel && pageLabel.textContent !== range) pageLabel.textContent = range;
      if (node('btn-object-prev')) node('btn-object-prev').disabled = listPage === 0;
      if (node('btn-object-next')) node('btn-object-next').disabled = start + span >= matches.length;
      const lightCount = geographic() ? 0 : (lighting().lights || []).length;
      const counter = node('render-object-count'), summary = lightCount
        ? uiText('{count} / {max} objects · {lights} lights · {selected} selected', {count: objects().length, max: MAX_OBJECTS, lights: lightCount, selected: selection.size})
        : uiText('{count} / {max} objects · {selected} selected', {count: objects().length, max: MAX_OBJECTS, selected: selection.size});
      // Scene Studio's inspector reads the number, not the words (scene-workspace.js).
      if (counter.textContent !== summary) counter.textContent = summary;
      if (counter.dataset.selected !== String(selection.size)) counter.dataset.selected = String(selection.size);
      if (node('btn-structure-export')) node('btn-structure-export').disabled = !selection.size;
      structureLibrary?.sync(); artworkLibrary?.sync(); clipPanel?.sync(); layerTree?.sync(); paintingPanel?.sync(); structureLinks?.sync(); syncArrangement();
    }

    function retainHistoryContext(context) {
      if (!studio.appearance) return;
      if (node('render-arrange-status')) node('render-arrange-status').textContent = '';
      if (context) {
        activeLayer = context.activeLayer;
        activeLight = context.activeLight || '';
        selected = context.selected;
        selection.clear();
        for (const id of context.selection || []) selection.add(id);
        groupScope = [...(context.groupScope || [])];
      }
      // A fixed pivot is a transient guide for the current selection. Undo and
      // Redo replace the appearance object, but should not discard that guide
      // when the same selection and canvas remain active.
      if (customPivot) pivotOwner = studio.appearance;
      const ids = new Set(objects().map(item => item.id));
      for (const id of [...selection]) if (!ids.has(id)) selection.delete(id);
      if (!ids.has(selected)) selected = [...selection].at(-1) || objects().at(-1)?.id || '';
      if (selected && !selection.size) selection.add(selected);
      if (!drawingLayers().some(layer => layer.id === activeLayer)) activeLayer = layerOf(current())?.id || 'base';
      groupOwner = studio.appearance;
      world = state.activeWorldId;
      signature = fingerprint();
    }

    /* `known` is a fingerprint just taken; `list` false leaves the object
       list to a caller about to reveal the selection in it. */
    function render(known = null, list = true) {
      if (!studio.catalog || !studio.appearance || !node('render-object-list')) return;
      const next = known || fingerprint();
      // Enabling the captions layer keeps the selected artwork and its active ring.
      // A gesture still checks the full layer list before it commits.
      if (world !== state.activeWorldId || !sameFingerprint(signature, next, false) || groupOwner !== studio.appearance) {
        stylePreview=null;
        if(node('render-style-status'))node('render-style-status').textContent='';
        groupOwner = studio.appearance;
        undo.length = redo.length = 0;
        selected = ''; groupScope = []; groupPage=0;groupFocus='';collapsedGroups.clear();groupMoveDrag=null;groupParentSource='';node('render-group-move-status').textContent='';node('render-group-parent-search').value='';node('render-group-parent').value='';node('render-group-search').value='';node('render-group-name-status').textContent=''; referenceLoad++; placingReference=false; referenceAlignment=null;
        if(node('render-reference-status'))node('render-reference-status').textContent='';
        selection.clear();
        node('render-art-snap-status').textContent='';node('render-object-art-snap').checked=false;
        if(node('render-object-reference-snap'))node('render-object-reference-snap').checked=false;referenceLines.clear();activeReference=0;
        transformDrag = null; transformStatus('');
        if(node('render-arrange-status'))node('render-arrange-status').textContent='';
        draft = []; drag = null; maskDrag = null; layerMaskDrag = null; lightDrag = null; boxSelect = null; listPage = 0;
        clearStructure(); activeLayer = layerOnFloor(shownFloor()); activeLight = '';
        node('render-art-status').textContent = '';
        if (node('render-object-search')) node('render-object-search').value = '';
        if (node('render-object-filter')) node('render-object-filter').value = 'all';
        if (world !== state.activeWorldId) {
          if (background) urls.revokeObjectURL(background);
          background = null; backgroundSettings = ''; loading += 1;
          node('render-object-bg-status').textContent = '';
        }
        world = state.activeWorldId;
      }
      signature = next;
      renderStampChoices();
      const ids = new Set(objects().map(item => item.id));
      // An object removed hands the selection to the last one; nothing
      // selected stays so. A scene or sheet opens with nothing selected,
      // not with its last-drawn wall, and a redraw no longer undoes Deselect.
      if (selected && !ids.has(selected)) selected = objects().at(-1)?.id || '';
      for (const id of selection) if (!ids.has(id)) selection.delete(id);
      if (selected && !selection.size) selection.add(selected);
      renderDrawingLayers();
      renderLightingControls();
      renderSceneSunControls();
      if (list) renderObjectList();
      renderArt();
      const scene = sceneTools.validate(studio.appearance.scene, studio.catalog.scene_defaults);
      renderFloorChoices();
      node('render-scene-columns').max = sceneTools.maxColumns(scene);
      for (const key of Object.keys(scene)) if (key !== 'canvas') node(`render-scene-${key}`).value = scene[key];
      // A named canvas shows in the list; any other ratio as Other proportions.
      const named = sceneTools.named.includes(scene.canvas);
      node('render-scene-canvas').value = named ? scene.canvas : 'custom';
      if (node('render-scene-ratio')) {
        if (!named) node('render-scene-ratio').value = scene.canvas;
        node('render-scene-ratio-label').hidden = named;
      }
      node('render-scene-status').textContent = studio.layers.includes('scene')
        ? uiText('{canvas} canvas · {columns} columns · {scale}. Author scale; no geographic coordinates.', {canvas: scene.canvas, columns: scene.columns, scale: sceneTools.scaleLabel(scene)})
        : uiText('Scene paper is not selected.');
      if (!history) {
        node('btn-object-undo').disabled = !undo.length;
        node('btn-object-redo').disabled = !redo.length;
      }
      if (node('btn-structure-export')) node('btn-structure-export').disabled = !selection.size;
      structureLibrary?.sync(); artworkLibrary?.sync(); syncArrangement();
      fields();
      syncReference();
      syncEditableTerrain();
      draw();
    }

    /* The stamp library: shelves (Favourites first, then battle-map
       furniture, dungeon dressing, outdoors, map symbols and plain shapes),
       narrowed by the search words. Favourites are kept on this device. */
    const STAMP_SHELVES = [['favourites', 'Favourites'], ['furniture', 'Furniture'], ['dungeon', 'Dungeon'],
      ['outdoors', 'Outdoors'], ['map', 'Map symbols'], ['shapes', 'Shapes and lines']];
    const shelfOf = (id, definition) => definition.group
      || (id === 'door' ? 'dungeon' : ['rectangle', 'ellipse', 'arrow', 'line'].includes(id) ? 'shapes' : 'map');
    function renderStampChoices() {
      const kind = node('render-object-kind'), previous = kind.value;
      const favourites = new Set(sceneEditorChoices().favourites || []);
      const words = (node('render-object-kind-search')?.value || '').trim().toLowerCase();
      const shelves = new Map(STAMP_SHELVES.map(([id]) => [id, []]));
      for (const [id, definition] of Object.entries(studio.catalog.object_symbols)) {
        if (['art', 'path', 'polygon'].includes(id)) continue;
        const label = say(definition.label), shelf = shelfOf(id, definition);
        const text = `${label} ${definition.label} ${id.replaceAll('_', ' ')} ${say(STAMP_SHELVES.find(row => row[0] === shelf)[1])}`.toLowerCase();
        if (words && !words.split(/\s+/).every(word => text.includes(word))) continue;
        shelves.get(favourites.has(id) ? 'favourites' : shelf).push([id, label]);
      }
      kind.replaceChildren();
      for (const [shelf, title] of STAMP_SHELVES) {
        const rows = shelves.get(shelf);
        if (!rows.length) continue;
        const group = doc.createElement('optgroup');
        group.label = say(title);
        for (const [id, label] of rows) {
          const option = doc.createElement('option');
          option.value = id;
          option.textContent = shelf === 'favourites' ? `★ ${label}` : label;
          group.append(option);
        }
        kind.append(group);
      }
      if (!kind.options.length) {
        const none = doc.createElement('option');
        none.value = ''; none.disabled = true; none.textContent = say('No stamp matches those words.');
        kind.append(none);
      }
      if (previous && [...kind.options].some(option => option.value === previous)) kind.value = previous;
      syncFavourite();
    }
    function syncFavourite() {
      const button = node('btn-object-kind-favourite');
      if (!button) return;
      const id = node('render-object-kind').value, on = !!id && (sceneEditorChoices().favourites || []).includes(id);
      button.disabled = !id;
      button.setAttribute('aria-pressed', String(on));
      button.querySelector('[aria-hidden]').textContent = on ? '★' : '☆';
    }
    function toggleFavourite() {
      const id = node('render-object-kind').value;
      if (!id) return;
      const favourites = new Set(sceneEditorChoices().favourites || []);
      if (favourites.has(id)) favourites.delete(id); else favourites.add(id);
      rememberSceneEditor({favourites: [...favourites].filter(kind => Object.hasOwn(studio.catalog.object_symbols, kind))});
      renderStampChoices();
    }
    /* A battle-map stamp's own first look (world/map_objects.py
       BATTLE_SYMBOLS): sized in grid cells and given its height in the
       scene's unit, so a table is a low obstacle and a bookshelf blocks
       sight on the tabletop. */
    const FEET_PER_UNIT = {ft: 1, m: 3.2808, squares: 5, mi: 5280, km: 3280.8};
    function stampLook(kind) {
      const look = studio.catalog.object_symbols[kind]?.look;
      if (!look || geographic()) return {};
      const spec = sceneSpec(), cell = 1000 / spec.columns;
      const out = {fill: look.fill, size: Math.round(clamp(look.cells * cell / 10, .25, 100) * 1e4) / 1e4};
      if (look.height_ft) out.height = Math.round(clamp(look.height_ft / (FEET_PER_UNIT[spec.unit] || 1), 0, 500) * 1e4) / 1e4;
      if (look.height_ft >= 3) out.shadow = .35;
      return out;
    }

    function add(x = 50, y = 50) {
      if (objects().length >= MAX_OBJECTS) {
        message(uiText('A composition can contain up to {count} objects.', {count: MAX_OBJECTS}));
        return;
      }
      const kind = node('render-object-kind').value;
      if (!kind) { message(say('No stamp matches those words.')); return; }
      const item = newObject(kind, {name: say(studio.catalog.object_symbols[kind].label), x, y, ...stampLook(kind)});
      change(() => selectNewObject(item), 'add artwork');
    }

    function select(id, extend = false) {
      if(drag)endDrag({pointerId:drag.id,stopPropagation(){}},true);
      cancelStylePreview();
      if (transformDrag) finishTransform(true);
      const item = objects().find(o => o.id === id);
      if (!item) return;
      if(!groupTools.inside(item,groupScope)){groupScope=[];extend=false;}
      if (!extend) selection.clear();
      const members = groupTools.members(objects(),item,groupScope);
      if (extend && selection.has(id)) members.forEach(o => selection.delete(o.id));
      else members.forEach(o => selection.add(o.id));
      activeVertex = 0; activeRing = 0;
      selected = selection.has(id) ? id : [...selection].at(-1) || '';
      renderDrawingLayers();
      revealSelected();
    }

    function deselect() {
      selection.clear();
      selected = '';
      activeVertex = 0; activeRing = 0;
      revealSelected();
      fields();
      draw();
    }

    /* Ask before throwing work away. Without a dialog to ask through (a
       headless test), the action simply runs. */
    function confirmThen(options, action) {
      Helpers.confirmThen(requestConfirmation, options, action);
    }

    function deleteSelection() {
      if (!current() || blocked()) return;
      change(() => {
        studio.appearance.objects = objects().filter(item => !selection.has(item.id));
        selection.clear();
      }, 'delete artwork');
    }

    // Large sheets: a translation preserves every cross-object constraint
    // except the wall openings that follow moving doors. Replace the moved
    // rows, so retained tiles and undo can share the untouched rows.
    const canTranslate = () => history && objects().length >= CULL_FROM && !drag && !transformDrag
      && !stylePreview && !referenceAlignment && !chosen().some(item => item.kind === 'door' || STAIR_KINDS.includes(item.kind));
    // Undo/redo can use this path only if the *entire* document and
    // editor context match apart from valid coordinates on selected rows.
    // Imports, reorders and structural edits go through the full reader.
    function restorePositions(value, context) {
      const same = historyTools()?.same, incoming = value?.appearance?.objects;
      if (!context || !same || !Array.isArray(incoming) || incoming.length !== objects().length
          || !canTranslate() || !same(context, editorContext({activeLayer, activeLight, selected, selection, groupScope}))) return false;
      const now = documentNow(), rows = now.appearance.objects;
      if (!same({...now, appearance:{...now.appearance, objects:incoming}}, value)) return false;
      const moved = objects().slice();
      for (let i=0; i<rows.length; ++i) {
        const row = incoming[i];
        if (rows[i] === row) continue;
        // Restored IndexedDB snapshots have values but no identity marker.
        if (!selection.has(rows[i].id)) {
          if (same(rows[i], row)) continue;
          return false;
        }
        if (!row || ![row.x,row.y].every(n => Number.isFinite(n) && n>=0 && n<=100)
            || !same({...rows[i], x:row.x, y:row.y}, row)) return false;
        moved[i] = {...moved[i], x:row.x, y:row.y};
      }
      studio.appearance.objects = moved;
      commit(false, true);
      return true;
    }
    function translateRows(move, label) {
      const before = {document: documentNow(), activeLayer, activeLight, selected, selection, groupScope};
      studio.appearance.objects = objects().map(item => selection.has(item.id) ? move(item) : item);
      remember(before, label);
      commit(true, true);
    }
    function nudge(dx, dy) {
      if (!selection.size || blocked()) return;
      // Keep bulk keyboard moves on the coalesced tile path. The active
      // stamp and every selection frame follow each individual keypress.
      // Lifting the whole group here would force a full-sheet raster on
      // the first repeat, while the pointer path needs it only on drag.
      const offset = (value, step) => Math.round(clamp(value + step, 0, 100) * 1e4) / 1e4;
      if (canTranslate()) {
        translateRows(o => ({...o, x:offset(o.x, dx), y:offset(o.y, dy)}), 'move selection');
        return;
      }
      change(() => {
        for (const item of chosen()) {
          item.x = offset(item.x, dx);
          item.y = offset(item.y, dy);
        }
      }, 'move selection', true, new Set(selection));
    }

    function cancelDrawing() {
      if (lightDrag) finishLightDrag(lightDrag.id, true);
      cancelMask();
      cancelLayerMask();
      draft = [];
      drawing = false;
      draw();
    }

    /* What a line or an area drawn on a scene is: its look sized in grid
       cells, its height in feet (a wall or a hedge blocks sight on the
       tabletop, a fence does not), and whether it is drawn smooth. */
    const LINE_KINDS = {
      wall: {name: 'Wall', stroke: '#3b3128', cells: .3, height_ft: 10, cap: 'square', join: 'miter'},
      road: {name: 'Road', stroke: '#b9a27c', cells: 2, cap: 'round', smooth: true, opacity: .92},
      track: {name: 'Track', stroke: '#a8916a', cells: 1, cap: 'round', smooth: true, opacity: .85},
      river: {name: 'River', stroke: '#6f9fb0', cells: 2.5, cap: 'round', smooth: true},
      stream: {name: 'Stream', stroke: '#7fb0bf', cells: .8, cap: 'round', smooth: true},
      fence: {name: 'Fence', stroke: '#7a5a3c', cells: .15, height_ft: 4, dash: 'dashed'},
      hedge: {name: 'Hedge', stroke: '#5f7a45', cells: .6, height_ft: 5, cap: 'round', smooth: true},
      cliff: {name: 'Cliff edge', stroke: '#3b3128', cells: .2, dash: 'dotted'},
    };
    const AREA_KINDS = {
      flagstones: {name: 'Stone floor', fill: '#c4baa6', texture: 'flagstones'},
      cobbles: {name: 'Cobbled ground', fill: '#9b948a', texture: 'cobbles'},
      planks: {name: 'Wooden floor', fill: '#b38d5f', texture: 'planks'},
      grass: {name: 'Grass', fill: '#8fa66a', smooth: true, texture: 'grass'},
      dirt: {name: 'Dirt', fill: '#a38663', smooth: true, texture: 'dirt'},
      sand: {name: 'Sand', fill: '#dcc89a', smooth: true, texture: 'sand'},
      mud: {name: 'Mud', fill: '#6f5a43', smooth: true},
      shallows: {name: 'Shallow water', fill: '#8cb7c2', opacity: .9, smooth: true, texture: 'water'},
      deep: {name: 'Deep water', fill: '#4f7f95', smooth: true, texture: 'deep_water'},
      lava: {name: 'Lava', fill: '#c4562e', stroke: '#6b2a17', smooth: true},
      rock: {name: 'Solid rock', fill: '#4a4540', height_ft: 20},
    };
    /* Give a drawn shape one of the procedural textures (scene-textures.js),
       tiled on the scene's grid. Answers the artwork to add to the scene, or
       null when the scene has it already. */
    function textureWith(item, kind) {
      const textures = globalThis.AtlasSceneTextures;
      if (!textures || !textures.KINDS[kind]) return null;
      const incoming = textures.asset(kind, say(textures.KINDS[kind].name), studio.appearance);
      item.texture = incoming.id;
      item.texture_tile = textures.tile(kind, sceneSpec().columns);
      return assets().some(asset => asset.id === incoming.id) ? null : incoming;
    }
    function drawnKind(item) {
      if (geographic()) return null;
      if (draftBrush) {
        const kind = !draftErase && node('render-brush-texture')?.value;
        if (!kind || !globalThis.AtlasSceneTextures?.KINDS[kind]) return null;
        item.name = say(globalThis.AtlasSceneTextures.KINDS[kind].name);
        return textureWith(item, kind);
      }
      const table = item.kind === 'polygon' ? AREA_KINDS : LINE_KINDS;
      return applyKind(item, table[node(item.kind === 'polygon' ? 'render-area-kind' : 'render-line-kind')?.value]);
    }
    /* A drawn line or area made one of LINE_KINDS or AREA_KINDS. Answers the
       texture artwork the scene still needs, as textureWith. */
    function applyKind(item, kind) {
      if (!kind) return null;
      const spec = sceneSpec(), cell = 1000 / spec.columns, unitFeet = {ft: 1, m: 3.2808, squares: 5, mi: 5280, km: 3280.8}[spec.unit] || 1;
      item.name = say(kind.name);
      if (kind.stroke || item.kind !== 'polygon') item.stroke = kind.stroke || kind.fill;
      if (kind.fill) { item.fill = kind.fill; item.stroke = kind.stroke || kind.fill; }
      if (kind.cells) item.width = Math.round(clamp(kind.cells * cell, .25, 40) * 100) / 100;
      for (const key of ['cap', 'join', 'dash', 'opacity']) if (kind[key] !== undefined) item[key] = kind[key];
      if (kind.height_ft) item.height = Math.round(clamp(kind.height_ft / unitFeet, 0, 500) * 1e4) / 1e4;
      if (kind.smooth && item.points.length > 2 && !item.handles?.length) item.handles = curves.smooth(item);
      return kind.texture ? textureWith(item, kind.texture) : null;
    }

    function finishDrawing() {
      if (draft.length < (draftBrush ? 1 : draftKind === 'polygon' ? 3 : 2)) {
        message(uiText('Add at least two points for a path or three for a polygon.'));
        return;
      }
      if (objects().length >= MAX_OBJECTS) {
        message(uiText('A composition can contain up to {count} objects.', {count: MAX_OBJECTS}));
        return;
      }
      const xs = draft.map(p => p.x * 10), ys = draft.map(p => p.y * yScale());
      const cx = (Math.min(...xs) + Math.max(...xs)) / 2, cy = (Math.min(...ys) + Math.max(...ys)) / 2;
      const scale = Math.max(1.25, (Math.max(...xs) - Math.min(...xs)) / 2, (Math.max(...ys) - Math.min(...ys)) / 2);
      const item = newObject(draftKind, {
        name: draftKind === 'polygon' ? 'Drawn polygon' : 'Drawn path',
        x: cx / 10, y: cy / yScale(), size: scale / 5,
        points: draft.map(p => [(p.x * 10 - cx) / scale, (p.y * yScale() - cy) / scale].map(clampUnit)),
        width: Number(node('render-object-brush-width').value),
        fill: draftKind === 'polygon' ? '#eee0bb' : 'none',
      });
      if (draftBrush) {
        item.name = draftErase ? 'Artwork eraser' : 'Brush stroke';
        item.stroke = node('render-brush-color').value;
        item.opacity = Number(node('render-brush-opacity').value);
        item.blur = Number(node('render-brush-blur').value);
        item.blend = draftErase ? 'erase' : 'normal';
        if (draft.length === 1) {
          // A click is a round dab.
          item.kind = 'ellipse';
          item.size = Math.max(.25, item.width / 10);
          item.fill = item.stroke;
          item.width = .25;
          item.points = [];
        }
      }
      try {
        if (draftCurve) item.handles = curves.smooth(item);
        const texture = drawnKind(item);
        const library = texture ? artTools.validate([...assets(), texture]) : assets();
        validate([item], studio.catalog, library);
        change(() => {
          if (texture) studio.appearance.assets = library;
          selectNewObject(item);
          draft = [];
        }, draftBrush ? (draftErase ? 'draw eraser stroke' : 'draw brush stroke') : 'draw artwork');
      } catch (error) {
        message(error.message);
      }
    }

    function styleSelectionKey(){return JSON.stringify([[...selection].sort(),groupScope,mode()]);}
    function styleStatus(text){node('render-style-status').textContent=text;}
    function styleGroups(){return Object.keys(styleTools.FIELDS).filter(key=>node('render-style-'+key).checked);}
    function syncStyle(){
      if(stylePreview&&(stylePreview.owner!==studio.appearance||stylePreview.key!==styleSelectionKey()||!transformable())){stylePreview=null;styleStatus(uiText('Style preview cancelled because the selection or map changed.'));}
      node('btn-style-copy').disabled=!current()||!!stylePreview;
      node('btn-style-clear').disabled=!copiedStyle;
      const ready=transformable()&&mode()==='select';
      node('btn-style-preview').disabled=!copiedStyle||!ready||!styleGroups().length;
      node('render-style-source').textContent=!copiedStyle?uiText('No style copied yet. Select a source object, then copy its style, or use a saved style below.')
        :copiedStyle.saved?uiText('Using saved style {name}. Renaming or removing it in the library does not change this copy.',{name:copiedStyle.name})
        :uiText('Copied from {name}. This snapshot stays unchanged if its source is edited.',{name:copiedStyle.name});
      styleLibrary?.sync();
      node('render-style-preview-controls').hidden=!stylePreview;
      if(stylePreview)node('render-style-preview-status').textContent=uiText('Preview only: {count} of {total} selected objects will change ({parts}). Apply or cancel.',{count:stylePreview.count,total:stylePreview.items.size,parts:stylePreview.groups.map(key=>uiText(styleTools.LABELS[key])).join(', ')});
      if(copiedStyle&&!ready&&!stylePreview)styleStatus(uiText('Choose complete visible, unlocked objects or groups in Select and move.'));
    }
    function cancelStylePreview(){if(!stylePreview)return;stylePreview=null;styleStatus(uiText('Style preview cancelled. No style changes saved.'));syncStyle();draw();}
    function showCopiedStyle(){
      const list=node('render-style-values');list.replaceChildren();
      if(!copiedStyle)return;
      for(const [key,fields]of Object.entries(styleTools.FIELDS)){const term=doc.createElement('dt'),detail=doc.createElement('dd');term.textContent=styleTools.LABELS[key];detail.textContent=fields.map(field=>field.replaceAll('_',' ')+': '+copiedStyle.values[field]).join(' · ');list.append(term,detail);}
    }
    function copyStyle(){
      const item=current();if(!item)return;
      copiedStyle=styleTools.capture(item);stylePreview=null;showCopiedStyle();
      styleStatus(uiText('Style copied from {name}. Select targets, choose properties and preview.',{name:item.name}));syncStyle();
    }
    // A saved style becomes the copied style; it reaches the map only through
    // the same preview and Apply, so it is one Undo like any other paste.
    function useSavedStyle(snapshot){
      cancelStylePreview();copiedStyle=snapshot;stylePreview=null;showCopiedStyle();
      styleStatus(uiText('Using saved style {name}. Select targets, choose properties and preview.',{name:snapshot.name}));syncStyle();draw();
    }
    function previewStyle(){
      if(!copiedStyle||!transformable()||mode()!=='select')return;
      finishTransform(true);cancelReferenceAlignment(false);placingReference=false;pickingPivot=false;stylePreview=null;cancelDrawing();
      try{
        const groups=styleGroups(),original=chosen(),proposed=styleTools.transfer(copiedStyle,original,groups);
        const replacements=new Map(proposed.map(item=>[item.id,item]));
        const validated=validate(objects().map(item=>replacements.get(item.id)||item),studio.catalog,assets());
        const items=new Map(validated.filter(item=>selection.has(item.id)).map(item=>[item.id,item]));
        const fields=groups.flatMap(key=>styleTools.FIELDS[key]);
        const count=original.filter(item=>fields.some(field=>item[field]!==items.get(item.id)[field])).length;
        if(!count){styleStatus(uiText('Selected objects already have these style values. Nothing changed.'));syncStyle();draw();return;}
        stylePreview={owner:studio.appearance,key:styleSelectionKey(),items,count,groups};
        styleStatus(uiText('Preview ready on the canvas. Apply to keep it.'));draw();canvas().focus({preventScroll:true});revealCanvas();
      }catch(error){styleStatus(error.message);syncStyle();draw();}
    }
    function applyStyle(){
      syncStyle();const preview=stylePreview;if(!preview)return;
      stylePreview=null;
      if(change(()=>{studio.appearance.objects=objects().map(item=>preview.items.get(item.id)||item);},'apply artwork style')){styleStatus(uiText('Style applied to {count} objects. Undo restores their previous appearance.',{count:preview.count}));}
    }
    function referenceStatus(text){node('render-reference-status').textContent=text;}
    /* The sheet's reference images, bottom first: `reference`, then
       `extra_references` drawn above it in order. The panel edits one of
       them at a time, the one chosen in the list. */
    function referenceList(){const a=studio.appearance;return a.reference?[a.reference,...(a.extra_references||[])]:[];}
    function currentReference(){const list=referenceList();if(activeReference>=list.length)activeReference=Math.max(0,list.length-1);return list[activeReference]||null;}
    function setReferences(list){studio.appearance.reference=list[0]||null;studio.appearance.extra_references=list.slice(1);}
    function setReferenceAt(index,spec){const list=referenceList();list[index]=spec;setReferences(list);}
    /* Replace the chosen reference (or add the first); null removes it. */
    function setCurrentReference(spec){
      const list=referenceList();
      if(!list.length){if(spec)setReferences([spec]);activeReference=0;return;}
      if(spec)list[activeReference]=spec;else{list.splice(activeReference,1);activeReference=Math.max(0,Math.min(activeReference,list.length-1));}
      setReferences(list);
    }
    /* A calibrated reference in another projection, across the date line or
       warped is drawn onto the whole-world sheet from its control points: a
       picture made once per image and calibration, off the drawing path. */
    const warpedPictures=new Map();
    function warpedHref(ref){
      const key=`${artTools.fingerprint(ref).at(-1)}|${ref.width}x${ref.height}|${JSON.stringify(ref.calibration)}`;
      let entry=warpedPictures.get(key);
      if(!entry){
        entry={url:null};warpedPictures.set(key,entry);
        if(warpedPictures.size>2*referenceTools.MAX_REFERENCES){const [oldest,old]=warpedPictures.entries().next().value;if(old.url)view.URL?.revokeObjectURL?.(old.url);warpedPictures.delete(oldest);}
        referenceTools.warpedPicture(ref,doc).then(url=>{entry.url=url;if(alive)draw();}).catch(()=>{entry.url='';referenceStatus(uiText('The calibrated reference could not be drawn.'));});
      }
      return entry.url?{href:entry.url,key}:null;
    }
    function referenceDrawing(ref,height){
      if(geographicSheet()&&referenceTools.warped(ref)){const picture=warpedHref(ref);return picture?{href:picture.href,x:0,y:0,width:1000,height,opacity:ref.opacity,preserveAspectRatio:'none',key:picture.key}:{};}
      return {href:ref.data,...referenceTools.bounds(ref,height),transform:referenceTools.transform(ref,height),opacity:ref.opacity,key:artTools.fingerprint(ref).at(-1)};
    }
    function cancelReferenceAlignment(announce=true){
      if(!referenceAlignment)return;
      referenceAlignment=null;syncReference();draw();
      if(announce)referenceStatus(uiText('Reference alignment cancelled. The saved transform is unchanged.'));
    }
    const geographicSheet=()=>studio.appearance.scene.space!=='local'&&!studio.layers.some(id=>['scene','scene_grid'].includes(id));
    /* The projection, method and central meridian chosen for a calibration. */
    function calibrationOptions(){
      const projection=node('render-reference-projection')?.value||'plate-carree',method=node('render-reference-method')?.value||'fit',text=(node('render-reference-meridian')?.value||'').trim();
      const central=text===''?null:Number(text);
      if(central!==null&&!(Number.isFinite(central)&&central>=-180&&central<=180))throw Error(uiText('Enter a central meridian from −180 to 180, or leave it blank to take it from the points.'));
      return {projection,method,central};
    }
    const maxControlPoints=()=>node('render-reference-method')?.value==='warp'?warpTools.MAX_WARP_POINTS:referenceTools.MAX_CONTROL_POINTS;
    function startReferenceAlignment(geographic=false){
      cancelStylePreview();
      const ref=currentReference();if(!ref)return;
      if(ref.locked){referenceStatus(uiText('Unlock this reference to move or calibrate it.'));return;}
      if(geographic&&!geographicSheet()){referenceStatus(uiText('Open a whole-world geographic sheet to calibrate this reference.'));return;}
      if(!ref.visible||ref.opacity===0){referenceStatus(uiText('Show the reference in the editor with opacity above zero before aligning it.'));return;}
      finishTransform(true);cancelDrawing();placingReference=false;pickingPivot=false;
      if(geographic){
        // Start from what the reference was calibrated as, if it says.
        const saved=ref.calibration?.version===2?ref.calibration:null;
        if(node('render-reference-projection'))node('render-reference-projection').value=saved?.projection||'plate-carree';
        if(node('render-reference-method'))node('render-reference-method').value=saved?.method||'fit';
        if(node('render-reference-meridian'))node('render-reference-meridian').value=saved?String(saved.central_lon):'';
      }
      referenceAlignment={geographic,original:ref,index:activeReference,points:[],preview:null,cursor:{x:500,y:canvasHeight()/2}};
      if(geographic&&backgroundSettings!==JSON.stringify(backdropOptions()))loadBackground();
      syncReference();referenceAlignmentStatus();draw();canvas().focus({preventScroll:true});revealCanvas();
    }
    /* A session picks landmarks 1 and 2 on the image, then their destinations.
       A geographic session may then add further landmark/destination pairs,
       up to twelve for a fit and forty for a warp; with three or more a fit
       reports each point's miss, and a warp checks each point against the
       warp the others make. */
    const isSourcePick=index=>index<2||(index>=4&&index%2===0);
    // How snapping guides line up, in words: "vertically and horizontally".
    function guideDirections(guides){
      return guides.map(g=>g.axis==='x'?uiText('vertically'):uiText('horizontally')).join(' '+uiText('and')+' ');
    }
    function alignmentStep(session){
      const n=session.points.length,destination=number=>session.geographic
        ?uiText('Choose the world destination (click the map or enter coordinates) for landmark {number}.',{number})
        :uiText('Choose the canvas destination for landmark {number}.',{number});
      if(n<2)return uiText('Choose landmark {number} on the reference image.',{number:n+1});
      if(n<4)return destination(n-1);
      if(n%2)return destination((n-5)/2+3);
      return session.adding?uiText('Choose landmark {number} on the reference image.',{number:n/2+1}):'';
    }
    function controlPairs(session){
      const p=session.points,pairs=p.length>=4?[[p[0],p[2]],[p[1],p[3]]]:[];
      for(let i=4;i+1<p.length;i+=2)pairs.push([p[i],p[i+1]]);
      return pairs;
    }
    function previewAlignment(session){
      session.preview=null;session.short=0;
      if(session.points.length<4||session.points.length%2)return '';
      try{
        if(!session.geographic){session.preview=referenceTools.align(session.original,canvasHeight(),session.points);return '';}
        const points=controlPairs(session).map(([source,dest])=>({u:source.uv.x,v:source.uv.y,lat:90-dest.y/500*180,lon:dest.x/1000*360-180}));
        const options=calibrationOptions();
        // A warp needs four points; until then the preview is the fit of those chosen.
        session.short=options.method==='warp'?Math.max(0,warpTools.MIN_WARP_POINTS-points.length):0;
        session.preview=referenceTools.calibrateWith(session.original,referenceTools.calibration(points,session.short?{...options,method:'fit'}:options,session.original));
        return '';
      }catch(e){return e.message;}
    }
    function planetRadiusKm(){
      const world=globalThis.state?.activeWorldData||{};
      return [world.planet_radius_km,world.manifest?.resolved_config?.radius_km,world.summary?.planet?.radius_km].map(Number).find(v=>Number.isFinite(v)&&v>0)||6371;
    }
    const kmText=km=>km==null?uiText('not checked'):km<10?`${decimalText(km.toFixed(1))} km`:`${deviceNumber(Math.round(km))} km`;
    // A projection's own name, as the catalogue says it (Plate Carrée is the same everywhere).
    const projectionName=c=>c.version===2?uiText(warpTools.NAMES[c.projection]):'Plate Carrée';
    function calibrationFrame(c){
      if(c.version!==2)return 'Plate Carrée';
      const meridian=uiText('central meridian {degrees}°',{degrees:Math.abs(c.central_lon)===180?'180':decimalText(String(c.central_lon))});
      return c.method==='warp'?uiText('{projection} warp ({meridian})',{projection:projectionName(c),meridian})
        :`${projectionName(c)} (${meridian})`;
    }
    function calibrationText(spec){
      const c=spec.calibration,points=c.points,coords=points.map((p,i)=>{
        const place=shapedPlace(p.lat,p.lon);
        return place?uiText('{number}: {place}',{number:i+1,place})
          :uiText('{number}: {lat}° latitude, {lon}° longitude',{number:i+1,lat:decimalText(unsignedZero(p.lat.toFixed(4))),lon:decimalText(unsignedZero(p.lon.toFixed(4)))});
      }).join('; ');
      if(points.length===2)return uiText('{frame} controls: {points}. Two points place the image exactly, so its fit elsewhere is not measured; add a third control point to measure it.',{frame:calibrationFrame(c),points:coords});
      const fit=referenceTools.residuals(spec,c,planetRadiusKm()),misses=fit.points.map((d,i)=>`${i+1}: ${kmText(d)}`).join(', '),worst=fit.points.indexOf(fit.max_km)+1;
      const values={frame:calibrationFrame(c),points:coords,count:points.length,misses,largest:kmText(fit.max_km),worst,rms:kmText(fit.rms_km)};
      if(c.method==='warp')return uiText('{frame} controls: {points}. Warped through all {count} points; each is checked against the warp the others make: {misses}. Largest miss {largest} (point {worst}); {rms} RMS.',values);
      return uiText('{frame} controls: {points}. Fitted to {count} points by least squares (uniform scale); they miss the fit by {misses} — {rms} RMS. Largest miss {largest} (point {worst}).',values);
    }
    function referenceAlignmentStatus(error=''){
      if(!referenceAlignment)return;
      const session=referenceAlignment,{points,preview,cursor}=session,step=alignmentStep(session),pairs=controlPairs(session).length;
      node('render-reference-geographic-inputs').hidden=!session.geographic||isSourcePick(points.length)||(points.length>=4&&!(points.length%2));
      if(!node('render-reference-geographic-inputs').hidden)syncGeographicFields();
      if(node('render-reference-calibration-options'))node('render-reference-calibration-options').hidden=!session.geographic;
      const drawn=preview&&referenceTools.warped(preview)?uiText('Preview drawn from the control points.'):preview?uiText('Preview: {rotation}° clockwise, width {width}% of sheet.',{rotation:decimalText(unsignedZero(preview.rotation.toFixed(2))),width:decimalText(preview.width_percent.toFixed(2))}):'';
      const short=' '+(session.short?(session.short===1?uiText('A warp bends the map through every point: add 1 more control point to warp it.'):uiText('A warp bends the map through every point: add {count} more control points to warp it.',{count:session.short})):uiText('Apply to keep this alignment.'));
      let described='';if(preview?.calibration){try{described=' '+calibrationText(preview);}catch(e){described=' '+e.message;}}
      node('render-reference-alignment-status').textContent=error||(preview&&!session.adding?`${drawn}${short}${described}`:step||uiText('Go back and choose different destination points.'));
      node('btn-reference-align-back').disabled=!points.length;
      node('btn-reference-align-apply').disabled=!preview||session.adding||!!session.short;
      const add=node('btn-reference-align-add');
      if(add){add.hidden=!session.geographic;add.disabled=!preview||session.adding||pairs>=maxControlPoints();}
      canvas().setAttribute('aria-description',uiText('Reference alignment. {step} Crosshair {x}% from left, {y}% from top.',{step:step||uiText('Preview ready.'),x:decimalText(unsignedZero((cursor.x/10).toFixed(1))),y:decimalText(unsignedZero((cursor.y/yScale()).toFixed(1)))}));
    }
    function addReferencePoint(){
      const session=referenceAlignment;if(!session?.geographic||!session.preview||controlPairs(session).length>=maxControlPoints())return;
      session.adding=true;draw();referenceAlignmentStatus();canvas().focus({preventScroll:true});
    }
    function chooseReferencePoint(point){
      const session=referenceAlignment;if(!session)return;
      const n=session.points.length;
      if(!(n<4||(session.geographic&&session.adding&&n<2*maxControlPoints())))return;
      if(point.x<0||point.x>1000||point.y<0||point.y>canvasHeight()){referenceAlignmentStatus(uiText('Choose a point inside the canvas.'));return;}
      if(isSourcePick(n)){
        // A landmark is read off the image as it is shown: the preview, once there is one.
        const shown=session.geographic&&session.preview||session.original,local=referenceTools.imagePoint(shown,canvasHeight(),point,session.geographic&&geographicSheet());
        if(!local||local.x<0||local.x>1||local.y<0||local.y>1){referenceAlignmentStatus(uiText('Choose a landmark inside the reference image.'));return;}
        point={...point,uv:local};
      }
      if(n===1&&Math.hypot(point.x-session.points[0].x,point.y-session.points[0].y)<2){referenceAlignmentStatus(uiText('Choose a different second landmark, at least 2 canvas units away.'));return;}
      session.points.push({...point});session.cursor={x:point.x,y:point.y};
      if(session.points.length>4&&!(session.points.length%2))session.adding=false;
      const error=previewAlignment(session);
      draw();referenceAlignmentStatus(error);
    }
    function setDestLabel(id,key){
      const input=node(id),label=input?.closest?.('label');
      if(!label)return;
      label.dataset.i18n=key;
      const textNode=[...label.childNodes].find(child=>child.nodeType===3);
      if(textNode)textNode.textContent=uiText(key)+' ';
    }
    function syncGeographicFields(){
      const disc=openDisc(),sheet=disc?null:flatSheet();
      const lat=node('render-reference-latitude'),lon=node('render-reference-longitude');
      const button=node('btn-reference-geographic-point');
      if(disc){
        setDestLabel('render-reference-latitude','Distance from the hub in km');
        setDestLabel('render-reference-longitude','Bearing (0–359°)');
        if(lat){lat.min='0';lat.max=String(Number(disc.rim_km)||90);}
        if(lon){lon.min='0';lon.max='359';}
        if(button){button.title=uiText('Use the entered distance from the hub and bearing as the destination for this image landmark.');button.dataset.i18nTitle='Use the entered distance from the hub and bearing as the destination for this image landmark.';}
      }else if(sheet){
        setDestLabel('render-reference-latitude','East (km)');
        setDestLabel('render-reference-longitude','North (km)');
        if(lat){lat.min=String(-sheet.width_km/2);lat.max=String(sheet.width_km/2);}
        if(lon){lon.min=String(-sheet.height_km/2);lon.max=String(sheet.height_km/2);}
        if(button){button.title=uiText('Use the entered kilometres east and north of the middle as the destination for this image landmark.');button.dataset.i18nTitle='Use the entered kilometres east and north of the middle as the destination for this image landmark.';}
      }else{
        setDestLabel('render-reference-latitude','Destination latitude');
        setDestLabel('render-reference-longitude','Destination longitude');
        if(lat){lat.min='-90';lat.max='90';}
        if(lon){lon.min='-180';lon.max='180';}
        if(button){button.title=uiText('Use the entered latitude and longitude as the destination for this image landmark.');}
      }
    }
    function geographicPoint(){
      const session=referenceAlignment,n=session?.points.length;
      if(!session?.geographic||isSourcePick(n)||(n>=4&&!(n%2)))return;
      const latText=node('render-reference-latitude').value,lonText=node('render-reference-longitude').value,first=Number(latText),second=Number(lonText);
      const disc=openDisc(),sheet=disc?null:flatSheet();
      let lat=first,lon=second;
      if(disc){
        if(!latText.trim()||!lonText.trim()||!Number.isFinite(first)||!Number.isFinite(second)||first<0||first>(Number(disc.rim_km)||0)+1e-6||second<0||second>359){referenceAlignmentStatus(uiText('Enter a distance from the hub and a bearing.'));return;}
        const point=discLatLon(first,second);if(!point){referenceAlignmentStatus(uiText('Enter a distance from the hub and a bearing.'));return;}
        lat=point.lat;lon=point.lon;
      }else if(sheet){
        if(!latText.trim()||!lonText.trim()||!Number.isFinite(first)||!Number.isFinite(second)||Math.abs(first)>sheet.width_km/2+1e-6||Math.abs(second)>sheet.height_km/2+1e-6){referenceAlignmentStatus(uiText('Enter kilometres east and north of the middle.'));return;}
        const point=sheetLatLon(first,second);if(!point){referenceAlignmentStatus(uiText('Enter kilometres east and north of the middle.'));return;}
        lat=point.lat;lon=point.lon;
      }else if(!latText.trim()||!lonText.trim()||!Number.isFinite(lat)||!Number.isFinite(lon)||lat< -90||lat>90||lon< -180||lon>180){referenceAlignmentStatus(uiText('Enter latitude from −90 to 90 and longitude from −180 to 180.'));return;}
      chooseReferencePoint({x:(lon+180)/360*1000,y:(90-lat)/180*500});
    }
    function backReferencePoint(){
      const session=referenceAlignment;if(!session)return;
      // Asked for another point but not chosen one yet: stop asking.
      if(session.adding&&!(session.points.length%2))session.adding=false;
      else{session.points.pop();session.adding=session.points.length>4&&session.points.length%2===1;}
      const error=previewAlignment(session);draw();referenceAlignmentStatus(error);canvas().focus({preventScroll:true});
    }
    /* A changed projection, method or meridian re-fits the points already chosen. */
    function recalibrate(){
      const session=referenceAlignment;if(!session?.geographic)return;
      const error=previewAlignment(session);draw();referenceAlignmentStatus(error);
    }
    function applyReferenceAlignment(){
      const session=referenceAlignment;if(!session?.preview||session.short)return;
      if(session.original!==currentReference()||session.index!==activeReference){cancelReferenceAlignment();referenceStatus(uiText('Reference changed. Start alignment again.'));return;}
      const preview=session.preview;referenceAlignment=null;
      if(JSON.stringify(preview)===JSON.stringify(currentReference())){syncReference();draw();referenceStatus(uiText('Reference alignment unchanged.'));return;}
      if(change(()=>{setCurrentReference(preview);},'align reference map'))referenceStatus(preview.calibration?uiText('Reference geographically calibrated. Control points are saved; Undo restores its prior placement and calibration.'):uiText('Reference aligned. Undo restores its previous position, rotation and scale.'));
    }
    /* The box a drag across empty paper draws, and what it selects: every
       visible, unlocked object on the shown floor whose pick target it
       meets, found through the spatial index, whole groups at a time. */
    /* The room tool (render-scenes.js rooms): a drag lays floor on the grid
       cells it covers and Alt-drag clears them; a click on a wall puts a
       door in it, or takes the door out. Each time the walls are drawn
       again around the floor of the active drawing layer. */
    const roomTools = sceneTools.rooms;
    /* The room uses as the Room is list names them. */
    const ROOM_USE_NAMES = {tavern: 'Tavern hall', bedroom: 'Bedroom', library: 'Library', storeroom: 'Storeroom', shrine: 'Shrine',
      guardroom: 'Guard room', kitchen: 'Kitchen', throne: 'Throne room', crypt: 'Crypt', forge: 'Forge', mine: 'Mine gallery'};
    const onActiveLayer = item => item.layer === activeLayer;
    function roomBox(value) {
      const cell = 1000 / sceneSpec().columns, height = canvasHeight();
      const left = Math.floor(Math.min(value.start.x, value.end.x) / cell) * cell;
      const top = Math.floor(Math.min(value.start.y, value.end.y) / cell) * cell;
      const right = Math.min(1000, Math.max(left + cell, Math.ceil(Math.max(value.start.x, value.end.x) / cell) * cell));
      const bottom = Math.min(height, Math.max(top + cell, Math.ceil(Math.max(value.start.y, value.end.y) / cell) * cell));
      return {left, top, right, bottom, cell};
    }
    function drawRoomBox(stage) {
      stage.querySelector('[data-room-box]')?.remove();
      if (!roomDrag) return;
      const box = roomBox(roomDrag), spec = sceneSpec();
      const across = Math.round((box.right - box.left) / box.cell), down = Math.round((box.bottom - box.top) / box.cell);
      const group = svg('g', {'data-room-box': '', 'pointer-events': 'none'}, stage);
      const look = {fill: roomDrag.erase ? '#b2443a33' : '#cbbfa899', stroke: roomDrag.erase ? '#b2443a' : '#2879cd', 'stroke-width': 2,
        'stroke-dasharray': '6 4', 'vector-effect': 'non-scaling-stroke'};
      // Shift draws a round room: the cells whose middles fall in the oval.
      if (roomDrag.round) svg('ellipse', {cx: (box.left + box.right) / 2, cy: (box.top + box.bottom) / 2,
        rx: (box.right - box.left) / 2, ry: (box.bottom - box.top) / 2, ...look}, group);
      else svg('rect', {x: box.left, y: box.top, width: box.right - box.left, height: box.bottom - box.top, ...look}, group);
      // How big the room is, in cells and in the scene's own distance.
      const label = spec.unit === 'squares' ? `${across} × ${down}`
        : `${across} × ${down} · ${across * spec.cell_size} × ${down * spec.cell_size} ${spec.unit}`;
      svg('text', {x: box.left + 4, y: Math.max(14, box.top - 6), 'font-size': 14, 'font-family': 'sans-serif', fill: '#1d2b3a',
        stroke: '#ffffff', 'stroke-width': 3, 'paint-order': 'stroke'}, group).textContent = label;
    }
    /* A door moved, turned, hidden or deleted by hand: the room tool's walls
       on its layer are drawn again, so the old opening closes and a door
       now standing across a wall opens it. The floors stay as they are.
       Answers whether any walls were drawn again. */
    function followDoors(previous) {
      if (geographic()) return false;
      const doorsBy = list => {
        const by = new Map();
        for (const item of list) {
          if (item.kind !== 'door') continue;
          const layer = item.layer ?? 'base';
          by.set(layer, (by.get(layer) || '') + JSON.stringify([item.id, item.x, item.y, item.size, item.aspect,
            item.angle, item.flip, item.visible]));
        }
        return by;
      };
      const was = doorsBy(previous), now = doorsBy(objects());
      const layers = [...new Set([...was.keys(), ...now.keys()])].filter(layer => was.get(layer) !== now.get(layer));
      let items = objects(), redrawn = false;
      for (const layer of layers) {
        const scope = item => (item.layer ?? 'base') === layer, mine = items.filter(scope);
        const floors = mine.filter(roomTools.isFloor);
        if (!floors.length) continue;
        const spec = sceneSpec(), height = canvasHeight(), prefix = crypto.randomUUID().slice(0, 8);
        const made = roomTools.roomObjects(roomTools.roomCells(mine, spec, height), spec, height,
          {...studio.catalog.object_defaults, layer}, mine.filter(item => item.kind === 'door'),
          index => `${prefix}-${index}`, roomTools.roomFills(mine), mine.find(item => item.id === 'ship-hull'));
        items = roomTools.replaceRooms(items, {floors, walls: made.walls}, scope);
        redrawn = true;
      }
      if (redrawn) studio.appearance.objects = items;
      return redrawn;
    }
    function rebuildRooms(cells, items, fills = null) {
      roomsRedrawn = true;
      const doors = items.filter(item => item.kind === 'door' && onActiveLayer(item));
      const prefix = crypto.randomUUID().slice(0, 8);
      const made = roomTools.roomObjects(cells, sceneSpec(), canvasHeight(), {...studio.catalog.object_defaults, layer: activeLayer},
        doors, index => `${prefix}-${index}`, fills || roomTools.roomFills(items.filter(onActiveLayer)),
        items.find(item => item.id === 'ship-hull' && onActiveLayer(item)));
      return roomTools.replaceRooms(items, made, onActiveLayer);
    }
    // The server returns a proposal only. A delayed response must never
    // replace a different scene, layer or more recent drawing.
    let planRequest = 0;
    async function floorPlan(action, options) {
      const ticket = ++planRequest, scene = state.activeWorldId, layer = activeLayer, prior = objects();
      const {columns, canvas} = sceneSpec();
      try {
        const response = await request('/api/scenes/floorplan', {
          method: 'POST', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({action, columns, canvas, ...options})
        });
        const data = await response.json();
        if (!alive || ticket !== planRequest || scene !== state.activeWorldId || layer !== activeLayer
          || prior !== objects() || columns !== sceneSpec().columns || canvas !== sceneSpec().canvas) return null;
        if (!response.ok) throw Error(say('Could not lay out the rooms. Try again.'));
        return data;
      } catch (error) {
        if (scene === state.activeWorldId && ticket === planRequest) message(error.message);
        return null;
      }
    }
    function plannedObject(item, prefix) {
      const ruin = /^Ruined chamber (\d+)$/.exec(item.name);
      const name = ruin ? say('Ruined chamber {number}', {number: ruin[1]}) : say(item.name);
      const value = newObject(item.kind, {...item, name});
      // Each layer gets independent ids. Preserve the prefixes the key and
      // room editor read, including the unnumbered gallery.
      if (roomTools.isFloor(value)) {
        value.id = value.id.replace(/^roomfloor-(?!hall_)/, 'roomfloor-' + prefix + '-');
        if (value.id.startsWith('roomfloor-hall_')) value.id += '-' + prefix;
      } else if (roomTools.isWall(value)) value.id = 'roomwall-' + prefix + '-' + item.id.slice(9);
      else value.id = crypto.randomUUID();
      return value;
    }
    let lastDungeon = null;
    async function generateDungeon(site = null) {
      const text = site?.brief || node('render-dungeon-brief')?.value || '';
      const seed = site?.seed ?? Math.floor(Math.random() * 2147483647);
      const plan = await floorPlan('dungeon', {text, seed});
      if (!plan) return false;
      if (!plan.rooms.length) { message(say('The grid is too small for a dungeon; give the scene more grid columns.')); return; }
      const again = lastDungeon && lastDungeon.after === objects();
      const start = again ? lastDungeon.before : objects();
      const kept = start.filter(item => !(onActiveLayer(item) && (roomTools.isFloor(item) || roomTools.isWall(item) || item.kind === 'door')));
      const needed = [];
      const applied = change(() => {
        const prefix = crypto.randomUUID().slice(0, 8);
        roomsRedrawn = true;
        const made = plan.objects.map(item => {
          const value = plannedObject(item, prefix);
          if (site?.floor && roomTools.isFloor(value)) value.fill = site.floor;
          if (item.id.startsWith('water-')) {
            const texture = applyKind(value, {...AREA_KINDS.shallows, smooth: false});
            value.width = .25;
            if (texture && !needed.some(asset => asset.id === texture.id)) needed.push(texture);
          }
          return value;
        });
        studio.appearance.objects = [...kept, ...made];
        if (needed.length) studio.appearance.assets = artTools.validate([...assets(), ...needed]);
        selection.clear();
        selected = '';
      }, 'generate dungeon');
      if (!applied) return;
      lastDungeon = {before: start, after: objects()};
      const uses = plan.rooms.map(room => say(ROOM_USE_NAMES[room.use] || 'Empty').toLowerCase());
      // What the sentence asked for and did not get is said, not dropped:
      // rooms there was no space for, and words the reading made nothing of.
      const unlaid = [...new Set(plan.unlaid)].map(use => say(ROOM_USE_NAMES[use] || 'Empty').toLowerCase());
      message([say('Laid {rooms} rooms: {uses}. Generate again for another plan; Undo takes it away.',
        {rooms: plan.rooms.length, uses: uses.join(', ')}),
      ...(unlaid.length ? [say('No room left for: {uses}.', {uses: unlaid.join(', ')})] : []),
      ...(plan.brief.unread.length ? [say('Not acted on: {words}.', {words: plan.brief.unread.join(', ')})] : [])].join(' '));
      return true;
    }
    // A stroke depends on the walls left by the preceding one. Capture the
    // user's tool choice now, but read the floor after that stroke commits.
    let roomQueue = Promise.resolve();
    function finishRoom(cancel) {
      const value = roomDrag;
      roomDrag = null;
      drawRoomBox(canvas());
      if (cancel || !value) { draw(); return; }
      const use = value.erase ? '' : node('render-room-use')?.value || '';
      const scene = state.activeWorldId, layer = activeLayer, {columns, canvas: sheet} = sceneSpec();
      roomQueue = roomQueue.then(() => {
        if (alive && scene === state.activeWorldId && layer === activeLayer
          && columns === sceneSpec().columns && sheet === sceneSpec().canvas) return commitRoom(value, use);
      }).catch(error => message(error.message));
    }
    async function commitRoom(value, use) {
      const spec = sceneSpec(), height = canvasHeight(), scale = (canvas().getBoundingClientRect().width || 1000) / 1000;
      const layerItems = objects().filter(onActiveLayer);
      const hull = layerItems.find(item => item.id === 'ship-hull');
      const cells = roomTools.roomCells(layerItems, spec, height);
      // A room laid from the keyboard is always a room, even one cell.
      const moved = value.keys || Math.max(Math.abs(value.end.x - value.start.x), Math.abs(value.end.y - value.start.y)) * scale >= 6;
      // A drag along a wall: a door in each side of a cell it passes,
      // as a click puts one in the side under it.
      const along = moved && !value.keys && !value.erase && !value.round
        && roomTools.edgesAlong(cells, spec, height, value.start, value.end, Boolean(hull));
      if (along) {
        const items = objects().filter(onActiveLayer);
        const open = along.filter(edge => !roomTools.doorAcross(items, edge, spec, height));
        if (!open.length) { message(say('Every side along that wall already has a door.')); draw(); return; }
        change(() => {
          const doors = open.map(edge => ({...roomTools.doorOn(edge, spec, height, cells, studio.catalog.object_defaults),
            id: crypto.randomUUID(), layer: activeLayer}));
          studio.appearance.objects = rebuildRooms(cells, [...objects(), ...doors]);
        }, 'add door');
        message(say(open.length === 1 ? 'Door added. Click it again with the room tool to take it out.'
          : '{count} doors added along the wall. Click one with the room tool to take it out.', {count: open.length}));
        return;
      }
      if (!moved) {
        // A click: a door in the wall under it, or the door taken out.
        const edge = roomTools.nearestEdge(cells, spec, height, value.end, Boolean(hull));
        if (!edge) { message(say('Drag across the grid to lay a room or corridor; Alt-drag clears floor; click a wall, or drag along it, to put doors in it.')); draw(); return; }
        const there = roomTools.doorAcross(objects().filter(onActiveLayer), edge, spec, height);
        change(() => {
          const items = there ? objects().filter(item => item.id !== there.id)
            : [...objects(), {...roomTools.doorOn(edge, spec, height, cells, studio.catalog.object_defaults), id: crypto.randomUUID(), layer: activeLayer}];
          studio.appearance.objects = rebuildRooms(cells, items);
        }, there ? 'remove door' : 'add door');
        message(say(there ? 'Door taken out; the wall is closed again.' : 'Door added. Click it again with the room tool to take it out.'));
        return;
      }
      let keys = roomTools.boxCells(spec, height, value.start, value.end);
      if (value.round) {
        const box = roomBox(value), cell = box.cell, cx = (box.left + box.right) / 2, cy = (box.top + box.bottom) / 2;
        const rx = (box.right - box.left) / 2, ry = (box.bottom - box.top) / 2;
        keys = keys.filter(key => {
          const [c, r] = key.split(',').map(Number);
          return ((c + .5) * cell - cx) ** 2 / rx ** 2 + ((r + .5) * cell - cy) ** 2 / ry ** 2 <= 1.05;
        });
      }
      if (hull) {
        const cell = 1000 / spec.columns;
        keys = keys.filter(key => {
          const [c, r] = key.split(',').map(Number);
          return roomTools.inside(hull, [(c+.5)*cell, (r+.5)*cell], height);
        });
        if (!keys.length) { draw(); return; }
      }
      let laid = cells;
      if (value.erase) for (const key of keys) laid.delete(key);
      else laid = roomTools.layRoom(cells, keys, crypto.randomUUID().replaceAll('-', '').slice(0, 6));
      const pieces = use ? await floorPlan('furnish', {use, cells: keys.map(key => key.split(',').map(Number)),
        seed: Math.floor(Math.random() * 2147483647)}) : {objects: []};
      if (!pieces) return;
      if (change(() => {
        studio.appearance.objects = rebuildRooms(laid, objects());
        for (const piece of pieces.objects) objects().push(plannedObject(piece));
        selection.clear();
        selected = '';
      }, value.erase ? 'clear room floor' : use ? 'draw furnished room' : 'draw room')) {
        message(say(value.erase ? 'Floor cleared; the walls follow the rooms that are left.' : 'Room laid. Draw over a room to join it; a room that only touches another gets a wall between them.'));
      }
    }
    function boxOf(value) {
      return {left: Math.min(value.start.x, value.end.x), right: Math.max(value.start.x, value.end.x),
        top: Math.min(value.start.y, value.end.y), bottom: Math.max(value.start.y, value.end.y)};
    }
    function drawSelectionBox(stage) {
      const drawnBox = stage.querySelector('[data-selection-box]');
      if (!boxSelect) { drawnBox?.remove(); return; }
      const box = boxOf(boxSelect), place = {x: box.left, y: box.top, width: box.right - box.left, height: box.bottom - box.top};
      // Following the pointer changes the box's attributes, not the sheet.
      if (drawnBox) { sheet.setAttributes(drawnBox, place); return; }
      svg('rect', {'data-selection-box': '', ...place,
        fill: '#2879cd14', stroke: '#2879cd', 'stroke-width': 1, 'stroke-dasharray': '4 3', 'vector-effect': 'non-scaling-stroke',
        'pointer-events': 'none'}, stage);
    }
    function objectsInBox(box) {
      const height = canvasHeight(), candidates = objects().filter(item => visible(item) && onShownFloor(layerOf(item)));
      const index = boxIndex.sync(candidates, height), near = index.search(box);
      return candidates.filter(item => near.has(item.id) && !locked(item) && spatialTools.meets(item, box, height));
    }
    function finishBoxSelect(cancel) {
      const value = boxSelect;
      boxSelect = null;
      const box = boxOf(value), scale = (canvas().getBoundingClientRect().width || 1000) / 1000;
      // A click on empty paper, or a slip of the hand, selects nothing.
      if (cancel || Math.max(box.right - box.left, box.bottom - box.top) * scale < 4) { draw(); return; }
      cancelStylePreview();
      const hits = objectsInBox(box);
      if (hits.some(item => !groupTools.inside(item, groupScope))) groupScope = [];
      const depth = groupScope.length, inScope = hits.filter(item => groupTools.inside(item, groupScope));
      const groups = new Set(inScope.map(item => groupTools.key(item, depth)).filter(Boolean));
      const ids = new Set(inScope.filter(item => !groupTools.key(item, depth)).map(item => item.id));
      if (groups.size) for (const item of objects()) if (groupTools.inside(item, groupScope) && groups.has(groupTools.key(item, depth))) ids.add(item.id);
      if (!value.extend) selection.clear();
      ids.forEach(id => selection.add(id));
      selected = hits.length ? hits.at(-1).id : [...selection].at(-1) || '';
      activeVertex = 0; activeRing = 0;
      renderDrawingLayers();
      revealSelected();
      fields();
      draw();
    }
    function drawReferenceAlignment(stage,pixelScale){
      if(!referenceAlignment){canvas().removeAttribute('aria-description');return;}
      const group=svg('g',{'data-reference-alignment-guide':'','pointer-events':'none'},stage);
      referenceAlignment.points.forEach((p,i)=>{const source=isSourcePick(i),colour=source?'#2680bc':'#c44722';svg('circle',{cx:p.x,cy:p.y,r:5/pixelScale,fill:'#fff',stroke:colour,'stroke-width':2/pixelScale},group);const label=svg('text',{x:p.x,y:clamp(p.y+(source?-12:20)/pixelScale,14/pixelScale,canvasHeight()-4/pixelScale),fill:colour,'text-anchor':'middle','font-size':12/pixelScale,'font-weight':'bold','paint-order':'stroke',stroke:'#fff','stroke-width':2/pixelScale},group);label.textContent=String(i<4?i%2+1:Math.floor((i-4)/2)+3);});
      drawResiduals(group,pixelScale);
      const p=referenceAlignment.cursor;svg('path',{d:`M ${p.x-8/pixelScale} ${p.y} H ${p.x+8/pixelScale} M ${p.x} ${p.y-8/pixelScale} V ${p.y+8/pixelScale}`,stroke:'#a32323','stroke-width':1.5/pixelScale},group);
      referenceAlignmentStatus();
    }
    /* Each control point's miss, drawn: a line from the destination the
       author chose to where the fit (or, for a warp, the other points) put
       that landmark, with a ring at the far end. */
    function drawResiduals(group,pixelScale){
      const session=referenceAlignment,preview=session.preview;
      if(!session.geographic||!preview?.calibration||session.adding||preview.calibration.points.length<3)return;
      let fit;try{fit=referenceTools.residuals(preview,preview.calibration,planetRadiusKm());}catch(_){return;}
      const height=canvasHeight(),pairs=controlPairs(session);
      fit.predicted?.forEach((guess,i)=>{
        const dest=pairs[i]?.[1];if(!guess||!dest||!(fit.points[i]>0))return;
        // The nearer copy of the predicted place, across the date line if need be.
        let x=(guess[1]+180)/360*1000;const y=(90-guess[0])/180*height;if(x-dest.x>500)x-=1000;else if(dest.x-x>500)x+=1000;
        svg('path',{d:`M ${dest.x} ${dest.y} L ${x} ${y}`,stroke:'#8a2be2','stroke-width':1.5/pixelScale,'stroke-dasharray':`${4/pixelScale} ${3/pixelScale}`,'data-reference-residual':i+1},group);
        svg('circle',{cx:x,cy:y,r:3.5/pixelScale,fill:'none',stroke:'#8a2be2','stroke-width':1.5/pixelScale},group);
      });
    }
    function lockedReference(){const ref=currentReference();if(ref?.locked){referenceStatus(uiText('This reference is locked. Unlock it in the list to move, replace or remove it.'));return true;}return false;}
    function rotateReference(amount){const ref=currentReference();if(!ref||lockedReference())return;change(()=>{setCurrentReference({...referenceTools.uncalibrated(ref),rotation:((ref.rotation||0)+amount+540)%360-180});},'rotate reference map');referenceStatus(uiText('Reference rotated. Undo restores its previous angle.'));}

    /* The reference maps' lines, found once per image when snapping to them
       is switched on (render-reference-snap.js); every shown reference is a
       candidate, the nearest line wins. */
    const referenceLines = new Map();
    function syncReferenceLines(){
      const list=referenceList(),box=node('render-object-reference-snap');
      if(box)box.disabled=!list.length;
      if(!list.length||!box?.checked||!view?.Image)return;
      const wanted=list.filter(ref=>ref.visible&&!referenceLines.has(ref.data));if(!wanted.length)return;
      const status=node('render-art-snap-status');if(status)status.textContent=uiText('Finding the lines of the reference map…');
      for(const ref of wanted){
        referenceLines.set(ref.data,null);
        referenceSnap.load(ref,doc).then(field=>{if(!referenceLines.has(ref.data))return;referenceLines.set(ref.data,field);if(status&&![...referenceLines.values()].includes(null))status.textContent=uiText('Reference lines ready. Drawing points, vertices and moved objects settle on them; hold Alt to place freely.');})
          .catch(()=>{if(referenceLines.get(ref.data)===null){referenceLines.delete(ref.data);if(status)status.textContent=uiText('The reference image could not be read for snapping.');}});
      }
    }
    /* A sheet point settled on the nearest reference line in reach, or null. */
    function referenceHit(at,event){
      if(event?.altKey||!node('render-object-reference-snap')?.checked)return null;
      const height=canvasHeight(),geographic=geographicSheet(),tolerance=6000/canvas().getBoundingClientRect().width;let best=null;
      for(const ref of referenceList()){
        const field=ref.visible&&referenceLines.get(ref.data);if(!field)continue;
        const hit=referenceSnap.snap(field,ref,height,at,tolerance,geographic);
        const distance=hit&&Math.hypot(hit.point.x-at.x,hit.point.y-at.y);
        if(hit&&(!best||distance<best.distance))best={hit,distance};
      }
      return best?.hit||null;
    }
    /* One line per reference, top first as they are drawn: choose one to
       edit it below, show or hide it, lock it in place. */
    function referenceSummary(ref){
      const c=ref.calibration,parts=[uiText('{percent}% opacity',{percent:Math.round(ref.opacity*100)})];
      const counted={projection:c?projectionName(c):'',count:c?.points.length};
      if(c)parts.push(c.version!==2?uiText('{projection}, {count} points',counted)
        :c.method==='warp'?uiText('{projection} warp, {count} points',counted):uiText('{projection} fit, {count} points',counted));
      if(!ref.visible)parts.push(uiText('hidden'));
      if(ref.export)parts.push(uiText('exported'));
      return parts.join(' · ');
    }
    function renderReferenceList(){
      const host=node('render-reference-list');if(!host)return;
      const list=referenceList(),busy=!!referenceAlignment;host.replaceChildren();host.hidden=!list.length;
      for(let index=list.length-1;index>=0;index--){
        const ref=list[index],row=doc.createElement('li');row.dataset.referenceRow=String(index);if(index===activeReference)row.className='is-selected';
        const choose=doc.createElement('button');choose.type='button';choose.className='btn btn-ghost btn-sm';choose.dataset.referenceChoose=String(index);choose.textContent=ref.name;choose.setAttribute('aria-pressed',String(index===activeReference));choose.disabled=busy;choose.title=uiText('Edit this reference below');
        const summary=doc.createElement('span');summary.className='side-note';summary.textContent=referenceSummary(ref);
        const flag=(key,text,label)=>{const wrap=doc.createElement('label'),box=doc.createElement('input');box.type='checkbox';box.dataset.referenceFlag=key;box.dataset.referenceIndex=String(index);box.checked=!!ref[key];box.disabled=busy;box.setAttribute('aria-label',`${label} ${ref.name}`);wrap.append(box,' '+text);return wrap;};
        row.append(choose,' ',summary,' ',flag('visible',uiText('Show'),uiText('Show')),' ',flag('locked',uiText('Lock'),uiText('Lock')));
        host.append(row);
      }
    }
    function chooseReference(index){
      if(referenceAlignment||index===activeReference||!referenceList()[index])return;
      activeReference=index;placingReference=false;syncReference();draw();
      referenceStatus(uiText('Editing reference {number} of {count}: {name}.',{number:index+1,count:referenceList().length,name:currentReference().name}));
    }
    function flagReference(index,key,on){
      const ref=referenceList()[index];if(!ref||referenceAlignment)return;
      const next={...ref};if(key==='locked'){if(on)next.locked=true;else delete next.locked;}else next[key]=on;
      if(change(()=>{setReferenceAt(index,next);},key==='locked'?(on?'lock reference map':'unlock reference map'):(on?'show reference map':'hide reference map')))
        referenceStatus(uiText(key==='locked'?(on?'{name} is locked in place.':'{name} can be moved again.'):(on?'{name} is shown.':'{name} is hidden in the editor.'),{name:ref.name}));
    }
    /* Up draws the chosen reference above the next one; down, beneath. */
    function moveReference(step){
      const list=referenceList(),to=activeReference+step;if(referenceAlignment||to<0||to>=list.length)return;
      [list[activeReference],list[to]]=[list[to],list[activeReference]];
      const name=list[to].name;
      if(change(()=>{setReferences(list);activeReference=to;},'reorder reference maps'))referenceStatus(to===list.length-1?uiText('{name} is now the top reference.',{name}):to===0?uiText('{name} is now the bottom reference.',{name}):uiText('{name} is now reference {number} of {count}.',{name,number:to+1,count:list.length}));
    }
    function syncReference(){
      syncReferenceLines();
      renderReferenceList();
      const list=referenceList(),ref=currentReference(),locked=!!ref?.locked,busy=!!referenceAlignment;
      for(const id of ['btn-reference-geographic','btn-reference-clear-geographic','render-reference-import','render-reference-rotation','btn-reference-left','btn-reference-right','btn-reference-align','render-reference-x','render-reference-y','render-reference-width','render-reference-opacity','render-reference-visible','render-reference-export','btn-reference-apply','btn-reference-fit','btn-reference-place','btn-reference-remove'])node(id).disabled=busy||(!ref&&id!=='render-reference-import');
      // A locked reference keeps its place, image and calibration; how it shows can still change.
      if(locked)for(const id of ['btn-reference-clear-geographic','render-reference-import','render-reference-rotation','btn-reference-left','btn-reference-right','btn-reference-align','render-reference-x','render-reference-y','render-reference-width','btn-reference-fit','btn-reference-place','btn-reference-remove'])node(id).disabled=true;
      if(node('render-reference-add'))node('render-reference-add').disabled=busy||!list.length||list.length>=referenceTools.MAX_REFERENCES;
      if(node('btn-reference-up'))node('btn-reference-up').disabled=busy||activeReference>=list.length-1;
      if(node('btn-reference-down'))node('btn-reference-down').disabled=busy||activeReference<=0;
      node('render-reference-alignment').hidden=!referenceAlignment;
      node('btn-reference-geographic').disabled=busy||!ref||locked||!geographicSheet();
      node('btn-reference-clear-geographic').disabled=busy||locked||!ref?.calibration;
      node('render-reference-geographic-info').textContent=ref?.calibration?savedCalibrationText(ref):geographicSheet()?uiText('No geographic control points saved.'):uiText('Geographic calibration is available on whole-world geographic sheets. Use canvas landmark alignment for local scenes.');
      node('render-reference-info').textContent=ref?(list.length>1?uiText('Reference {number} of {count}:',{number:activeReference+1,count:list.length})+' ':'')+uiText('{name} · {width} × {height} pixels retained. Normalised to PNG without resizing. Labels, layers and terrain remain image pixels; geographic control points are authored separately.',{name:ref.name,width:ref.width,height:ref.height})+(ref.metadata?' '+referenceTools.describeMetadata(ref.metadata):''):uiText('No reference map. Import a still PNG or JPEG without reducing its pixel dimensions.');
      if(!ref){placingReference=false;referenceAlignment=null;return;}
      for(const [id,key]of [['x','x'],['y','y'],['width','width_percent'],['rotation','rotation'],['opacity','opacity']])node('render-reference-'+id).value=ref[key]??0;
      node('render-reference-visible').checked=ref.visible;node('render-reference-export').checked=ref.export;
    }
    function savedCalibrationText(ref){
      const c=ref.calibration,n=c.points.length;
      const points=c.points.map((p,i)=>`${i+1}: ${decimalText(unsignedZero(p.lat.toFixed(4)))}°, ${decimalText(unsignedZero(p.lon.toFixed(4)))}°`).join('; ');
      let text=uiText('Saved {frame} calibration: {points}.',{frame:calibrationFrame(c),points});
      if(n>2){try{const fit=referenceTools.residuals(ref,c,planetRadiusKm()),values={count:n,rms:kmText(fit.rms_km),largest:kmText(fit.max_km)};text+=' '+(c.method==='warp'?uiText('Warped through {count} points; checked against each other, {rms} RMS, largest miss {largest}.',values):uiText('Fitted to {count} points; {rms} RMS, largest miss {largest}.',values));}catch(_){}}
      return text+(geographicSheet()?'':` ${uiText('Geographic calibration is inactive on this local sheet.')}`);
    }
    /* Import a reference image: `add` puts it above the others, otherwise it
       replaces the chosen one (or becomes the first). */
    async function importReference(event,add=false){
      const file=event.target.files?.[0];if(!file)return;
      const ticket=++referenceLoad,owner=studio.appearance,height=canvasHeight(),before=add?referenceList().length:currentReference();
      referenceStatus(uiText('Reading reference image…'));
      try{
        const spec=await referenceTools.importImage(file,doc,height);
        if(!alive||ticket!==referenceLoad||owner!==studio.appearance)return;
        if((add?referenceList().length:currentReference())!==before||height!==canvasHeight()){referenceStatus(uiText('Reference or canvas changed while reading. Import the image again to replace it.'));return;}
        if(add){if(before>=referenceTools.MAX_REFERENCES){referenceStatus(uiText('A sheet holds at most {count} reference images.',{count:referenceTools.MAX_REFERENCES}));return;}
          if(change(()=>{setReferences([...referenceList(),spec]);activeReference=referenceList().length-1;},'add reference map'))referenceStatus(uiText('Reference added above the others at full pixel dimensions ({number} of {count}). Undo removes it.',{number:referenceList().length,count:referenceTools.MAX_REFERENCES}));}
        else if(change(()=>{setCurrentReference(spec);},'import reference map'))referenceStatus(uiText('Reference imported at full pixel dimensions. Undo restores the previous reference.'));
      }catch(error){if(alive&&ticket===referenceLoad&&owner===studio.appearance)referenceStatus(error.message);}
      finally{event.target.value='';}
    }
    function applyReference(){
      const ref=currentReference();if(!ref)return;
      try{
        const spec={...ref};
        for(const [id,key]of [['x','x'],['y','y'],['width','width_percent'],['rotation','rotation'],['opacity','opacity']]){const value=node('render-reference-'+id).value;if(!value.trim())throw Error(uiText('Complete the reference position, width, rotation and opacity.'));spec[key]=Number(value);}
        spec.visible=node('render-reference-visible').checked;spec.export=node('render-reference-export').checked;
        if(['x','y','width_percent','rotation'].some(k=>spec[k]!==ref[k])){if(ref.locked)throw Error(uiText('This reference is locked. Unlock it in the list to move it.'));delete spec.calibration;}
        referenceTools.validate(spec);
        if(JSON.stringify(spec)===JSON.stringify(ref)){referenceStatus(uiText('Reference unchanged.'));return;}
        if(change(()=>{setCurrentReference(spec);},'edit reference map'))referenceStatus(uiText('Reference updated. Undo restores its previous settings.'));
      }catch(error){referenceStatus(error.message);}
    }

    async function loadBackground() {
      if (!state.activeWorldId || !studio.appearance) return;
      const id = ++loading, worldId = state.activeWorldId, options = backdropOptions();
      const status = node('render-object-bg-status');
      if (!options.layers.length) {
        if (background) urls.revokeObjectURL(background);
        background = null;
        draw();
        status.textContent = uiText('No underlying layers selected; the editing surface is blank.');
        return;
      }
      status.textContent = uiText('Drawing map background…');
      try {
        const response = await request(`/api/worlds/${encodeURIComponent(worldId)}/render-studio/preview`,
          {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(options)});
        if (!response.ok) {
          const error = await response.json();
          throw new Error(error.error || uiText('Background could not be drawn.'));
        }
        const blob = await response.blob();
        if (!alive || id !== loading || worldId !== state.activeWorldId) return;
        if (background) urls.revokeObjectURL(background);
        background = urls.createObjectURL(blob);
        backgroundSettings = JSON.stringify(options);
        status.textContent = uiText('Background loaded. Place or drag objects on the canvas.');
        draw();
      } catch (error) {
        if (alive && id === loading && worldId === state.activeWorldId) status.textContent = error.message;
      }
    }

    function terrainStatus(text) {
      const status = node('render-editable-terrain-status');
      if (status) status.textContent = text;
    }

    // The world revision as a vector's origin records it
    // (world/editable_terrain.py revision_token).
    function revisionToken() {
      const revision = String(state.activeWorldData?.active_revision || 'legacy');
      return revision.replace(/[^A-Za-z0-9_.-]/g, '-').slice(0, 40) || 'legacy';
    }

    // Vectors made from terrain before the world was last rebuilt, on layers a
    // refresh may change (a hidden or locked layer is the author's to keep).
    function staleTerrainVectors() {
      const current = revisionToken();
      const layers = new Map(drawingLayers().map(layer => [layer.id, layer]));
      return objects().filter(item => {
        const layer = layers.get(item.layer || 'base');
        return item.origin && item.origin.split('/')[0] !== current
          && (!layer || (layer.visible && !layer.locked));
      });
    }

    function syncEditableTerrain() {
      const panel = node('render-editable-terrain-panel');
      const button = node('btn-render-editable-terrain');
      if (!panel || !button) return;
      const available = geographic() && Boolean(state.activeWorldId);
      panel.hidden = !available;
      button.disabled = !available || terrainBusy || objects().length >= MAX_OBJECTS;
      const refresh = node('btn-render-editable-terrain-refresh');
      const stale = available ? staleTerrainVectors().length : 0;
      if (refresh) {
        refresh.hidden = !stale;
        refresh.disabled = terrainBusy;
      }
      if (terrainOwner !== state.activeWorldId) {
        terrainOwner = state.activeWorldId;
        terrainTracked = null;
        terrainNotice = 0;
        terrainStatus(objects().length >= MAX_OBJECTS
          ? uiText('This composition already uses all {count} editable objects. Remove some before converting terrain.', {count: MAX_OBJECTS})
          : uiText('New vectors go on their own drawing layer and the converted procedural layers turn off to prevent duplicate artwork. Undo restores everything in one step.'));
      } else if (!terrainBusy && terrainTracked) {
        const present = new Set(objects().map(item => item.id));
        const count = terrainTracked.ids.filter(id => present.has(id)).length;
        if (terrainTracked.present && count === 0) {
          terrainTracked.present = false;
          terrainStatus(uiText('Removed {count} editable terrain vectors. Undo restored the previous map layers; Redo brings the conversion back.', {count: terrainTracked.count}));
        } else if (!terrainTracked.present && count > 0) {
          terrainTracked.present = true;
          terrainStatus(uiText('Restored {count} editable terrain vectors with Redo. They remain individually editable on their drawing layer.', {count}));
        }
      }
      if (stale && !terrainBusy && terrainNotice !== stale) {
        terrainNotice = stale;
        terrainStatus(stale === 1
          ? uiText('1 editable terrain vector was made before this world was rebuilt. Follow the rebuilt world to move the ones you have not changed onto the new ground; the ones you changed stay as they are.')
          : uiText('{count} editable terrain vectors were made before this world was rebuilt. Follow the rebuilt world to move the ones you have not changed onto the new ground; the ones you changed stay as they are.', {count: stale}));
      }
    }

    async function refreshEditableTerrain() {
      if (!geographic() || !state.activeWorldId || !studio.appearance || terrainBusy) return;
      const button = node('btn-render-editable-terrain-refresh');
      const worldId = state.activeWorldId;
      const requestId = ++terrainRequest;
      terrainBusy = true;
      if (button) button.disabled = true;
      terrainStatus(uiText('Reading the rebuilt terrain…'));
      try {
        const response = await request(
          `/api/worlds/${encodeURIComponent(worldId)}/render-studio/editable-terrain`,
          {method: 'POST', headers: {'Content-Type': 'application/json'},
           body: JSON.stringify({...settings(), refresh: true})});
        const result = await response.json();
        if (!response.ok) throw Error(result.error || uiText('Editable terrain could not be refreshed.'));
        if (!alive || requestId !== terrainRequest || worldId !== state.activeWorldId) return;
        if (!result || result.version !== 1 || !result.refresh || !Array.isArray(result.remove)
            || !Array.isArray(result.objects)) {
          throw Error(uiText('Editable terrain response was incomplete.'));
        }
        const gone = new Set(result.remove);
        const added = result.objects.map(item => ({...item}));
        const retag = result.retag && typeof result.retag === 'object' ? result.retag : {};
        if (!gone.size && !added.length && !Object.keys(retag).length) {
          terrainStatus(result.edited_kept
            ? uiText('Every stale vector has been changed by you, so all {count} stay as they are.', {count: result.edited_kept})
            : uiText('The editable terrain already follows this world.'));
          return;
        }
        const changed = change(() => {
          if (result.layer && !drawingLayers().some(layer => layer.id === result.layer.id)) {
            studio.appearance.object_layers.push({...result.layer});
          }
          studio.appearance.objects = studio.appearance.objects
            .filter(item => !gone.has(item.id))
            .map(item => (Object.hasOwn(retag, item.id) ? {...item, origin: retag[item.id]} : item));
          studio.appearance.objects.push(...added);
          selection.clear();
          selected = null;
        }, 'follow the rebuilt world');
        if (!changed) return;
        terrainNotice = 0;
        terrainStatus(uiText('{count} vectors you had not changed now follow the rebuilt ground ({made} made from it){details}. Undo puts the old ones back.', {count: gone.size, made: added.length,
          details: (result.edited_kept ? uiText('; {count} you changed stay as they are', {count: result.edited_kept}) : '') + (result.held ? uiText('; {count} on hidden or locked layers were left', {count: result.held}) : '')}));
      } catch (error) {
        if (alive && requestId === terrainRequest && worldId === state.activeWorldId) {
          terrainStatus(error.message);
        }
      } finally {
        if (requestId === terrainRequest) {
          terrainBusy = false;
          syncEditableTerrain();
        }
      }
    }

    async function generateEditableTerrain() {
      if (!geographic() || !state.activeWorldId || !studio.appearance) return;
      const button = node('btn-render-editable-terrain');
      const worldId = state.activeWorldId;
      const requestId = ++terrainRequest;
      terrainBusy = true;
      button.disabled = true;
      terrainStatus(uiText('Reading saved terrain and preparing editable vectors…'));
      try {
        const payload = {...settings(), mode: node('render-editable-terrain-mode').value,
          amount: node('render-editable-terrain-amount').value};
        const response = await request(
          `/api/worlds/${encodeURIComponent(worldId)}/render-studio/editable-terrain`,
          {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload)});
        const result = await response.json();
        if (!response.ok) throw Error(result.error || uiText('Editable terrain could not be prepared.'));
        if (!alive || requestId !== terrainRequest || worldId !== state.activeWorldId) return;
        if (!result || result.version !== 1 || !Array.isArray(result.objects)
            || !result.layer || !Array.isArray(result.disable_layers)) {
          throw Error(uiText('Editable terrain response was incomplete.'));
        }
        if (!result.objects.length) {
          const reason = result.already_present
            ? uiText('{count} matching terrain vectors are already present.', {count: result.already_present})
            : uiText('No eligible terrain symbols were found at this detail level.');
          terrainStatus(uiText('{reason} Nothing changed.', {reason}));
          return;
        }
        const added = result.objects.map(item => ({...item}));
        const changedTerrain = change(() => {
          if (!drawingLayers().some(layer => layer.id === result.layer.id)) {
            studio.appearance.object_layers.push({...result.layer});
          }
          studio.appearance.objects.push(...added);
          studio.layers = studio.layers.filter(id => !result.disable_layers.includes(id));
          if (!studio.layers.includes('objects')) studio.layers.push('objects');
          activeLayer = result.layer.id;
          selection.clear();
          selected = added.at(-1).id;
          selection.add(selected);
        }, 'make generated terrain editable');
        if (!changedTerrain) return;
        terrainTracked = {ids: added.map(item => item.id), count: added.length, present: true};
        const kinds = Object.entries(result.kind_counts || {})
          .map(([kind, count]) => `${count} ${studio.catalog.object_symbols[kind]?.label || kind}`)
          .join(', ');
        terrainStatus(result.omitted
          ? uiText('Created {count} editable vectors on “{layer}”{kinds}. {omitted} denser candidates remain procedural. Undo restores the procedural layers.', {count: added.length, layer: result.layer.name, kinds: kinds ? `: ${kinds}` : '', omitted: result.omitted})
          : uiText('Created {count} editable vectors on “{layer}”{kinds}. All eligible candidates are editable. Undo restores the procedural layers.', {count: added.length, layer: result.layer.name, kinds: kinds ? `: ${kinds}` : ''}));
      } catch (error) {
        if (alive && requestId === terrainRequest && worldId === state.activeWorldId) {
          terrainStatus(error.message);
        }
      } finally {
        if (requestId === terrainRequest) {
          terrainBusy = false;
          syncEditableTerrain();
        }
      }
    }

    function point(event) {
      const {x, y} = transformPoint(event);
      const step = snapStep();
      const snap = (v, s) => clamp(s ? Math.round(v / s) * s : v, 0, 100);
      const at = {x: snap(x / 10, step), y: snap(y / yScale(), step * 1000 / canvasHeight())};
      if (!gridSnapping() || event.altKey) return at;
      const grid = snapAt({x: at.x * 10, y: at.y * yScale()}, event);
      return {x: grid.x / 10, y: grid.y / yScale()};
    }
    function cancelMask() {
      if (!maskDrag) return;
      maskDrag = null;
      fields();
    }
    function cancelLayerMask() {
      if (!layerMaskDrag) return;
      layerMaskDrag = null;
      renderDrawingLayers();
    }
    function startMask(event, p, tool) {
      const item = current();
      if (!item || locked(item)) {
        message(uiText('Select an unlocked object before painting its mask.'));
        return;
      }
      const local = paintTools.local(item, p, canvasHeight());
      if (local.some(v => Math.abs(v) > 4)) {
        message(uiText('Paint closer to the selected object.'));
        return;
      }
      const width = Number(node('render-mask-width').value) / 50, softness = Number(node('render-mask-softness').value) / 100;
      try {
        if (!Number.isFinite(softness) || softness < 0 || softness > 1) throw Error(uiText('Use mask softness from 0 to 100%.'));
        const stroke = paintTools.validateMasks([{points: [local], width, feather: width / 2 * softness,
          opacity: node('render-mask-opacity').value, mode: tool === 'mask-erase' ? 'erase' : 'restore'}])[0];
        const before = snapshot();
        validate(objects().map(o => o === item ? {...o, masks: [...o.masks, stroke]} : o), studio.catalog, assets());
        maskDrag = {before, item, stroke, id: event.pointerId};
        canvas().setPointerCapture(event.pointerId);
        draw();
      } catch (error) {
        message(error.message);
      }
    }
    function moveMask(p, id) {
      if (maskDrag.id !== id) return;
      const {item, stroke} = maskDrag, local = paintTools.local(item, p, canvasHeight()), last = stroke.points.at(-1);
      if (local.some(v => Math.abs(v) > 4) || stroke.points.length >= 128 || Math.hypot(local[0] - last[0], local[1] - last[1]) < .02) return;
      stroke.points.push(local);
      scheduleDraw();
    }
    function finishMask(id, cancel) {
      if (maskDrag.id !== id) return;
      const {before, item, stroke} = maskDrag;
      maskDrag = null;
      try {
        if (cancel) {
          fields();
          draw();
          return;
        }
        item.masks.push(stroke);
        studio.appearance.objects = validate(objects(), studio.catalog, assets());
        remember(before, 'paint object mask');
        commit();
      } catch (error) {
        restore(before);
        signature = fingerprint();
        render();
        message(error.message);
      }
    }

    function startLayerMask(event, p, tool) {
      const layer = drawingLayers().find(value => value.id === activeLayer);
      if (!layer || !layer.visible || layer.locked) {
        message(uiText('Choose a visible, unlocked drawing layer before painting its mask.'));
        return;
      }
      const width = Number(node('render-layer-mask-width').value);
      const softness = Number(node('render-layer-mask-softness').value) / 100;
      try {
        if (!Number.isFinite(softness) || softness < 0 || softness > 1) throw Error(uiText('Use layer mask softness from 0 to 100%.'));
        const stroke = paintTools.validateLayerMasks([{points: [[p.x, p.y]], width, feather: softness,
          opacity: node('render-layer-mask-opacity').value, mode: tool === 'layer-mask-erase' ? 'erase' : 'restore'}])[0];
        const before = snapshot();
        validateLayers(drawingLayers().map(value => value === layer ? {...value, masks: [...value.masks, stroke]} : value), objects());
        layerMaskDrag = {before, layer, stroke, id: event.pointerId};
        canvas().setPointerCapture(event.pointerId);
        draw();
      } catch (error) {
        message(error.message);
      }
    }
    function moveLayerMask(p, id) {
      if (layerMaskDrag.id !== id) return;
      const {stroke} = layerMaskDrag, last = stroke.points.at(-1);
      if (stroke.points.length >= 128 || Math.hypot(p.x - last[0], p.y - last[1]) < .1) return;
      stroke.points.push([p.x, p.y]);
      scheduleDraw();
    }
    function finishLayerMask(id, cancel) {
      if (layerMaskDrag.id !== id) return;
      const {before, layer, stroke} = layerMaskDrag;
      layerMaskDrag = null;
      try {
        if (cancel) {
          renderDrawingLayers();
          draw();
          return;
        }
        layer.masks.push(stroke);
        studio.appearance.object_layers = validateLayers(drawingLayers(), objects());
        remember(before, 'paint drawing layer mask');
        commit();
      } catch (error) {
        restore(before);
        signature = fingerprint();
        render();
        message(error.message);
      }
    }

    function startLightDrag(event, item) {
      activeLight = item.id;
      lightDrag = {id: event.pointerId, before: snapshot(), item, moved: false};
      renderLightingControls();
      canvas().setPointerCapture(event.pointerId);
      draw();
    }

    function moveLight(p, id) {
      if (!lightDrag || lightDrag.id !== id) return;
      const x = Math.round(p.x * 10) / 10, y = Math.round(p.y * 10) / 10;
      if (lightDrag.item.x === x && lightDrag.item.y === y) return;
      lightDrag.item.x = x; lightDrag.item.y = y; lightDrag.moved = true;
      renderLightingControls(); scheduleDraw();
    }

    function finishLightDrag(id, cancel) {
      if (!lightDrag || lightDrag.id !== id) return;
      const pending = lightDrag; lightDrag = null;
      if (cancel) {
        restore(pending.before); signature = fingerprint(); render(); return;
      }
      try {
        studio.appearance.lighting = lightingTools.validate(lighting());
        if (pending.moved) { remember(pending.before, 'move light source'); commit(false); }
        else { renderLightingControls(); draw(); }
      } catch (error) {
        restore(pending.before); signature = fingerprint(); render(); message(error.message);
      }
    }

    // The desk owns its clipboard, so no OS clipboard permission is needed.
    // Keep a snapshot, not a reference to the live selection or the undo list.
    let clipboard = [], pasteCount = 0;
    function deskCommand(event) {
      const {command, args} = event.detail;
      if (command === 'layers') {
        event.detail.layers = drawingLayers().map(({id, name, visible}) => ({id, name, visible}));
        return;
      }
      if (!studio.appearance || drag || transformDrag || stylePreview || drawing || roomDrag || referenceAlignment) return;
      if (command === "select" || command === "editable") {
        const item = objects().find(row => row.id === args[0]);
        if (!item || !visible(item) || (command === "editable" && locked(item))) { event.preventDefault(); return; }
        if (command === "select" && !selection.has(item.id)) { select(item.id); render(); }
        return;
      }
      if (command === 'paste') {
        if (!clipboard.length) return;
        if (objects().length + clipboard.length > MAX_OBJECTS) {
          message(uiText('Copying this selection would exceed {count} objects.', {count: MAX_OBJECTS}));
          return;
        }
        if (clipboard.some(item => !visible(item) || locked(item))) {
          message(uiText('Select unlocked objects to transform.'));
          return;
        }
        const offset = 2 * ++pasteCount;
        change(() => {
          const copies = groupTools.remap(clone(clipboard), () => crypto.randomUUID(), 0);
          selection.clear();
          for (const item of copies) {
            item.id = crypto.randomUUID();
            item.x = Math.min(100, item.x + offset);
            item.y = Math.min(100, item.y + offset);
            objects().push(item);
            selection.add(item.id);
            selected = item.id;
          }
        }, 'duplicate artwork');
        return;
      }
      if (!transformable()) return;
      if (command === 'duplicate') copySelection();
      if (command === 'copy' || command === 'cut') {
        clipboard = clone(chosen());
        pasteCount = 0;
      }
      if (command === 'cut' || command === 'remove') deleteSelection();
      if (command === 'rotate') {
        const angle = node('render-selection-angle'), scale = node('render-selection-scale');
        const prior = [angle.value, scale.value];
        angle.value = args[0];
        scale.value = 1;
        try { transformSelection(); }
        finally { [angle.value, scale.value] = prior; }
      }
    }

    function onPointerDown(event) {
      event.preventDefault();
      event.stopPropagation();
      if (event.button !== 0 || !studio.appearance) return;
      canvas().focus?.({preventScroll:true});
      if(stylePreview){cancelStylePreview();return;}
      if (transformDrag || drag || maskDrag || layerMaskDrag || lightDrag) return;
      if(referenceAlignment){chooseReferencePoint(transformPoint(event));return;}
      if(placingReference){const at=transformPoint(event);placingReference=false;const ref=currentReference();if(ref&&!ref.locked)change(()=>{setCurrentReference({...referenceTools.uncalibrated(ref),x:clamp(at.x/10,0,100),y:clamp(at.y/yScale(),0,100)});});return;}
      if(pickingPivot){const at=transformPoint(event);setPivot({x:clamp(at.x/10,0,100),y:clamp(at.y/yScale(),0,100)});return;}
      if(event.target.closest('[data-transform-pivot]')){pickPivot();return;}
      const grip = event.target.closest('[data-transform-handle]');
      if (grip && mode() === 'select') { startTransform(event,grip); return; }
      const p = point(event), tool = mode();
      if (tool === 'paint') { paintingPanel?.pointerDown(event); return; }
      if (tool === 'sight') {
        sightOrigin = {x: p.x * 10, y: p.y * yScale()};
        draw();
        return;
      }
      if (tool === 'light') {
        const id = event.target.closest('[data-light-id]')?.dataset.lightId;
        const item = lighting().lights.find(value => value.id === id);
        if (item) startLightDrag(event, item); else addLightAt(p.x, p.y, 'place light source');
        return;
      }
      if (tool === 'structure') {
        placeStructure(p.x, p.y);
        return;
      }
      if (tool === 'room') {
        if (geographic()) { message(say('Rooms are drawn on a scene: use scene paper first (Canvas & grid).')); return; }
        const at = roomPoint(event);
        roomDrag = {id: event.pointerId, start: at, end: at, erase: event.altKey, round: event.shiftKey};
        canvas().setPointerCapture(event.pointerId);
        drawRoomBox(canvas());
        return;
      }
      if (tool === 'place') {
        add(Math.round(p.x * 10) / 10, Math.round(p.y * 10) / 10);
        return;
      }
      if (tool.startsWith('layer-mask-')) {
        startLayerMask(event, p, tool);
        return;
      }
      if (tool.startsWith('mask-')) {
        startMask(event, p, tool);
        return;
      }
      if (['path', 'polygon', 'curve', 'curve-polygon', 'brush', 'eraser'].includes(tool)) {
        draftCurve = ['curve', 'curve-polygon'].includes(tool);
        draftBrush = ['brush', 'eraser'].includes(tool);
        draftErase = tool === 'eraser';
        draftKind = ['polygon', 'curve-polygon'].includes(tool) ? 'polygon' : 'path';
        if (draftBrush) {
          draft = [p];
          drawing = true;
          canvas().setPointerCapture(event.pointerId);
        } else if (draft.length < (draftCurve ? 64 : 256)) {
          // A clicked point settles on a reference line within reach.
          const hit = referenceHit({x: p.x * 10, y: p.y * yScale()}, event);
          draft.push(hit ? {x: clamp(hit.point.x / 10, 0, 100), y: clamp(hit.point.y / yScale(), 0, 100)} : p);
        }
        draw();
        return;
      }
      let id = event.target.closest('[data-object-id]')?.dataset.objectId;
      if (!id && picks) {
        const {x,y} = transformPoint(event);
        id = objectsAt(x,y)[0]?.id;
      }
      if (!id) {
        // A drag across empty paper draws a box; what it meets is selected.
        if (tool === 'select') {
          const at = {x: p.x * 10, y: p.y * yScale()};
          // The box moves over the previous selection. Its release or
          // cancellation always draws and queues the final set of tiles.
          tiles?.pause();
          boxSelect = {id: event.pointerId, start: at, end: at, extend: event.shiftKey || node('render-object-multi').checked};
          canvas().setPointerCapture(event.pointerId);
        }
        return;
      }
      const vertex = event.target.getAttribute('data-vertex');
      const handle = event.target.getAttribute('data-curve-handle');
      const anchor = event.target.getAttribute('data-curve-anchor');
      const extend = event.shiftKey || node('render-object-multi').checked;
      if (!selection.has(id) || extend || !completeGroups()) select(id, extend);
      else { selected = id; revealSelected(); }
      const onVertex = tool === 'vertices' && (vertex !== null || anchor !== null);
      if (onVertex) { activeVertex = Number(vertex ?? anchor); if (event.target.hasAttribute('data-ring')) activeRing = Number(event.target.getAttribute('data-ring')); }
      fields();
      draw();
      const item = current();
      if (!item || blocked()) return;
      // What the drag needs from the rest of the sheet (the state to undo
      // to, what it may snap to) is gathered when it first moves: a click
      // that only selects costs nothing more on a crowded sheet.
      drag = {before: null, start: p, x: item.x, y: item.y, id: event.pointerId,
        ring: onVertex && item.rings?.length ? activeRing : null, ringPreview: new Map(), ringError: '',
        vertex: onVertex ? Number(vertex ?? anchor) : null, handle: tool === 'vertices' && handle !== null ? Number(handle) : null,
        items: new Map(chosen().map(o => [o.id, onVertex?o:{...o}])),
        guides: [], targets: null, source: chosen().map(o=>({...o})),
        snapVertex: onVertex && handle === null && !item.rings?.length ? [item, Number(vertex ?? anchor)] : null, vertexTargets: null,
        originals: objects().filter(o => selection.has(o.id)).map(o => ({id: o.id, x: o.x, y: o.y})),
        // A clipped object moves under a mask that stays put, so it is redrawn too.
        translateOnly: !onVertex && chosen().every(o => !o.masks.length && o.blend !== 'erase' && !o.clip)};
      canvas().setPointerCapture(event.pointerId);
    }

    function ringStep(pending) {
      pending.ringFrame = null;
      const step = pending.ringWanted;
      if (!step) return;
      pending.ringWanted = null;
      const edited = clone(pending.before.objects.find(o => o.id === step.id));
      try { if(pending.handle!==null)curves.setRingHandle(edited,pending.ring,pending.vertex,pending.handle,step.wanted);else curves.setRingAnchor(edited, pending.ring, pending.vertex, step.wanted); pending.ringPreview.set(step.id, edited); pending.ringError = ''; }
      catch (error) { pending.ringPreview.clear(); pending.ringError = error.message; }
      if (drag !== pending) return;
      node('render-curve-status').textContent = pending.ringError || uiText('Ring curve preview. Release to apply; Escape cancels.');
      scheduleDraw();
    }

    function onPointerMove(event) {
      event.stopPropagation();
      if (transformDrag) { moveTransform(event); return; }
      if (roomDrag) {
        if (roomDrag.id !== event.pointerId) return;
        roomDrag.end = roomPoint(event);
        drawRoomBox(canvas());
        return;
      }
      if (boxSelect) {
        if (boxSelect.id !== event.pointerId) return;
        const p = point(event);
        boxSelect.end = {x: p.x * 10, y: p.y * yScale()};
        drawSelectionBox(canvas());
        return;
      }
      if (!maskDrag && !layerMaskDrag && !lightDrag && !drawing && !drag) return;
      const p = point(event);
      if (lightDrag) { moveLight(p, event.pointerId); return; }
      if (layerMaskDrag) {
        moveLayerMask(p, event.pointerId);
        return;
      }
      if (maskDrag) {
        moveMask(p, event.pointerId);
        return;
      }
      if (drawing) {
        const last = draft.at(-1);
        if (draft.length < 256 && Math.hypot((p.x - last.x) * 1000 / canvasHeight(), p.y - last.y) > .35) draft.push(p);
        scheduleDraw();
        return;
      }
      if (!drag || drag.id !== event.pointerId) return;
      if (!drag.before) {
        drag.before = snapshot();
        if (picks && selection.size > LIVE_SELECTION && liftedSelection !== selection.version && drag.vertex === null) {
          liftedSelection = selection.version;
          draw();
        }
        tiles?.flush();
      }
      if (drag.vertex !== null) {
        const item = current();
        let at = {x: p.x * 10, y: p.y * yScale()};
        drag.guides = [];
        if (drag.snapVertex && node('render-object-art-snap').checked && !event.altKey) {
          drag.vertexTargets ??= vertexTargets(...drag.snapVertex);
          const snapped = transforms.snapPoint(at, drag.vertexTargets, 6000 / canvas().getBoundingClientRect().width);
          at = snapped.point; drag.guides = snapped.guides;
          node('render-art-snap-status').textContent = snapped.vertex ? uiText('On another vertex. Release to apply; hold Alt to place freely.')
            : snapped.guides.length ? uiText('Aligned to artwork {directions}. Hold Alt to place freely.', {directions: guideDirections(snapped.guides)}) : '';
        }
        // Another drawing's vertex wins; otherwise the reference map's lines.
        const traced = drag.handle === null && !drag.guides.some(g => g.kind === 'point') ? referenceHit({x: p.x * 10, y: p.y * yScale()}, event) : null;
        if (traced) {
          at = traced.point; drag.guides = traced.guides;
          node('render-art-snap-status').textContent = uiText('On a line of the reference map. Release to apply; hold Alt to place freely.');
        }
        if (gridSnapping() && !event.altKey && !drag.guides.length) at = snapAt(at, event);
        const wanted = transforms.toLocal(item, at, canvasHeight());
        const target = wanted.map(clampUnit);
        if (drag.ring !== null) {
          // Certifying a large ring takes milliseconds, and pointers report
          // far more often than frames: one step per frame, at the latest spot.
          drag.ringWanted = {id: item.id, wanted};
          if (drag.ringFrame === undefined || drag.ringFrame === null) {
            const pending = drag;
            pending.ringFrame = view?.requestAnimationFrame
              ? view.requestAnimationFrame(() => ringStep(pending)) : (ringStep(pending), null);
          }
          return;
        }
        if (drag.handle !== null) {
          const edited = {...item, handles: drag.before.objects.find(o => o.id === item.id).handles.map(pair => pair.map(p => [...p]))};
          try { curves.setHandle(edited, drag.vertex, drag.handle, target); item.handles[drag.vertex] = edited.handles[drag.vertex]; }
          catch (error) { node('render-curve-status').textContent = error.message; return; }
        } else {
          const original = drag.before.objects.find(o => o.id === item.id);
          const delta = target.map((v, k) => v - original.points[drag.vertex][k]);
          item.points[drag.vertex] = target;
          // Handles travel with their anchor.
          if (item.handles.length) item.handles[drag.vertex] = original.handles[drag.vertex].map(pair => pair.map((v, k) => clampUnit(v + delta[k])));
        }
      } else {
        const enabled=node('render-object-art-snap').checked&&!event.altKey;
        if (enabled) drag.targets ??= snapTargets();
        const result=transforms.snapTranslation(drag.source,drag.targets||[],canvasHeight(),(p.x-drag.start.x)*10,(p.y-drag.start.y)*yScale(),enabled?6000/canvas().getBoundingClientRect().width:0);
        drag.guides=result.guides;
        // With no artwork to align to, the grabbed object's centre may settle on a reference line.
        const lead=drag.source.find(o=>o.id===selected)||drag.source[0];
        const traced=!result.guides.length&&lead?referenceHit({x:lead.x*10+result.dx,y:lead.y*yScale()+result.dy},event):null;
        if(traced){result.dx=traced.point.x-lead.x*10;result.dy=traced.point.y-lead.y*yScale();drag.guides=traced.guides;}
        // On a scene's grid the grabbed object's centre settles on a cell's corner or centre.
        else if(lead&&gridSnapping()&&!event.altKey){const on=snapAt({x:lead.x*10+(p.x-drag.start.x)*10,y:lead.y*yScale()+(p.y-drag.start.y)*yScale()},event);result.dx=on.x-lead.x*10;result.dy=on.y-lead.y*yScale();drag.guides=[];}
        for(const original of drag.originals){const item=drag.items.get(original.id);item.x=clamp(original.x+result.dx/10,0,100);item.y=clamp(original.y+result.dy/yScale(),0,100);}
        if(traced)node('render-art-snap-status').textContent=uiText('Centre on a line of the reference map. Release to apply; hold Alt to place freely.');
        else node('render-art-snap-status').textContent=result.guides.length?uiText('Aligned to artwork {directions}. Release to apply; Escape cancels.',{directions:guideDirections(result.guides)}):enabled?uiText('Drag near another object or group edge/centre to align. Hold Alt to bypass.'):'';
      }
      scheduleDraw();
    }

    function endDrag(event, cancel = false) {
      event.stopPropagation();
      if (transformDrag) { if(transformDrag.id===event.pointerId) finishTransform(cancel); return; }
      if (boxSelect) { if (boxSelect.id === event.pointerId) finishBoxSelect(cancel); return; }
      if (roomDrag) { if (roomDrag.id === event.pointerId) finishRoom(cancel); return; }
      if (lightDrag) { finishLightDrag(event.pointerId, cancel); return; }
      if (maskDrag) {
        finishMask(event.pointerId, cancel);
        return;
      }
      if (layerMaskDrag) {
        finishLayerMask(event.pointerId, cancel);
        return;
      }
      if (drawing) {
        drawing = false;
        if (cancel) {
          draft = [];
          draw();
        } else finishDrawing();
        return;
      }
      if (!drag || drag.id !== event.pointerId) return;
      const before = drag.before, pending=drag;
      drag = null;
      node('render-art-snap-status').textContent='';
      // Pressed and released without moving: the press already selected.
      if (!before) return;
      if (cancel) {
        restore(before);
        signature = fingerprint();
        render();
        return;
      }
      if (pending.ring !== null) {
        // The last position may still be waiting for its frame.
        ringStep(pending);
        if (pending.ringError) {
          fields(); draw(); node('render-curve-status').textContent = pending.ringError || uiText('Ring anchor move cancelled.'); return;
        }
        const edited = pending.ringPreview.get(selected), item = current();
        if (!edited || !item || item.id !== edited.id || locked(item)) { fields(); draw(); return; }
        try {
          curves.commitRings(item,edited);
          studio.appearance.objects = validate(objects(), studio.catalog, assets());
        } catch (error) { restore(before); signature = fingerprint(); render(); node('render-curve-status').textContent = error.message; return; }
      }
      if(pending.vertex===null){
        try{studio.appearance.objects=validate(objects().map(item=>pending.items.get(item.id)||item),studio.catalog,assets(),raw=>!pending.items.has(raw.id)&&raw);}
        catch(error){restore(before);signature=fingerprint();render();message(error.message);return;}
      }
      // A dragged point moved its object in place.
      if (pending.vertex !== null) touched(pending.items.values());
      // Only the dragged objects can have changed.
      const same = historyTools()?.same || ((a, b) => JSON.stringify(a) === JSON.stringify(b));
      const was = new Map(before.objects.map(item => [item.id, item]));
      if (objects().some(item => pending.items.has(item.id) && !same(item, was.get(item.id)))) {
        // A door dragged along a wall takes its opening with it.
        try { if (followDoors(before.objects)) studio.appearance.objects = validate(objects(), studio.catalog, assets()); }
        catch (error) { restore(before); signature = fingerprint(); render(); message(error.message); return; }
        remember(before, pending.vertex !== null ? 'edit drawing point' : 'move selection');
        commit();
      } else { fields(); draw(); }
    }

    /* The Room tool from the keyboard: Enter starts a room on the cell in
       the middle of the scene (Shift+Enter a round one, Alt+Enter clears
       floor), the arrow keys grow or shrink it a cell at a time and
       Shift+arrows move it whole, and Enter lays it. */
    function roomKey(event) {
      if (mode() !== 'room' || geographic() || event.ctrlKey || event.metaKey) return false;
      const cell = 1000 / sceneSpec().columns, height = canvasHeight();
      const delta = {ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1]}[event.key];
      if (roomDrag?.keys) {
        if (delta) {
          const step = point => ({x: clamp(point.x + delta[0] * cell, cell / 2, 1000 - cell / 2),
            y: clamp(point.y + delta[1] * cell, cell / 2, height - cell / 2)});
          roomDrag.end = step(roomDrag.end);
          if (event.shiftKey) roomDrag.start = step(roomDrag.start);
          drawRoomBox(canvas());
        } else if (event.key === 'Enter' || event.key === ' ') finishRoom(false);
        else if (event.key === 'Escape') finishRoom(true);
        else return false;
        return true;
      }
      if (roomDrag || (event.key !== 'Enter' && event.key !== ' ')) return false;
      const middle = {x: (Math.floor(500 / cell) + .5) * cell, y: (Math.floor(height / 2 / cell) + .5) * cell};
      roomDrag = {id: null, keys: true, start: middle, end: middle, erase: event.altKey, round: event.shiftKey};
      drawRoomBox(canvas());
      message(say('Arrow keys size the room and Shift with an arrow moves it; Enter lays it, Escape cancels.'));
      return true;
    }

    function onKeyDown(event) {
      if (event.target === canvas() && roomKey(event)) { event.preventDefault(); event.stopPropagation(); return; }
      if (roomDrag) { if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); finishRoom(true); } return; }
      // G turns snapping to the scene grid on or off, as Dungeondraft's own key does.
      if ((event.key === 'g' || event.key === 'G') && !event.ctrlKey && !event.metaKey && !event.altKey && node('render-object-grid-snap') && !geographic()) {
        const box = node('render-object-grid-snap');
        box.checked = !box.checked;
        box.dispatchEvent(new Event('change', {bubbles: true}));
        message(say(box.checked ? 'Snapping to the scene grid.' : 'Placing freely, off the grid.'));
        event.preventDefault(); event.stopPropagation(); return;
      }
      if(boxSelect){if(event.key==='Escape'){event.preventDefault();event.stopPropagation();finishBoxSelect(true);}return;}
      if(drag||lightDrag){const active=drag||lightDrag;if(event.key==='Escape'){event.preventDefault();event.stopPropagation();endDrag({pointerId:active.id,stopPropagation(){}},true);}return;}
      // The canvas is focusable: the pointer tools have keyboard equivalents.
      if (event.ctrlKey || event.metaKey || event.altKey || !studio.appearance) return;
      const lightHandle = event.target.closest?.('[data-light-id]');
      if (lightHandle && mode() === 'light') {
        const item = lighting().lights.find(value => value.id === lightHandle.dataset.lightId);
        const delta = {ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1]}[event.key];
        if (item && delta) {
          const step = event.shiftKey ? 2 : .5;
          activeLight = item.id;
          editLighting(spec => { const target = spec.lights.find(value => value.id === item.id); target.x = clamp(target.x + delta[0] * step, 0, 100); target.y = clamp(target.y + delta[1] * step, 0, 100); }, 'move light source');
        } else if (item && (event.key === 'Enter' || event.key === ' ')) { activeLight = item.id; renderLightingControls(); draw(); }
        else return;
        event.preventDefault(); event.stopPropagation(); return;
      }
      if(stylePreview){if(event.key==='Escape'){event.preventDefault();event.stopPropagation();cancelStylePreview();}return;}
      if (transformDrag) {
        if (event.key === 'Escape') { finishTransform(true);event.preventDefault();event.stopPropagation(); }
        return;
      }
      if(referenceAlignment){
        if(event.key==='Escape')cancelReferenceAlignment();
        else if(event.key==='Backspace')backReferencePoint();
        else if(event.key==='Enter'){if(referenceAlignment.preview)applyReferenceAlignment();else chooseReferencePoint(referenceAlignment.cursor);}
        else {const delta={ArrowLeft:[-1,0],ArrowRight:[1,0],ArrowUp:[0,-1],ArrowDown:[0,1]}[event.key];if(!delta)return;const step=event.shiftKey?5:1;referenceAlignment.cursor={x:clamp(referenceAlignment.cursor.x+delta[0]*step*10,0,1000),y:clamp(referenceAlignment.cursor.y+delta[1]*step*yScale(),0,canvasHeight())};draw();}
        event.preventDefault();event.stopPropagation();return;
      }
      if(placingReference&&event.key==='Escape'){placingReference=false;draw();referenceStatus(uiText('Reference placement cancelled.'));event.preventDefault();event.stopPropagation();return;}
      if(pickingPivot&&event.key==='Escape'){pickingPivot=false;draw();pivotStatus(uiText('Pivot placement cancelled. Current origin unchanged.'));event.preventDefault();event.stopPropagation();return;}
      if(event.target.closest('[data-transform-pivot]')){
        const delta={ArrowLeft:[-1,0],ArrowRight:[1,0],ArrowUp:[0,-1],ArrowDown:[0,1]}[event.key];
        if(delta&&customPivot){const step=event.shiftKey?20:5;setPivot({x:clamp(customPivot.x+delta[0]*step/10,-100,200),y:clamp(customPivot.y+delta[1]*step/yScale(),-100,200)});canvas().querySelector('[data-transform-pivot]')?.focus();}
        else if(event.key==='Enter'||event.key===' ')pickPivot();
        if(event.key!=='Tab'){event.preventDefault();event.stopPropagation();}return;
      }
      const grip=event.target.closest('[data-transform-handle]');
      if (grip && ['ArrowLeft','ArrowRight','ArrowUp','ArrowDown'].includes(event.key) && transformable()) {
        event.preventDefault();event.stopPropagation();
        const handle=grip.dataset.transformHandle, items=chosen(), frame=transforms.frame(items,canvasHeight());
        const pivot=pivotPoint()||transforms.worldPoint(frame,{x:frame.cx,y:frame.cy}),positive=['ArrowRight','ArrowUp'].includes(event.key);
        try {
          const values=handle==='rotate'?transforms.rotate(items,pivot,(positive?1:-1)*(event.shiftKey?15:5),canvasHeight()):
            ['n','s','e','w'].includes(handle)?transforms.stretch(items,frame,handle,Math.pow(event.shiftKey?1.1:1.05,positive?1:-1),canvasHeight(),pivotPoint()).objects:
            transforms.resize(items,pivot,Math.pow(event.shiftKey?1.1:1.05,positive?1:-1),canvasHeight()).objects;
          const clean=validate(values,studio.catalog,assets());
          const changed = JSON.stringify(clean)!==JSON.stringify(items);
          if (changed) change(()=>clean.forEach(value=>Object.assign(objects().find(item=>item.id===value.id),value)));
          canvas().querySelector(`[data-transform-handle="${handle}"]`)?.focus();
          transformStatus(changed?uiText('Selection transformed. Undo restores the previous map.'):uiText('Size limit reached. No transform applied.'));
        } catch(error) { transformStatus(error.message); }
        return;
      }
      // On a scene's grid an arrow moves a whole cell (Shift, five).
      const cellStep = gridSnapping() ? 100 / sceneSpec().columns : 0;
      const step = cellStep ? cellStep * (event.shiftKey ? 5 : 1) : event.shiftKey ? 2 : .5;
      const rise = cellStep ? step * 1000 / canvasHeight() : step;
      const arrows = {ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -rise], ArrowDown: [0, rise]};
      if (event.key === 'Escape') {
        if (mode() === 'structure') { node('render-object-mode').value = 'select'; structureStatus(); event.preventDefault(); event.stopPropagation(); return; }
        if (draft.length || drawing || maskDrag || layerMaskDrag || lightDrag) cancelDrawing();
        // Nothing being drawn: Escape lets the selection go first. Only an
        // Escape with nothing to let go reaches the panel, which it puts away.
        else if (selection.size) deselect();
        else return;
      } else if (event.key === 'Enter') {
        if (!draft.length) return;
        finishDrawing();
      } else if (event.key === 'Delete' || event.key === 'Backspace') {
        if (draft.length && !drawing) {
          draft.pop();
          draw();
        } else deleteSelection();
      } else if (arrows[event.key]) {
        nudge(...arrows[event.key]);
      } else return;
      event.preventDefault();
      event.stopPropagation();
    }

    const ARRANGE_ACTIONS=['left','cx','right','top','cy','bottom','space-x','space-y','centers-x','centers-y','gap-x','gap-y','spread'];
    function syncArrangement() {
      if (!node('render-arrange-target')) return;
      const count=transforms.units(chosen(),canvasHeight(),groupScope.length).length,ready=transformable();
      const target=node('render-arrange-target').value;
      for(const action of ARRANGE_ACTIONS) {
        const button=node('btn-arrange-'+action);if(!button)continue;
        button.disabled=!ready || count<(/^(space|centers)-/.test(action)?3:action.startsWith('gap-')||action==='spread'?2:target==='canvas'?1:2);
      }
      node('render-arrange-count').textContent=ready?uiText('{count} selected items; each complete group counts as one. Alignment and a fixed gap need two items, or choose Canvas to align a single selection. Equal spacing needs three.',{count}):
        uiText('Select visible, unlocked objects, including every member of their groups, to arrange them.');
    }
    function arrangeSelection(action) {
      finishTransform(true);
      if(!transformable())return;
      try {
        const gap=Number(node('render-arrange-gap')?.value)*10;
        const items=chosen(),values=transforms.arrange(items,canvasHeight(),action,node('render-arrange-target').value,selected,groupScope.length,gap);
        const clean=validate(values,studio.catalog,assets());
        if(JSON.stringify(clean)===JSON.stringify(items)){node('render-arrange-status').textContent=uiText('Already arranged. No changes made.');return;}
        const targets=new Map(objects().map(item=>[item.id,item]));
        if(change(()=>clean.forEach(value=>Object.assign(targets.get(value.id),value)),action==='spread'?'spread artwork apart':'arrange artwork'))node('render-arrange-status').textContent=action==='spread'?uiText('Overlapping items moved apart; the rest stayed where they were. Undo restores the previous positions.'):uiText('Selection arranged. Undo restores the previous positions.');
      } catch(error) {node('render-arrange-status').textContent=error.message;}
    }

    function transformSelection() {
      if (!selection.size || blocked() || (customPivot&&!transformable())) {
        message(uiText('Select unlocked objects to transform.'));
        return;
      }
      const factor = Number(node('render-selection-scale').value), degrees = Number(node('render-selection-angle').value);
      if (!Number.isFinite(factor) || factor < .25 || factor > 4 || !Number.isFinite(degrees) || Math.abs(degrees) > 180) {
        message(uiText('Use a scale from 0.25 to 4 and rotation from −180 to 180.'));
        return;
      }
      if(factor===1&&degrees===0){message(uiText('No transform applied.'));return;}
      const items = chosen();
      const origin=pivotPoint();
      const cx = origin?.x ?? items.reduce((sum, o) => sum + o.x * 10, 0) / items.length;
      const cy = origin?.y ?? items.reduce((sum, o) => sum + o.y * yScale(), 0) / items.length;
      const r = degrees * Math.PI / 180;
      const updates = items.map(o => {
        const dx = (o.x * 10 - cx) * factor, dy = (o.y * yScale() - cy) * factor;
        return {...o, x: (cx + dx * Math.cos(r) - dy * Math.sin(r)) / 10, y: (cy + dx * Math.sin(r) + dy * Math.cos(r)) / yScale(),
          size: o.size * factor, angle: ((o.angle + degrees + 540) % 360) - 180};
      });
      try {
        const clean = validate(updates, studio.catalog, assets());
        change(() => clean.forEach(value => Object.assign(objects().find(o => o.id === value.id), value)), 'transform selection');
      } catch (error) {
        message(uiText('Selection was not changed: {reason}', {reason: error.message}));
      }
    }

    function copySelection() {
      if (!current() || blocked()) return;
      if (objects().length + selection.size > MAX_OBJECTS) {
        message(uiText('Copying this selection would exceed {count} objects.', {count: MAX_OBJECTS})); return;
      }
      change(() => {
        const copies = groupTools.remap(clone(chosen()),()=>crypto.randomUUID(),groupScope.length).map(item => ({...item,id:crypto.randomUUID(),
          name:`${item.name.slice(0,73)} copy`,x:Math.min(100,item.x+2),y:Math.min(100,item.y+2)}));
        objects().push(...copies);
        selection.clear();
        copies.forEach(o => selection.add(o.id));
        selected = copies.at(-1).id;
      }, 'duplicate artwork');
    }

    function restack(delta) {
      if (!current() || blocked()) return;
      change(() => {
        const indices = objects().map((_, i) => i);
        if (delta > 0) indices.reverse();
        for (const from of indices) {
          let to = from + delta;
          while (to >= 0 && to < objects().length && objects()[to].layer !== objects()[from].layer) to += delta;
          if (selection.has(objects()[from].id) && to >= 0 && to < objects().length && !selection.has(objects()[to].id)) {
            [objects()[from], objects()[to]] = [objects()[to], objects()[from]];
          }
        }
      }, delta > 0 ? 'raise artwork' : 'lower artwork');
    }

    function writeField(field, value) {
      field.value = value ?? '';
      if (field.type === 'number') field.step = globalThis.AtlasFormatting?.decimalStep(value, field.min) ?? 'any';
    }

    function applyFields() {
      const item = current();
      if (!item || locked(item)) return;
      const status = node('render-object-status');
      const refused = [...node('render-object-fields').querySelectorAll('input')]
        .find(el => !el.checkValidity());
      if (refused) {
        const why = fieldRefusal(refused);
        if (status) status.textContent = why;
        message(why);
        refused.setAttribute('aria-invalid', 'true');
        refused.focus?.();
        return;
      }
      for (const el of node('render-object-fields').querySelectorAll('[aria-invalid]')) el.removeAttribute('aria-invalid');
      if (status) status.textContent = '';
      const value = {...item};
      for (const key of numericKeys) value[key] = node(`render-object-${key}`).value;
      for (const key of ['dash', 'cap', 'join', 'door_state', 'texture', 'blend']) value[key] = node(`render-object-${key}`).value;
      value.fill = node('render-object-no-fill').checked ? 'none' : node('render-object-fill').value;
      for (const key of ['visible', 'flip']) value[key] = node(`render-object-${key}`).checked;
      if (STAIR_KINDS.includes(item.kind) && node('render-object-stair_to')) value.stair_to = node('render-object-stair_to').value;
      try {
        const clean = validate([value], studio.catalog, assets())[0];
        if (canTranslate() && selection.has(item.id)
            && historyTools().same({...item, x:clean.x, y:clean.y}, clean)) {
          // Apply edits the active stamp only, even inside a group.
          translateRows(row => row === item ? clean : row, 'edit artwork properties');
          return;
        }
        const previous = item.stair_to;
        change(() => {
          Object.assign(item, clean);
          if (item.stair_to !== previous) relinkStairs(item, previous);
        }, 'edit artwork properties', true, new Set([item.id]));
      } catch (error) {
        message(error.message);
      }
    }

    async function importArt(event) {
      const files = [...(event.target.files || [])];
      if (!files.length) return;
      const owner = state.activeWorldId, appearance = studio.appearance;
      try {
        if (files.length > artTools.LIMITS.assets) throw Error(uiText('Choose at most {count} images in one batch.', {count: artTools.LIMITS.assets}));
        const incoming = [], known = new Set(assets().map(asset => asset.data)), notes = [];
        let total = artTools.bytes(assets());
        // Images larger than a working copy keep their original with this
        // world's maps; large stamps on big sheets are drawn from it.
        const upload = async data => {
          const response = await request(`/api/worlds/${encodeURIComponent(owner)}/map-documents`,
            {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({action: 'original', data})});
          const result = await response.json();
          if (!response.ok) throw Error(result.error || uiText('The original artwork could not be kept.'));
          if (result.note) notes.push(`${current}: ${result.note}`);
          return result;
        };
        let current = '';
        for (const [index, file] of files.entries()) {
          current = file.name;
          node('render-art-status').textContent = uiText('Preparing artwork {number} of {count}…', {number: index + 1, count: files.length});
          const asset = await artTools.importImage(file, doc, upload);
          if (!alive || owner !== state.activeWorldId || appearance !== studio.appearance) return;
          if (known.has(asset.data)) continue;
          known.add(asset.data); incoming.push(asset); total += artTools.bytes([asset]);
          if (assets().length + incoming.length > artTools.LIMITS.assets || total > artTools.LIMITS.totalBytes) throw Error(uiText('This batch exceeds {count} assets or 8 MiB. No artwork was added; choose a smaller batch.', {count: artTools.LIMITS.assets}));
        }
        // Another import or metadata edit may have completed during decoding.
        const next = [...assets()];
        for (const asset of incoming) if (!next.some(existing => existing.data === asset.data)) next.push(asset);
        artTools.validate(next);
        const added = next.length - assets().length;
        if (!added) { node('render-art-status').textContent = uiText('These images are already in the library.'); return; }
        change(() => {
          studio.appearance.assets = next;
          artId = next.at(-1).id;
        }, 'import artwork');
        node('render-art-status').textContent = (added === 1 ? uiText('Artwork imported: 1 asset.') : uiText('Artwork imported: {count} assets.', {count: added}))
          + ' ' + (files.length - added === 1 ? uiText('1 duplicate reused.') : uiText('{count} duplicates reused.', {count: files.length - added}))
          + ' ' + uiText('Undo removes this batch.') + (notes.length ? ' ' + notes.join(' ') : '');
      } catch (error) {
        if (alive && owner === state.activeWorldId && appearance === studio.appearance) node('render-art-status').textContent = error.message;
      } finally {
        event.target.value = '';
      }
    }

    async function importArtPack(event) {
      const file = event.target.files?.[0];
      if (!file) return;
      const owner = state.activeWorldId, appearance = studio.appearance;
      try {
        node('render-art-status').textContent = uiText('Reading art pack…');
        if (file.size > artTools.LIMITS.fileBytes + artTools.PORTABLE.originalsBytes) throw Error(uiText('Art packs must be smaller than 16 MiB, plus 128 MiB of artwork originals.'));
        const pack = JSON.parse(await file.text());
        if (!alive || owner !== state.activeWorldId || appearance !== studio.appearance) return;
        if (pack.format !== 'cartovox-art-pack' || pack.version !== 1) throw Error(uiText('Choose a CartoVox art pack.'));
        await artTools.verifyImages(artTools.validate(pack.assets));
        if (!alive || owner !== state.activeWorldId || appearance !== studio.appearance) return;
        // Originals the pack carries are kept with this project's maps; artwork whose original is not there keeps its working copy.
        const {assets: incoming, kept, dropped} = await artTools.keepOriginals(request, owner, artTools.validate(pack.assets), pack.originals);
        if (!alive || owner !== state.activeWorldId || appearance !== studio.appearance) return;
        const next = [...assets()];
        for (const art of incoming) {
          if (next.some(a => a.data === art.data)) continue;
          next.push({...art, id: next.some(a => a.id === art.id) ? crypto.randomUUID() : art.id});
        }
        artTools.validate(next);
        change(() => { studio.appearance.assets = next; }, 'import artwork pack');
        node('render-art-status').textContent = uiText('Art pack imported. Identical images already in the library were reused.')
          + (kept ? ' ' + (kept === 1 ? uiText('1 original came with it, for large stamps on big sheets.') : uiText('{count} originals came with it, for large stamps on big sheets.', {count: kept})) : '')
          + (dropped ? ' ' + (dropped === 1 ? uiText('1 image arrived without its original and uses the working copy.') : uiText('{count} images arrived without their original and use the working copy.', {count: dropped})) : '');
      } catch (error) {
        if (alive && owner === state.activeWorldId && appearance === studio.appearance) node('render-art-status').textContent = error.message;
      } finally {
        event.target.value = '';
      }
    }

    async function exportArtPack() {
      try {
        const list = artTools.validate(assets());
        // Imported artwork's originals travel in the pack, so large stamps stay sharp where it is used.
        const originals = await artTools.readOriginals(request, state.activeWorldId, list);
        const pack = {format: 'cartovox-art-pack', version: 1, assets: list, ...(Object.keys(originals).length ? {originals} : {})};
        const url = urls.createObjectURL(new Blob([JSON.stringify(pack, null, 2)], {type: 'application/json'}));
        const link = doc.createElement('a');
        link.href = url;
        link.download = 'cartovox-art-pack.json';
        doc.body.append(link);
        link.click();
        link.remove();
        setTimeout(() => urls.revokeObjectURL(url), 1000);
      } catch (error) {
        node('render-art-status').textContent = error.message;
      }
    }

    function renderStarterKit() {
      const grid=node('render-kit-grid');
      if (!grid || !studio.catalog || !node('render-kit-panel').open) return;
      const category=node('render-kit-category').value;
      const entries=structureTools.starterKit(studio.catalog,node('render-kit-palette').value,node('render-kit-collection').value)
        .filter(entry=>category==='all'||entry.category===category);
      grid.replaceChildren();
      for (const entry of entries) {
        const button=doc.createElement('button');button.type='button';button.className='render-kit-card';
        button.dataset.tip = uiText('Load {name} so you can place editable copies on the canvas.', {name: entry.name});
        button.dataset.kitId=entry.id;button.setAttribute('aria-label',uiText('Load {name}',{name:entry.name}));
        const bounds=transforms.bounds(entry.structure.objects,1000), padding=20;
        const preview=svg('svg',{viewBox:`${bounds.left-padding} ${bounds.top-padding} ${bounds.right-bounds.left+padding*2} ${bounds.bottom-bounds.top+padding*2}`,
          'aria-hidden':'true',focusable:'false'},button);
        for (const item of entry.structure.objects) {
          const group=svg('g',{transform:`translate(${item.x*10} ${item.y*10}) rotate(${item.angle}) scale(${item.size*5*item.aspect} ${item.size*5})`},preview);
          for (const path of (item.rings?.length?[{closed:true,fill:true}]:paths(item,studio.catalog))) svg(item.rings?.length?'path':path.closed?'polygon':'polyline',{
            ...(item.rings?.length?{d:curves.ringsPath(item.rings,item.ring_handles),'fill-rule':'evenodd'}:{points:path.points.map(point=>point.join(',')).join(' ')}),fill:path.fill?item.fill:'none',stroke:item.stroke,
            'stroke-width':item.width/(item.size*5),'stroke-linejoin':'round'},group);
        }
        const title=doc.createElement('strong');title.textContent=entry.name;button.append(title);
        const detail=doc.createElement('span');detail.textContent=`${entry.description} ${uiText('{count} editable parts.',{count:entry.structure.objects.length})}`;button.append(detail);
        grid.append(button);
      }
    }
    function loadStarterKit(event) {
      const id=event.target.closest('[data-kit-id]')?.dataset.kitId;
      if (!id) return;
      try {
        const entry=structureTools.starterKit(studio.catalog,node('render-kit-palette').value,node('render-kit-collection').value).find(value=>value.id===id);
        if (!entry) return;
        finishTransform(true); cancelDrawing();
        structureLoad++; structure=entry.structure; structureSource=null;
        node('render-object-mode').value='select';
        node('render-structure-name').value=structure.name;
        structureStatus(uiText('Loaded {name}. Use Place on canvas or Place at centre below. Your map is unchanged.', {name: structure.name}));
      } catch (error) { structureStatus(error.message); }
    }

    function structureStatus(note = '') {
      const status = node('render-structure-status');
      if (status) status.textContent = note || (structure
        ? uiText('{name} · {count} objects · {images} images.', {name: structure.name, count: structure.objects.length, images: structure.assets.length})
          + ' ' + (mode() === 'structure' ? uiText('Click the canvas to place a copy. Escape exits placement.') : uiText('Ready to place.'))
        : uiText('Load a kit piece, saved structure or structure file. Loading does not change your map.'));
      if (node('render-kit-status')) node('render-kit-status').textContent = status?.textContent || '';
      if (node('btn-structure-place')) node('btn-structure-place').disabled = !structure;
      if (node('btn-structure-center')) node('btn-structure-center').disabled = !structure;
      if (node('btn-structure-clear')) node('btn-structure-clear').disabled = !structure;
      structureLibrary?.sync(); artworkLibrary?.sync(); syncArrangement();
      const option = node('render-object-mode')?.querySelector('option[value="structure"]');
      if (option) option.disabled = !structure;
    }

    function clearStructure() {
      structure = null; structureSource = null; structureLoad++;
      if (mode() === 'structure') node('render-object-mode').value = 'select';
      structureStatus();
    }

    async function loadStructure(event) {
      const file = event.target.files?.[0];
      if (!file) return;
      const ticket = ++structureLoad, owner = state.activeWorldId, appearance = studio.appearance;
      const owns = () => alive && ticket === structureLoad && owner === state.activeWorldId && appearance === studio.appearance;
      try {
        structureStatus(uiText('Reading structure…'));
        if (file.size > structureTools.PORTABLE_FILE_BYTES) throw Error(uiText('This structure file exceeds the portable artwork budget.'));
        const portable = structureTools.decodePortable(JSON.parse(await file.text()), studio.catalog);
        const value = portable.structure;
        await artTools.verifyImages(value.assets);
        await structureTools.verifyPortableOriginals(portable);
        if (!owns()) return;
        if (Object.keys(portable.originals).length) {
          const retained = await artTools.keepOriginals(request, owner, value.assets, portable.originals);
          if (retained.dropped) throw Error(uiText('Artwork originals could not be kept in this map. The structure was not loaded.'));
          if (!owns()) return;
          const savedOriginals = await artTools.readOriginals(request, owner, value.assets);
          if (Object.entries(portable.originals).some(([name,data]) => savedOriginals[name] !== data)) {
            throw Error(uiText('Artwork originals were not preserved intact in this map. The structure was not loaded.'));
          }
          if (!owns()) return;
        }
        structure = value; structureSource = null;
        structureStatus();
      } catch (error) {
        if (owns()) structureStatus(error.message + (structure ? ' ' + uiText('Previously loaded structure is still available.') : ''));
      } finally { event.target.value = ''; }
    }

    async function exportStructure() {
      const owner = state.activeWorldId, appearance = studio.appearance;
      try {
        const value = structureTools.capture(node('render-structure-name').value, ordered().filter(item => selection.has(item.id)), assets(), canvasHeight(), studio.catalog);
        // Imported artwork's originals travel in the file, so the structure
        // stays sharp in the map or library it goes to.
        const originals = await artTools.readOriginals(request, owner, value.assets);
        if (!alive || owner !== state.activeWorldId || appearance !== studio.appearance) return;
        const {text, archive} = structureTools.encodePortable(value, originals, studio.catalog);
        const url = urls.createObjectURL(new Blob([text], {type: 'application/json'}));
        const link = doc.createElement('a');
        link.href = url; link.download = `${value.name.replace(/[^a-zA-Z0-9_-]+/g, '-').slice(0, 60) || 'atlas'}.${archive ? 'structure-library' : 'atlas-structure'}.json`;
        doc.body.append(link); link.click(); link.remove();
        setTimeout(() => urls.revokeObjectURL(url), 1000);
        structureStatus(uiText(archive ? 'Structure exported: {name}. Includes {count} objects and {images} referenced images with their artwork originals.' : 'Structure exported: {name}. Includes {count} objects and {images} referenced images.', {name: value.name, count: value.objects.length, images: value.assets.length}));
      } catch (error) { structureStatus(error.message); }
    }

    function placeStructure(x, y) {
      if (!structure) { structureStatus(); return; }
      try {
        if (structureSource && node('render-structure-link')?.checked) { placeLinked(x, y); return; }
        const value = structureTools.place(structure, objects(), assets(), {x, y, height: canvasHeight(),
          scale: Number(node('render-structure-scale').value) / 100, group: node('render-structure-group').checked, scope:groupScope}, studio.catalog);
        if (!change(() => {
          studio.appearance.objects = value.objects.map(item => value.ids.includes(item.id) ? {...item, layer: activeLayer} : item); studio.appearance.assets = value.assets;
          selection.clear(); value.ids.forEach(id => selection.add(id)); selected = value.ids.at(-1);
        }, 'place artwork structure')) return;
        structureStatus(uiText('Placed {name}. Undo removes this copy and its newly added images.', {name: structure.name}) + (value.adjusted ? ' ' + uiText('Position adjusted to keep object centres on the canvas.') : ''));
      } catch (error) { structureStatus(uiText('Nothing placed: {reason}', {reason: error.message})); }
    }

    /* A copy that stays linked to its library entry: always grouped, so the
       copy moves as one, with the group named after the structure. */
    function placeLinked(x, y) {
      const scale = Number(node('render-structure-scale').value) / 100, source = structureSource;
      if (objects().length + structure.objects.length > MAX_OBJECTS) throw Error(uiText('This structure would exceed {count} objects. No objects were placed.', {count: MAX_OBJECTS}));
      if (!(scale >= .1 && scale <= 4)) throw Error(uiText('Choose a placement scale from 10% to 400%.'));
      const groups = new Set(objects().flatMap(groupTools.path));
      let group; do { group = crypto.randomUUID(); } while (groups.has(group));
      const value = linkTools.resolve(structure, {x, y, scale, rotation: 0}, {linkId: crypto.randomUUID(), group,
        prefix: groupScope, layer: activeLayer, height: canvasHeight(), objectIds: objects().map(item => item.id),
        groupIds: [...groups], assets: assets(), structure: source.id, digest: source.digest});
      if (!change(() => {
        objects().push(...value.objects); studio.appearance.assets = value.assets;
        studio.appearance.structure_links = [...(studio.appearance.structure_links || []), value.link];
        selection.clear(); value.objects.forEach(item => selection.add(item.id)); selected = value.objects.at(-1).id;
      }, 'place linked structure copy')) return;
      structureStatus(uiText('Placed a linked copy of {name}. It follows the saved structure when you update it from Linked copies; Undo removes it.', {name: structure.name}) + (value.adjusted ? ' ' + uiText('Position adjusted to keep object centres on the canvas.') : ''));
    }

    /* "From the linked place": the scene's linked world place, read on the
       server and laid out as ground, water, trees and rock. */
    async function placeLayout(inside = null) {
      const say = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
        ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
      const scene = state.activeWorldId;
      if (!/^scene_[0-9a-f]{32}$/.test(scene || '')) throw Error(say('Open a saved scene first.'));
      const season = node('render-scene-season')?.value || '';
      const query = inside !== null ? '?inside=1' : season ? '?season=' + encodeURIComponent(season) : '';
      const response = await request(`/api/scenes/${scene}/ground${query}`);
      const ground = await response.json();
      if (!response.ok) throw Error(ground.error || say('The linked place could not be read.'));
      return {ground, objects: sceneTools.fromGround(ground, studio.catalog.object_defaults, sceneTools.aspect(studio.appearance.scene || {})),
        said: say('Laid out from {place}: {reading}.', {place: ground.place,
          reading: ground.reading.map(row => say(row.key, row.values)).join(', ')})};
    }

    /* Inside the linked cave: the rock under the place says which kind of
       cave (world/battle_ground.py cave), and the server floor planner
       lays a new one of that kind on the grid each time, with the old
       dungeon's two rooms opening off it. */
    async function caveLayout(seed = Math.floor(Math.random() * 2147483647), own = null) {
      const sceneId = state.activeWorldId;
      let place;
      // A cave of a kind the author chose (the library's Caves starter)
      // needs no world: it is laid on bare rock.
      if (own) place = {ground: {kind: own, background: '#2b2824'},
        said: say('Cave laid: its chambers, passages and two vaults are rooms; redraw any of them with the Room tool.')};
      else try { place = await placeLayout(1); } catch (error) { message(error.message); return; }
      if (state.activeWorldId !== sceneId) return false;
      const made = await floorPlan('cave', {kind: place.ground.kind, seed});
      if (!made) return false;
      const sceneLayers = ['scene', 'objects', ...(lighting().enabled ? ['lighting'] : []), 'scene_grid', 'captions'];
      const applied = change(() => {
        studio.appearance.scene.space = 'local';
        studio.appearance.scene.background = place.ground.background;
        studio.layers = [...sceneLayers];
        studio.layerOrder = [...sceneLayers, ...studio.catalog.layers.map(x => x.id).filter(id => !sceneLayers.includes(id))];
        const prefix = crypto.randomUUID().slice(0, 8);
        roomsRedrawn = true;
        const kept = objects().filter(item => !onActiveLayer(item) ||
          !(roomTools.isFloor(item) || roomTools.isWall(item) || item.kind === 'door'));
        studio.appearance.objects = [...kept, ...made.objects.map(item => plannedObject(item, prefix))];
        selection.clear();
        selected = '';
      }, 'lay out a cave');
      if (applied) message(place.said);
      return applied;
    }

    async function createScene() {
      const template = node('render-scene-template').value;
      if (template === 'cave') { await caveLayout(); return; }
      let layout, place = null;
      const starter = ['tavern', 'market', 'gate', 'harbour', 'battlefield'].includes(template);
      try {
        if (template === 'place') {
          place = await placeLayout();
          layout = place.objects;
        } else layout = sceneTools.layout(template, studio.catalog.object_defaults,
          starter ? 1.5 : sceneTools.aspect(studio.appearance.scene || {}));
      } catch (error) {
        message(error.message);
        return;
      }
      if (objects().length + layout.length > MAX_OBJECTS) {
        message(uiText('This layout would exceed {count} objects.', {count: MAX_OBJECTS}));
        return;
      }
      const sceneLayers = ['scene', 'objects', ...(lighting().enabled ? ['lighting'] : []), 'captions'];
      const textures = [...new Set(layout.map(item => item.texture).filter(value => value?.startsWith('scene-texture-')))];
      change(() => {
        // The five starters are composed on the wide sheet they fill; a blank
        // canvas keeps whatever proportion its author chose.
        if (starter) studio.appearance.scene.canvas = '3:2';
        if (textures.length && globalThis.AtlasSceneTextures) {
          const known = new Set(assets().map(asset => asset.id));
          const additions = [];
          for (const id of textures) {
            const kind = id.slice('scene-texture-'.length);
            if (!Object.hasOwn(globalThis.AtlasSceneTextures.KINDS, kind)) continue;
            const asset = globalThis.AtlasSceneTextures.asset(kind, undefined, studio.appearance);
            for (const item of layout) if (item.texture === id) item.texture = asset.id;
            if (!known.has(asset.id)) additions.push(asset);
          }
          if (additions.length) studio.appearance.assets = [...assets(), ...additions];
        }
        objects().push(...layout.map(item => groupTools.assign({...item, layer: activeLayer},[...groupScope,...groupTools.path(item)])));
        if (place) studio.appearance.scene.background = place.ground.background;
        studio.appearance.scene.space = 'local';
        studio.layers = [...sceneLayers];
        studio.layerOrder = [...sceneLayers, ...studio.catalog.layers.map(x => x.id).filter(id => !sceneLayers.includes(id))];
        // Nothing is selected afterwards, so the layout shows as it will be
        // played rather than under a hundred selection boxes.
        selection.clear();
        selected = '';
      }, 'apply starting scene layout');
      if (place) message(place.said);
    }

    function init() {
      initCurveHandleFields();
      const libraryTools = isNode ? require('./render-structure-library.js') : globalThis.AtlasStructureLibrary;
      structureLibrary = libraryTools.create({document: doc, request, URL: urls, catalog: () => studio.catalog,
        capture: () => structureTools.capture(node('render-structure-name').value, ordered().filter(item => selection.has(item.id)), assets(), canvasHeight(), studio.catalog),
        loaded: () => structure, owner: () => studio.appearance, loadVersion: () => structureLoad, canCapture: () => !!selection.size,
        confirm: requestConfirmation,
        ownerId: () => state.activeWorldId || '',
        onReplaced: entry => structureLinks?.offerEverywhere(entry.id, entry.name),
        onChanged: () => structureLinks?.refresh(),
        onLoad: (value, entry) => { structureLoad++; structure = value; structureSource = entry ? {id: entry.id, digest: entry.digest} : null; structureStatus(); }});
      structureLibrary.init();
      structureLinks = linkTools?.panel({document: doc, studio, objects, assets, canvasHeight, change, chosen, request,
        selectCopy: link => { if (groupTools.catalogue(objects()).some(row => row.id === link.group)) selectNamedGroup(link.group); else select(link.members[0].id); fields(); draw(); },
        layerLocked: item => !layerOf(item)?.visible || !!layerOf(item)?.locked,
        ownerId: () => state.activeWorldId || '', documentId: () => node('map-document-select')?.value || '',
        confirm: requestConfirmation, message, validateStructure: value => structureTools.validate(value, studio.catalog),
        libraryChanged: () => structureLibrary?.refresh()}) || null;
      structureLinks?.init();
      const artworkTools = isNode ? require('./render-artwork-library.js') : globalThis.AtlasArtworkLibrary;
      artworkLibrary = artworkTools.create({document: doc, request, URL: urls,
        capture: () => assets().find(asset => asset.id === artId), owner: () => studio.appearance,
        selectionKey: () => [...selection].sort().join(','), canTexture: canTextureArtwork,
        onUse: useLibraryArtwork, confirm: requestConfirmation, ownerId: () => state.activeWorldId || ''});
      artworkLibrary.init();
      symbolPacks = artworkTools.createSymbolPacks?.({document: doc, request, onUse: useLibraryArtwork,
        confirm: requestConfirmation, current: () => studio.appearance?.symbol_pack ?? null}) || null;
      symbolPacks?.init();
      const fontTools = isNode ? require('./author-fonts.js') : globalThis.AtlasAuthorFonts;
      // The page's one font manager: the same panel also opens as a dialog elsewhere.
      authorFontsShared = typeof fontTools?.shared === 'function';
      authorFonts = (authorFontsShared ? fontTools.shared(doc, {request, confirm: requestConfirmation}) : fontTools?.createManager?.({document: doc, request, confirm: requestConfirmation})) || null;
      authorFonts?.init();
      const styleLibraryTools = isNode ? require('./render-style-library.js') : globalThis.AtlasStyleLibrary;
      styleLibrary = styleLibraryTools?.create({document: doc, request, URL: urls,
        copied: () => copiedStyle, onUse: useSavedStyle, confirm: requestConfirmation}) || null;
      styleLibrary?.init();
      clipPanel = clipTools.panel({document: doc, appearance: () => studio.appearance, objects, chosen, current, blocked, draw,
        selectedGroupId, change, uuid: () => crypto.randomUUID(),
        geometry: item => clipTools.geometryOf(item, value => paths(value, studio.catalog), transforms.toSheet, canvasHeight(), curves.sample)});
      clipPanel.init();
      layerTree = treeTools.panel({document: doc, appearance: () => studio.appearance, objects, layers: drawingLayers, visible, locked,
        symbol: item => studio.catalog.object_symbols[item.kind]?.label || item.kind, selection: () => [...selection],
        activeLayer: () => activeLayer, setActiveLayer: id => { cancelDrawing(); activeLayer = id; render(); },
        select: id => { select(id); fields(); draw(); }, selectGroup: id => selectNamedGroup(id), change, uuid: () => crypto.randomUUID()});
      layerTree.init();
      listen('render-object-reference-snap', 'change', syncReferenceLines);
      paintingPanel = paintingTools?.editor({document: doc, studio, canvas, canvasHeight, activeLayer: () => activeLayer,
        drawingLayers, shownFloor, change, message, redraw: draw, requestConfirmation,
        request, ownerId: () => state.activeWorldId || '', renderOptions: backdropOptions}) || null;
      paintingPanel?.init();
      initDrawingLayers();
      initLighting();
      initSceneSun();
      alive = true;
      if (doc.defaultView?.ResizeObserver) {
        resizeObserver = new doc.defaultView.ResizeObserver(() => { layout = null; draw(); });
        resizeObserver.observe(canvas());
      }
      listen('render-kit-panel', 'toggle', renderStarterKit);
      listen('render-kit-collection', 'change', () => {
        const select=node('render-kit-category');select.replaceChildren();
        const categories={all:'All pieces',...structureTools.kitCollections[node('render-kit-collection').value].categories};
        for(const [value,label] of Object.entries(categories)){const option=doc.createElement('option');option.value=value;option.textContent=label;select.append(option);}
        renderStarterKit();
      });
      listen('render-kit-category', 'change', renderStarterKit);
      listen('render-kit-palette', 'change', renderStarterKit);
      listen('render-kit-grid', 'click', loadStarterKit);
      renderStarterKit();
      listen('render-structure-import', 'change', loadStructure);
      listen('btn-structure-export', 'click', exportStructure);
      listen('btn-structure-clear', 'click', clearStructure);
      listen('btn-structure-center', 'click', () => placeStructure(50, 50));
      listen('btn-structure-place', 'click', () => {
        if (!structure) return;
        cancelDrawing(); node('render-object-mode').value = 'structure'; structureStatus();
        revealCanvas({block: 'center', behavior: 'instant'}); canvas().focus({preventScroll: true});
      });
      listen('render-object-search', 'input', () => { listPage = 0; renderObjectList(); });
      listen('render-object-filter', 'change', () => { listPage = 0; renderObjectList(); });
      listen('btn-object-prev', 'click', () => { listPage--; renderObjectList(); });
      listen('btn-object-next', 'click', () => { listPage++; renderObjectList(); });
      listen('btn-object-reveal', 'click', () => { revealSelected(); showOnCanvas(current()); });
      listen('btn-scene-create', 'click', createScene);
      listen('render-scene-template', 'change', () => {
        const row = node('render-scene-season-row');
        if (row) row.hidden = node('render-scene-template').value !== 'place';
      });
      listen('render-scene-canvas', 'change', () => {
        const custom = node('render-scene-canvas').value === 'custom';
        if (node('render-scene-ratio-label')) node('render-scene-ratio-label').hidden = !custom;
        if (custom) node('render-scene-ratio')?.focus();
      });
      listen('btn-scene-apply', 'click', () => {
        const value = {};
        for (const key of Object.keys(studio.catalog.scene_defaults)) value[key] = node(`render-scene-${key}`).value;
        if (value.canvas === 'custom') value.canvas = (node('render-scene-ratio')?.value || '').trim();
        try {
          const clean = sceneTools.validate(value, studio.catalog.scene_defaults);
          change(() => { studio.appearance.scene = clean; }, 'change scene canvas');
        } catch (error) {
          node('render-scene-status').textContent = error.message;
        }
      });
      listen('render-art-upload', 'change', importArt);
      listen('render-art-search', 'input', renderArt);
      listen('render-art-pack-filter', 'change', renderArt);
      listen('render-art-usage', 'change', renderArt);
      listen('btn-art-prune', 'click', () => {
        const used = usedArt(), unused = assets().filter(asset => !used.has(asset.id));
        if (!unused.length) return;
        const candidates = new Set(unused.map(asset => asset.id)), owner = state.activeWorldId, appearance = studio.appearance;
        confirmThen({title: unused.length === 1 ? uiText('Remove 1 unused art assets?') : uiText('Remove {count} unused art assets?', {count: unused.length}), description: 'Used stamps and textures are kept, including hidden objects. Undo restores the removed library entries.', confirmLabel: 'Remove unused'},
          () => { if (!alive || owner !== state.activeWorldId || appearance !== studio.appearance) return; change(() => {
            const currentUsed = usedArt();
            studio.appearance.assets = assets().filter(asset => currentUsed.has(asset.id) || !candidates.has(asset.id));
          }); });
      });
      listen('render-art-list', 'change', event => { artId = event.target.value; renderArt(); });
      listen('btn-art-update', 'click', () => {
        const art = assets().find(a => a.id === artId);
        if (!art) return;
        const updated = {...art};
        for (const key of ['name', 'pack', 'tags']) updated[key] = node(`render-art-${key}`).value;
        try {
          artTools.validate([updated]);
          change(() => Object.assign(art, updated), 'edit artwork asset details');
        } catch (error) {
          node('render-art-status').textContent = error.message;
        }
      });
      listen('btn-art-export', 'click', exportArtPack);
      listen('render-art-import', 'change', importArtPack);
      listen('btn-art-delete', 'click', () => {
        if (objects().some(o => o.asset === artId || o.texture === artId)) {
          node('render-art-status').textContent = uiText('This art is used by an object. Remove those objects or their texture before deleting it.');
          return;
        }
        const art = assets().find(a => a.id === artId);
        if (!art) return;
        confirmThen({
          eyebrow: 'Render Studio',
          title: uiText('Remove the art “{name}”?', {name: art.name || art.id}),
          description: 'It leaves this recipe. Import the file again to bring it back.',
          confirmLabel: 'Remove art',
        }, () => change(() => { studio.appearance.assets = assets().filter(a => a.id !== artId); }, 'remove artwork asset'));
      });
      listen('btn-art-place', 'click', () => {
        const art = assets().find(a => a.id === artId);
        if (!art) return;
        if (objects().length >= MAX_OBJECTS) {
          message(uiText('A composition can contain up to {count} objects.', {count: MAX_OBJECTS})); return;
        }
        change(() => selectNewObject(newObject('art', {asset: art.id, name: art.name, size: 8})), 'place imported artwork');
      });
      listen('render-object-zoom', 'change', event => {
        canvas().style.width = `${Number(event.target.value) * 100}%`;
        layout = null;
        // The observer draws the resized sheet before paint, after the wheel
        // handler has anchored the viewport. Measuring it here forced a second
        // layout and drew all of the same ink twice for a single zoom.
        if (!resizeObserver) draw();
        syncZoomButtons();
      });
      const zoom = node('render-object-zoom');
      const syncZoomButtons = () => {
        if (node('btn-object-zoom-out')) node('btn-object-zoom-out').disabled = zoom.selectedIndex <= 0;
        if (node('btn-object-zoom-in')) node('btn-object-zoom-in').disabled = zoom.selectedIndex >= zoom.options.length - 1;
      };
      for (const [id, step] of [['btn-object-zoom-out', -1], ['btn-object-zoom-in', 1], ['btn-object-zoom-fit', 0]]) {
        listen(id, 'click', () => {
          zoom.selectedIndex = step ? clamp(zoom.selectedIndex + step, 0, zoom.options.length - 1)
            : [...zoom.options].findIndex(option => option.value === '1');
          zoom.dispatchEvent(new Event('change', {bubbles: true}));
          if (!step) { node('render-object-viewport').scrollLeft = 0; node('render-object-viewport').scrollTop = 0; }
        });
      }
      /* The whole sheet, when at 100% it is taller than its window: a square
         scene fitted to the window's width ran on below it, and Zoom out was
         disabled there (hands-on report). The choice comes first, so Zoom
         out reaches it, and follows the window's size. */
      function syncWholeSheet() {
        const port = node('render-object-viewport');
        if (!zoom || !studio.appearance?.scene || !port?.clientWidth || !port.clientHeight) return;
        const fit = Math.floor(Math.min(1, (port.clientHeight - 4) / (port.clientWidth * canvasHeight() / 1000)) * 100) / 100;
        let whole = zoom.querySelector('option[data-whole-sheet]');
        if (fit >= .95) {
          if (whole) {
            const shown = whole.selected;
            whole.remove();
            if (shown) { zoom.value = '1'; zoom.dispatchEvent(new Event('change', {bubbles: true})); }
          }
        } else {
          if (!whole) {
            whole = doc.createElement('option');
            whole.dataset.wholeSheet = '';
            whole.dataset.i18n = 'Whole sheet';
            whole.textContent = uiText('Whole sheet');
            zoom.prepend(whole);
          }
          if (!(Math.abs(Number(whole.value) - fit) <= .005)) {
            whole.value = String(fit);
            if (whole.selected) zoom.dispatchEvent(new Event('change', {bubbles: true}));
          }
        }
        syncZoomButtons();
      }
      if (zoom && doc.defaultView?.ResizeObserver) {
        let fittedHeight;
        wholeSheetObserver = new doc.defaultView.ResizeObserver(entries => {
          if (!studio.appearance?.scene) return;
          // Zoom resizes the SVG on every wheel frame. Its fit depends only
          // on the viewport and the sheet's aspect, so avoid measuring the
          // freshly painted SVG again when those are unchanged.
          const height = canvasHeight();
          if (height === fittedHeight && entries.every(entry => entry.target === canvas())) return;
          fittedHeight = height;
          syncWholeSheet();
        });
        for (const element of [node('render-object-viewport'), canvas()]) if (element) wholeSheetObserver.observe(element);
      }
      if (zoom) syncZoomButtons();
      listen('render-object-snap', 'change', draw);
      if (node('render-object-kind-search')) {
        listen('render-object-kind-search', 'input', renderStampChoices);
        listen('render-object-kind', 'change', syncFavourite);
        listen('btn-object-kind-favourite', 'click', toggleFavourite);
      }
      if (node('render-object-grid-snap')) {
        node('render-object-grid-snap').checked = sceneEditorChoices().gridSnap === true;
        listen('render-object-grid-snap', 'change', () => { rememberSceneEditor({gridSnap: node('render-object-grid-snap').checked}); draw(); });
      }
      listen('render-object-viewport', 'scroll', viewMoved);
      listen('render-object-mode', 'change', () => { cancelStylePreview(); cancelReferenceAlignment(); finishTransform(true); if (drag && drag.ring !== null) endDrag({pointerId:drag.id,stopPropagation(){}},true); cancelDrawing(); structureStatus(); sightModeChanged(); draw(); });
      listen('btn-anchor-move', 'click', moveAnchorTo);
      listen('btn-handle-in-apply', 'click', () => moveHandleTo(0));
      listen('btn-handle-out-apply', 'click', () => moveHandleTo(1));
      listen('render-handle-link', 'change', event => {
        const item = current();
        if (!item || locked(item) || !(item.rings?.length ? item.ring_handles?.[activeRing]?.length : item.handles?.length)) return;
        const linked = event.target.checked;
        if (change(() => {
          if(item.rings?.length){
            const flags=item.ring_linked_handles ? clone(item.ring_linked_handles) : item.rings.map(()=>[]);
            flags[activeRing]=flags[activeRing].length ? flags[activeRing] : item.rings[activeRing].map(()=>false);
            flags[activeRing][activeVertex]=linked;
            const clean=curves.validateRingLinks(flags,item.ring_handles,item.rings);
            if(clean.length)item.ring_linked_handles=clean;else delete item.ring_linked_handles;
            return;
          }
          const flags = item.linked_handles ? [...item.linked_handles] : item.points.map(() => false);
          flags[activeVertex] = linked;
          if (flags.some(Boolean)) item.linked_handles = flags;
          else delete item.linked_handles;
        }, linked ? 'link future tangent moves' : 'unlink tangent moves')) {
          fields(); draw();
          node('render-curve-status').textContent = linked
            ? uiText('Future moves link these tangents. Existing handles stay where they are.')
            : uiText('Handles move independently. Existing handles stay where they are.');
        }
      });
      listen('render-curve-ring', 'change', event => {
        if (drag) endDrag({pointerId:drag.id,stopPropagation(){}},true);
        activeRing = Number(event.target.value); activeVertex = 0; fields(); draw();
      });
      listen('render-curve-anchor', 'change', event => {
        activeVertex = Number(event.target.value);
        fields();
        draw();
      });
      for (const [id, action] of [['btn-curve-smooth', 'smooth'], ['btn-curve-straight', 'straight'], ['btn-curve-split', 'split'], ['btn-curve-remove', 'remove']]) {
        listen(id, 'click', () => {
          const item = current();
          if (item?.rings?.length) {
            if (locked(item)) return;
            try {
              if (action === 'split' && objects().reduce((n, value) => n + (value.rings || []).reduce((n, ring) => n + ring.length, 0), 0) >= 8192)
                throw Error(uiText('Composition compound polygons are limited to 8192 anchors.'));
              const edited = clone(item), ring = activeRing, anchor = activeVertex, curvedRing = !!item.ring_handles?.[ring]?.length;
              if(action==='smooth'||action==='straight')curves.curveRing(edited,ring,action==='straight');
              else if (action === 'split') curves.splitRing(edited, ring, anchor);
              else curves.removeRingAnchor(edited, ring, anchor);
              if (change(() => { curves.commitRings(item,edited); }, action + ' ring geometry')) {
                activeVertex = action === 'split' ? anchor + 1 : Math.min(anchor, edited.rings[ring].length - 1);
                node('render-object-mode').value = 'vertices'; fields(); draw();
                node('render-curve-status').textContent = action === 'smooth' || action === 'straight'
                  ? uiText(action==='smooth'?'Ring {ring} bounded cubic handles enabled. Undo restores the ring.':'Ring {ring} made straight. Undo restores the ring.', {ring: ring + 1}) : action === 'split'
                  ? uiText(curvedRing ? 'Ring {ring} segment after anchor {anchor} split at its curve midpoint; both halves keep the curve. Undo restores the ring.' : 'Ring {ring} segment after anchor {anchor} split at its straight midpoint. Undo restores the ring.', {ring: ring + 1, anchor: anchor + 1})
                  : uiText(curvedRing ? 'Ring {ring} anchor {anchor} removed; one fitted curve now joins its neighbours. Undo restores the ring.' : 'Ring {ring} anchor {anchor} removed. Undo restores the ring.', {ring: ring + 1, anchor: anchor + 1});
              }
            } catch (error) { node('render-curve-status').textContent = error.message; }
            return;
          }
          if (!item || locked(item) || !DRAWING_KINDS.includes(item.kind) || !item.points.length) return;
          change(() => {
            if (action === 'smooth') item.handles = curves.smooth(item);
            else if (action === 'straight') { item.handles = []; delete item.linked_handles; }
            else curves[action](item, activeVertex);
          });
          node('render-object-mode').value = 'vertices';
          fields();
          draw();
        });
      }
      listen('btn-boolean-shapes', 'click', () => {
        const values=chosen();
        try {
          if(values.some(item=>locked(item)||!visible(item)))throw Error(uiText('Choose visible, unlocked polygons.'));
          const ids=new Set(values.map(item=>item.id));
          if((studio.appearance.structure_links||[]).some(link=>link.members.some(member=>ids.has(member.id))))throw Error(uiText('Unlink these polygons from their structure before combining them.'));
          const operation=node('render-boolean-op').value,result=curves.booleanObjects(values,operation,canvasHeight());
          if(objects().length-values.length+result.length>MAX_OBJECTS)throw Error(uiText('Boolean result exceeds the object limit.'));
          const at=objects().findIndex(item=>ids.has(item.id));
          result.forEach(item=>{item.id=crypto.randomUUID();});
          if(change(()=>{
            const remaining=objects().filter(item=>!ids.has(item.id));remaining.splice(at,0,...result);studio.appearance.objects=remaining;
            selection.clear();result.forEach(item=>selection.add(item.id));selected=result[0]?.id||'';
          },'Boolean '+operation)){
            const traced=values.some(item=>item.handles?.length||item.ring_handles?.some(h=>h.length))?' '+uiText('Curves were traced as short straight edges, so the result is straight-edged.'):'';
            fields();draw();node('render-curve-status').textContent=(result.some(item=>item.rings?.length)
              ? uiText('{operation}: one compound polygon with {count} rings; holes stay transparent.',{operation,count:result[0].rings.length})
              : uiText('{operation}: {count} polygon part(s).',{operation,count:result.length}))+traced+' '+uiText('Undo restores the originals.');
          }
        }catch(error){node('render-curve-status').textContent=error.message;}
      });
      listen('btn-mask-clear', 'click', () => {
        const item = current();
        if (!item || locked(item) || !item.masks.length) return;
        confirmThen({
          eyebrow: 'Render Studio',
          title: item.masks.length === 1 ? uiText('Clear 1 mask on this object?') : uiText('Clear {count} masks on this object?', {count: item.masks.length}),
          description: 'The object shows whole again. Undo brings the masks back.',
          confirmLabel: 'Clear masks',
        }, () => change(() => { item.masks = []; }, 'clear object mask'));
      });
      listen('btn-object-finish', 'click', finishDrawing);
      listen('btn-object-cancel', 'click', cancelDrawing);
      listen('btn-object-select-all', 'click', () => {
        selection.clear();
        objects().filter(o=>visible(o)&&groupTools.inside(o,groupScope)).forEach(o => selection.add(o.id));
        selected = [...selection].at(-1) || '';
        render();
      });
      listen('btn-pivot-pick','click',pickPivot);
      listen('btn-pivot-selection','click',()=>{const box=transforms.frame(chosen(),canvasHeight());if(box){const at=transforms.worldPoint(box,{x:box.cx,y:box.cy});setPivot({x:at.x/10,y:at.y/yScale()});}});
      listen('btn-pivot-canvas','click',()=>setPivot({x:50,y:50}));
      listen('btn-pivot-apply','click',()=>{const x=node('render-pivot-x').value,y=node('render-pivot-y').value;if(!x.trim()||!y.trim()){pivotStatus(uiText('Enter both pivot percentages.'));return;}setPivot({x:Number(x),y:Number(y)});});
      listen('btn-pivot-reset','click',()=>{if(transformDrag)finishTransform(true);customPivot=null;pickingPivot=false;draw();pivotStatus(uiText('Automatic origins restored.'));});
      listen('render-pivot-keep','change',event=>{if(customPivot)pivotScope=JSON.stringify([state.activeWorldId,event.target.checked?'kept':[...selection].sort(),event.target.checked?'':groupScope,canvasHeight()]);pivotStatus(event.target.checked?uiText('The pivot stays put when the selection changes, until you reset it or change the canvas.'):uiText('The pivot resets when the selection changes.'));});
      listen('btn-selection-transform', 'click', transformSelection);
      listen('render-arrange-target','change',syncArrangement);
      for(const action of ARRANGE_ACTIONS)listen('btn-arrange-'+action,'click',()=>arrangeSelection(action));
      listen('render-group-search','input',()=>{groupPage=0;renderGroupNavigator();});
      listen('render-group-tree','click',event=>{const row=event.target.closest('[data-group-id]');if(!row)return;const id=row.dataset.groupId;groupFocus=id;if(event.target.closest('[data-group-toggle]'))toggleGroupRow(id);else{selectNamedGroup(id);focusGroupRow(id);}});
      listen('render-group-tree','focusin',event=>{const row=event.target.closest('[data-group-id]');if(row)groupFocus=row.dataset.groupId;});
      listen('render-group-tree','keydown',groupTreeKey);
      listen('btn-group-expand','click',()=>{collapsedGroups.clear();renderGroupNavigator();});
      listen('btn-group-collapse','click',()=>{for(const row of groupTreeView().rows)if(row.children)collapsedGroups.add(row.id);groupPage=0;renderGroupNavigator();});
      listen('btn-group-reveal','click',()=>revealGroupRow(selectedGroupId()));
      listen('btn-group-prev','click',()=>{groupPage--;renderGroupNavigator();});
      listen('btn-group-next','click',()=>{groupPage++;renderGroupNavigator();});
      listen('render-group-parent-search','input',()=>renderGroupParents());
      listen('render-group-parent','change',()=>{node('btn-group-move').disabled=!selectedGroupId()||!node('render-group-parent').value;});
      listen('btn-group-move','click',()=>{const choice=node('render-group-parent').value;if(choice)moveArtworkGroup(selectedGroupId(),choice==='root:'?'':choice.slice(6));});
      listen('render-group-tree','dragstart',startGroupMove);
      listen('render-group-controls','dragover',overGroupDrop);
      listen('render-group-controls','drop',finishGroupDrop);
      listen('render-group-controls','dragleave',event=>{const target=groupDropTarget(event);if(target&&!target.contains(event.relatedTarget))target.removeAttribute('data-group-drop');});
      listen('render-group-controls','dragend',()=>{if(groupMoveDrag){const error=groupMoveDrag.lastError;groupMoveDrag=null;clearGroupDrop();node('render-group-move-status').textContent=error||uiText('Group move cancelled. No artwork changed.');}});
      listen('btn-group-name','click',renameSelectedGroup);
      listen('render-group-hidden','change',event=>setGroupFlag('visible',event.target.checked));
      listen('render-group-locked','change',event=>setGroupFlag('locked',event.target.checked));
      listen('render-group-opacity','change',event=>setGroupLook('opacity',event.target.value));
      listen('render-group-blend','change',event=>setGroupLook('blend',event.target.value));
      listen('render-group-name','keydown',event=>{if(event.key==='Enter'){event.preventDefault();event.stopPropagation();renameSelectedGroup();}});
      listen('btn-style-copy','click',copyStyle);
      listen('btn-style-clear','click',()=>{copiedStyle=null;stylePreview=null;node('render-style-values').replaceChildren();styleStatus(uiText('Copied style cleared.'));syncStyle();draw();});
      listen('btn-style-preview','click',previewStyle);
      listen('btn-style-apply','click',applyStyle);
      listen('btn-style-cancel','click',cancelStylePreview);
      for(const key of Object.keys(styleTools.FIELDS))listen('render-style-'+key,'change',()=>{cancelStylePreview();syncStyle();});
      listen('render-style-preview-controls','keydown',event=>{if(event.key==='Escape'){event.preventDefault();event.stopPropagation();cancelStylePreview();canvas().focus({preventScroll:true});}});
      listen('btn-group-enter','click',enterGroup);
      listen('btn-group-parent','click',()=>leaveGroup());
      listen('btn-group-root','click',()=>leaveGroup(true));
      listen('btn-object-group', 'click', () => {
        if(blocked()){message(uiText('Select unlocked objects to group.'));return;}
        change(()=>{studio.appearance.objects=groupTools.group(objects(),chosen(),groupScope,crypto.randomUUID());},'group artwork');
      });
      listen('btn-object-ungroup', 'click', () => {
        if(blocked()||!chosen().some(o=>groupTools.key(o,groupScope.length)))return;
        change(()=>{studio.appearance.objects=groupTools.ungroup(objects(),chosen(),groupScope);},'ungroup artwork');
      });
      listen('btn-reference-left','click',()=>rotateReference(-90));
      listen('btn-reference-right','click',()=>rotateReference(90));
      listen('btn-reference-align','click',()=>startReferenceAlignment());
      listen('btn-reference-geographic','click',()=>startReferenceAlignment(true));
      listen('btn-reference-geographic-point','click',geographicPoint);
      listen('btn-reference-clear-geographic','click',()=>{const ref=currentReference();if(ref?.calibration&&!lockedReference()&&change(()=>{setCurrentReference(referenceTools.uncalibrated(ref));}))referenceStatus(uiText('Geographic control points cleared. Image placement unchanged; Undo restores calibration.'));});
      listen('btn-reference-align-back','click',backReferencePoint);
      listen('btn-reference-align-add','click',addReferencePoint);
      listen('btn-reference-align-apply','click',applyReferenceAlignment);
      listen('btn-reference-align-cancel','click',()=>cancelReferenceAlignment());
      listen('render-reference-alignment','keydown',event=>{if(event.key==='Escape'){event.preventDefault();event.stopPropagation();cancelReferenceAlignment();canvas().focus({preventScroll:true});}});
      listen('render-reference-import','change',event=>importReference(event));
      listen('render-reference-add','change',event=>importReference(event,true));
      listen('btn-reference-up','click',()=>moveReference(1));
      listen('btn-reference-down','click',()=>moveReference(-1));
      listen('render-reference-list','click',event=>{const button=event.target.closest?.('[data-reference-choose]');if(button)chooseReference(Number(button.dataset.referenceChoose));});
      listen('render-reference-list','change',event=>{const box=event.target;if(box?.dataset?.referenceFlag)flagReference(Number(box.dataset.referenceIndex),box.dataset.referenceFlag,box.checked);});
      for(const id of ['render-reference-projection','render-reference-method','render-reference-meridian'])listen(id,'change',recalibrate);
      listen('btn-reference-apply','click',applyReference);
      listen('btn-reference-fit','click',()=>{const ref=currentReference();if(ref&&!lockedReference())change(()=>{setCurrentReference(referenceTools.fit(ref,canvasHeight()));});});
      listen('btn-reference-remove','click',()=>{if(lockedReference())return;referenceLoad++;placingReference=false;if(currentReference())change(()=>{setCurrentReference(null);},'remove reference map');referenceStatus(uiText('Reference removed. Undo restores it.'));});
      listen('btn-reference-place','click',()=>{if(!currentReference()||lockedReference())return;finishTransform(true);pickingPivot=false;placingReference=true;draw();canvas().focus?.({preventScroll:true});revealCanvas();referenceStatus(uiText('Click the canvas to position the reference centre. Escape cancels.'));});
      listen('btn-object-background', 'click', loadBackground);
      listen('btn-render-editable-terrain', 'click', generateEditableTerrain);
      listen('btn-render-editable-terrain-refresh', 'click', refreshEditableTerrain);
      listen('btn-object-add', 'click', () => add());
      listen('render-object-list', 'change', event => {
        select(event.target.value, node('render-object-multi').checked);
        fields();
        // Picking from the list skips the full render since 11c18c31e, but it
        // still notices a rebuild made since: the terrain vectors' follow offer.
        syncEditableTerrain();
        draw();
      });
      listen('render-object-lock', 'change', event => {
        if (current() && !chosen().some(o => layerOf(o)?.locked)) change(() => { chosen().forEach(o => { o.locked = event.target.checked; }); }, event.target.checked ? 'lock artwork' : 'unlock artwork');
      });
      listen('btn-object-apply', 'click', applyFields);
      listen('render-object-across', 'input', () => sizeFromUnits('across'));
      listen('render-object-down', 'input', () => sizeFromUnits('down'));
      for (const id of ['render-object-size', 'render-object-aspect']) listen(id, 'input', showSceneSize);
      listen('btn-dungeon-generate', 'click', generateDungeon);
      listen('render-dungeon-brief', 'keydown', event => { if (event.key === 'Enter') { event.preventDefault(); generateDungeon(); } });
      listen('btn-object-delete', 'click', () => {
        if (!current() || blocked()) return;
        const count = chosen().length;
        confirmThen({
          eyebrow: 'Render Studio',
          title: count === 1 ? uiText('Delete “{name}”?', {name: current().name || uiText('this object')}) : uiText('Delete {count} objects?', {count}),
          description: 'Undo brings them back.',
          confirmLabel: count === 1 ? 'Delete object' : 'Delete objects',
        }, deleteSelection);
      });
      listen('btn-object-copy', 'click', copySelection);
      listen('btn-object-up', 'click', () => restack(1));
      listen('btn-object-down', 'click', () => restack(-1));
      if (!history) for (const [id, from, to] of [['btn-object-undo', undo, redo], ['btn-object-redo', redo, undo]]) {
          listen(id, 'click', () => {
            if (!from.length) return;
            to.push(snapshot());
            restore(from.pop());
            commit();
          });
        }
      for (const type of ['mousedown', 'click', 'dblclick']) listen('render-object-canvas', type, event => event.stopPropagation());
      listen("render-object-canvas", "canvas-command", deskCommand);
      listen('render-object-canvas', 'pointerdown', onPointerDown);
      listen('render-object-canvas', 'pointermove', onPointerMove);
      listen('render-object-canvas', 'pointerup', event => endDrag(event));
      listen('render-object-canvas', 'pointercancel', event => endDrag(event, true));
      listen('render-object-canvas', 'keydown', onKeyDown);
      listen('render-object-canvas', 'lostpointercapture', event => { if(transformDrag?.id===event.pointerId) finishTransform(true); if(drag?.id===event.pointerId||maskDrag?.id===event.pointerId||layerMaskDrag?.id===event.pointerId||lightDrag?.id===event.pointerId||boxSelect?.id===event.pointerId)endDrag(event,true); });
    }

    function dispose() {
      drawings.delete(canvas());
      transformDrag = null;
      maskDrag = null; layerMaskDrag = null; lightDrag = null;
      artworkLibrary?.dispose(); artworkLibrary = null;
      symbolPacks?.dispose(); symbolPacks = null;
      if (!authorFontsShared) authorFonts?.dispose();
      authorFonts = null;
      structureLibrary?.dispose(); structureLibrary = null;
      structureLinks?.dispose(); structureLinks = null;
      styleLibrary?.dispose(); styleLibrary = null;
      clipPanel?.dispose(); clipPanel = null;
      layerTree?.dispose(); layerTree = null;
      paintingPanel?.dispose(); paintingPanel = null;
      copiedStyle=null;stylePreview=null;
      alive = false; planRequest++; referenceLoad++; terrainRequest++; placingReference=false; referenceAlignment=null;
      structure = null; structureSource = null; structureLoad++;
      cancelFrame();
      drawn.clear();
      tiles?.clear();
      if (tiles) sheet.backdrop(null);
      picks = null;
      loading++;
      resizeObserver?.disconnect();
      resizeObserver = null;
      wholeSheetObserver?.disconnect();
      wholeSheetObserver = null;
      listeners.splice(0).forEach(([el, type, fn]) => el.removeEventListener(type, fn));
      if (background) urls.revokeObjectURL(background);
      background = null;
    }

    /* An object's frame in sheet percentages, for lettering placed beside
       it: the same rotated authoring frame snapping and alignment use. */
    function frameOf(id) {
      const item = (studio.appearance?.objects || []).find(o => o.id === id);
      if (!item) return null;
      const box = transforms.bounds([item], canvasHeight()), h = canvasHeight();
      return {left: box.left / 10, right: box.right / 10, cx: box.cx / 10,
        top: box.top / h * 100, bottom: box.bottom / h * 100, cy: box.cy / h * 100};
    }

    return {init, objectCopies, keeper, timeOfDay: applyTimeOfDay, timeOfDayNow, lightFires: lightTheFires,
      dragging: () => Boolean(drag || transformDrag || boxSelect || roomDrag || lightDrag || maskDrag || layerMaskDrag),
      siteSvg: () => sceneTools.siteSvg(objects().filter(item => layerOf(item).visible), sceneSpec(), canvasHeight()),
      generateCave: kind => sceneTools.CAVE_FLOOR[kind] ? caveLayout(undefined, kind) : false,
      async generateSite({worldId, articleId, kind}) {
        if (kind === 'cave') return caveLayout(sceneTools.sitePlan(worldId, articleId, kind).seed);
        const sceneId = state.activeWorldId;
        let ground;
        try { ground = (await placeLayout()).ground.ground; }
        catch (error) { message(error.message); return false; }
        if (state.activeWorldId !== sceneId) return false;
        return generateDungeon(sceneTools.sitePlan(worldId, articleId, kind, ground));
      }, render: () => render(), refresh: () => { if (!committing) render(); }, retainHistoryContext, restorePositions, frameOf,
      // Captions copy one explicitly selected ring, never a compound walk.
      captionRing(id) {
        const item=current();
        return item?.id===id && item.rings?.[activeRing] ? {index:activeRing,count:item.rings.length,anchors:item.rings[activeRing].length} : null;
      },
      // Another view of the sheet (the isometric picture) picks an object.
      selectObject(id) { if (!objects().some(o => o.id === id)) return false; select(id); fields(); draw(); return true; },
      // ... or drags it (sheet percent): the plan's own move, with its
      // group, one undo step. False when nothing moved (locked, or gone).
      moveObject(id, dx, dy) {
        if (!objects().some(o => o.id === id) || !Number.isFinite(dx) || !Number.isFinite(dy)) return false;
        if (!selection.has(id)) select(id);
        if (blocked()) { message(uiText('Locked artwork stays where it is. Unlock it in the plan to move it.')); return false; }
        const moved = change(() => {
          for (const item of chosen()) {
            item.x = Math.round(clamp(item.x + dx, 0, 100) * 10) / 10;
            item.y = Math.round(clamp(item.y + dy, 0, 100) * 10) / 10;
          }
        }, 'move artwork in isometric', true, new Set(selection));
        if (moved) fields();
        return moved;
      },
      resetHistory() { undo.length = redo.length = 0; signature = null; }, dispose};
  }

  return {validate, validateLayers, validateGroups, pairEditedStairs, debug, pick, compositeChain, groupState, layeredObjects, fieldRefusal, DEFAULT_LAYERS, MAX_LAYERS, create, CAPTION_PATH_KINDS, MAX_OBJECTS, PAGE_SIZE, packSettings};
}));
