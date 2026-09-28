/* Original vector decorations, with bounded per-composition undo history. */
(function (root, factory) {
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasRenderObjects = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';
  const clone = value => JSON.parse(JSON.stringify(value));
  const MAX_OBJECTS = 1000, PAGE_SIZE = 200;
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
  const numericKeys = ['name', 'x', 'y', 'size', 'aspect', 'angle', 'opacity', 'width', 'stroke',
    'shadow', 'shadow_blur', 'shadow_x', 'shadow_y', 'shadow_color', 'blur', 'height'];
  const NUMERIC_LIMITS = [['x', 0, 100], ['y', 0, 100], ['size', .25, 100], ['aspect', .25, 4],
    ['angle', -180, 180], ['opacity', 0, 1], ['width', .25, 40], ['shadow', 0, 1],
    ['shadow_blur', 0, 20], ['shadow_x', -30, 30], ['shadow_y', -30, 30], ['blur', 0, 20],
    ['height', 0, 500]];
  const DRAWING_KINDS = ['path', 'polygon'];
  const CAPTION_PATH_KINDS = ['path', 'polygon', 'line', 'ellipse'];
  const clamp = (value, lo, hi) => Math.max(lo, Math.min(hi, value));
  const clampUnit = value => clamp(value, -1, 1);
  const isNumeric = value => ['number', 'string'].includes(typeof value) && String(value).trim() !== '' && Number.isFinite(Number(value));

  function paths(item, catalog) {
    if (DRAWING_KINDS.includes(item.kind) && item.points.length) {
      return [{points: item.points, closed: item.kind === 'polygon', fill: item.kind === 'polygon'}];
    }
    return catalog.object_symbols[item.kind].paths;
  }

  function validate(value, catalog, assets) {
    if (!Array.isArray(value) || value.length > MAX_OBJECTS) throw new Error(`Use at most ${MAX_OBJECTS} map objects.`);
    const ids = new Set(), known = assets ? new Set(assets.map(a => a.id)) : null;
    const result = value.map(raw => {
      if (!raw || typeof raw !== 'object' || Array.isArray(raw)
          || Object.keys(raw).some(k => k !== 'id' && !Object.hasOwn(catalog.object_defaults, k))) {
        throw new Error('Unknown map object option.');
      }
      const item = {...catalog.object_defaults, ...raw};
      if (typeof item.id !== 'string' || !/^[a-zA-Z0-9_-]{1,80}$/.test(item.id) || ids.has(item.id)) {
        throw new Error('Invalid or duplicate map object ID.');
      }
      ids.add(item.id);
      if (!Object.hasOwn(catalog.object_symbols, item.kind)) throw new Error('Unknown map symbol.');
      if (typeof item.name !== 'string' || !item.name.trim() || item.name.length > 80 || /[\x00-\x1f]/.test(item.name)) {
        throw new Error('Objects need a printable name of 1–80 characters.');
      }
      item.name = item.name.trim();
      for (const key of ['visible', 'locked', 'flip']) {
        if (typeof item[key] !== 'boolean') throw new Error('Object flags must be true or false.');
      }
      for (const [key, lo, hi] of NUMERIC_LIMITS) {
        const number = item[key];
        if (!isNumeric(number) || Number(number) < lo || Number(number) > hi) throw new Error(`Invalid object ${key}.`);
        item[key] = Number(number);
      }
      for (const key of ['stroke', 'fill', 'shadow_color']) {
        if (key === 'fill' && item[key] === 'none') continue;
        if (typeof item[key] !== 'string' || !/^#[a-f0-9]{6}$/i.test(item[key])) {
          throw new Error('Object colors need six-digit hex values.');
        }
        item[key] = item[key].toLowerCase();
      }
      for (const key of ['asset', 'texture', 'group', 'layer']) {
        if (typeof item[key] !== 'string' || (item[key] && !/^[a-zA-Z0-9_-]{1,80}$/.test(item[key]))) {
          throw Error(`Invalid object ${key}.`);
        }
      }
      if (typeof item.origin !== 'string'
          || (item.origin && !/^[A-Za-z0-9_.-]{1,40}\/[a-z]{1,16}\/[a-z]{1,16}\/[a-f0-9]{16}$/.test(item.origin))) {
        throw Error('Invalid origin for a vector made from saved terrain.');
      }
      if (!['solid', 'dashed', 'dotted'].includes(item.dash)) throw Error('Unknown line pattern.');
      if (!['auto', 'round', 'butt', 'square'].includes(item.cap)) throw Error('Unknown line end.');
      if (!['round', 'miter', 'bevel'].includes(item.join)) throw Error('Unknown line corner.');
      if (!['closed', 'open', 'locked', 'secret'].includes(item.door_state)) throw Error('Unknown door state.');
      if (!Array.isArray(item.points) || item.points.length > 256) throw Error('Use at most 256 points per drawing.');
      item.points = item.points.map(point => {
        if (!Array.isArray(point) || point.length !== 2 || point.some(v => !isNumeric(v) || Math.abs(Number(v)) > 1)) {
          throw Error('Invalid drawing point.');
        }
        return point.map(Number);
      });
      if (DRAWING_KINDS.includes(item.kind) && item.points.length && item.points.length < (item.kind === 'polygon' ? 3 : 2)) {
        throw Error('The drawing needs more points.');
      }
      item.handles = curves.validate(item.handles, item.kind, item.points);
      if (assets) {
        if ((item.kind === 'art' && !known.has(item.asset)) || (item.texture && !known.has(item.texture))) {
          throw Error('Drawing references missing custom artwork.');
        }
      }
      if (!paintTools.blends.includes(item.blend)) throw Error('Unknown artwork blend mode.');
      item.masks = paintTools.validateMasks(item.masks);
      return item;
    });
    groupTools.validate(result);
    paintTools.checkLimits(result);
    return result;
  }

  const LAYER_DEFAULT = {id: 'base', name: 'Base', visible: true, locked: false, opacity: 1, blend: 'normal', masks: [], level: 0};
  /* A drawing layer's floor in a scene (world/map_objects.py MIN_LEVEL..MAX_LEVEL). */
  const MIN_LEVEL = -5, MAX_LEVEL = 10;
  const floorName = level => level === 0 ? 'Ground floor' : level > 0 ? `Floor ${level} up` : `Cellar ${-level}`;
  const DEFAULT_LAYERS = [LAYER_DEFAULT];
  const MAX_LAYERS = 32;
  function validateLayers(value, items = []) {
    if (!Array.isArray(value) || value.length < 1 || value.length > MAX_LAYERS) throw Error('Use 1–32 drawing layers.');
    const ids = new Set();
    const result = value.map(raw => {
      if (!raw || typeof raw !== 'object' || Array.isArray(raw)
          || !['id','name','visible','locked'].every(key => Object.hasOwn(raw, key))
          || Object.keys(raw).some(key => !Object.hasOwn(LAYER_DEFAULT, key))) throw Error('Unknown drawing layer option.');
      const layer = {...LAYER_DEFAULT, ...raw,
        masks: Object.hasOwn(raw, 'masks') ? raw.masks : []};
      if (typeof layer.id !== 'string' || !/^[a-zA-Z0-9_-]{1,80}$/.test(layer.id) || ids.has(layer.id)) throw Error('Invalid or duplicate drawing layer ID.');
      if (typeof layer.name !== 'string' || !layer.name.trim() || layer.name.length > 80 || /[\x00-\x1f]/.test(layer.name)) throw Error('Drawing layers need a printable name of 1–80 characters.');
      if (typeof layer.visible !== 'boolean' || typeof layer.locked !== 'boolean') throw Error('Drawing layer flags must be true or false.');
      if (!isNumeric(layer.opacity) || Number(layer.opacity) < 0 || Number(layer.opacity) > 1) throw Error('Drawing layer opacity must be from 0 to 1.');
      if (!paintTools.layerBlends.includes(layer.blend)) throw Error('Unknown drawing layer blend mode.');
      layer.opacity = Number(layer.opacity);
      if (!isNumeric(layer.level) || !Number.isInteger(Number(layer.level)) || Number(layer.level) < MIN_LEVEL || Number(layer.level) > MAX_LEVEL) throw Error(`A drawing layer's floor is a whole number from ${MIN_LEVEL} to ${MAX_LEVEL}.`);
      layer.level = Number(layer.level);
      layer.masks = paintTools.validateLayerMasks(layer.masks);
      ids.add(layer.id);
      return {...layer, name: layer.name.trim()};
    });
    if (!ids.has('base') || items.some(item => !ids.has(item.layer ?? 'base'))) throw Error('Drawing references a missing layer.');
    paintTools.checkLayerLimits(result);
    return result;
  }
  /* Hide and Lock set on a whole group, mirroring clean_groups in
     world/map_objects.py: kept only for groups some object still belongs to,
     and only when different from shown and unlocked. Members' own flags are
     never rewritten. */
  const MAX_GROUP_FLAGS = 256;
  const chainOf = item => Array.isArray(item.group_path) && item.group_path.length ? item.group_path : (item.group ? [item.group] : []);
  function validateGroups(value = {}, items = []) {
    if (!value || typeof value !== 'object' || Array.isArray(value) || Object.keys(value).length > MAX_GROUP_FLAGS) throw Error(`Use at most ${MAX_GROUP_FLAGS} group visibility and lock settings.`);
    const present = new Set(items.flatMap(chainOf)), result = {};
    for (const [id, flags] of Object.entries(value)) {
      if (!flags || typeof flags !== 'object' || Object.keys(flags).some(key => !['visible', 'locked', 'opacity', 'blend'].includes(key))
          || ('visible' in flags && typeof flags.visible !== 'boolean') || ('locked' in flags && typeof flags.locked !== 'boolean')) throw Error('Group visibility and lock must be true or false.');
      const opacity = flags.opacity ?? 1, blend = flags.blend ?? 'normal';
      if (typeof opacity !== 'number' || !Number.isFinite(opacity) || opacity < 0 || opacity > 1) throw Error('Group opacity must be a number from 0 to 1.');
      if (!paintTools.layerBlends.includes(blend)) throw Error('Unknown group blend mode.');
      const clean = {visible: flags.visible ?? true, locked: flags.locked ?? false};
      if (opacity !== 1) clean.opacity = opacity;
      if (blend !== 'normal') clean.blend = blend;
      if (present.has(id) && (!clean.visible || clean.locked || 'opacity' in clean || 'blend' in clean)) result[id] = clean;
    }
    return result;
  }
  /* The enclosing groups drawn as one picture, outermost first: only those
     with their own opacity or blend (composite_chain in map_objects.py). */
  function compositeChain(item, groups = {}) {
    return chainOf(item).filter(id => (groups[id]?.opacity ?? 1) !== 1 || (groups[id]?.blend ?? 'normal') !== 'normal');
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

  function create({document: doc, studio, state, changed, renderLayers, message,
                   request, requestConfirmation, settings, history, URL: urls}) {
    const structureTools = isNode ? require('./render-structures.js') : globalThis.AtlasRenderStructures;
    const node = id => doc.getElementById(id);
    const listeners = [], undo = [], redo = [];
    const selection = new Set();
    let artId = '', draft = [], draftKind = 'path', drawing = false, draftBrush = false, draftErase = false;
    let transformDrag = null, copiedStyle = null, stylePreview = null;
    let referenceLoad = 0, placingReference = false, referenceAlignment = null;
    let groupScope = [], groupOwner = null, groupPage = 0, groupFocus = '';
    const collapsedGroups = new Set();
    let groupMoveDrag=null, groupParentSource='';
    let customPivot = null, pickingPivot = false, pivotScope = '', pivotOwner = null;
    let maskDrag = null, layerMaskDrag = null, lightDrag = null, resizeObserver = null, activeVertex = 0, draftCurve = false;
    // Where the line-of-sight check looks from, in canvas units, while that tool is chosen.
    let sightOrigin = null;
    let selected = '', world = null, signature = '', background = null, backgroundSettings = '';
    let loading = 0, alive = true, drag = null, listPage = 0, frame = null;
    let terrainRequest = 0, terrainBusy = false, terrainOwner = '', terrainTracked = null, terrainNotice = 0;
    const view = doc.defaultView;
    const drawn = new Map();
    let structure = null, structureLoad = 0, activeLayer = 'base', activeLight = '', structureLibrary = null, artworkLibrary = null, styleLibrary = null;
    const objects = () => studio.appearance?.objects || [];
    const assets = () => studio.appearance?.assets || [];
    const lighting = () => studio.appearance?.lighting || lightingTools.defaults;
    const sceneSun = () => ({...studio.catalog.scene_sun_defaults,
                             ...(studio.appearance?.scene_sun || {})});
    const currentLight = () => lighting().lights.find(item => item.id === activeLight);
    const chosen = () => objects().filter(item => selection.has(item.id));
    const drawingLayers = () => studio.appearance.object_layers || DEFAULT_LAYERS;
    // The floor the scene shows; every layer says which floor it is on.
    const shownFloor = () => Number(studio.appearance.scene?.level || 0);
    const onShownFloor = layer => Number(layer?.level || 0) === shownFloor();
    const floors = () => [...new Set([0, shownFloor(), ...drawingLayers().map(layer => Number(layer.level || 0))])].sort((a, b) => b - a);
    const layerOf = item => drawingLayers().find(layer => layer.id === (item?.layer ?? 'base'));
    const groupFlags = () => studio.appearance.object_groups || {};
    const groupHidden = item => groupState(item, groupFlags()).hidden;
    const locked = item => item?.locked || layerOf(item)?.locked || (item ? groupState(item, groupFlags()).locked : false);
    const visible = item => item.visible && layerOf(item)?.visible && !groupHidden(item);
    const ordered = () => layeredObjects(objects(), drawingLayers());
    const blocked = () => chosen().some(locked);
    const current = () => objects().find(item => item.id === selected);
    const mode = () => node('render-object-mode').value;
    const canvas = () => node('render-object-canvas');
    const geographic = () => studio.appearance?.scene?.space !== 'local'
      && !studio.layers.some(id => id === 'scene' || id === 'scene_grid');
    const canvasHeight = () => (studio.appearance.scene.space === 'local' || studio.layers.includes('scene') || studio.layers.includes('scene_grid'))
      ? 1000 / sceneTools.aspect(studio.appearance.scene) : 500;
    const yScale = () => canvasHeight() / 100;
    const snapStep = () => {
      const value = Number(node('render-object-snap').value);
      return Number.isFinite(value) && value >= .5 && value <= 10 ? value : 0;
    };
    const snapshot = () => ({
      document: settings(),
      objects: clone(objects()), reference: studio.appearance.reference ? {...studio.appearance.reference} : null, assets: assets().map(asset => ({...asset})), scene: clone(studio.appearance.scene), lighting: clone(lighting()),
      objectLayers: clone(drawingLayers()), objectGroups: clone(groupFlags()), activeLayer, activeLight, layers: [...studio.layers], order: [...studio.layerOrder], selected, selection: [...selection], groupScope: [...groupScope],
    });
    const editorContext = value => ({activeLayer: value.activeLayer, activeLight: value.activeLight, selected: value.selected,
      selection: [...value.selection], groupScope: [...value.groupScope]});
    const fingerprint = () => JSON.stringify([objects(), assets().map(artTools.fingerprint), studio.appearance.scene, lighting(), studio.layers, drawingLayers(), groupFlags(), referenceFingerprint()]);
    function referenceFingerprint(){const ref=studio.appearance.reference;return ref?[ref.name,ref.width,ref.height,ref.source_format,ref.x,ref.y,ref.width_percent,ref.rotation||0,ref.opacity,ref.visible,ref.export,artTools.fingerprint(ref).at(-1),ref.calibration||null]:null;}

    function listen(id, type, fn) {
      const el = node(id);
      if (!el) return;
      el.addEventListener(type, fn);
      listeners.push([el, type, fn]);
    }
    function remember(before, label = 'edit artwork') {
      if (history) {
        const after = snapshot();
        history.record(label, before.document, after.document,
          {before: editorContext(before), after: editorContext(after)});
        return;
      }
      undo.push(before);
      if (undo.length > 40) undo.shift();
      redo.length = 0;
    }
    function commit(includeObjects = true) {
      stylePreview=null;
      referenceAlignment=null;
      if (node('render-arrange-status')) node('render-arrange-status').textContent='';
      if (transformDrag) finishTransform(true);
      if (includeObjects && !studio.layers.includes('objects')) studio.layers.push('objects');
      signature = fingerprint();
      render(); revealSelected(); renderLayers(); changed();
    }
    function restore(value) {
      studio.appearance.scene = value.scene;
      studio.appearance.lighting = value.lighting;
      studio.appearance.object_layers = value.objectLayers; activeLayer = value.activeLayer;
      studio.appearance.object_groups = value.objectGroups || {};
      activeLight = value.activeLight || '';
      studio.layers = value.layers;
      studio.layerOrder = value.order;
      studio.appearance.reference = value.reference;
      studio.appearance.objects = value.objects;
      studio.appearance.assets = value.assets;
      groupScope = value.groupScope || [];
      selected = value.selected;
      selection.clear();
      value.selection.forEach(id => selection.add(id));
    }
    function change(fn, label = 'edit artwork', includeObjects = true) {
      if(drag)endDrag({pointerId:drag.id,stopPropagation(){}},true);
      const before = snapshot();
      try {
        fn();
        studio.appearance.objects = validate(objects(), studio.catalog, assets());
        referenceTools.validate(studio.appearance.reference);
        studio.appearance.lighting = lightingTools.validate(lighting());
        studio.appearance.object_layers = validateLayers(drawingLayers(), objects());
        studio.appearance.object_groups = validateGroups(groupFlags(), objects());
        const existing = new Set(before.objects.map(item => item.id));
        if (objects().some(item => !existing.has(item.id) && (!layerOf(item).visible || layerOf(item).locked))) {
          throw Error('Choose a visible, unlocked drawing layer before adding objects.');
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
    }
    function newObject(kind, extra = {}) {
      return {...clone(studio.catalog.object_defaults), id: crypto.randomUUID(), kind, layer: activeLayer, ...extra};
    }
    function backdropOptions() {
      const value = clone(settings());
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

    function drawObject(item, group, defs, spec, pixelScale) {
      const scale = 5 * item.size;
      const outer = svg('g', {'data-object-id': item.id}, group);
      drawn.set(item.id, {element: outer, x: item.x, y: item.y});
      const art = svg('g', {opacity: item.opacity}, outer);
      const transform = `translate(${item.x * 10} ${item.y * yScale()}) rotate(${item.angle}) scale(${scale * item.aspect * (item.flip ? -1 : 1)} ${scale})`;
      const painted = maskDrag?.item.id === item.id ? {...item, masks: [...item.masks, maskDrag.stroke]} : item;
      const g = svg('g', {transform}, paintTools.content(svg, defs, art, painted, canvasHeight()));
      svg('title', {}, g).textContent = item.name;
      const strokeWidth = item.width * pixelScale;
      let ink = spec.color || item.stroke, fill = spec.color || item.fill;
      const asset = assets().find(a => a.id === item.asset), texture = assets().find(a => a.id === item.texture);
      if (texture && item.kind !== 'art') {
        const pattern = svg('pattern', {id: `object-texture-${item.id}`, patternUnits: 'userSpaceOnUse', x: -1, y: -1, width: 2, height: 2}, defs);
        svg('use', {href: '#editor-art-' + texture.id}, pattern);
        ink = fill = `url(#object-texture-${item.id})`;
      }
      if (item.kind === 'art' && asset) {
        svg('use', {href: '#editor-art-' + asset.id}, g);
      } else {
        for (const path of paths(item, studio.catalog)) {
          const geometry = item.handles.length ? {d: curves.path(item)} : {points: path.points.map(p => p.join(',')).join(' ')};
          const dash = item.dash === 'solid' ? 'none' : item.dash === 'dashed' ? `${strokeWidth * 5} ${strokeWidth * 3}` : `${strokeWidth} ${strokeWidth * 2}`;
          svg(item.handles.length ? 'path' : path.closed ? 'polygon' : 'polyline', {
            ...geometry,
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
      const hit = svg('g', {transform}, outer);
      // An invisible hit target makes thin lines and small stamps selectable.
      svg('rect', {x: -1.1, y: -1.1, width: 2.2, height: 2.2, fill: 'transparent',
        stroke: selection.has(item.id) ? '#2879cd' : 'none', 'stroke-width': 1.5, 'stroke-dasharray': '4 3',
        'vector-effect': 'non-scaling-stroke'}, hit);
      if (item.id !== selected || locked(item) || mode() !== 'vertices') return;
      item.handles.forEach((pair, index) => pair.forEach((point, handle) => {
        const openEnd = item.kind === 'path' && ((index === 0 && handle === 0) || (index === item.points.length - 1 && handle === 1));
        if (openEnd) return;
        svg('line', {x1: item.points[index][0], y1: item.points[index][1], x2: point[0], y2: point[1], stroke: '#a846ae',
          'stroke-width': 1, 'vector-effect': 'non-scaling-stroke', 'pointer-events': 'none'}, hit);
        svg('circle', {'data-curve-anchor': index, 'data-curve-handle': handle, cx: point[0], cy: point[1],
          r: 4 / (scale * pixelScale), fill: '#f7cbfa', stroke: '#862a90', 'stroke-width': 1, 'vector-effect': 'non-scaling-stroke'}, hit);
      }));
      item.points.forEach((point, index) => svg('circle', {'data-vertex': index, cx: point[0], cy: point[1],
        r: 5 / (scale * pixelScale), fill: index === activeVertex ? '#80baff' : '#ffffff', stroke: '#2879cd',
        'stroke-width': 1, 'vector-effect': 'non-scaling-stroke'}, hit));
    }

    /* A drawing point in the object's own frame to and from percent of the
       sheet, the same transform the renderer and a pointer drag use. */
    function anchorOnSheet(item, point) {
      const a = item.angle * Math.PI / 180, scale = item.size * 5;
      const dx = point[0] * scale * item.aspect * (item.flip ? -1 : 1), dy = point[1] * scale;
      return {x: (item.x * 10 + dx * Math.cos(a) - dy * Math.sin(a)) / 10,
              y: (item.y * yScale() + dx * Math.sin(a) + dy * Math.cos(a)) / yScale()};
    }
    function anchorFromSheet(item, x, y) {
      const a = -item.angle * Math.PI / 180, scale = item.size * 5, dx = (x - item.x) * 10, dy = (y - item.y) * yScale();
      return [(dx * Math.cos(a) - dy * Math.sin(a)) / (scale * item.aspect * (item.flip ? -1 : 1)),
              (dx * Math.sin(a) + dy * Math.cos(a)) / scale];
    }
    function moveAnchorTo() {
      const item = current(), x = Number(node('render-anchor-x').value), y = Number(node('render-anchor-y').value);
      if (!item || locked(item) || !DRAWING_KINDS.includes(item.kind) || !item.points[activeVertex]) return;
      if (!Number.isFinite(x) || !Number.isFinite(y) || x < 0 || x > 100 || y < 0 || y > 100) {
        node('render-curve-status').textContent = 'Give the anchor a place from 0 to 100% across and down the sheet.';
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
          ? 'Anchor moved as far as the drawing’s own frame allows. Resize the drawing to reach farther.'
          : `Anchor ${index + 1} moved. Undo puts it back.`;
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
    function sheetVertex(item,local){
      const a=item.angle*Math.PI/180,s=item.size*5,rx=local[0]*s*item.aspect*(item.flip?-1:1),ry=local[1]*s;
      return {x:item.x*10+rx*Math.cos(a)-ry*Math.sin(a),y:item.y*yScale()+rx*Math.sin(a)+ry*Math.cos(a)};
    }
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
    function draw() {
      cancelFrame();
      drawn.clear();
      const stage = canvas();
      if (!stage || !studio.catalog) return;
      syncStyle();
      stage.replaceChildren();
      stage.setAttribute('viewBox', `0 0 1000 ${canvasHeight()}`);
      stage.style.aspectRatio = String(1000 / canvasHeight());
      const pixelScale = (stage.getBoundingClientRect().width || 1000) / 1000;
      svg('rect', {width: 1000, height: canvasHeight(), fill: '#e8e3d6'}, stage);
      if (studio.layers.includes('scene')) drawScene(stage, true);
      else if (background) svg('image', {href: background, width: 1000, height: canvasHeight(), preserveAspectRatio: 'none'}, stage);
      const ref=referenceAlignment?.preview||studio.appearance.reference;
      if(ref?.visible)svg('image',{href:ref.data,...referenceTools.bounds(ref,canvasHeight()),transform:referenceTools.transform(ref,canvasHeight()),opacity:ref.opacity,'data-reference-map':'','pointer-events':'none'},stage);
      const spec = studio.appearance.layer_styles.objects || {};
      const defs = svg('defs', {}, stage);
      const used = artTools.usedIds(objects().filter(visible));
      for (const asset of assets()) if (used.has(asset.id)) {
        svg('image', {id: 'editor-art-' + asset.id, href: asset.data, x: -1, y: -1,
          width: 2, height: 2, preserveAspectRatio: 'none'}, defs);
      }
      const composition = svg('g', {opacity: spec.opacity ?? 1, style: 'isolation:isolate'}, stage);
      if (spec.color) {
        const filter = svg('filter', {id: 'object-layer-tint', 'color-interpolation-filters': 'sRGB'}, defs);
        svg('feFlood', {'flood-color': spec.color, result: 'ink'}, filter);
        svg('feComposite', {in: 'ink', in2: 'SourceGraphic', operator: 'in'}, filter);
        composition.setAttribute('filter', 'url(#object-layer-tint)');
      }
      const step = snapStep();
      if (step > 0) {
        const guide = {stroke: '#668099', 'stroke-opacity': .25, 'stroke-width': .5};
        for (let x = 0; x <= 1000; x += step * 10) svg('line', {x1: x, x2: x, y1: 0, y2: canvasHeight(), ...guide}, stage);
        for (let y = 0; y <= canvasHeight(); y += step * 10) svg('line', {x1: 0, x2: 1000, y1: y, y2: y, ...guide}, stage);
        stage.append(composition);
      }
      const orderedItems = ordered();
      // The floor below, faint and out of reach, so walls and stairs can be
      // lined up with it. Only the shown floor can be selected or edited.
      const below = drawingLayers().filter(layer => layer.visible && Number(layer.level || 0) === shownFloor() - 1);
      if (below.length) {
        const ghost = svg('g', {'data-floor-below': '', opacity: .22, 'pointer-events': 'none'}, composition);
        const ids = new Set(below.map(layer => layer.id));
        for (const item of orderedItems) {
          if (item.visible && !groupHidden(item) && ids.has(item.layer ?? 'base')) drawObject(item, ghost, defs, spec, pixelScale);
        }
      }
      for (const layer of drawingLayers()) {
        if (!layer.visible || !onShownFloor(layer)) continue;
        const paintedLayer = layerMaskDrag?.layer.id === layer.id
          ? {...layer, masks: [...layer.masks, layerMaskDrag.stroke]} : layer;
        const attrs = {'data-drawing-layer': layer.id, opacity: layer.opacity, style: 'isolation:isolate'};
        if (layer.blend !== 'normal') attrs.style += `;mix-blend-mode:${layer.blend}`;
        const layerGroup = svg('g', attrs, composition);
        paintTools.layerMask(svg, defs, layerGroup, paintedLayer, canvasHeight());
        const flags = groupFlags(), open = [];
        for (const item of orderedItems) {
          if (item.visible && !groupHidden(item) && (item.layer ?? 'base') === layer.id) {
            // A group with its own opacity or blend is one <g>, so its
            // members are flattened before it is laid down, as in export.
            const chain = compositeChain(item, flags);
            let depth = 0;
            while (depth < Math.min(open.length, chain.length) && open[depth].id === chain[depth]) depth += 1;
            open.length = depth;
            for (const id of chain.slice(depth)) {
              const attrs = {'data-composite-group': id, opacity: flags[id].opacity ?? 1, style: 'isolation:isolate'};
              if ((flags[id].blend ?? 'normal') !== 'normal') attrs.style += `;mix-blend-mode:${flags[id].blend}`;
              open.push({id, node: svg('g', attrs, open.length ? open[open.length - 1].node : layerGroup)});
            }
            drawObject(stylePreview?.items.get(item.id) || transformDrag?.preview.get(item.id) || (drag?.vertex===null?drag.items.get(item.id):null) || item,
              open.length ? open[open.length - 1].node : layerGroup, defs, spec, pixelScale);
          }
        }
      }
      if (studio.layers.includes('lighting')) lightingTools.render(svg, defs, stage, lighting(), canvasHeight());
      if (studio.layers.includes('scene_grid')) drawScene(stage);
      if (mode() === 'light') lightingTools.handles(svg, stage, lighting(), activeLight, canvasHeight());
      if (mode() === 'sight' && sightOrigin) drawSight(stage);
      if (draft.length) {
        svg(draftKind === 'polygon' ? 'polygon' : 'polyline', {points: draft.map(p => `${p.x * 10},${p.y * yScale()}`).join(' '),
          fill: draftKind === 'polygon' ? '#2879cd33' : 'none', stroke: '#2879cd', 'stroke-width': 2, 'stroke-dasharray': '4 3'}, stage);
      }
      drawTransformHandles(stage, pixelScale);
      drawReferenceAlignment(stage,pixelScale);
      drawSnapGuides(stage);
      if(drag?.vertex===null)drag.overlayOrigin={...drag.items.values().next().value};
      if (background && backgroundSettings !== JSON.stringify(backdropOptions())) {
        node('render-object-bg-status').textContent = 'Map settings changed. Reload the background to update it.';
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
    function drawSight(stage) {
      const width = 1000, height = canvasHeight(), blockers = sightBlockers();
      const polygon = sightTools.visible(sightOrigin.x, sightOrigin.y, blockers, width, height);
      const ring = polygon.map(([x, y]) => `${x.toFixed(2)},${y.toFixed(2)}`).join(' L');
      svg('path', {'data-sight-shade': '', d: `M0,0 H${width} V${height} H0 Z M${ring} Z`, 'fill-rule': 'evenodd',
        fill: '#0d1320', 'fill-opacity': .62, 'pointer-events': 'none'}, stage);
      svg('circle', {'data-sight-origin': '', cx: sightOrigin.x, cy: sightOrigin.y, r: 7, fill: '#ffd58a',
        stroke: '#172033', 'stroke-width': 2, 'pointer-events': 'none'}, stage);
      const share = Math.round(sightTools.area(polygon) / (width * height) * 100);
      node('render-drawing-status').textContent = `${share}% of the scene is in view from the marked point. `
        + `${blockers.length} wall and door segments block sight: shapes at least ${sightTools.EYE_LEVEL_M} m tall `
        + 'and every door that is not open. Click elsewhere to look from there.';
    }
    function sightModeChanged() {
      if (mode() === 'sight') {
        node('render-drawing-status').textContent = 'Click the scene to see what can be seen from there: '
          + `shapes at least ${sightTools.EYE_LEVEL_M} m tall and doors that are not open block sight, `
          + 'as a virtual tabletop reads this scene.';
      } else sightOrigin = null;
    }

    function completeGroups() {return groupTools.complete(objects(),chosen(),groupScope);}
    function syncGroups(){
      if(groupScope.length&&!objects().some(o=>groupTools.inside(o,groupScope)))groupScope=[];
      const items=chosen(),keys=new Set(items.map(o=>groupTools.key(o,groupScope.length)));
      const canEnter=completeGroups()&&keys.size===1&&!![...keys][0];
      node('btn-group-enter').disabled=!canEnter;
      node('btn-group-parent').disabled=!groupScope.length;
      node('btn-group-root').disabled=!groupScope.length;
      renderGroupNavigator();
      const trail=groupTools.catalogue(objects()).find(row=>row.id===groupScope.at(-1))?.breadcrumb||'';
      node('render-group-status').textContent=groupScope.length?`Editing group contents · level ${groupScope.length} of 8 · ${trail}. Select an object outside this group to return to the whole map.`:'Whole map. Selecting an object also selects its outer group.';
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
        if(row.children&&!search){toggle.dataset.groupToggle='';toggle.title=(collapsedGroups.has(row.id)?'Expand ':'Collapse ')+row.title;}
        const label=doc.createElement('span'),title=doc.createElement('strong'),detail=doc.createElement('span');
        title.textContent=search?`${row.index}. ${row.breadcrumb}`:row.name?`${row.index}. ${row.title}`:row.title;
        const hidden=row.items.filter(o=>!visible(o)).length,locks=row.items.filter(locked).length;
        detail.textContent=`${row.items.length} objects${hidden?' · '+hidden+' hidden':''}${locks?' · '+locks+' locked':''}`;
        detail.className='group-row-detail';label.append(title,detail);el.append(toggle,label);el.title=row.breadcrumb;list.append(el);
      }
      node('btn-group-prev').disabled=groupPage===0;node('btn-group-next').disabled=(groupPage+1)*100>=matches.length;
      node('btn-group-expand').disabled=search||!rows.some(row=>row.children&&collapsedGroups.has(row.id));
      node('btn-group-collapse').disabled=search||!rows.some(row=>row.children&&!collapsedGroups.has(row.id));
      node('btn-group-reveal').disabled=!id;
      node('render-group-list-status').textContent=matches.length?`${groupPage*100+1}–${Math.min((groupPage+1)*100,matches.length)} of ${matches.length} ${search?'matching':'shown'} groups · ${rows.length} total. ${search?'Search shows matching paths regardless of collapsed branches.':'Collapsing branches changes this list only.'}`:rows.length?'No matching groups. Clear the search to see all groups.':'No artwork groups yet. Select two objects and use Group selection.';
      const row=rows.find(row=>row.id===id);node('render-group-name').disabled=!row;node('btn-group-name').disabled=!row;
      node('render-group-name').value=row?.name||'';
      const flags=row?groupFlags()[row.id]||{}:{};
      for(const [control,on]of [['render-group-hidden',flags.visible===false],['render-group-locked',flags.locked===true]]){const box=node(control);if(box){box.checked=!!on;box.disabled=!row;}}
      const opacityBox=node('render-group-opacity'),blendBox=node('render-group-blend');
      if(opacityBox){opacityBox.value=String(Math.round((flags.opacity??1)*100));opacityBox.disabled=!row;}
      if(blendBox){blendBox.value=flags.blend??'normal';blendBox.disabled=!row;}
      node('render-group-selection-status').textContent=row?`Selected: ${row.breadcrumb} · ${row.items.length} objects · ${row.items.filter(o=>!visible(o)).length} hidden · ${row.items.filter(locked).length} locked.${page.some(r=>r.id===id)?'':' Use Show selected group to reveal this selection.'}`:'Select one complete group to rename it.';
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
      if(done)node('render-group-name-status').textContent=`${row?.breadcrumb||'Group'} ${key==='opacity'?`drawn at ${Math.round(value*100)}% opacity`:`blended by ${value}`} as one picture, so its own objects do not darken where they overlap. Undo takes it back.`;
    }
    function setGroupFlag(key,on){
      const id=selectedGroupId();if(!id)return;
      const row=groupTools.catalogue(objects()).find(r=>r.id===id);
      const done=change(()=>{const flags={...groupFlags()},entry={visible:true,locked:false,...(flags[id]||{})};
        entry[key]=key==='visible'?!on:on;flags[id]=entry;studio.appearance.object_groups=flags;},
        key==='visible'?(on?'hide artwork group':'show artwork group'):(on?'lock artwork group':'unlock artwork group'));
      if(done)node('render-group-name-status').textContent=`${row?.breadcrumb||'Group'} ${key==='visible'?(on?'hidden':'shown'):(on?'locked':'unlocked')} as a whole. Its objects keep their own visibility and locks; Undo takes it back.`;
    }
    function renderGroupParents(rows=groupTools.catalogue(objects()),id=selectedGroupId()){
      const list=node('render-group-parent'),source=rows.find(row=>row.id===id);
      if(groupParentSource!==id){groupParentSource=id;node('render-group-parent-search').value='';list.value='';node('render-group-move-status').textContent='';}
      const previous=list.value,query=node('render-group-parent-search').value.trim().toLowerCase();
      const candidates=rows.filter(row=>!row.path.includes(id)&&row.breadcrumb.toLowerCase().includes(query));
      list.replaceChildren();
      for(const [value,label]of [['','Choose a destination'],['root:','Top level (no parent)']]){const option=doc.createElement('option');option.value=value;option.textContent=label;list.append(option);}
      for(const row of candidates.slice(0,100)){const option=doc.createElement('option');option.value='group:'+row.id;option.textContent=`${row.index}. ${row.breadcrumb}`;list.append(option);}
      list.value=[...list.options].some(o=>o.value===previous)?previous:'';list.disabled=!source;
      node('render-group-parent-search').disabled=!source;
      node('btn-group-move').disabled=!source||!list.value;
      node('render-group-parent-status').textContent=source?`${Math.min(100,candidates.length)} of ${candidates.length} parent choices. Search to find other groups. Moving changes ancestry only; object positions and layers stay fixed.`:'Select a complete group to choose its parent.';
    }
    function groupMoveValue(id,parent){
      const rows=groupTools.catalogue(objects()),source=rows.find(row=>row.id===id),target=rows.find(row=>row.id===parent);
      if(source?.items.some(locked)||target?.items.some(locked))throw Error('Unlock the source and destination artwork or drawing layers before moving groups.');
      return groupTools.reparent(objects(),id,parent);
    }
    function moveArtworkGroup(id,parent){
      try{
        const value=groupMoveValue(id,parent);
        if(JSON.stringify(value)===JSON.stringify(objects())){node('render-group-move-status').textContent='Group already has that parent. No artwork changed.';return;}
        const members=value.filter(o=>groupTools.path(o).includes(id)),path=groupTools.path(members[0]);
        if(change(()=>{studio.appearance.objects=value;groupScope=path.slice(0,path.indexOf(id));selection.clear();members.forEach(o=>selection.add(o.id));selected=members[0].id;},'move artwork group')){
          node('render-group-parent').value='';revealGroupRow(id);
          node('render-group-move-status').textContent='Group moved. Positions, layers and inner groups are unchanged. Undo restores the previous parent.';
        }
      }catch(error){node('render-group-move-status').textContent=error.message;}
    }
    function clearGroupDrop(){for(const el of node('render-group-controls').querySelectorAll('[data-group-drop]'))el.removeAttribute('data-group-drop');}
    function startGroupMove(event){
      const row=event.target.closest('[data-group-id]');
      if(!row||event.target.closest('[data-group-toggle]')){event.preventDefault();return;}
      const source=groupTools.catalogue(objects()).find(r=>r.id===row.dataset.groupId);
      if(!source||source.items.some(locked)){event.preventDefault();node('render-group-move-status').textContent='Unlock the source artwork or drawing layer before moving this group.';return;}
      groupMoveDrag={id:source.id,owner:studio.appearance,signature:fingerprint(),checks:new Map()};
      event.dataTransfer.effectAllowed='move';event.dataTransfer.setData('application/x-atlas-artwork-group',source.id);
      node('render-group-move-status').textContent='Drop on a group to make it the parent, or on Top level. Escape cancels.';
    }
    function groupDropTarget(event){return event.target.closest('[data-group-id],#render-group-root-drop');}
    function inspectGroupDrop(event){
      const target=groupDropTarget(event);if(!groupMoveDrag||!target)return null;
      const parent=target.dataset.groupId||'';
      let error='';
      if(groupMoveDrag.owner!==studio.appearance||groupMoveDrag.signature!==fingerprint())error='Artwork changed during this drag. Start the move again.';
      else{
        if(!groupMoveDrag.checks.has(parent)){try{groupMoveValue(groupMoveDrag.id,parent);groupMoveDrag.checks.set(parent,'');}catch(e){groupMoveDrag.checks.set(parent,e.message);}}
        error=groupMoveDrag.checks.get(parent);
      }
      return {target,parent,error};
    }
    function overGroupDrop(event){const result=inspectGroupDrop(event);if(!result)return;event.preventDefault();event.stopPropagation();event.dataTransfer.dropEffect=result.error?'none':'move';groupMoveDrag.lastError=result.error;clearGroupDrop();result.target.dataset.groupDrop=result.error?'invalid':'ready';node('render-group-move-status').textContent=result.error||'Release to move this group '+(result.parent?'inside the highlighted parent.':'to the top level.');}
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
      node('render-group-name-status').textContent='Selected '+row.breadcrumb+'.';
    }
    function renameSelectedGroup(){
      const id=selectedGroupId();if(!id)return;
      try{
        const value=groupTools.rename(objects(),id,node('render-group-name').value);
        if(JSON.stringify(value)===JSON.stringify(objects())){node('render-group-name-status').textContent='Group name unchanged.';return;}
        if(change(()=>{studio.appearance.objects=value;},'rename artwork group'))node('render-group-name-status').textContent='Group renamed. Undo restores its previous name.';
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
        pivotStatus('Automatic origins. Choose a complete visible, unlocked selection to set a pivot.');
      }
      const ready=transformable()&&mode()==='select';
      if(!ready)pickingPivot=false;
      for(const id of ['btn-pivot-pick','btn-pivot-selection','btn-pivot-canvas','btn-pivot-apply','render-pivot-x','render-pivot-y'])if(node(id))node(id).disabled=!ready;
      if(node('btn-pivot-reset'))node('btn-pivot-reset').disabled=!customPivot&&!pickingPivot;
      canvas().style.cursor=pickingPivot||placingReference||referenceAlignment?'crosshair':'';
    }
    function pivotPoint(){return customPivot?{x:customPivot.x*10,y:customPivot.y*yScale()}:null;}
    function setPivot(point){
      if(!transformable()||mode()!=='select'){pivotStatus('Select a complete visible, unlocked selection first.');return;}
      try{transforms.checkPivot({x:point.x*10,y:point.y*yScale()},canvasHeight());}
      catch(error){pivotStatus(error.message);return;}
      if(transformDrag)finishTransform(true);
      customPivot={...point};pickingPivot=false;
      node('render-pivot-x').value=point.x;node('render-pivot-y').value=point.y;
      const off=point.x<0||point.x>100||point.y<0||point.y>100;
      pivotStatus(`Fixed pivot: ${point.x.toFixed(2)}% from left, ${point.y.toFixed(2)}% from top${off?', off the canvas (its marker waits at the nearest edge)':''}. Reset pivot restores automatic origins.`);
      pivotScope=JSON.stringify([state.activeWorldId,node('render-pivot-keep')?.checked?'kept':[...selection].sort(),node('render-pivot-keep')?.checked?'':groupScope,canvasHeight()]);
      draw();
    }
    function pickPivot(){
      cancelStylePreview();
      if(!transformable()||mode()!=='select')return;
      if(transformDrag)finishTransform(true);
      cancelReferenceAlignment(false);placingReference=false;pickingPivot=true;syncPivot();pivotStatus('Click a point on the canvas to set the pivot. Escape cancels; the current pivot stays unchanged.');
      canvas().focus?.({preventScroll:true});canvas().scrollIntoView?.({block:'center'});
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
      const handles=[['nw',frame.left,frame.top,'upper-left'],['ne',frame.right,frame.top,'upper-right'],
        ['sw',frame.left,frame.bottom,'lower-left'],['se',frame.right,frame.bottom,'lower-right']];
      if(frame.stretchable)handles.push(['n',frame.cx,frame.top,'height from top'],['s',frame.cx,frame.bottom,'height from bottom'],
        ['w',frame.left,frame.cy,'width from left'],['e',frame.right,frame.cy,'width from right']);
      handles.push(['rotate',frame.cx,frame.top-34/pixelScale,'rotation']);
      if(node('render-side-handle-help'))node('render-side-handle-help').textContent=frame.stretchable?
        (customPivot?'Side handles stretch along an axis through the fixed pivot.':'Side handles change width or height along the selection axes. Opposite edges stay fixed.'):
        'This selection mixes rotations. Corner handles keep its proportions; side handles appear when objects share axes (including quarter turns).';
      for (const [handle,x,y,label] of handles) {
        const point=transforms.worldPoint(frame,{x,y});
        const grip=svg('g', {'data-transform-handle':handle,transform:`translate(${fitX(point.x)} ${fitY(point.y)})`,
          'pointer-events':'all',tabindex:'0',role:'button','aria-label':handle==='rotate'?'Rotate selection':'Resize selection '+label,
          style:`cursor:${handle==='rotate'?'grab':['n','s'].includes(handle)?'ns-resize':['e','w'].includes(handle)?'ew-resize':handle==='nw'||handle==='se'?'nwse-resize':'nesw-resize'}`},overlay);
        svg('circle',{r:13/pixelScale,fill:'transparent'},grip);
        svg(handle==='rotate'?'circle':'rect',handle==='rotate'?{r:6/pixelScale,fill:'#2879cd',stroke:'#ffffff','stroke-width':1.5,'vector-effect':'non-scaling-stroke'}:
          {x:-5/pixelScale,y:-5/pixelScale,width:10/pixelScale,height:10/pixelScale,rx:1/pixelScale,fill:'#ffffff',stroke:'#2879cd','stroke-width':1.5,'vector-effect':'non-scaling-stroke'},grip);
        grip.dataset.frame=JSON.stringify(['n','s','e','w'].includes(handle)?geometry:frame);
      }
      if(customPivot){
        const point=pivotPoint(),outside=point.x<0||point.x>1000||point.y<0||point.y>canvasHeight();
        const marker=svg('g',{'data-transform-pivot':'',transform:`translate(${fitX(point.x)} ${fitY(point.y)})`,
          role:'button',tabindex:'0','aria-label':outside?'Custom transform pivot, off the canvas':'Custom transform pivot','pointer-events':'all',style:'cursor:crosshair'},stage);
        if(outside)marker.setAttribute('data-off-canvas','');
        svg('circle',{r:12/pixelScale,fill:'#ffcc66',stroke:'#332b20','stroke-width':1.5,'vector-effect':'non-scaling-stroke'},marker);
        svg('path',{d:`M ${-8/pixelScale} 0 H ${8/pixelScale} M 0 ${-8/pixelScale} V ${8/pixelScale}`,stroke:'#332b20','stroke-width':1.5,'vector-effect':'non-scaling-stroke'},marker);
      }
    }
    function transformPoint(event) {
      const rect=canvas().getBoundingClientRect();
      return {x:(event.clientX-rect.left)/rect.width*1000,y:(event.clientY-rect.top)/rect.height*canvasHeight()};
    }
    function startTransform(event,grip) {
      if (!transformable()) return;
      const originals=clone(chosen());
      transformDrag={id:event.pointerId,handle:grip.dataset.transformHandle,frame:JSON.parse(grip.dataset.frame),
        start:transformPoint(event),pivot:pivotPoint(),originals,owner:studio.appearance,signature:fingerprint(),
        selection:[...selection].sort().join(','),preview:new Map(originals.map(item=>[item.id,item]))};
      canvas().setPointerCapture(event.pointerId);
      transformStatus('Drag to transform. Shift snaps rotation to 15°. Escape cancels.');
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
        transformStatus(result.degrees!==undefined?`Rotate selection: ${result.degrees.toFixed(1)}°`:
          `${result.axis||'Selection size'}: ${(result.scale*100).toFixed(1)}%${result.limited?' · size, aspect or canvas limit reached':''}`);
        scheduleDraw();
      } catch(error) { transformStatus(error.message+' Last valid preview kept.'); }
    }
    function finishTransform(cancel=false) {
      if (!transformDrag) return;
      const held=transformDrag;transformDrag=null;
      if (canvas().hasPointerCapture?.(held.id)) canvas().releasePointerCapture(held.id);
      if (cancel) { draw();transformStatus('Transform cancelled. Map unchanged.');return; }
      if (held.owner!==studio.appearance || held.signature!==fingerprint() || held.selection!==[...selection].sort().join(',') || !transformable()) {
        draw();transformStatus('Map or selection changed during the gesture. Transform cancelled.');return;
      }
      const values=[...held.preview.values()];
      if (JSON.stringify(values)===JSON.stringify(held.originals)) { draw();transformStatus('No transform applied.');return; }
      const applied=change(()=>values.forEach(value=>Object.assign(objects().find(item=>item.id===value.id),value)),'transform selection');
      transformStatus(applied?'Selection transformed. Undo restores the previous map.':'Transform could not be applied.');
    }

    function fields() {
      const item = current();
      const host = node('render-object-fields');
      if (!host) return;
      host.disabled = !item || locked(item);
      node('render-object-lock').disabled = !item || chosen().some(o => layerOf(o)?.locked);
      node('render-object-lock').checked = !!item?.locked;
      for (const id of ['btn-object-delete', 'btn-object-copy', 'btn-object-up', 'btn-object-down']) node(id).disabled = !item || blocked();
      node('render-mask-status').textContent = item ? `${item.masks.length} / 32 mask strokes on ${item.name}` : 'Select an object to paint its mask.';
      node('btn-mask-clear').disabled = !item || locked(item) || !item.masks.length;
      const isDrawing = item && DRAWING_KINDS.includes(item.kind) && item.points.length >= 2;
      activeVertex = Math.min(activeVertex, Math.max(0, (item?.points.length || 1) - 1));
      const anchors = node('render-curve-anchor');
      anchors.replaceChildren();
      if (isDrawing) {
        item.points.forEach((_, i) => {
          const option = doc.createElement('option');
          option.value = i;
          option.textContent = `Anchor ${i + 1}`;
          anchors.append(option);
        });
      }
      anchors.value = activeVertex;
      anchors.disabled = !isDrawing || locked(item);
      // The active anchor's place on the sheet, exactly.
      const at = isDrawing ? anchorOnSheet(item, item.points[activeVertex]) : null;
      for (const [id, value] of [['render-anchor-x', at?.x], ['render-anchor-y', at?.y]]) {
        const input = node(id); if (!input) continue;
        input.value = Number.isFinite(value) ? String(Math.round(value * 100) / 100) : '';
        input.disabled = !isDrawing || locked(item);
      }
      if (node('btn-anchor-move')) node('btn-anchor-move').disabled = !isDrawing || locked(item);
      node('btn-curve-smooth').disabled = !isDrawing || locked(item) || item.points.length > 64;
      node('btn-curve-straight').disabled = !isDrawing || locked(item) || !item.handles.length;
      node('btn-curve-split').disabled = !isDrawing || locked(item) || item.points.length >= (item.handles.length ? 64 : 256)
        || (item.kind === 'path' && activeVertex === item.points.length - 1);
      node('btn-curve-remove').disabled = !isDrawing || locked(item) || item.points.length <= (item.kind === 'polygon' ? 3 : 2);
      node('render-curve-status').textContent = isDrawing
        ? `${item.points.length} anchors · ${item.handles.length ? 'Bézier curve' : 'Straight segments'}`
        : 'Select a drawn path or polygon.';
      if (!item) return;
      for (const key of numericKeys) node(`render-object-${key}`).value = item[key];
      for (const key of ['dash', 'cap', 'join', 'door_state', 'texture', 'blend']) node(`render-object-${key}`).value = item[key];
      // Only a Door says whether it is open; a tabletop export reads it.
      const doorLabel = node('render-object-door_state')?.closest('label');
      if (doorLabel) doorLabel.hidden = item.kind !== 'door';
      node('render-object-fill').value = item.fill === 'none' ? '#eee0bb' : item.fill;
      node('render-object-no-fill').checked = item.fill === 'none';
      for (const key of ['visible', 'flip']) node(`render-object-${key}`).checked = item[key];
    }

    function renderDrawingLayers() {
      const list = node('render-drawing-layer');
      if (!list) return;
      if (!drawingLayers().some(layer => layer.id === activeLayer)) activeLayer = 'base';
      list.replaceChildren();
      for (const layer of [...drawingLayers()].reverse()) {
        const option = doc.createElement('option'); option.value = layer.id;
        const count = objects().filter(item => item.layer === layer.id).length;
        option.textContent = `${layer.name} · ${count}${layer.visible ? '' : ' (hidden)'}${layer.locked ? ' (locked)' : ''}`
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
      node('render-layer-mask-status').textContent = `${layer.masks.length} / 32 mask strokes on ${layer.name}. Erasers and masks affect only this layer.`;
      node('render-layer-status').textContent = `${drawingLayers().length} / ${MAX_LAYERS} drawing layers. New artwork goes on ${layer.name}.${!layer.visible || layer.locked ? ' Show and unlock this layer to add artwork.' : ''}`;
    }

    function editLayer(fn, label = 'edit drawing layer') {
      cancelDrawing();
      change(() => fn(drawingLayers().find(layer => layer.id === activeLayer)), label);
    }

    function initDrawingLayers() {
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
          studio.appearance.scene = {...studio.appearance.scene, level};
          activeLayer = id;
        }, 'add a floor above');
      });
      listen('render-scene-level', 'change', event => {
        const level = Number(event.target.value);
        cancelDrawing();
        change(() => {
          studio.appearance.scene = {...studio.appearance.scene, level};
          // Keep drawing on the floor now shown.
          const here = drawingLayers().filter(layer => Number(layer.level || 0) === level);
          if (here.length && !here.some(layer => layer.id === activeLayer)) activeLayer = here[here.length - 1].id;
        }, 'show another floor');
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
        confirmThen({eyebrow: 'Render Studio', title: `Clear ${layer.masks.length} mask stroke${layer.masks.length === 1 ? '' : 's'} on “${layer.name}”?`,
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
          if (layer.locked) throw Error('Unlock the destination layer first.');
          chosen().forEach(item => { item.layer = activeLayer; });
        }, 'move selection to drawing layer');
      });
      listen('btn-layer-remove', 'click', () => editLayer(layer => {
        if (layer.id === 'base' || layer.locked || drawingLayers().find(l => l.id === 'base').locked) return;
        objects().filter(item => item.layer === activeLayer).forEach(item => { item.layer = 'base'; });
        studio.appearance.object_layers = drawingLayers().filter(l => l.id !== activeLayer);
        activeLayer = 'base';
      }, 'remove drawing layer'));
    }

    const lightingPresets = {
      warm: {enabled: true, darkness: .55, shade: '#21171a', color: '#ffc36b', radius: 18, intensity: .85, softness: .72},
      moon: {enabled: true, darkness: .68, shade: '#10192c', color: '#9ec5ff', radius: 24, intensity: .65, softness: .85},
      dusk: {enabled: true, darkness: .32, shade: '#34233f', color: '#ffad82', radius: 30, intensity: .5, softness: .9},
      off: {enabled: false},
    };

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
        ? `No shape has a height yet. Give one a height in ${scene.unit} under Draw and arrange, and it will cast a shadow.`
        : `${sun.enabled ? 'On' : 'Off'} · ${standing.length} shape${standing.length === 1 ? '' : 's'} with a height, the tallest ${tallest} ${scene.unit}.`
          + (sun.enabled ? '' : ' Turn it on to see them stand up.')
          + (block ? ` ${block.name} is filled and covers most of the sheet, so it stands as one solid block ${block.height} ${scene.unit} high and hides whatever sits on it. Draw its walls as their own unfilled shape to have them cast alone.` : '');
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
        option.textContent = `${item.name} · ${item.radius}% radius`;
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
      const state = spec.enabled ? 'Lighting is on' : 'Lighting is off';
      node('render-lighting-status').textContent = `${state} · ${spec.lights.length} / ${lightingTools.maxLights} light sources.${item ? ` Selected: ${item.name}.` : ' Add a light, or choose a mood that starts one for you.'} Choose Place or move a light under All canvas tools to work directly on the map.`;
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

    function addLightAt(x = 50, y = 50, label = 'add light source') {
      if (lighting().lights.length >= lightingTools.maxLights) {
        message(`A lighting rig can contain up to ${lightingTools.maxLights} light sources.`);
        return;
      }
      const id = crypto.randomUUID();
      editLighting(spec => {
        spec.enabled = true;
        spec.lights.push({...lightingTools.lightDefaults, id, name: `Light ${spec.lights.length + 1}`,
          x: Math.round(x * 10) / 10, y: Math.round(y * 10) / 10});
        activeLight = id;
      }, label);
    }

    function initLighting() {
      listen('render-light-list', 'change', event => { activeLight = event.target.value; renderLightingControls(); draw(); });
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
      const used = artTools.usedIds(objects());
      const pack = node('render-art-pack-filter'), selectedPack = pack?.value || '';
      if (pack) {
        pack.replaceChildren();
        for (const name of ['', ...new Set(assets().map(asset => asset.pack).filter(Boolean))]) {
          const option = doc.createElement('option'); option.value = name; option.textContent = name || 'All packs'; pack.append(option);
        }
        pack.value = [...pack.options].some(option => option.value === selectedPack) ? selectedPack : '';
      }
      const usage = node('render-art-usage')?.value || 'all';
      list.replaceChildren();
      for (const art of assets().filter(a => `${a.name} ${a.pack} ${a.tags}`.toLowerCase().includes(search)
        && (!pack?.value || a.pack === pack.value) && (usage === 'all' || used.has(a.id) === (usage === 'used')))) {
        const option = doc.createElement('option');
        option.value = art.id;
        option.textContent = (art.pack ? `${art.pack} / ${art.name}` : art.name) + (used.has(art.id) ? ' · used' : '');
        list.append(option);
      }
      if (![...list.options].some(o => o.value === artId)) artId = list.options[0]?.value || '';
      list.value = artId;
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
      const texture = node('render-object-texture'), previous = texture.value;
      texture.replaceChildren();
      for (const art of [{id: '', name: 'None'}, ...assets()]) {
        const option = doc.createElement('option');
        option.value = art.id;
        option.textContent = art.name;
        texture.append(option);
      }
      texture.value = previous;
      if (node('render-art-capacity')) node('render-art-capacity').textContent = `${assets().length} / ${artTools.LIMITS.assets} assets · ${(artTools.bytes(assets()) / 1048576).toFixed(2)} / 8 MiB · ${list.options.length} shown`;
      artworkLibrary?.sync();
      if (node('btn-art-prune')) node('btn-art-prune').disabled = !assets().some(asset => !used.has(asset.id));
    }

    function canTextureArtwork() {
      return !!selection.size && chosen().every(item => visible(item) && !locked(item)
        && item.kind !== 'art' && !['line','arrow','path'].includes(item.kind) && item.fill !== 'none' && item.blend !== 'erase');
    }

    function useLibraryArtwork(asset, action) {
      if (action === 'texture' && !canTextureArtwork()) throw Error('Select visible, unlocked, filled shapes first.');
      if (action === 'stamp' && objects().length >= MAX_OBJECTS) throw Error(`A composition can contain up to ${MAX_OBJECTS} objects.`);
      const previous = assets().find(value => value.data === asset.data);
      const incoming = previous || {...asset, id: crypto.randomUUID()};
      const next = previous ? assets() : [...assets(), incoming];
      artTools.validate(next);
      if (action === 'add' && previous) {
        artId = previous.id; node('render-art-search').value = ''; node('render-art-pack-filter').value = ''; node('render-art-usage').value = 'all'; renderArt();
        return 'This image is already in this map. Its existing name, pack and tags were kept.';
      }
      const applied = change(() => {
        studio.appearance.assets = next; artId = incoming.id;
        if (action === 'stamp') selectNewObject(newObject('art', {asset: incoming.id, name: incoming.name, size: 8}));
        if (action === 'texture') chosen().forEach(item => { item.texture = incoming.id; });
      });
      if (!applied) throw Error('Artwork was not added. Check the map limits and choose a visible, unlocked drawing layer.');
      node('render-art-search').value = ''; node('render-art-pack-filter').value = ''; node('render-art-usage').value = 'all'; artId = incoming.id; renderArt();
      return `${action === 'stamp' ? 'Placed saved artwork at center.' : action === 'texture' ? 'Textured selected shapes.' : 'Added artwork to this map.'} ${previous ? 'Existing image and details reused. ' : ''}Undo restores the previous map.`;
    }

    function filteredObjects() {
      const search = (node('render-object-search')?.value || '').trim().toLowerCase();
      const visibility = node('render-object-filter')?.value || 'all';
      return ordered().filter(item => `${item.name} ${item.kind} ${item.group} ${groupTools.names(item).join(" ")} ${layerOf(item)?.name || ''}`.toLowerCase().includes(search)
        && (visibility === 'all' || (visibility === 'hidden' ? !item.visible : visibility === 'locked' ? locked(item) : item.visible))).reverse();
    }

    function revealSelected() {
      let matches = filteredObjects();
      if (selected && !matches.some(item => item.id === selected)) {
        if (node('render-object-search')) node('render-object-search').value = '';
        if (node('render-object-filter')) node('render-object-filter').value = 'all';
        matches = filteredObjects();
      }
      listPage = Math.floor(Math.max(0, matches.findIndex(item => item.id === selected)) / PAGE_SIZE);
      renderObjectList();
    }

    function renderObjectList() {
      syncGroups();
      const list = node('render-object-list'), matches = filteredObjects();
      listPage = clamp(listPage, 0, Math.max(0, Math.ceil(matches.length / PAGE_SIZE) - 1));
      const start = listPage * PAGE_SIZE;
      const fragment = doc.createDocumentFragment();
      for (const item of matches.slice(start, start + PAGE_SIZE)) {
        const option = doc.createElement('option');
        option.value = item.id;
        option.textContent = `${selection.has(item.id) ? '✓ ' : ''}${item.name}${item.group ? ` [${groupTools.names(item).filter(Boolean).join(' / ')||'group'}${groupTools.path(item).length>1?' · '+groupTools.path(item).length+' levels':''}]` : ''} [${layerOf(item)?.name || 'Base'}]${locked(item) ? ' (locked)' : ''}${item.visible ? '' : ' (hidden)'}`;
        fragment.append(option);
      }
      list.replaceChildren(fragment);
      list.value = selected;
      if (node('render-object-page')) node('render-object-page').textContent = matches.length
        ? `${start + 1}–${Math.min(start + PAGE_SIZE, matches.length)} of ${matches.length} matches · top object first`
        : 'No matching objects';
      if (node('btn-object-prev')) node('btn-object-prev').disabled = listPage === 0;
      if (node('btn-object-next')) node('btn-object-next').disabled = start + PAGE_SIZE >= matches.length;
      node('render-object-count').textContent = `${objects().length} / ${MAX_OBJECTS} objects · ${selection.size} selected`;
      if (node('btn-structure-export')) node('btn-structure-export').disabled = !selection.size;
      structureLibrary?.sync(); artworkLibrary?.sync(); syncArrangement();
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

    function render() {
      if (!studio.catalog || !studio.appearance || !node('render-object-list')) return;
      const next = fingerprint();
      if (world !== state.activeWorldId || signature !== next || groupOwner !== studio.appearance) {
        stylePreview=null;
        if(node('render-style-status'))node('render-style-status').textContent='';
        groupOwner = studio.appearance;
        undo.length = redo.length = 0;
        selected = ''; groupScope = []; groupPage=0;groupFocus='';collapsedGroups.clear();groupMoveDrag=null;groupParentSource='';node('render-group-move-status').textContent='';node('render-group-parent-search').value='';node('render-group-parent').value='';node('render-group-search').value='';node('render-group-name-status').textContent=''; referenceLoad++; placingReference=false; referenceAlignment=null;
        if(node('render-reference-status'))node('render-reference-status').textContent='';
        selection.clear();
        node('render-art-snap-status').textContent='';node('render-object-art-snap').checked=false;
        transformDrag = null; transformStatus('');
        if(node('render-arrange-status'))node('render-arrange-status').textContent='';
        draft = []; drag = null; maskDrag = null; layerMaskDrag = null; lightDrag = null; listPage = 0;
        clearStructure(); activeLayer = 'base'; activeLight = '';
        node('render-art-status').textContent = '';
        if (node('render-object-search')) node('render-object-search').value = '';
        if (node('render-object-filter')) node('render-object-filter').value = 'all';
        if (world !== state.activeWorldId) {
          if (background) urls.revokeObjectURL(background);
          background = null; backgroundSettings = ''; loading += 1;
          node('render-object-bg-status').textContent = '';
        }
        world = state.activeWorldId;
        signature = next;
      }
      const kind = node('render-object-kind'), previous = kind.value;
      kind.replaceChildren();
      for (const [id, definition] of Object.entries(studio.catalog.object_symbols)) {
        if (['art', 'path', 'polygon'].includes(id)) continue;
        const option = doc.createElement('option');
        option.value = id;
        option.textContent = definition.label;
        kind.append(option);
      }
      if (previous) kind.value = previous;
      const ids = new Set(objects().map(item => item.id));
      if (!ids.has(selected)) selected = objects().at(-1)?.id || '';
      for (const id of selection) if (!ids.has(id)) selection.delete(id);
      if (selected && !selection.size) selection.add(selected);
      renderDrawingLayers();
      renderLightingControls();
      renderSceneSunControls();
      renderObjectList();
      renderArt();
      const scene = sceneTools.validate(studio.appearance.scene, studio.catalog.scene_defaults);
      const floorList = node('render-scene-level');
      if (floorList) {
        floorList.replaceChildren(...floors().map(level => {
          const option = doc.createElement('option'); option.value = String(level);
          const count = drawingLayers().filter(layer => Number(layer.level || 0) === level).length;
          option.textContent = `${floorName(level)}${count ? '' : ' (empty)'}`;
          return option;
        }));
      }
      for (const key of Object.keys(scene)) if (key !== 'canvas') node(`render-scene-${key}`).value = scene[key];
      // A named canvas shows in the list; any other ratio as Other proportions.
      const named = sceneTools.named.includes(scene.canvas);
      node('render-scene-canvas').value = named ? scene.canvas : 'custom';
      if (node('render-scene-ratio')) {
        if (!named) node('render-scene-ratio').value = scene.canvas;
        node('render-scene-ratio-label').hidden = named;
      }
      node('render-scene-status').textContent = studio.layers.includes('scene')
        ? `${scene.canvas} canvas · ${scene.columns} columns · ${sceneTools.scaleLabel(scene)}. Author scale; no geographic coordinates.`
        : 'Scene paper is not selected.';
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

    function add(x = 50, y = 50) {
      if (objects().length >= MAX_OBJECTS) {
        message(`A composition can contain up to ${MAX_OBJECTS} objects.`);
        return;
      }
      const kind = node('render-object-kind').value;
      const item = newObject(kind, {name: studio.catalog.object_symbols[kind].label, x, y});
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
      activeVertex = 0;
      selected = selection.has(id) ? id : [...selection].at(-1) || '';
      renderDrawingLayers();
      revealSelected();
    }

    /* Ask before throwing work away. Without a dialog to ask through (a
       headless test), the action simply runs. */
    function confirmThen(options, action) {
      const ask = requestConfirmation
        || (typeof globalThis !== 'undefined' ? globalThis.requestConfirmation : null);
      if (typeof ask !== 'function') { action(); return; }
      Promise.resolve(ask(options)).then((ok) => { if (ok) action(); });
    }

    function deleteSelection() {
      if (!current() || blocked()) return;
      change(() => {
        studio.appearance.objects = objects().filter(item => !selection.has(item.id));
        selection.clear();
      }, 'delete artwork');
    }

    function nudge(dx, dy) {
      if (!selection.size || blocked()) return;
      change(() => {
        for (const item of chosen()) {
          item.x = Math.round(clamp(item.x + dx, 0, 100) * 10) / 10;
          item.y = Math.round(clamp(item.y + dy, 0, 100) * 10) / 10;
        }
      }, 'move selection');
    }

    function cancelDrawing() {
      if (lightDrag) finishLightDrag(lightDrag.id, true);
      cancelMask();
      cancelLayerMask();
      draft = [];
      drawing = false;
      draw();
    }

    function finishDrawing() {
      if (draft.length < (draftBrush ? 1 : draftKind === 'polygon' ? 3 : 2)) {
        message('Add at least two points for a path or three for a polygon.');
        return;
      }
      if (objects().length >= MAX_OBJECTS) {
        message(`A composition can contain up to ${MAX_OBJECTS} objects.`);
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
        validate([item], studio.catalog, assets());
        change(() => {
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
      if(stylePreview&&(stylePreview.owner!==studio.appearance||stylePreview.key!==styleSelectionKey()||!transformable())){stylePreview=null;styleStatus('Style preview cancelled because the selection or map changed.');}
      node('btn-style-copy').disabled=!current()||!!stylePreview;
      node('btn-style-clear').disabled=!copiedStyle;
      const ready=transformable()&&mode()==='select';
      node('btn-style-preview').disabled=!copiedStyle||!ready||!styleGroups().length;
      node('render-style-source').textContent=!copiedStyle?'No style copied yet. Select a source object, then copy its style, or use a saved style below.'
        :copiedStyle.saved?'Using saved style '+copiedStyle.name+'. Renaming or removing it in the library does not change this copy.'
        :'Copied from '+copiedStyle.name+'. This snapshot stays unchanged if its source is edited.';
      styleLibrary?.sync();
      node('render-style-preview-controls').hidden=!stylePreview;
      if(stylePreview)node('render-style-preview-status').textContent=`Preview only: ${stylePreview.count} of ${stylePreview.items.size} selected objects will change (${stylePreview.groups.map(key=>styleTools.LABELS[key]).join(', ')}). Apply or cancel.`;
      if(copiedStyle&&!ready&&!stylePreview)styleStatus('Choose complete visible, unlocked objects or groups in Select and move.');
    }
    function cancelStylePreview(){if(!stylePreview)return;stylePreview=null;styleStatus('Style preview cancelled. No style changes saved.');syncStyle();draw();}
    function showCopiedStyle(){
      const list=node('render-style-values');list.replaceChildren();
      if(!copiedStyle)return;
      for(const [key,fields]of Object.entries(styleTools.FIELDS)){const term=doc.createElement('dt'),detail=doc.createElement('dd');term.textContent=styleTools.LABELS[key];detail.textContent=fields.map(field=>field.replaceAll('_',' ')+': '+copiedStyle.values[field]).join(' · ');list.append(term,detail);}
    }
    function copyStyle(){
      const item=current();if(!item)return;
      copiedStyle=styleTools.capture(item);stylePreview=null;showCopiedStyle();
      styleStatus('Style copied from '+item.name+'. Select targets, choose properties and preview.');syncStyle();
    }
    // A saved style becomes the copied style; it reaches the map only through
    // the same preview and Apply, so it is one Undo like any other paste.
    function useSavedStyle(snapshot){
      cancelStylePreview();copiedStyle=snapshot;stylePreview=null;showCopiedStyle();
      styleStatus('Using saved style '+snapshot.name+'. Select targets, choose properties and preview.');syncStyle();draw();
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
        if(!count){styleStatus('Selected objects already have these style values. Nothing changed.');syncStyle();draw();return;}
        stylePreview={owner:studio.appearance,key:styleSelectionKey(),items,count,groups};
        styleStatus('Preview ready on the canvas. Apply to keep it.');draw();canvas().focus({preventScroll:true});canvas().scrollIntoView({block:'center'});
      }catch(error){styleStatus(error.message);syncStyle();draw();}
    }
    function applyStyle(){
      syncStyle();const preview=stylePreview;if(!preview)return;
      stylePreview=null;
      if(change(()=>{studio.appearance.objects=objects().map(item=>preview.items.get(item.id)||item);},'apply artwork style')){styleStatus('Style applied to '+preview.count+' objects. Undo restores their previous appearance.');}
    }
    function referenceStatus(text){node('render-reference-status').textContent=text;}
    function cancelReferenceAlignment(announce=true){
      if(!referenceAlignment)return;
      referenceAlignment=null;syncReference();draw();
      if(announce)referenceStatus('Reference alignment cancelled. The saved transform is unchanged.');
    }
    const geographicSheet=()=>studio.appearance.scene.space!=='local'&&!studio.layers.some(id=>['scene','scene_grid'].includes(id));
    function startReferenceAlignment(geographic=false){
      cancelStylePreview();
      const ref=studio.appearance.reference;if(!ref)return;
      if(geographic&&!geographicSheet()){referenceStatus('Open a whole-world geographic sheet to calibrate this reference.');return;}
      if(!ref.visible||ref.opacity===0){referenceStatus('Show the reference in the editor with opacity above zero before aligning it.');return;}
      finishTransform(true);cancelDrawing();placingReference=false;pickingPivot=false;
      referenceAlignment={geographic,original:ref,points:[],preview:null,cursor:{x:500,y:canvasHeight()/2}};
      if(geographic&&backgroundSettings!==JSON.stringify(backdropOptions()))loadBackground();
      syncReference();referenceAlignmentStatus();draw();canvas().focus({preventScroll:true});canvas().scrollIntoView({block:'center'});
    }
    /* A session picks landmarks 1 and 2 on the image, then their destinations.
       A geographic session may then add further landmark/destination pairs,
       up to twelve; with three or more the image is fitted by least squares
       and each point's miss is reported. */
    const isSourcePick=index=>index<2||(index>=4&&index%2===0);
    function alignmentStep(session){
      const n=session.points.length,destination=session.geographic?'world destination (click the map or enter coordinates)':'canvas destination';
      if(n<2)return `Choose landmark ${n+1} on the reference image.`;
      if(n<4)return `Choose the ${destination} for landmark ${n-1}.`;
      if(n%2)return `Choose the ${destination} for landmark ${(n-5)/2+3}.`;
      return session.adding?`Choose landmark ${n/2+1} on the reference image.`:'';
    }
    function controlPairs(session){
      const p=session.points,pairs=p.length>=4?[[p[0],p[2]],[p[1],p[3]]]:[];
      for(let i=4;i+1<p.length;i+=2)pairs.push([p[i],p[i+1]]);
      return pairs;
    }
    function previewAlignment(session){
      session.preview=null;
      if(session.points.length<4||session.points.length%2)return '';
      try{session.preview=session.geographic?referenceTools.calibrate(session.original,controlPairs(session).map(([source,dest])=>{const q=referenceTools.imagePoint(session.original,500,source);return {u:q.x,v:q.y,lat:90-dest.y/500*180,lon:dest.x/1000*360-180};})):referenceTools.align(session.original,canvasHeight(),session.points);return '';}
      catch(e){return e.message;}
    }
    function planetRadiusKm(){
      const world=globalThis.state?.activeWorldData||{};
      return [world.planet_radius_km,world.manifest?.resolved_config?.radius_km,world.summary?.planet?.radius_km].map(Number).find(v=>Number.isFinite(v)&&v>0)||6371;
    }
    const kmText=km=>km<10?`${km.toFixed(1)} km`:`${Math.round(km).toLocaleString()} km`;
    function calibrationText(spec){
      const points=spec.calibration.points,coords=points.map((p,i)=>`${i+1}: ${p.lat.toFixed(4)}° latitude, ${p.lon.toFixed(4)}° longitude`).join('; ');
      if(points.length===2)return `Plate Carrée controls: ${coords}. Two points place the image exactly, so its fit elsewhere is not measured; add a third control point to measure it.`;
      const fit=referenceTools.residuals(spec,spec.calibration,planetRadiusKm());
      return `Plate Carrée controls: ${coords}. Fitted to ${points.length} points by least squares (uniform scale); they miss the fit by ${fit.points.map((d,i)=>`${i+1}: ${kmText(d)}`).join(', ')} — ${kmText(fit.rms_km)} RMS.`;
    }
    function referenceAlignmentStatus(error=''){
      if(!referenceAlignment)return;
      const session=referenceAlignment,{points,preview,cursor}=session,step=alignmentStep(session),pairs=controlPairs(session).length;
      node('render-reference-geographic-inputs').hidden=!session.geographic||isSourcePick(points.length)||(points.length>=4&&!(points.length%2));
      node('render-reference-alignment-status').textContent=error||(preview&&!session.adding?`Preview: ${preview.rotation.toFixed(2)}° clockwise, width ${preview.width_percent.toFixed(2)}% of sheet. Apply to keep this alignment.${preview.calibration?' '+calibrationText(preview):''}`:step||'Go back and choose different destination points.');
      node('btn-reference-align-back').disabled=!points.length;
      node('btn-reference-align-apply').disabled=!preview||session.adding;
      const add=node('btn-reference-align-add');
      if(add){add.hidden=!session.geographic;add.disabled=!preview||session.adding||pairs>=referenceTools.MAX_CONTROL_POINTS;}
      canvas().setAttribute('aria-description',`Reference alignment. ${step||'Preview ready.'} Crosshair ${ (cursor.x/10).toFixed(1)}% from left, ${(cursor.y/yScale()).toFixed(1)}% from top.`);
    }
    function addReferencePoint(){
      const session=referenceAlignment;if(!session?.geographic||!session.preview||controlPairs(session).length>=referenceTools.MAX_CONTROL_POINTS)return;
      session.adding=true;draw();referenceAlignmentStatus();canvas().focus({preventScroll:true});
    }
    function chooseReferencePoint(point){
      const session=referenceAlignment;if(!session)return;
      const n=session.points.length;
      if(!(n<4||(session.geographic&&session.adding&&n<2*referenceTools.MAX_CONTROL_POINTS)))return;
      if(point.x<0||point.x>1000||point.y<0||point.y>canvasHeight()){referenceAlignmentStatus('Choose a point inside the canvas.');return;}
      if(isSourcePick(n)){const local=referenceTools.imagePoint(session.original,canvasHeight(),point);if(local.x<0||local.x>1||local.y<0||local.y>1){referenceAlignmentStatus('Choose a landmark inside the reference image.');return;}}
      if(n===1&&Math.hypot(point.x-session.points[0].x,point.y-session.points[0].y)<2){referenceAlignmentStatus('Choose a different second landmark, at least 2 canvas units away.');return;}
      session.points.push({...point});session.cursor={...point};
      if(session.points.length>4&&!(session.points.length%2))session.adding=false;
      const error=previewAlignment(session);
      draw();referenceAlignmentStatus(error);
    }
    function geographicPoint(){
      const session=referenceAlignment,n=session?.points.length;
      if(!session?.geographic||isSourcePick(n)||(n>=4&&!(n%2)))return;
      const latText=node('render-reference-latitude').value,lonText=node('render-reference-longitude').value,lat=Number(latText),lon=Number(lonText);
      if(!latText.trim()||!lonText.trim()||!Number.isFinite(lat)||!Number.isFinite(lon)||lat< -90||lat>90||lon< -180||lon>180){referenceAlignmentStatus('Enter latitude from −90 to 90 and longitude from −180 to 180.');return;}
      chooseReferencePoint({x:(lon+180)/360*1000,y:(90-lat)/180*500});
    }
    function backReferencePoint(){
      const session=referenceAlignment;if(!session)return;
      // Asked for another point but not chosen one yet: stop asking.
      if(session.adding&&!(session.points.length%2))session.adding=false;
      else{session.points.pop();session.adding=session.points.length>4&&session.points.length%2===1;}
      const error=previewAlignment(session);draw();referenceAlignmentStatus(error);canvas().focus({preventScroll:true});
    }
    function applyReferenceAlignment(){
      const session=referenceAlignment;if(!session?.preview)return;
      if(session.original!==studio.appearance.reference){cancelReferenceAlignment();referenceStatus('Reference changed. Start alignment again.');return;}
      const preview=session.preview;referenceAlignment=null;
      if(JSON.stringify(preview)===JSON.stringify(studio.appearance.reference)){syncReference();draw();referenceStatus('Reference alignment unchanged.');return;}
      if(change(()=>{studio.appearance.reference=preview;},'align reference map'))referenceStatus(preview.calibration?'Reference geographically calibrated. Control points are saved; Undo restores its prior placement and calibration.':'Reference aligned. Undo restores its previous position, rotation and scale.');
    }
    function drawReferenceAlignment(stage,pixelScale){
      if(!referenceAlignment){stage.removeAttribute('aria-description');return;}
      const group=svg('g',{'data-reference-alignment-guide':'','pointer-events':'none'},stage);
      referenceAlignment.points.forEach((p,i)=>{const source=isSourcePick(i),colour=source?'#2680bc':'#c44722';svg('circle',{cx:p.x,cy:p.y,r:5/pixelScale,fill:'#fff',stroke:colour,'stroke-width':2/pixelScale},group);const label=svg('text',{x:p.x,y:clamp(p.y+(source?-12:20)/pixelScale,14/pixelScale,canvasHeight()-4/pixelScale),fill:colour,'text-anchor':'middle','font-size':12/pixelScale,'font-weight':'bold','paint-order':'stroke',stroke:'#fff','stroke-width':2/pixelScale},group);label.textContent=String(i<4?i%2+1:Math.floor((i-4)/2)+3);});
      const p=referenceAlignment.cursor;svg('path',{d:`M ${p.x-8/pixelScale} ${p.y} H ${p.x+8/pixelScale} M ${p.x} ${p.y-8/pixelScale} V ${p.y+8/pixelScale}`,stroke:'#a32323','stroke-width':1.5/pixelScale},group);
      referenceAlignmentStatus();
    }
    function rotateReference(amount){const ref=studio.appearance.reference;if(!ref)return;change(()=>{studio.appearance.reference={...referenceTools.uncalibrated(ref),rotation:((ref.rotation||0)+amount+540)%360-180};},'rotate reference map');referenceStatus('Reference rotated. Undo restores its previous angle.');}

    function syncReference(){
      const ref=studio.appearance.reference;
      for(const id of ['btn-reference-geographic','btn-reference-clear-geographic','render-reference-import','render-reference-rotation','btn-reference-left','btn-reference-right','btn-reference-align','render-reference-x','render-reference-y','render-reference-width','render-reference-opacity','render-reference-visible','render-reference-export','btn-reference-apply','btn-reference-fit','btn-reference-place','btn-reference-remove'])node(id).disabled=!!referenceAlignment||(!ref&&id!=='render-reference-import');
      node('render-reference-alignment').hidden=!referenceAlignment;
      node('btn-reference-geographic').disabled=!!referenceAlignment||!ref||!geographicSheet();
      node('btn-reference-clear-geographic').disabled=!!referenceAlignment||!ref?.calibration;
      node('render-reference-geographic-info').textContent=ref?.calibration?`Saved Plate Carrée calibration: ${ref.calibration.points.map((p,i)=>`${i+1}: ${p.lat.toFixed(4)}°, ${p.lon.toFixed(4)}°`).join('; ')}.${ref.calibration.points.length>2?(()=>{try{const fit=referenceTools.residuals(ref,ref.calibration,planetRadiusKm());return ` Fitted to ${ref.calibration.points.length} points; ${kmText(fit.rms_km)} RMS, largest miss ${kmText(fit.max_km)}.`;}catch(_){return '';}})():''}${geographicSheet()?'':' Geographic calibration is inactive on this local sheet.'}`:geographicSheet()?'No geographic control points saved.':'Geographic calibration is available on whole-world geographic sheets. Use canvas landmark alignment for local scenes.';
      node('render-reference-info').textContent=ref?`${ref.name} · ${ref.width} × ${ref.height} pixels retained. Normalized to PNG without resizing. Labels, layers and terrain remain image pixels; geographic control points are authored separately.${ref.metadata?' '+referenceTools.describeMetadata(ref.metadata):''}`:'No reference map. Import a still PNG or JPEG without reducing its pixel dimensions.';
      if(!ref){placingReference=false;referenceAlignment=null;return;}
      for(const [id,key]of [['x','x'],['y','y'],['width','width_percent'],['rotation','rotation'],['opacity','opacity']])node('render-reference-'+id).value=ref[key]??0;
      node('render-reference-visible').checked=ref.visible;node('render-reference-export').checked=ref.export;
    }
    async function importReference(event){
      const file=event.target.files?.[0];if(!file)return;
      const ticket=++referenceLoad,owner=studio.appearance,height=canvasHeight(),before=studio.appearance.reference;
      referenceStatus('Reading reference image…');
      try{
        const spec=await referenceTools.importImage(file,doc,height);
        if(!alive||ticket!==referenceLoad||owner!==studio.appearance)return;
        if(before!==studio.appearance.reference||height!==canvasHeight()){referenceStatus('Reference or canvas changed while reading. Import the image again to replace it.');return;}
        if(change(()=>{studio.appearance.reference=spec;},'import reference map'))referenceStatus('Reference imported at full pixel dimensions. Undo restores the previous reference.');
      }catch(error){if(alive&&ticket===referenceLoad&&owner===studio.appearance)referenceStatus(error.message);}
      finally{event.target.value='';}
    }
    function applyReference(){
      if(!studio.appearance.reference)return;
      try{
        const spec={...studio.appearance.reference};
        for(const [id,key]of [['x','x'],['y','y'],['width','width_percent'],['rotation','rotation'],['opacity','opacity']]){const value=node('render-reference-'+id).value;if(!value.trim())throw Error('Complete the reference position, width, rotation and opacity.');spec[key]=Number(value);}
        spec.visible=node('render-reference-visible').checked;spec.export=node('render-reference-export').checked;
        if(['x','y','width_percent','rotation'].some(k=>spec[k]!==studio.appearance.reference[k]))delete spec.calibration;
        referenceTools.validate(spec);
        if(JSON.stringify(spec)===JSON.stringify(studio.appearance.reference)){referenceStatus('Reference unchanged.');return;}
        if(change(()=>{studio.appearance.reference=spec;},'edit reference map'))referenceStatus('Reference updated. Undo restores its previous settings.');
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
        status.textContent = 'No underlying layers selected; the editing surface is blank.';
        return;
      }
      status.textContent = 'Drawing map background…';
      try {
        const response = await request(`/api/worlds/${encodeURIComponent(worldId)}/render-studio/preview`,
          {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(options)});
        if (!response.ok) {
          const error = await response.json();
          throw new Error(error.error || 'Background could not be drawn.');
        }
        const blob = await response.blob();
        if (!alive || id !== loading || worldId !== state.activeWorldId) return;
        if (background) urls.revokeObjectURL(background);
        background = urls.createObjectURL(blob);
        backgroundSettings = JSON.stringify(options);
        status.textContent = 'Background loaded. Place or drag objects on the canvas.';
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
          ? `This composition already uses all ${MAX_OBJECTS} editable objects. Remove some before converting terrain.`
          : 'New vectors go on their own drawing layer and the converted procedural layers turn off to prevent duplicate artwork. Undo restores everything in one step.');
      } else if (!terrainBusy && terrainTracked) {
        const present = new Set(objects().map(item => item.id));
        const count = terrainTracked.ids.filter(id => present.has(id)).length;
        if (terrainTracked.present && count === 0) {
          terrainTracked.present = false;
          terrainStatus(`Removed ${terrainTracked.count} editable terrain vectors. Undo restored the previous map layers; Redo brings the conversion back.`);
        } else if (!terrainTracked.present && count > 0) {
          terrainTracked.present = true;
          terrainStatus(`Restored ${count} editable terrain vectors with Redo. They remain individually editable on their drawing layer.`);
        }
      }
      if (stale && !terrainBusy && terrainNotice !== stale) {
        terrainNotice = stale;
        terrainStatus(`${stale} editable terrain vector${stale === 1 ? ' was' : 's were'} made before this world was rebuilt. Follow the rebuilt world to move the ones you have not changed onto the new ground; the ones you changed stay as they are.`);
      }
    }

    async function refreshEditableTerrain() {
      if (!geographic() || !state.activeWorldId || !studio.appearance || terrainBusy) return;
      const button = node('btn-render-editable-terrain-refresh');
      const worldId = state.activeWorldId;
      const requestId = ++terrainRequest;
      terrainBusy = true;
      if (button) button.disabled = true;
      terrainStatus('Reading the rebuilt terrain…');
      try {
        const response = await request(
          `/api/worlds/${encodeURIComponent(worldId)}/render-studio/editable-terrain`,
          {method: 'POST', headers: {'Content-Type': 'application/json'},
           body: JSON.stringify({...settings(), refresh: true})});
        const result = await response.json();
        if (!response.ok) throw Error(result.error || 'Editable terrain could not be refreshed.');
        if (!alive || requestId !== terrainRequest || worldId !== state.activeWorldId) return;
        if (!result || result.version !== 1 || !result.refresh || !Array.isArray(result.remove)
            || !Array.isArray(result.objects)) {
          throw Error('Editable terrain response was incomplete.');
        }
        const gone = new Set(result.remove);
        const added = result.objects.map(item => ({...item}));
        const retag = result.retag && typeof result.retag === 'object' ? result.retag : {};
        if (!gone.size && !added.length && !Object.keys(retag).length) {
          terrainStatus(result.edited_kept
            ? `Every stale vector has been changed by you, so all ${result.edited_kept} stay as they are.`
            : 'The editable terrain already follows this world.');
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
        terrainStatus(`${gone.size} vectors you had not changed now follow the rebuilt ground (${added.length} made from it)${result.edited_kept ? `; ${result.edited_kept} you changed stay as they are` : ''}${result.held ? `; ${result.held} on hidden or locked layers were left` : ''}. Undo puts the old ones back.`);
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
      terrainStatus('Reading saved terrain and preparing editable vectors…');
      try {
        const payload = {...settings(), mode: node('render-editable-terrain-mode').value,
          amount: node('render-editable-terrain-amount').value};
        const response = await request(
          `/api/worlds/${encodeURIComponent(worldId)}/render-studio/editable-terrain`,
          {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload)});
        const result = await response.json();
        if (!response.ok) throw Error(result.error || 'Editable terrain could not be prepared.');
        if (!alive || requestId !== terrainRequest || worldId !== state.activeWorldId) return;
        if (!result || result.version !== 1 || !Array.isArray(result.objects)
            || !result.layer || !Array.isArray(result.disable_layers)) {
          throw Error('Editable terrain response was incomplete.');
        }
        if (!result.objects.length) {
          const reason = result.already_present
            ? `${result.already_present} matching terrain vectors are already present.`
            : 'No eligible terrain symbols were found at this detail level.';
          terrainStatus(`${reason} Nothing changed.`);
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
        terrainStatus(`Created ${added.length} editable vectors on “${result.layer.name}”${kinds ? `: ${kinds}` : ''}. ${result.omitted ? `${result.omitted} denser candidates remain procedural.` : 'All eligible candidates are editable.'} Undo restores the procedural layers.`);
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
      const rect = canvas().getBoundingClientRect();
      const step = snapStep();
      const snap = (v, s) => clamp(s ? Math.round(v / s) * s : v, 0, 100);
      return {x: snap((event.clientX - rect.left) / rect.width * 100, step), y: snap((event.clientY - rect.top) / rect.height * 100, step * 1000 / canvasHeight())};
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
        message('Select an unlocked object before painting its mask.');
        return;
      }
      const local = paintTools.local(item, p, canvasHeight());
      if (local.some(v => Math.abs(v) > 4)) {
        message('Paint closer to the selected object.');
        return;
      }
      const width = Number(node('render-mask-width').value) / 50, softness = Number(node('render-mask-softness').value) / 100;
      try {
        if (!Number.isFinite(softness) || softness < 0 || softness > 1) throw Error('Use mask softness from 0 to 100%.');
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
        message('Choose a visible, unlocked drawing layer before painting its mask.');
        return;
      }
      const width = Number(node('render-layer-mask-width').value);
      const softness = Number(node('render-layer-mask-softness').value) / 100;
      try {
        if (!Number.isFinite(softness) || softness < 0 || softness > 1) throw Error('Use layer mask softness from 0 to 100%.');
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

    function onPointerDown(event) {
      event.preventDefault();
      event.stopPropagation();
      if (event.button !== 0 || !studio.appearance) return;
      canvas().focus?.({preventScroll:true});
      if(stylePreview){cancelStylePreview();return;}
      if (transformDrag || drag || maskDrag || layerMaskDrag || lightDrag) return;
      if(referenceAlignment){chooseReferencePoint(transformPoint(event));return;}
      if(placingReference){const at=transformPoint(event);placingReference=false;change(()=>{studio.appearance.reference={...referenceTools.uncalibrated(studio.appearance.reference),x:clamp(at.x/10,0,100),y:clamp(at.y/yScale(),0,100)};});return;}
      if(pickingPivot){const at=transformPoint(event);setPivot({x:clamp(at.x/10,0,100),y:clamp(at.y/yScale(),0,100)});return;}
      if(event.target.closest('[data-transform-pivot]')){pickPivot();return;}
      const grip = event.target.closest('[data-transform-handle]');
      if (grip && mode() === 'select') { startTransform(event,grip); return; }
      const p = point(event), tool = mode();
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
          draft.push(p);
        }
        draw();
        return;
      }
      const id = event.target.closest('[data-object-id]')?.dataset.objectId;
      if (!id) return;
      const vertex = event.target.getAttribute('data-vertex');
      const handle = event.target.getAttribute('data-curve-handle');
      const anchor = event.target.getAttribute('data-curve-anchor');
      const extend = event.shiftKey || node('render-object-multi').checked;
      if (!selection.has(id) || extend || !completeGroups()) select(id, extend);
      else { selected = id; revealSelected(); }
      const onVertex = tool === 'vertices' && (vertex !== null || anchor !== null);
      if (onVertex) activeVertex = Number(vertex ?? anchor);
      fields();
      draw();
      const item = current();
      if (!item || blocked()) return;
      drag = {before: snapshot(), start: p, x: item.x, y: item.y, id: event.pointerId,
        vertex: onVertex ? Number(vertex ?? anchor) : null, handle: tool === 'vertices' && handle !== null ? Number(handle) : null,
        items: new Map(chosen().map(o => [o.id, onVertex?o:{...o}])),
        guides: [], targets: snapTargets(), source: chosen().map(o=>({...o})),
        vertexTargets: onVertex && handle === null ? vertexTargets(item, Number(vertex ?? anchor)) : null,
        originals: objects().filter(o => selection.has(o.id)).map(o => ({id: o.id, x: o.x, y: o.y})),
        translateOnly: !onVertex && chosen().every(o => !o.masks.length && o.blend !== 'erase')};
      canvas().setPointerCapture(event.pointerId);
    }

    function onPointerMove(event) {
      event.stopPropagation();
      if (transformDrag) { moveTransform(event); return; }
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
      if (drag.vertex !== null) {
        const item = current(), a = -item.angle * Math.PI / 180, scale = item.size * 5;
        let at = {x: p.x * 10, y: p.y * yScale()};
        drag.guides = [];
        if (drag.vertexTargets && node('render-object-art-snap').checked && !event.altKey) {
          const snapped = transforms.snapPoint(at, drag.vertexTargets, 6000 / canvas().getBoundingClientRect().width);
          at = snapped.point; drag.guides = snapped.guides;
          node('render-art-snap-status').textContent = snapped.vertex ? 'On another vertex. Release to apply; hold Alt to place freely.'
            : snapped.guides.length ? 'Aligned to artwork ' + snapped.guides.map(g => g.axis === 'x' ? 'vertically' : 'horizontally').join(' and ') + '. Hold Alt to place freely.' : '';
        }
        const dx = at.x - item.x * 10, dy = at.y - item.y * yScale();
        const target = [
          clampUnit((dx * Math.cos(a) - dy * Math.sin(a)) / (scale * item.aspect * (item.flip ? -1 : 1))),
          clampUnit((dx * Math.sin(a) + dy * Math.cos(a)) / scale),
        ];
        if (drag.handle !== null) {
          item.handles[drag.vertex][drag.handle] = target;
        } else {
          const original = drag.before.objects.find(o => o.id === item.id);
          const delta = target.map((v, k) => v - original.points[drag.vertex][k]);
          item.points[drag.vertex] = target;
          // Handles travel with their anchor.
          if (item.handles.length) item.handles[drag.vertex] = original.handles[drag.vertex].map(pair => pair.map((v, k) => clampUnit(v + delta[k])));
        }
      } else {
        const enabled=node('render-object-art-snap').checked&&!event.altKey;
        const result=transforms.snapTranslation(drag.source,drag.targets,canvasHeight(),(p.x-drag.start.x)*10,(p.y-drag.start.y)*yScale(),enabled?6000/canvas().getBoundingClientRect().width:0);
        drag.guides=result.guides;
        for(const original of drag.originals){const item=drag.items.get(original.id);item.x=clamp(original.x+result.dx/10,0,100);item.y=clamp(original.y+result.dy/yScale(),0,100);}
        node('render-art-snap-status').textContent=result.guides.length?'Aligned to artwork '+result.guides.map(g=>g.axis==='x'?'vertically':'horizontally').join(' and ')+'. Release to apply; Escape cancels.':enabled?'Drag near another object or group edge/center to align. Hold Alt to bypass.':'';
      }
      scheduleDraw();
    }

    function endDrag(event, cancel = false) {
      event.stopPropagation();
      if (transformDrag) { if(transformDrag.id===event.pointerId) finishTransform(cancel); return; }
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
      if (cancel) {
        restore(before);
        signature = fingerprint();
        render();
        return;
      }
      if(pending.vertex===null){
        try{studio.appearance.objects=validate(objects().map(item=>pending.items.get(item.id)||item),studio.catalog,assets());}
        catch(error){restore(before);signature=fingerprint();render();message(error.message);return;}
      }
      if (JSON.stringify(before.objects) !== JSON.stringify(objects())) {
        remember(before, pending.vertex !== null ? 'edit drawing point' : 'move selection');
        commit();
      } else { fields(); draw(); }
    }

    function onKeyDown(event) {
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
      if(placingReference&&event.key==='Escape'){placingReference=false;draw();referenceStatus('Reference placement cancelled.');event.preventDefault();event.stopPropagation();return;}
      if(pickingPivot&&event.key==='Escape'){pickingPivot=false;draw();pivotStatus('Pivot placement cancelled. Current origin unchanged.');event.preventDefault();event.stopPropagation();return;}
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
          transformStatus(changed?'Selection transformed. Undo restores the previous map.':'Size limit reached. No transform applied.');
        } catch(error) { transformStatus(error.message); }
        return;
      }
      const step = event.shiftKey ? 2 : .5;
      const arrows = {ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step]};
      if (event.key === 'Escape') {
        if (mode() === 'structure') { node('render-object-mode').value = 'select'; structureStatus(); event.preventDefault(); event.stopPropagation(); return; }
        if (!draft.length && !drawing && !maskDrag && !layerMaskDrag && !lightDrag) return;
        cancelDrawing();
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
      node('render-arrange-count').textContent=ready?`${count} selected items; each complete group counts as one. Alignment and a fixed gap need two items, or choose Canvas to align a single selection. Equal spacing needs three.`:
        'Select visible, unlocked objects, including every member of their groups, to arrange them.';
    }
    function arrangeSelection(action) {
      finishTransform(true);
      if(!transformable())return;
      try {
        const gap=Number(node('render-arrange-gap')?.value)*10;
        const items=chosen(),values=transforms.arrange(items,canvasHeight(),action,node('render-arrange-target').value,selected,groupScope.length,gap);
        const clean=validate(values,studio.catalog,assets());
        if(JSON.stringify(clean)===JSON.stringify(items)){node('render-arrange-status').textContent='Already arranged. No changes made.';return;}
        const targets=new Map(objects().map(item=>[item.id,item]));
        if(change(()=>clean.forEach(value=>Object.assign(targets.get(value.id),value)),action==='spread'?'spread artwork apart':'arrange artwork'))node('render-arrange-status').textContent=action==='spread'?'Overlapping items moved apart; the rest stayed where they were. Undo restores the previous positions.':'Selection arranged. Undo restores the previous positions.';
      } catch(error) {node('render-arrange-status').textContent=error.message;}
    }

    function transformSelection() {
      if (!selection.size || blocked() || (customPivot&&!transformable())) {
        message('Select unlocked objects to transform.');
        return;
      }
      const factor = Number(node('render-selection-scale').value), degrees = Number(node('render-selection-angle').value);
      if (!Number.isFinite(factor) || factor < .25 || factor > 4 || !Number.isFinite(degrees) || Math.abs(degrees) > 180) {
        message('Use a scale from 0.25 to 4 and rotation from −180 to 180.');
        return;
      }
      if(factor===1&&degrees===0){message('No transform applied.');return;}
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
        message(`Selection was not changed: ${error.message}`);
      }
    }

    function copySelection() {
      if (!current() || blocked()) return;
      if (objects().length + selection.size > MAX_OBJECTS) {
        message(`Copying this selection would exceed ${MAX_OBJECTS} objects.`); return;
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

    function applyFields() {
      const item = current();
      if (!item || locked(item)) return;
      if (![...node('render-object-fields').querySelectorAll('input')].every(el => el.reportValidity())) return;
      const value = {...item};
      for (const key of numericKeys) value[key] = node(`render-object-${key}`).value;
      for (const key of ['dash', 'cap', 'join', 'door_state', 'texture', 'blend']) value[key] = node(`render-object-${key}`).value;
      value.fill = node('render-object-no-fill').checked ? 'none' : node('render-object-fill').value;
      for (const key of ['visible', 'flip']) value[key] = node(`render-object-${key}`).checked;
      try {
        const clean = validate([value], studio.catalog, assets())[0];
        change(() => Object.assign(item, clean), 'edit artwork properties');
      } catch (error) {
        message(error.message);
      }
    }

    async function importArt(event) {
      const files = [...(event.target.files || [])];
      if (!files.length) return;
      const owner = state.activeWorldId, appearance = studio.appearance;
      try {
        if (files.length > artTools.LIMITS.assets) throw Error('Choose at most 96 images in one batch.');
        const incoming = [], known = new Set(assets().map(asset => asset.data)), notes = [];
        let total = artTools.bytes(assets());
        // Images larger than a working copy keep their original with this
        // world's maps; large stamps on big sheets are drawn from it.
        const upload = async data => {
          const response = await request(`/api/worlds/${encodeURIComponent(owner)}/map-documents`,
            {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({action: 'original', data})});
          const result = await response.json();
          if (!response.ok) throw Error(result.error || 'The original artwork could not be kept.');
          if (result.note) notes.push(`${current}: ${result.note}`);
          return result;
        };
        let current = '';
        for (const [index, file] of files.entries()) {
          current = file.name;
          node('render-art-status').textContent = `Preparing artwork ${index + 1} of ${files.length}…`;
          const asset = await artTools.importImage(file, doc, upload);
          if (!alive || owner !== state.activeWorldId || appearance !== studio.appearance) return;
          if (known.has(asset.data)) continue;
          known.add(asset.data); incoming.push(asset); total += artTools.bytes([asset]);
          if (assets().length + incoming.length > artTools.LIMITS.assets || total > artTools.LIMITS.totalBytes) throw Error('This batch exceeds 96 assets or 8 MiB. No artwork was added; choose a smaller batch.');
        }
        // Another import or metadata edit may have completed during decoding.
        const next = [...assets()];
        for (const asset of incoming) if (!next.some(existing => existing.data === asset.data)) next.push(asset);
        artTools.validate(next);
        const added = next.length - assets().length;
        if (!added) { node('render-art-status').textContent = 'These images are already in the library.'; return; }
        change(() => {
          studio.appearance.assets = next;
          artId = next.at(-1).id;
        }, 'import artwork');
        node('render-art-status').textContent = `Artwork imported: ${added} asset${added === 1 ? '' : 's'}. ${files.length - added} duplicate${files.length - added === 1 ? '' : 's'} reused. Undo removes this batch.${notes.length ? ' ' + notes.join(' ') : ''}`;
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
        node('render-art-status').textContent = 'Reading art pack…';
        if (file.size > artTools.LIMITS.fileBytes) throw Error('Art packs must be smaller than 16 MiB.');
        const pack = JSON.parse(await file.text());
        if (!alive || owner !== state.activeWorldId || appearance !== studio.appearance) return;
        if (pack.format !== 'cartovox-art-pack' || pack.version !== 1) throw Error('Choose a CartoVox art pack.');
        const incoming = artTools.validate(pack.assets);
        await artTools.verifyImages(incoming);
        if (!alive || owner !== state.activeWorldId || appearance !== studio.appearance) return;
        const next = [...assets()];
        for (const art of incoming) {
          if (next.some(a => a.data === art.data)) continue;
          next.push({...art, id: next.some(a => a.id === art.id) ? crypto.randomUUID() : art.id});
        }
        artTools.validate(next);
        change(() => { studio.appearance.assets = next; }, 'import artwork pack');
        node('render-art-status').textContent = 'Art pack imported. Identical images already in the library were reused.';
      } catch (error) {
        if (alive && owner === state.activeWorldId && appearance === studio.appearance) node('render-art-status').textContent = error.message;
      } finally {
        event.target.value = '';
      }
    }

    function exportArtPack() {
      try {
        const pack = {format: 'cartovox-art-pack', version: 1, assets: artTools.validate(assets())};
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
        button.dataset.kitId=entry.id;button.setAttribute('aria-label',`Load ${entry.name}`);
        const bounds=transforms.bounds(entry.structure.objects,1000), padding=20;
        const preview=svg('svg',{viewBox:`${bounds.left-padding} ${bounds.top-padding} ${bounds.right-bounds.left+padding*2} ${bounds.bottom-bounds.top+padding*2}`,
          'aria-hidden':'true',focusable:'false'},button);
        for (const item of entry.structure.objects) {
          const group=svg('g',{transform:`translate(${item.x*10} ${item.y*10}) rotate(${item.angle}) scale(${item.size*5*item.aspect} ${item.size*5})`},preview);
          for (const path of paths(item,studio.catalog)) svg(path.closed?'polygon':'polyline',{
            points:path.points.map(point=>point.join(',')).join(' '),fill:path.fill?item.fill:'none',stroke:item.stroke,
            'stroke-width':item.width/(item.size*5),'stroke-linejoin':'round'},group);
        }
        const title=doc.createElement('strong');title.textContent=entry.name;button.append(title);
        const detail=doc.createElement('span');detail.textContent=`${entry.description} ${entry.structure.objects.length} editable parts.`;button.append(detail);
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
        structureLoad++; structure=entry.structure;
        node('render-object-mode').value='select';
        node('render-structure-name').value=structure.name;
        structureStatus(`Loaded ${structure.name}. Use Place on canvas or Place at center below. Your map is unchanged.`);
      } catch (error) { structureStatus(error.message); }
    }

    function structureStatus(note = '') {
      const status = node('render-structure-status');
      if (status) status.textContent = note || (structure
        ? `${structure.name} · ${structure.objects.length} objects · ${structure.assets.length} images. ${mode() === 'structure' ? 'Click the canvas to place a copy. Escape exits placement.' : 'Ready to place.'}`
        : 'Load a kit piece, saved structure or structure file. Loading does not change your map.');
      if (node('render-kit-status')) node('render-kit-status').textContent = status?.textContent || '';
      if (node('btn-structure-place')) node('btn-structure-place').disabled = !structure;
      if (node('btn-structure-center')) node('btn-structure-center').disabled = !structure;
      if (node('btn-structure-clear')) node('btn-structure-clear').disabled = !structure;
      structureLibrary?.sync(); artworkLibrary?.sync(); syncArrangement();
      const option = node('render-object-mode')?.querySelector('option[value="structure"]');
      if (option) option.disabled = !structure;
    }

    function clearStructure() {
      structure = null; structureLoad++;
      if (mode() === 'structure') node('render-object-mode').value = 'select';
      structureStatus();
    }

    async function loadStructure(event) {
      const file = event.target.files?.[0];
      if (!file) return;
      const ticket = ++structureLoad, owner = state.activeWorldId, appearance = studio.appearance;
      const owns = () => alive && ticket === structureLoad && owner === state.activeWorldId && appearance === studio.appearance;
      try {
        structureStatus('Reading structure…');
        if (file.size > structureTools.FILE_BYTES) throw Error('Choose a structure file smaller than 16 MiB.');
        const value = structureTools.validate(JSON.parse(await file.text()), studio.catalog);
        await artTools.verifyImages(value.assets);
        if (!owns()) return;
        structure = value;
        structureStatus();
      } catch (error) {
        if (owns()) structureStatus(`${error.message}${structure ? ' Previously loaded structure is still available.' : ''}`);
      } finally { event.target.value = ''; }
    }

    function exportStructure() {
      try {
        const value = structureTools.capture(node('render-structure-name').value, ordered().filter(item => selection.has(item.id)), assets(), canvasHeight(), studio.catalog);
        const text = structureTools.encode(value);
        const url = urls.createObjectURL(new Blob([text], {type: 'application/json'}));
        const link = doc.createElement('a');
        link.href = url; link.download = `${value.name.replace(/[^a-zA-Z0-9_-]+/g, '-').slice(0, 60) || 'atlas'}.atlas-structure.json`;
        doc.body.append(link); link.click(); link.remove();
        setTimeout(() => urls.revokeObjectURL(url), 1000);
        structureStatus(`Structure exported: ${value.name}. Includes ${value.objects.length} objects and ${value.assets.length} referenced images.`);
      } catch (error) { structureStatus(error.message); }
    }

    function placeStructure(x, y) {
      if (!structure) { structureStatus(); return; }
      try {
        const value = structureTools.place(structure, objects(), assets(), {x, y, height: canvasHeight(),
          scale: Number(node('render-structure-scale').value) / 100, group: node('render-structure-group').checked, scope:groupScope}, studio.catalog);
        if (!change(() => {
          studio.appearance.objects = value.objects.map(item => value.ids.includes(item.id) ? {...item, layer: activeLayer} : item); studio.appearance.assets = value.assets;
          selection.clear(); value.ids.forEach(id => selection.add(id)); selected = value.ids.at(-1);
        }, 'place artwork structure')) return;
        structureStatus(`Placed ${structure.name}. Undo removes this copy and its newly added images.${value.adjusted ? ' Position adjusted to keep object centers on the canvas.' : ''}`);
      } catch (error) { structureStatus(`Nothing placed: ${error.message}`); }
    }

    function createScene() {
      const layout = sceneTools.layout(node('render-scene-template').value, studio.catalog.object_defaults);
      if (objects().length + layout.length > MAX_OBJECTS) {
        message(`This layout would exceed ${MAX_OBJECTS} objects.`);
        return;
      }
      const sceneLayers = ['scene', 'objects', ...(lighting().enabled ? ['lighting'] : []), 'scene_grid', 'captions'];
      change(() => {
        objects().push(...layout.map(item => groupTools.assign({...item, layer: activeLayer},[...groupScope,...groupTools.path(item)])));
        studio.appearance.scene.space = 'local';
        studio.layers = [...sceneLayers];
        studio.layerOrder = [...sceneLayers, ...studio.catalog.layers.map(x => x.id).filter(id => !sceneLayers.includes(id))];
        selection.clear();
        layout.forEach(o => selection.add(o.id));
        selected = layout.at(-1)?.id || '';
      }, 'apply starting scene layout');
    }

    function init() {
      const libraryTools = isNode ? require('./render-structure-library.js') : globalThis.AtlasStructureLibrary;
      structureLibrary = libraryTools.create({document: doc, request, URL: urls, catalog: () => studio.catalog,
        capture: () => structureTools.capture(node('render-structure-name').value, ordered().filter(item => selection.has(item.id)), assets(), canvasHeight(), studio.catalog),
        loaded: () => structure, owner: () => studio.appearance, loadVersion: () => structureLoad, canCapture: () => !!selection.size,
        confirm: requestConfirmation,
        onLoad: value => { structureLoad++; structure = value; structureStatus(); }});
      structureLibrary.init();
      const artworkTools = isNode ? require('./render-artwork-library.js') : globalThis.AtlasArtworkLibrary;
      artworkLibrary = artworkTools.create({document: doc, request, URL: urls,
        capture: () => assets().find(asset => asset.id === artId), owner: () => studio.appearance,
        selectionKey: () => [...selection].sort().join(','), canTexture: canTextureArtwork,
        onUse: useLibraryArtwork, confirm: requestConfirmation});
      artworkLibrary.init();
      const styleLibraryTools = isNode ? require('./render-style-library.js') : globalThis.AtlasStyleLibrary;
      styleLibrary = styleLibraryTools?.create({document: doc, request, URL: urls,
        copied: () => copiedStyle, onUse: useSavedStyle, confirm: requestConfirmation}) || null;
      styleLibrary?.init();
      initDrawingLayers();
      initLighting();
      initSceneSun();
      alive = true;
      if (doc.defaultView?.ResizeObserver) {
        resizeObserver = new doc.defaultView.ResizeObserver(() => draw());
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
        canvas().scrollIntoView({block: 'center', behavior: 'instant'}); canvas().focus();
      });
      listen('render-object-search', 'input', () => { listPage = 0; renderObjectList(); });
      listen('render-object-filter', 'change', () => { listPage = 0; renderObjectList(); });
      listen('btn-object-prev', 'click', () => { listPage--; renderObjectList(); });
      listen('btn-object-next', 'click', () => { listPage++; renderObjectList(); });
      listen('btn-object-reveal', 'click', revealSelected);
      listen('btn-scene-create', 'click', createScene);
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
        const used = artTools.usedIds(objects()), unused = assets().filter(asset => !used.has(asset.id));
        if (!unused.length) return;
        const candidates = new Set(unused.map(asset => asset.id)), owner = state.activeWorldId, appearance = studio.appearance;
        confirmThen({title: `Remove ${unused.length} unused art assets?`, description: 'Used stamps and textures are kept, including hidden objects. Undo restores the removed library entries.', confirmLabel: 'Remove unused'},
          () => { if (!alive || owner !== state.activeWorldId || appearance !== studio.appearance) return; change(() => {
            const currentUsed = artTools.usedIds(objects());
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
          node('render-art-status').textContent = 'This art is used by an object. Remove those objects or their texture before deleting it.';
          return;
        }
        const art = assets().find(a => a.id === artId);
        if (!art) return;
        confirmThen({
          eyebrow: 'Render Studio',
          title: `Remove the art “${art.name || art.id}”?`,
          description: 'It leaves this recipe. Import the file again to bring it back.',
          confirmLabel: 'Remove art',
        }, () => change(() => { studio.appearance.assets = assets().filter(a => a.id !== artId); }, 'remove artwork asset'));
      });
      listen('btn-art-place', 'click', () => {
        const art = assets().find(a => a.id === artId);
        if (!art) return;
        if (objects().length >= MAX_OBJECTS) {
          message(`A composition can contain up to ${MAX_OBJECTS} objects.`); return;
        }
        change(() => selectNewObject(newObject('art', {asset: art.id, name: art.name, size: 8})), 'place imported artwork');
      });
      listen('render-object-zoom', 'change', event => {
        canvas().style.width = `${Number(event.target.value) * 100}%`;
        draw();
      });
      listen('render-object-snap', 'change', draw);
      listen('render-object-mode', 'change', () => { cancelStylePreview(); cancelReferenceAlignment(); finishTransform(true); cancelDrawing(); structureStatus(); sightModeChanged(); draw(); });
      listen('btn-anchor-move', 'click', moveAnchorTo);
      listen('render-curve-anchor', 'change', event => {
        activeVertex = Number(event.target.value);
        fields();
        draw();
      });
      for (const [id, action] of [['btn-curve-smooth', 'smooth'], ['btn-curve-straight', 'straight'], ['btn-curve-split', 'split'], ['btn-curve-remove', 'remove']]) {
        listen(id, 'click', () => {
          const item = current();
          if (!item || locked(item) || !DRAWING_KINDS.includes(item.kind) || !item.points.length) return;
          change(() => {
            if (action === 'smooth') item.handles = curves.smooth(item);
            else if (action === 'straight') item.handles = [];
            else curves[action](item, activeVertex);
          });
          node('render-object-mode').value = 'vertices';
          fields();
          draw();
        });
      }
      listen('btn-mask-clear', 'click', () => {
        const item = current();
        if (!item || locked(item) || !item.masks.length) return;
        confirmThen({
          eyebrow: 'Render Studio',
          title: `Clear ${item.masks.length} mask${item.masks.length === 1 ? '' : 's'} on this object?`,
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
      listen('btn-pivot-apply','click',()=>{const x=node('render-pivot-x').value,y=node('render-pivot-y').value;if(!x.trim()||!y.trim()){pivotStatus('Enter both pivot percentages.');return;}setPivot({x:Number(x),y:Number(y)});});
      listen('btn-pivot-reset','click',()=>{if(transformDrag)finishTransform(true);customPivot=null;pickingPivot=false;draw();pivotStatus('Automatic origins restored.');});
      listen('render-pivot-keep','change',event=>{if(customPivot)pivotScope=JSON.stringify([state.activeWorldId,event.target.checked?'kept':[...selection].sort(),event.target.checked?'':groupScope,canvasHeight()]);pivotStatus(event.target.checked?'The pivot stays put when the selection changes, until you reset it or change the canvas.':'The pivot resets when the selection changes.');});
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
      listen('render-group-controls','dragend',()=>{if(groupMoveDrag){const error=groupMoveDrag.lastError;groupMoveDrag=null;clearGroupDrop();node('render-group-move-status').textContent=error||'Group move cancelled. No artwork changed.';}});
      listen('btn-group-name','click',renameSelectedGroup);
      listen('render-group-hidden','change',event=>setGroupFlag('visible',event.target.checked));
      listen('render-group-locked','change',event=>setGroupFlag('locked',event.target.checked));
      listen('render-group-opacity','change',event=>setGroupLook('opacity',event.target.value));
      listen('render-group-blend','change',event=>setGroupLook('blend',event.target.value));
      listen('render-group-name','keydown',event=>{if(event.key==='Enter'){event.preventDefault();event.stopPropagation();renameSelectedGroup();}});
      listen('btn-style-copy','click',copyStyle);
      listen('btn-style-clear','click',()=>{copiedStyle=null;stylePreview=null;node('render-style-values').replaceChildren();styleStatus('Copied style cleared.');syncStyle();draw();});
      listen('btn-style-preview','click',previewStyle);
      listen('btn-style-apply','click',applyStyle);
      listen('btn-style-cancel','click',cancelStylePreview);
      for(const key of Object.keys(styleTools.FIELDS))listen('render-style-'+key,'change',()=>{cancelStylePreview();syncStyle();});
      listen('render-style-preview-controls','keydown',event=>{if(event.key==='Escape'){event.preventDefault();event.stopPropagation();cancelStylePreview();canvas().focus({preventScroll:true});}});
      listen('btn-group-enter','click',enterGroup);
      listen('btn-group-parent','click',()=>leaveGroup());
      listen('btn-group-root','click',()=>leaveGroup(true));
      listen('btn-object-group', 'click', () => {
        if(blocked()){message('Select unlocked objects to group.');return;}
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
      listen('btn-reference-clear-geographic','click',()=>{if(studio.appearance.reference?.calibration&&change(()=>{studio.appearance.reference=referenceTools.uncalibrated(studio.appearance.reference);}))referenceStatus('Geographic control points cleared. Image placement unchanged; Undo restores calibration.');});
      listen('btn-reference-align-back','click',backReferencePoint);
      listen('btn-reference-align-add','click',addReferencePoint);
      listen('btn-reference-align-apply','click',applyReferenceAlignment);
      listen('btn-reference-align-cancel','click',()=>cancelReferenceAlignment());
      listen('render-reference-alignment','keydown',event=>{if(event.key==='Escape'){event.preventDefault();event.stopPropagation();cancelReferenceAlignment();canvas().focus({preventScroll:true});}});
      listen('render-reference-import','change',importReference);
      listen('btn-reference-apply','click',applyReference);
      listen('btn-reference-fit','click',()=>{if(studio.appearance.reference)change(()=>{studio.appearance.reference=referenceTools.fit(studio.appearance.reference,canvasHeight());});});
      listen('btn-reference-remove','click',()=>{referenceLoad++;placingReference=false;if(studio.appearance.reference)change(()=>{studio.appearance.reference=null;});referenceStatus('Reference removed. Undo restores it.');});
      listen('btn-reference-place','click',()=>{if(!studio.appearance.reference)return;finishTransform(true);pickingPivot=false;placingReference=true;draw();canvas().focus?.({preventScroll:true});canvas().scrollIntoView?.({block:'center'});referenceStatus('Click the canvas to position the reference center. Escape cancels.');});
      listen('btn-object-background', 'click', loadBackground);
      listen('btn-render-editable-terrain', 'click', generateEditableTerrain);
      listen('btn-render-editable-terrain-refresh', 'click', refreshEditableTerrain);
      listen('btn-object-add', 'click', () => add());
      listen('render-object-list', 'change', event => {
        select(event.target.value, node('render-object-multi').checked);
        render();
      });
      listen('render-object-lock', 'change', event => {
        if (current() && !chosen().some(o => layerOf(o)?.locked)) change(() => { chosen().forEach(o => { o.locked = event.target.checked; }); }, event.target.checked ? 'lock artwork' : 'unlock artwork');
      });
      listen('btn-object-apply', 'click', applyFields);
      listen('btn-object-delete', 'click', () => {
        if (!current() || blocked()) return;
        const count = chosen().length;
        confirmThen({
          eyebrow: 'Render Studio',
          title: `Delete ${count === 1 ? `“${current().name || 'this object'}”` : `${count} objects`}?`,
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
      listen('render-object-canvas', 'pointerdown', onPointerDown);
      listen('render-object-canvas', 'pointermove', onPointerMove);
      listen('render-object-canvas', 'pointerup', event => endDrag(event));
      listen('render-object-canvas', 'pointercancel', event => endDrag(event, true));
      listen('render-object-canvas', 'keydown', onKeyDown);
      listen('render-object-canvas', 'lostpointercapture', event => { if(transformDrag?.id===event.pointerId) finishTransform(true); if(drag?.id===event.pointerId||maskDrag?.id===event.pointerId||layerMaskDrag?.id===event.pointerId||lightDrag?.id===event.pointerId)endDrag(event,true); });
    }

    function dispose() {
      transformDrag = null;
      maskDrag = null; layerMaskDrag = null; lightDrag = null;
      artworkLibrary?.dispose(); artworkLibrary = null;
      structureLibrary?.dispose(); structureLibrary = null;
      styleLibrary?.dispose(); styleLibrary = null;
      copiedStyle=null;stylePreview=null;
      alive = false; referenceLoad++; terrainRequest++; placingReference=false; referenceAlignment=null;
      structure = null; structureLoad++;
      cancelFrame();
      drawn.clear();
      loading++;
      resizeObserver?.disconnect();
      resizeObserver = null;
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

    return {init, render, refresh: render, retainHistoryContext, frameOf,
      resetHistory() { undo.length = redo.length = 0; signature = ''; }, dispose};
  }

  return {validate, validateLayers, validateGroups, compositeChain, groupState, layeredObjects, DEFAULT_LAYERS, MAX_LAYERS, create, CAPTION_PATH_KINDS, MAX_OBJECTS, PAGE_SIZE};
}));
