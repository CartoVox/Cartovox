/* Reusable cartographic recipes. Storage is local; exported recipes are portable. */
(function (root, factory) {
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasRenderRecipes = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';
  // A figure from toFixed in the reader's decimal mark (web/formatting.js).
  const decimalText = figure => globalThis.AtlasFormatting?.localDecimal?.(figure) ?? figure;
  const Helpers = typeof module !== 'undefined' && module.exports
    ? require('./shared-helpers.js') : globalThis.AtlasHelpers;

  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const placeLabels = typeof module !== 'undefined' && module.exports ? require('./render-place-labels.js') : globalThis.AtlasRenderPlaceLabels;
  const lettering = typeof module !== 'undefined' && module.exports ? require('./render-lettering.js') : globalThis.AtlasRenderLettering;
  const featureLetteringTools = typeof module !== 'undefined' && module.exports ? require('./render-feature-lettering.js') : globalThis.AtlasRenderFeatureLettering;
  const sceneTools = typeof module !== 'undefined' && module.exports ? require('./render-scenes.js') : globalThis.AtlasRenderScenes;
  const lightingTools = typeof module !== 'undefined' && module.exports ? require('./render-lighting.js') : globalThis.AtlasRenderLighting;
  const artTools = typeof module !== 'undefined' && module.exports ? require('./render-art.js') : globalThis.AtlasRenderArt;
  const referenceTools = typeof module !== 'undefined' && module.exports ? require('./render-reference.js') : globalThis.AtlasRenderReference;
  const objectTools = typeof module !== 'undefined' && module.exports ? require('./render-objects.js') : globalThis.AtlasRenderObjects;
  const historyTools = typeof module !== 'undefined' && module.exports ? require('./render-command-history.js') : globalThis.AtlasRenderCommandHistory;
  const directionTools = typeof module !== 'undefined' && module.exports ? require('./render-art-directions.js') : globalThis.AtlasRenderArtDirections;
  const showcaseTools = typeof module !== 'undefined' && module.exports ? require('./render-showcase-review.js') : globalThis.AtlasRenderShowcaseReview;
  const rampTools = typeof module !== 'undefined' && module.exports ? require('./render-ramp.js') : globalThis.AtlasRenderRamp;
  const STORAGE_KEY = 'cartovox.renderRecipes.v1';
  //: Embedded PNG stamps, stored once by content hash and referenced from
  //: every recipe and recent composition that uses them.
  const ART_KEY = 'cartovox.renderArt.v1';
  //: Browsers allow about 5 MiB of localStorage per origin, shared with every
  //: other CartoVox preference. Recipes and their art stay under this together.
  const STORE_LIMIT = 3.5 * 1024 * 1024;
  const RECENT_LIMIT = 30;
  //: How long a typed or stepped width or size waits for the next keystroke.
  const STYLE_PAUSE_MS = 300;
  const FORMAT = 'atlas-cartography-recipe';
  //: What each blend mode is called where an author chooses one.
  const BLEND_LABELS = {normal: 'Normal', multiply: 'Multiply', screen: 'Screen', overlay: 'Overlay',
    'soft-light': 'Soft light', darken: 'Darken', lighten: 'Lighten', 'color-burn': 'Colour burn'};
  const ART_PREFIX = 'data:image/png;base64,';
  const clone = Helpers.cloneJson;

  function hashText(text) {
    // Two FNV-1a passes give a 64-bit content key; identical images share one
    // entry and a collision is resolved by comparing the stored data.
    let a = 0x811c9dc5, b = 0x9747b28c;
    for (let i = 0; i < text.length; i++) {
      const c = text.charCodeAt(i);
      a = Math.imul(a ^ c, 0x01000193);
      b = Math.imul(b ^ c, 0x01000193) ^ (b >>> 13);
    }
    return (a >>> 0).toString(16).padStart(8, '0') + (b >>> 0).toString(16).padStart(8, '0');
  }
  function eachAsset(store, fn) {
    const recipes = Array.isArray(store.recipes) ? store.recipes : [];
    const recent = Array.isArray(store.recent) ? store.recent : [];
    for (const entry of [...recipes, ...recent.map(x => x?.recipe)]) {
      const assets = entry?.settings?.appearance?.assets;
      if (Array.isArray(assets)) assets.forEach((asset, index) => { if (asset && typeof asset === 'object') assets[index] = fn(asset); });
      const appearance=entry?.settings?.appearance;
      if(appearance?.reference)appearance.reference=fn(appearance.reference);
      if(Array.isArray(appearance?.extra_references))appearance.extra_references.forEach((spec,index)=>{if(spec&&typeof spec==='object')appearance.extra_references[index]=fn(spec);});
    }
  }
  function packStore(store, art = {}) {
    // Replace every embedded PNG with an `art:` reference. Returns the packed
    // store and only the art entries still referenced by it.
    const packed = clone(store), kept = {};
    eachAsset(packed, asset => {
      if (typeof asset.data !== 'string' || !asset.data.startsWith(ART_PREFIX)) {
        if (typeof asset.data === 'string' && asset.data.startsWith('art:') && art[asset.data.slice(4)]) kept[asset.data.slice(4)] = art[asset.data.slice(4)];
        return asset;
      }
      let key = hashText(asset.data), suffix = 0;
      while ((art[key] ?? kept[key]) !== undefined && (art[key] ?? kept[key]) !== asset.data) key = `${key.slice(0, 16)}-${++suffix}`;
      kept[key] = asset.data;
      return {...asset, data: `art:${key}`};
    });
    return {store: packed, art: kept};
  }
  function unpackStore(store, art = {}) {
    const unpacked = clone(store);
    eachAsset(unpacked, asset => (typeof asset.data === 'string' && asset.data.startsWith('art:') && art[asset.data.slice(4)])
      ? {...asset, data: art[asset.data.slice(4)]} : asset);
    return unpacked;
  }
  function storeBytes(store, art) {
    return JSON.stringify(store).length + JSON.stringify(art).length;
  }
  function trimStore(store, art, limit = STORE_LIMIT) {
    // Oldest recent compositions go first; the newest (last) is kept as long
    // as it fits beside the named recipes. Named recipes are never dropped.
    let packed = packStore(store, art), dropped = 0;
    while (storeBytes(packed.store, packed.art) > limit && (packed.store.recent || []).length) {
      packed.store.recent.shift(); dropped++;
      packed = packStore(packed.store, packed.art);
    }
    return {...packed, dropped, fits: storeBytes(packed.store, packed.art) <= limit};
  }

  /* `keep`, when given, answers for an incoming object the equal object the
     editor already holds, which is kept as it is (render-objects.js). */
  function validate(raw, catalog, keep = null) {
    if (!raw || raw.format !== FORMAT || raw.version !== 1 || !raw.settings) {
      throw new Error(t('Choose a CartoVox cartography recipe JSON file (version 1).'));
    }
    const input = raw.settings;
    const ids = catalog.layers.map(x => x.id);
    if (!catalog.bases.some(x => x.id === input.base)) throw new Error(t('Unknown starting style.'));
    if (!Array.isArray(input.layers) || !input.layers.length || input.layers.some(x => !ids.includes(x))) {
      throw new Error(t('The recipe must contain known map layers.'));
    }
    const order = input.layer_order || ids;
    if (!Array.isArray(order) || new Set(order).size !== order.length || order.some(x => !ids.includes(x))) {
      throw new Error(t('The recipe has invalid layer ordering.'));
    }
    if (input.appearance != null && (typeof input.appearance !== 'object' || Array.isArray(input.appearance))) throw new Error(t('Appearance must be an object.'));
    const appearance = {...clone(catalog.appearance_defaults), ...(input.appearance || {})};
    if (Object.keys(appearance).some(x => !Object.hasOwn(catalog.appearance_defaults, x))) throw new Error(t('Unknown appearance option.'));
    if (!['world', ...catalog.map_styles.map(x => x.id)].includes(appearance.map_style)
      || !['custom', ...catalog.art_directions.map(x => x.id)].includes(appearance.art_direction)
      || !catalog.filters.includes(appearance.filter) || !['km', 'mi', 'nmi'].includes(appearance.scale_unit)) {
      throw new Error(t('The recipe contains an unknown palette, art direction, filter, or unit.'));
    }
    function number(value, min, max) {
      if (value === null || !['number', 'string'].includes(typeof value) || String(value).trim() === '') throw new Error(t('A recipe value must be a number.'));
      const n = Number(value);
      if (!Number.isFinite(n) || n < min || n > max) throw new Error(t('A recipe value is outside its supported range.'));
      return n;
    }
    appearance.ocean_bands = number(appearance.ocean_bands, 0, 24);
    if (!Number.isInteger(appearance.ocean_bands)) throw new Error(t('Ocean bands must be a whole number.'));
    appearance.contour_interval = number(appearance.contour_interval, 100, 5000);
    if (!['off', 'subtle', 'full'].includes(appearance.relief_depth || 'off')) {
      throw new Error(t('Choose a supported relief depth.'));
    }
    appearance.relief_depth = appearance.relief_depth || 'off';
    if (!['drawn', 'painted', 'line_art'].includes(appearance.stamp_style || 'drawn')) throw new Error(t('Choose a supported stamp style.'));
    appearance.stamp_style = appearance.stamp_style || 'drawn';
    // The author's own symbol pack (world/symbol_packs.py), or none.
    if (appearance.symbol_pack != null && !/^pack_[0-9a-f]{16}$/.test(String(appearance.symbol_pack))) throw new Error(t('Choose a symbol pack on this computer.'));
    appearance.symbol_pack = appearance.symbol_pack ?? null;
    // The author's own realm palette (world/colour_ramps.py), "default", or null (world default).
    if (appearance.realm_palette != null && appearance.realm_palette !== '' && appearance.realm_palette !== 'default'
        && !/^[a-z0-9][a-z0-9-]{0,39}$/.test(String(appearance.realm_palette))) {
      throw new Error(t('Unknown realm palette.'));
    }
    appearance.realm_palette = appearance.realm_palette || null;
    appearance.relief_depth_strength = number(
      appearance.relief_depth_strength === undefined
        ? 1 : appearance.relief_depth_strength, 0, 1);
    appearance.graticule_step = number(appearance.graticule_step, 5, 90);
    appearance.settlement_density = number(appearance.settlement_density, .25, 2);
    appearance.custom_ramp = rampTools.validate(appearance.custom_ramp ?? null);
    const styles = appearance.layer_styles;
    if (!styles || Array.isArray(styles) || typeof styles !== 'object') throw new Error(t('Invalid layer styles.'));
    appearance.layer_styles = {};
    for (const [id, spec] of Object.entries(styles)) {
      if (!ids.includes(id) || !spec || typeof spec !== 'object' || Array.isArray(spec)) throw new Error(t('Unknown layer style.'));
      const clean = {};
      for (const [key, value] of Object.entries(spec)) {
        if (key === 'color' || key === 'halo_color' || (key === 'water_color' && id === 'labels')) {
          if (typeof value !== 'string' || !/^#[a-f0-9]{6}$/i.test(value)) throw new Error(t('Invalid ink colour.'));
          clean[key] = value;
        } else if (key === 'font' || key === 'symbol') {
          const choices = key === 'font' ? ['serif', 'italic', 'display'] : ['default', 'circle', 'square', 'diamond', 'triangle', 'star'];
          if (!choices.includes(value) && !(key === 'font' && /^font:font_[0-9a-f]{16}$/.test(value || ''))) throw new Error(t('Unknown font or marker symbol.'));
          clean[key] = value;
        } else if (key === 'x' || key === 'y') {
          clean[key] = number(value, 0, 100);
        } else if (['opacity', 'width', 'size', 'density', 'halo_width'].includes(key)) {
          clean[key] = number(value, ['opacity', 'halo_width'].includes(key) ? 0 : .25, key === 'opacity' ? 1 : 4);
        } else if (key === 'blend') {
          // How the layer meets the ones under it (cartography.SHEET_BLENDS).
          if (!(catalog.blends || ['normal']).includes(value)) throw new Error(t('Unknown blend mode.'));
          clean[key] = value;
        } else if (key === 'design') {
          // Map furniture designs (world/map_furniture.py), as the catalogue lists them.
          const designs = (id === 'paper' ? catalog.paper?.designs : catalog.furniture?.designs?.[id]) || [];
          if (!designs.some(design => design.id === value)) throw new Error(t('Unknown map furniture design.'));
          clean[key] = value;
        } else if ((id === 'cartouche' && ['title', 'subtitle', 'author', 'date'].includes(key)) || (id === 'legend' && key === 'title')) {
          const limit = catalog.furniture?.cartouche_text?.[key] || 120;
          if (typeof value !== 'string' || value.length > limit || /[\u0000-\u001f]/.test(value)) throw new Error(t('Cartouche text must be one line of printable characters.'));
          clean[key] = value.split(/\s+/).filter(Boolean).join(' ');
        } else if (id === 'legend' && key === 'columns') {
          if (value !== 1 && value !== 2) throw new Error(t('A legend has one or two columns.'));
          clean[key] = value;
        } else if (id === 'legend' && key === 'omit') {
          // Rows the author leaves out (world/map_furniture.py LEGEND_ROWS).
          const rows = (catalog.furniture?.legend_rows || []).map(row => row.id);
          if (!Array.isArray(value) || value.some(row => !rows.includes(row))) throw new Error(t('A legend leaves out only rows it can show.'));
          clean[key] = rows.filter(row => value.includes(row));
        } else if (id === 'border' && key === 'inset') {
          clean[key] = number(value, catalog.furniture?.border_inset?.min ?? 0, catalog.furniture?.border_inset?.max ?? 12);
        } else if ((id === 'compass' || id === 'border' || id === 'cartouche') && key === 'custom') {
          // The author's own rose, border or cartouche (compass-designer.js);
          // the server checks each choice (world/furniture_designs.py).
          if (!value || typeof value !== 'object' || Array.isArray(value)) throw new Error(t('Unknown layer style option.'));
          clean[key] = {...value};
        } else if (catalog.line_styles?.[id]?.[key]) {
          // The coastline's and realm borders' line looks (cartography.LINE_STYLES).
          const rule = catalog.line_styles[id][key];
          if (rule.choices) {
            if (!rule.choices.some(choice => choice.id === value)) throw new Error(t('Unknown line style.'));
            clean[key] = value;
          } else clean[key] = number(value, rule.min, rule.max);
        } else throw new Error(t('Unknown layer style option.'));
      }
      appearance.layer_styles[id] = clean;
    }
    const landmarkStyles = appearance.landmark_styles || {};
    if (!landmarkStyles || typeof landmarkStyles !== 'object' || Array.isArray(landmarkStyles) || Object.keys(landmarkStyles).length > 5000) throw Error(t('Invalid landmark styles.'));
    appearance.landmark_styles = Object.create(null);
    for (const [id, spec] of Object.entries(landmarkStyles)) {
      if (!id || id.length > 200 || ['__proto__', 'constructor', 'prototype'].includes(id) || !spec || typeof spec !== 'object' || Array.isArray(spec)) throw Error(t('Invalid landmark style.'));
      const clean = {};
      for (const [key, value] of Object.entries(spec)) {
        if (key === 'visible' && typeof value === 'boolean') clean[key] = value;
        else if (key === 'size') clean[key] = number(value, .25, 4);
        else if (key === 'color' && typeof value === 'string' && /^#[a-f0-9]{6}$/i.test(value)) clean[key] = value;
        else if (key === 'symbol' && ['default','circle','square','diamond','triangle','star'].includes(value)) clean[key] = value;
        else throw Error(t('Invalid landmark style option.'));
      }
      appearance.landmark_styles[id] = clean;
    }
    // Per-division styling for saved described regions and political
    // divisions. Like the landmark styles above, an unknown key is refused
    // rather than kept, and the fill keys are bounded the same way the server
    // bounds them (world/cartography.py).
    const divisionStyles = appearance.division_styles || {};
    if (!divisionStyles || typeof divisionStyles !== 'object' || Array.isArray(divisionStyles) || Object.keys(divisionStyles).length > 5000) throw Error(t('Invalid division styles.'));
    appearance.division_styles = Object.create(null);
    for (const [id, spec] of Object.entries(divisionStyles)) {
      if (!id || id.length > 200 || ['__proto__', 'constructor', 'prototype'].includes(id) || !spec || typeof spec !== 'object' || Array.isArray(spec)) throw Error(t('Invalid division style.'));
      const clean = {};
      for (const [key, value] of Object.entries(spec)) {
        if (key === 'visible' && typeof value === 'boolean') clean[key] = value;
        else if (key === 'opacity') clean[key] = number(value, 0, 1);
        else if (key === 'width') clean[key] = number(value, .25, 8);
        else if ((key === 'color' || key === 'fill') && typeof value === 'string' && /^#[a-f0-9]{6}$/i.test(value)) clean[key] = value;
        else throw Error(t('Invalid division style option.'));
      }
      appearance.division_styles[id] = clean;
    }
    appearance.page_labels = lettering.validate(appearance.page_labels);
    appearance.scene = sceneTools.validate(appearance.scene, catalog.scene_defaults);
    appearance.lighting = lightingTools.validate(appearance.lighting);
    appearance.label_layout = placeLabels.validateLayout(appearance.label_layout);
    appearance.reference = referenceTools.validate(appearance.reference);
    appearance.extra_references = referenceTools.validateList(appearance.extra_references ?? [], appearance.reference);
    appearance.assets = artTools.validate(appearance.assets);
    appearance.objects = objectTools.validate(appearance.objects, catalog, appearance.assets, keep);
    appearance.object_layers = objectTools.validateLayers(appearance.object_layers, appearance.objects);
    appearance.object_groups = objectTools.validateGroups(appearance.object_groups || {}, appearance.objects, appearance.object_layers.map(layer => layer.id));
    const clipTools = typeof module !== 'undefined' && module.exports ? require('./render-clips.js') : globalThis.AtlasRenderClips;
    appearance.clip_masks = clipTools.validate(appearance.clip_masks ?? []);
    clipTools.checkUses(appearance.objects, appearance.object_groups, appearance.clip_masks);
    const paintingTools = typeof module !== 'undefined' && module.exports ? require('./render-painting.js') : globalThis.AtlasRenderPainting;
    appearance.painting = paintingTools.validate(appearance.painting ?? [], appearance.object_layers.map(layer => layer.id));
    const linkTools = typeof module !== 'undefined' && module.exports ? require('./render-structure-links.js') : globalThis.AtlasStructureLinks;
    appearance.structure_links = linkTools ? linkTools.validate(appearance.structure_links ?? [], appearance.objects) : [];
    appearance.label_edits = placeLabels.validate(appearance.label_edits);
    appearance.showcase_review = showcaseTools.validateReview(
      appearance.showcase_review, catalog.showcase_briefs || []);
    if (input.base === 'coastline' && input.layers.some(x => ['ocean', 'land', 'biomes', 'realms', 'relief', 'lakes'].includes(x))) {
      throw new Error(t('Coastline-only recipes cannot include filled layers.'));
    }
    if (input.base === 'mono' && input.layers.includes('relief')) throw new Error(t('Monochrome recipes cannot include relief shading.'));
    return {format: FORMAT, version: 1, name: String(raw.name || 'My map style').slice(0, 80),
      settings: {base: input.base, layers: [...new Set(input.layers)], layer_order: [...order, ...ids.filter(x => !order.includes(x))], appearance,
        detail: number(input.detail || 0, 0, 1), textures: {}}};
  }

  function create({document: doc, studio, state, changed, storage, URL: urls,
                   Blob: BlobType, request, requestConfirmation, settings, history,
                   previewSettings, previewBlob, renderSettings, refreshPlan, redrawPreview,
                   durable = false, sceneOnly = false}) {
    // What a local scene may hold (world/render_studio.py LOCAL_SCENE_LAYERS).
    const localLayer = id => ['scene', 'objects', 'scene_relief', 'lighting', 'scene_grid', 'captions', 'paper',
      'compass', 'scale_bar', 'cartouche', 'border'].includes(id);
    // "Only layers in use" lists the checked layers alone: a sheet uses a
    // dozen of the thirty, and the rest are a long scroll between them.
    const inUseOnly = () => Boolean(doc.getElementById?.('render-layers-in-use')?.checked);
    const visibleOrder = () => studio.layerOrder.filter(id => (!sceneOnly || localLayer(id))
      && (!inUseOnly() || studio.layers?.includes(id)));
    function checked(raw, catalog = studio.catalog, keep = null) {
      const safe = validate(raw, catalog, keep);
      if (sceneOnly && (safe.settings.appearance.scene.space !== 'local' || !safe.settings.layers.length ||
          safe.settings.layers.some(id => !localLayer(id)))) {
        throw Error(t('This workspace accepts local scene recipes. World maps can be opened in the World Library.'));
      }
      return safe;
    }

    /* Ask before throwing work away. Without a dialog to ask through (a
       headless test), the action simply runs. */
    function confirmThen(options, action) {
      Helpers.confirmThen(requestConfirmation, options, action);
    }
    const node = id => doc.getElementById(id);
    const listeners = [];
    const layerSettings = () => JSON.stringify([studio.layerOrder, studio.layers,
      studio.appearance?.layer_styles, studio.appearance?.landmark_styles, studio.appearance?.division_styles]);
    function restoreHistory(value, editorContext) {
      if (objectEditor?.restorePositions?.(value, editorContext)) return;
      const previousLayers = layerSettings();
      const safe = checked({format: FORMAT, version: 1, settings: value}, studio.catalog, objectEditor?.keeper?.()).settings;
      Object.assign(studio, {base: safe.base, layers: safe.layers, appearance: safe.appearance,
        layerOrder: safe.layer_order, detail: safe.detail, resolution: value.resolution,
        textures: clone(value.textures || {})});
      objectEditor?.retainHistoryContext(editorContext);
      current = 'custom';
      render({keepLayers: previousLayers === layerSettings()});
      changed();
    }
    function applyDirectionSettings(value, label) {
      const safe = checked({format: FORMAT, version: 1, settings: value}).settings;
      const before = settings();
      Object.assign(studio, {base: safe.base, layers: safe.layers, appearance: safe.appearance,
        layerOrder: safe.layer_order, detail: safe.detail,
        resolution: value.resolution || studio.resolution,
        textures: clone(value.textures || {})});
      current = 'custom';
      history.record(label, before, settings());
      render();
      changed();
    }
    history ||= historyTools.create({apply: restoreHistory, limit: 40});
    const placeEditor = placeLabels.create({document: doc, studio, state,
      changed: update, message, renderLayers, requestConfirmation, history, settings});
    const objectEditor = objectTools.create({document: doc, studio, state,
      changed: update, message, renderLayers, request, requestConfirmation,
      settings, history, selectionChanged: refreshCaptionPaths, URL: urls});
    const directionEditor = directionTools.create({document: doc, studio, settings,
      apply: applyDirectionSettings,
      preview: value => {
        if (typeof previewSettings !== 'function') throw Error(t('Direction preview is unavailable.'));
        return previewSettings(value);
      },
      message, isLocal: () => sceneOnly || studio.appearance?.scene?.space === 'local'
        || studio.layers?.some(id => id === 'scene' || id === 'scene_grid'),
      // Each card shows this world in its direction (render-art-directions.js).
      swatch: typeof previewBlob === 'function' ? previewBlob : null,
      owner: () => state?.activeWorldId});
    const showcaseEditor = showcaseTools.create({document: doc, studio, settings,
      apply: applyDirectionSettings, previewBlob, renderSettings, message, request,
      ownerId: () => state.activeWorldId, URL: urls,
      ownerKind: () => sceneOnly ? 'scene' : 'world',
      isLocal: () => sceneOnly || studio.appearance?.scene?.space === 'local'
        || studio.layers?.some(id => id === 'scene' || id === 'scene_grid')});
    // Colours by height: one undo step per change, like any appearance edit.
    const rampEditor = rampTools.create({document: doc, studio, message,
      commit(label, value) {
        const before = settings();
        studio.appearance.custom_ramp = value; update();
        history.record(label, before, settings());
        rampEditor.render();
      }});
    if (!featureLetteringTools?.create && !sceneOnly) {
      throw Error(t('Feature lettering tools are unavailable. Reload the world editor.'));
    }
    // Standalone scenes have no world feature paths. Keep their shared recipe
    // editor usable without loading a world-only helper and its data endpoint.
    const featureLetteringEditor = featureLetteringTools?.create
      ? featureLetteringTools.create({document:doc,studio,state,request,
        isLocal:()=>sceneOnly||studio.appearance?.scene?.space==='local'
          ||studio.layers?.some(id=>id==='scene'||id==='scene_grid'),
        onAdd(caption,row){
          if(studio.appearance.page_labels.length>=50)throw Error(t('A composition can contain up to 50 captions.'));
          rememberCaptions();studio.appearance.page_labels.push(caption);
          captionsChanged(`add ${lettering.ROLES[caption.role]?.label.toLowerCase()||'feature'} label`);
          if(!studio.layers.includes('captions'))studio.layers.push('captions');
          renderCaptions();renderLayers();update();
        }})
      : {render() {}, init() {}, dispose() {}};
    let captionBefore = null;
    let captionWorld=null,captionSignature='';
    function rememberCaptions(){captionBefore=settings();}
    function captionsChanged(label='edit caption'){
      history.record(label,captionBefore,settings());captionBefore=null;
      captionSignature=JSON.stringify(studio.appearance.page_labels);
    }
    let recipes = [];
    let current = 'custom';
    let loadedWorld = null;
    let alive = true;
    function listen(el, event, fn) {
      if (!el) return;
      el.addEventListener(event, fn); listeners.push([el, event, fn]);
    }
    function message(text) { if (node('render-recipe-status')) node('render-recipe-status').textContent = text; }
    function readJson(key) {
      try {
        const raw = JSON.parse(storage?.getItem(key) || '{}');
        return raw && typeof raw === 'object' && !Array.isArray(raw) ? raw : {};
      } catch (_) { message(t('Saved recipes could not be read. You can still import a recipe file.')); return {}; }
    }
    function readStore() { return unpackStore(readJson(STORAGE_KEY), readJson(ART_KEY)); }
    function saveStore(data, {quiet = false} = {}) {
      const trimmed = trimStore(data, readJson(ART_KEY));
      if (!trimmed.fits) {
        message(t('Saved recipes and their artwork exceed the {size} MB this browser can keep. Remove a saved recipe or its custom art, or export a recipe file.', {size: Math.round(STORE_LIMIT / 1048576 * 10) / 10}));
        return false;
      }
      try {
        if (!storage) throw new Error();
        storage.setItem(STORAGE_KEY, JSON.stringify(trimmed.store));
        storage.setItem(ART_KEY, JSON.stringify(trimmed.art));
        if (trimmed.dropped && !quiet) message(trimmed.dropped === 1 ? t('1 older last-composition were dropped to stay within browser storage.') : t('{count} older last-compositions were dropped to stay within browser storage.', {count: trimmed.dropped}));
        return true;
      } catch (_) { message(t('Local storage is unavailable or full. Export a recipe file to keep these settings.')); return false; }
    }
    let persisted = '';
    function record(name) {
      if (!studio.catalog || !studio.layers) throw new Error(t('Open a saved world and wait for its map controls to load.'));
      return {format: FORMAT, version: 1, name, settings: {
        base: studio.base, layers: studio.layers, appearance: studio.appearance,
        layer_order: studio.layerOrder || studio.catalog.layers.map(x => x.id), detail: studio.detail}};
    }
    function persist() {
      if (durable) return; // Project documents own current compositions; retain legacy data for migration.
      if (!state.activeWorldId || !studio.catalog || !studio.appearance) return;
      const entry = {world: state.activeWorldId, recipe: record('Last composition')};
      const signature = JSON.stringify(entry);
      if (signature === persisted) return;
      const stored = readStore();
      // One current recipe per world, bounded to the most recently edited
      // worlds and to the storage budget; the newest entry is trimmed last.
      const recent = (Array.isArray(stored.recent) ? stored.recent : [])
        .filter(x => x && typeof x.world === 'string' && x.world !== state.activeWorldId).slice(-(RECENT_LIMIT - 1));
      recent.push(entry);
      if (saveStore({...stored, recent}, {quiet: true})) persisted = signature;
    }
    function update() {
      current = 'custom';
      if (node('render-recipe')) node('render-recipe').value = current;
      objectEditor.refresh(); refreshCaptionPaths(); changed();
    }
    function apply(recipe) {
      const safe = checked(recipe);
      const before = settings();
      Object.assign(studio, {base: safe.settings.base, layers: safe.settings.layers,
        layerOrder: safe.settings.layer_order, appearance: safe.settings.appearance,
        detail: safe.settings.detail, textures: {}});
      current = 'custom';
      history.record('apply map recipe',before,settings());
      render(); changed();
    }
    function option(select, value, label) {
      const opt = doc.createElement('option'); opt.value = value; opt.textContent = label; select.appendChild(opt);
    }
    function refreshRealmPalettes() {
      const select = node('render-realm-palette');
      if (!select) return;
      const fill = ramps => {
        const realms = (Array.isArray(ramps) ? ramps : []).filter(row => row.kind === 'realms');
        select.replaceChildren();
        option(select, '', t('World default'));
        option(select, 'default', t('Built-in palette'));
        realms.forEach(row => option(select, row.id, row.name));
        const wanted = studio.appearance?.realm_palette || '';
        select.value = ['', 'default', ...realms.map(r => r.id)].includes(wanted) ? wanted : '';
      };
      const rampsStudio = globalThis.AtlasColourRampStudio?.instance;
      if (rampsStudio?.load) rampsStudio.load().then(fill).catch(() => {});
      else fill([]);
    }
    function render({keepLayers = false} = {}) {
      const catalog = studio.catalog;
      if (!catalog || !node('render-recipe')) return;
      studio.appearance ||= clone(catalog.appearance_defaults);
      studio.layerOrder ||= catalog.layers.map(x => x.id);
      if (loadedWorld !== state.activeWorldId) {
        keepLayers = false;
        loadedWorld = state.activeWorldId;
        const saved = readStore();
        recipes = [];
        for (const value of (Array.isArray(saved.recipes) ? saved.recipes : []).slice(0, 50)) {
          try { recipes.push(checked(value, catalog)); } catch (_) { message(t('An incompatible saved recipe was skipped.')); }
        }
        const recent = (Array.isArray(saved.recent) ? saved.recent : []).find(x => x && x.world === loadedWorld);
        // Every world starts with its own last composition, or the full-color defaults.
        let settings = {base: 'full', layers: catalog.bases.find(x => x.id === 'full').layers,
          appearance: clone(catalog.appearance_defaults), layer_order: catalog.layers.map(x => x.id), detail: 0};
        if (recent) {
          try { settings = checked(recent.recipe, catalog).settings; } catch (_) { message(t('The last composition could not be restored; using defaults.')); }
        }
        Object.assign(studio, {base: settings.base, layers: [...settings.layers], appearance: settings.appearance,
          layerOrder: settings.layer_order, detail: settings.detail, textures: {}});
        current = 'custom';
      }
      const select = node('render-recipe'); select.replaceChildren();
      option(select, 'custom', t('Custom composition'));
      catalog.recipes.forEach(x => option(select, x.id, t(x.label)));
      recipes.forEach((x, i) => option(select, `saved:${i}`, x.name)); select.value = current;
      const palette = node('render-palette'); palette.replaceChildren();
      option(palette, 'world', t("Use world's palette"));
      catalog.map_styles.forEach(x => option(palette, x.id, t(x.label)));
      for (const [id, key] of [['render-palette', 'map_style'], ['render-filter', 'filter'],
        ['render-ocean-bands', 'ocean_bands'], ['render-contour-interval', 'contour_interval'],
        ['render-relief-depth', 'relief_depth'], ['render-stamp-style', 'stamp_style'],
        ['render-grid-step', 'graticule_step'], ['render-scale-unit', 'scale_unit'],
        ['render-settlement-density', 'settlement_density']]) node(id).value = studio.appearance[key];
      // The packs are listed by the symbol pack panel (render-artwork-library.js).
      if (node('render-symbol-pack')) node('render-symbol-pack').value = studio.appearance?.symbol_pack || '';
      refreshRealmPalettes();
      node('render-base').value = studio.base;
      node('render-base-note').textContent = t(catalog.bases.find(x => x.id === studio.base)?.note || '');
      node('render-detail').value = studio.detail;
      node('render-detail-val').textContent = studio.detail ? t('{value} — invented grain', {value: decimalText(studio.detail.toFixed(2))}) : t('off');
      directionEditor.render(); showcaseEditor.render(); featureLetteringEditor.render();
      if (!keepLayers) renderLayers();
      renderCaptions(); placeEditor.render(); objectEditor.render(); rampEditor.render();
    }
    let landmarkCatalog = [];
    const symbols = () => [['default', t('Default')], ['circle', t('Circle')], ['square', t('Square')], ['diamond', t('Diamond')], ['triangle', t('Triangle')], ['star', t('Star')]];
    /* The described regions and political divisions an author can tint one at
       a time. Filled from the plan, like the landmark catalogue beside it, and
       only those the server says can actually be drawn. */
    let divisionCatalog = [];
    let selectedDivision = null;
    /* The picker itself, built once per catalogue: a world's divisions can run
       to thousands, and the layer list is redrawn on every style change. */
    let divisionPicker = null;
    function divisionChoices() {
      if (divisionPicker) return divisionPicker;
      const picker = doc.createElement('select');
      picker.setAttribute('aria-label', t('Individual region or division')); picker.dataset.i18nAttrs = 'aria-label';
      let group = null;
      for (const record of divisionCatalog) {
        /* Grouped under the world's own word for each level (States,
           Counties), as its gazetteer names them. */
        const title = record.group || t('Described regions');
        if (!group || group.label !== title) { group = doc.createElement('optgroup'); group.label = title; picker.append(group); }
        option(group, record.id, record.name);
      }
      picker.addEventListener('change', () => { selectedDivision = picker.value; renderLayers(); });
      return divisionPicker = picker;
    }
    let selectedLandmark = null;
    /* The stack is built afresh on every change (a box ticked, a style
       reset, the language changed); the keyboard keeps its place through it
       (shared-helpers.js keepFocus). */
    function renderLayers() {
      const host = node('render-layers');
      if (!host) return;
      Helpers.keepFocus(host, () => drawLayers(host));
    }
    function drawLayers(host) {
      const openedStyles = new Set([...host.querySelectorAll?.('[data-layer-id] > details[open]') || []].map(details => details.parentElement.dataset.layerId));
      host.replaceChildren();
      const order = visibleOrder();
      [...order].reverse().forEach((id, position) => {
        const layer = studio.catalog.layers.find(x => x.id === id);
        if (!layer) return;
        const row = doc.createElement('div'); row.className = 'render-layer-row'; row.dataset.layerId = id;
        // The catalogue's layer names and notes are catalog messages too.
        const named = t(layer.label);
        const label = doc.createElement('label'); label.className = 'render-layer'; label.title = layer.note ? t(layer.note) : layer.note;
        const box = doc.createElement('input'); box.type = 'checkbox'; box.dataset.renderLayer = id;
        box.checked = studio.layers.includes(id); label.append(box, doc.createTextNode(` ${named}`)); row.append(label);
        for (const [direction, text, delta] of [['up', '↑', 1], ['down', '↓', -1]]) {
          const button = doc.createElement('button'); button.type = 'button'; button.textContent = text;
          button.className = 'btn btn-ghost btn-sm'; button.dataset.moveLayer = id; button.dataset.delta = delta;
          button.setAttribute('aria-label', direction === 'up' ? t('Move {layer} up', {layer: named}) : t('Move {layer} down', {layer: named}));
          button.dataset.tip = direction === 'up' ? t('Draw {layer} above the next layer in the stack.', {layer: named})
            : t('Draw {layer} beneath the preceding layer in the stack.', {layer: named});
          button.disabled = direction === 'up' ? position === 0 : position === order.length - 1;
          if (button.disabled) button.dataset.disabledReason = direction === 'up' ? t('{layer} is already the top layer.', {layer: named})
            : t('{layer} is already the bottom layer.', {layer: named});
          row.append(button);
        }
        const details = doc.createElement('details'); details.className = 'render-layer-style'; details.open = openedStyles.has(id);
        const summary = doc.createElement('summary'); summary.textContent = t('Style'); details.append(summary);
        const spec = studio.appearance.layer_styles[id] || {};
        const controls = doc.createElement('div'); controls.className = 'render-style-fields';
        const keys = ['opacity'];
        if ((studio.catalog.blends || []).length > 1) keys.push('blend');
        if (id !== 'lighting') keys.push('color');
        if (['coastline', 'borders', 'contours', 'graticule', 'rivers', 'roads', 'sea_lanes', 'divisions'].includes(id)) keys.push('width');
        const furniture = studio.catalog.furniture || {designs: {}, positions: {}};
        const placed = Object.hasOwn(furniture.positions, id);
        if (furniture.designs[id] || id === 'paper') keys.unshift('design');
        if (id === 'paper') keys.push('size');
        if (['labels', 'settlements', 'landmarks', 'captions', ...Object.keys(furniture.designs)].includes(id)) keys.push('size');
        if (['mountains', 'forests'].includes(id)) keys.push('size', 'density');
        if (['labels', 'captions', ...Object.keys(furniture.designs)].includes(id)) keys.push('halo_color', 'halo_width', 'font');
        if (['settlements', 'landmarks'].includes(id)) keys.push('symbol');
        if (id === 'labels') keys.push('water_color');
        if (placed) keys.push('x', 'y');
        if (id === 'legend') keys.push('columns', 'title');
        if (id === 'border') keys.push('inset');
        if (id === 'cartouche') keys.push('title', 'subtitle', 'author', 'date');
        const lineStyles = studio.catalog.line_styles?.[id] || {};
        keys.push(...Object.keys(lineStyles));
        keys.forEach(key => {
          const field = doc.createElement('label'); field.textContent = {opacity: t('Opacity'), color: id === 'paper' ? t('Stain colour') : ['mountains', 'forests', 'clouds', 'paint'].includes(id) ? t('Recolour') : t('Colour override'), width: t('Line width'), size: t('Size'), density: t('Density'), halo_color: id in furniture.designs ? t('Paper colour') : t('Halo colour'), halo_width: t('Halo width'), water_color: t('Water names colour'), font: t('Typeface'), symbol: t('Symbol'), x: t('Horizontal position (%)'), y: t('Vertical position (%)'),
            blend: t('Blend mode'), design: t('Design'), columns: t('Columns'), inset: t('Margin (%)'), title: t('Title'), subtitle: t('Subtitle'), author: t('Author'), date: t('Date'),
            coast_style: t('Coast style'), lines: t('Number of lines'), spacing: t('Line spacing'), fade: t('Fade'),
            dash: t('Line pattern'), tint: t('Tint band width'), tint_opacity: t('Tint band opacity')}[key];
          const lineRule = lineStyles[key];
          const select = ['font', 'symbol', 'design', 'columns', 'blend'].includes(key) || Boolean(lineRule?.choices);
          const input = doc.createElement(select ? 'select' : 'input'); input.dataset.layerStyle = id; input.dataset.styleKey = key;
          // German nouns keep their capitals.
          input.setAttribute('aria-label', `${named} ${doc.documentElement?.lang === 'de' ? field.textContent : field.textContent.toLowerCase()}`);
          if (select) {
            const choices = key === 'font' ? [['serif', t('Serif')], ['italic', t('Italic serif')], ['display', t('Display capitals')]]
              : key === 'design' ? (id === 'paper' ? studio.catalog.paper.designs : furniture.designs[id]).map(design => [design.id, t(design.label)])
              : key === 'columns' ? [['1', t('One column')], ['2', t('Two columns')]]
              : key === 'blend' ? studio.catalog.blends.map(mode => [mode, t(BLEND_LABELS[mode] || mode)])
              : lineRule ? lineRule.choices.map(choice => [choice.id, t(choice.label)])
              : symbols();
            choices.forEach(([value, text]) => option(input, value, text));
            if (key === 'font') globalThis.AtlasAuthorFonts?.populateSelect?.(input, { doc });
            input.value = key === 'columns' ? String(spec.columns || 1)
              : key === 'blend' ? spec.blend || layer.blend || 'normal'
              : lineRule ? spec[key] || choices[0][0]
              : spec[key] || (key === 'symbol' ? 'default' : key === 'design' ? choices[0][0] : id === 'captions' ? 'display' : 'serif');
          } else if (['title', 'subtitle', 'author', 'date'].includes(key)) {
            input.type = 'text'; input.value = spec[key] || '';
            input.maxLength = furniture.cartouche_text?.[key] || 120;
            if (key === 'title') input.placeholder = id === 'legend' ? t('Legend') : t('The world’s name');
          } else {
            input.type = key.includes('color') ? 'color' : 'number';
            const position = key === 'x' || key === 'y';
            const fallback = position ? furniture.positions[id]?.[key] ?? 50 : key === 'inset' ? furniture.border_inset?.default ?? 2 : 1;
            input.value = spec[key] ?? (key === 'color' ? (id === 'paper' ? '#7a5c38' : '#333333') : key === 'halo_color' ? '#ffffff'
              : key === 'water_color' ? '#243e60' : fallback);
            if (lineRule) {
              input.min = lineRule.min; input.max = lineRule.max; input.step = lineRule.step;
              input.value = spec[key] ?? lineRule.default;
            } else if (input.type !== 'color') {
              input.min = position || ['opacity', 'halo_width', 'inset'].includes(key) ? 0 : .25;
              input.max = position ? 100 : key === 'opacity' ? 1 : key === 'inset' ? furniture.border_inset?.max ?? 12 : 4;
              input.step = position || key === 'inset' ? .1 : .05;
            }
          }
          field.append(input); controls.append(field);
        });
        if (id === 'compass' || id === 'border' || id === 'cartouche') {
          // A rose, border or cartouche of the author's own (compass-designer.js).
          const own = doc.createElement('button');
          own.type = 'button';
          own.className = 'btn btn-ghost btn-sm';
          own.dataset.compassDesignerOpen = 'routed';
          own.dataset.furnitureLayer = id;
          own.dataset.tip = t('Create a custom design for the {layer} layer of this map.', {layer: named});
          own.textContent = id === 'compass' ? t('Design your own rose…')
            : id === 'cartouche' ? t('Design your own cartouche…') : t('Design your own border…');
          controls.append(own);
        }
        if (id === 'legend') {
          // The rows the shown layers would put in the legend, each one the
          // author may leave out.
          const omitted = new Set(spec.omit || []);
          const rows = (furniture.legend_rows || []).filter(row => studio.layers?.includes(row.layer));
          if (rows.length) {
            const fieldset = doc.createElement('fieldset'); fieldset.className = 'render-legend-omit';
            const caption = doc.createElement('legend'); caption.textContent = t('Leave out of the legend'); fieldset.append(caption);
            for (const row of rows) {
              const label = doc.createElement('label');
              const box = doc.createElement('input'); box.type = 'checkbox'; box.dataset.legendOmit = row.id;
              box.checked = omitted.has(row.id);
              label.append(box, doc.createTextNode(` ${t(row.label)}`)); fieldset.append(label);
            }
            controls.append(fieldset);
          }
        }
        if (id === 'landmarks' && landmarkCatalog.length) {
          const pickerLabel = doc.createElement('label'); pickerLabel.textContent = t('Individual landmark');
          const picker = doc.createElement('select'); picker.setAttribute('aria-label', t('Individual landmark'));
          for (const record of landmarkCatalog) option(picker, record.id, record.name);
          if (!landmarkCatalog.some(record => record.id === selectedLandmark)) selectedLandmark = landmarkCatalog[0].id;
          picker.value = selectedLandmark;
          picker.addEventListener('change', () => { selectedLandmark = picker.value; renderLayers(); });
          pickerLabel.append(picker); controls.append(pickerLabel);
          for (const record of landmarkCatalog.filter(record => record.id === selectedLandmark)) {
            const group = doc.createElement('fieldset');
            const legend = doc.createElement('legend'); legend.textContent = record.name; group.append(legend);
            const individual = Object.hasOwn(studio.appearance.landmark_styles || {}, record.id) ? studio.appearance.landmark_styles[record.id] : {};
            for (const [key, text] of [['visible', t('Visible')], ['color', t('Colour')], ['size', t('Size')], ['symbol', t('Symbol')]]) {
              const label = doc.createElement('label'); label.textContent = text;
              const input = doc.createElement(key === 'symbol' ? 'select' : 'input');
              input.dataset.landmarkStyle = record.id; input.dataset.styleKey = key;
              input.setAttribute('aria-label', `${record.name} ${text.toLowerCase()}`);
              if (key === 'symbol') {
                for (const [value, name] of symbols()) option(input, value, name);
                input.value = individual.symbol ?? spec.symbol ?? 'default';
              } else {
                input.type = key === 'visible' ? 'checkbox' : key === 'size' ? 'number' : 'color';
                if (key === 'visible') input.checked = individual.visible !== false;
                else input.value = individual[key] ?? spec[key] ?? (key === 'color' ? '#7d3d34' : 1);
                if (key === 'size') { input.min = .25; input.max = 4; input.step = .05; }
              }
              label.append(input); group.append(label);
            }
            const resetOne = doc.createElement('button'); resetOne.type = 'button'; resetOne.textContent = t('Use layer style');
            resetOne.addEventListener('click', () => { const before = settings(); delete studio.appearance.landmark_styles[record.id]; history.record('reset landmark style', before, settings()); renderLayers(); update(); });
            group.append(resetOne); controls.append(group);
          }
        }
        if (id === 'divisions' && divisionCatalog.length) {
          /* One saved described region or political division at a time, the
             way an individual landmark is styled above. */
          const pickerLabel = doc.createElement('label'); pickerLabel.textContent = t('Individual region or division');
          pickerLabel.dataset.i18n = 'Individual region or division';
          const picker = divisionChoices();
          if (!divisionCatalog.some(record => record.id === selectedDivision)) selectedDivision = divisionCatalog[0].id;
          picker.value = selectedDivision;
          pickerLabel.append(picker); controls.append(pickerLabel);
          for (const record of divisionCatalog.filter(record => record.id === selectedDivision)) {
            const fieldset = doc.createElement('fieldset');
            const legend = doc.createElement('legend'); legend.textContent = record.name; fieldset.append(legend);
            const individual = Object.hasOwn(studio.appearance.division_styles || {}, record.id) ? studio.appearance.division_styles[record.id] : {};
            for (const [key, text] of [['visible', 'Visible'], ['fill', 'Fill colour'], ['color', 'Boundary colour'], ['opacity', 'Fill opacity'], ['width', 'Boundary width']]) {
              const label = doc.createElement('label'); label.textContent = text; label.dataset.i18n = text;
              const input = doc.createElement('input');
              input.dataset.divisionStyle = record.id; input.dataset.styleKey = key;
              input.setAttribute('aria-label', `${record.name} ${t(text).toLowerCase()}`);
              input.type = key === 'visible' ? 'checkbox' : key === 'opacity' || key === 'width' ? 'number' : 'color';
              if (key === 'visible') input.checked = individual.visible !== false;
              else if (key === 'opacity') { input.min = 0; input.max = 1; input.step = .05; input.value = individual.opacity ?? .35; }
              else if (key === 'width') { input.min = .25; input.max = 8; input.step = .25; input.value = individual.width ?? spec.width ?? 1; }
              /* What the sheet draws until the author picks: the boundary in
                 the layer's ink, and a suggested fill (none is drawn until one
                 is chosen). */
              else input.value = individual[key] ?? (key === 'color' ? spec.color || '#547d9b' : '#8fa2c8');
              label.append(input); fieldset.append(label);
            }
            const resetOne = doc.createElement('button'); resetOne.type = 'button'; resetOne.textContent = t('Use layer style');
            resetOne.dataset.i18n = 'Use layer style';
            resetOne.addEventListener('click', () => { const before = settings(); delete studio.appearance.division_styles[record.id]; history.record('reset division style', before, settings()); renderLayers(); update(); });
            fieldset.append(resetOne); controls.append(fieldset);
          }
        }
        const reset = doc.createElement('button'); reset.type = 'button'; reset.className = 'text-btn';
        reset.dataset.tip = t('Restore the default appearance of the {layer} layer.', {layer: named});
        reset.dataset.resetLayer = id; reset.textContent = t('Reset style'); controls.append(reset);
        const hint = doc.createElement('small');
        hint.textContent = spec.color ? t('Custom colour {color}', {color: spec.color}) : t('Original colours; choose a colour to override.');
        if (id === 'objects') hint.textContent += ' ' + t('A layer colour also flattens imported art and textures into one-colour silhouettes; tint individual objects instead to keep their artwork.');
        if (id === 'mountains' || id === 'forests') hint.textContent += ' ' + t('Size scales each glyph; density changes how many stand on the same land. A layer colour flattens the artwork into one-colour silhouettes.');
        controls.append(hint); details.append(controls); row.append(details); host.append(row);
      });
    }
    /* The artwork a caption can align to or copy a path from. Every caption
       row has both pickers, so a crowded sheet would fill them with tens of
       thousands of entries on every edit: a long list is filled when the
       author reaches for the picker, and a list that has not changed since
       it was filled is left alone. */
    const EAGER_CHOICES=200,choiceLists=new WeakMap(),choiceMemo=new Map();
    // Remembered per list of objects: an edit replaces the list.
    const choiceFields=object=>object.id+'\u0000'+object.name+'\u0000'+object.kind+'\u0000'+object.blend;
    function objectChoices(name,fits){
      const objects=studio.appearance.objects||[],held=choiceMemo.get(name);
      if(held&&held.objects===objects&&held.length===objects.length)return held.rows;
      // An edit replaces the list and the objects it changed; if none of
      // those changed what a picker shows, the picker's rows stand.
      if(held&&held.length===objects.length&&objects.every((object,i)=>object===held.items[i]||choiceFields(object)===held.fields[i])){
        Object.assign(held,{objects,items:[...objects]});return held.rows;
      }
      const rows=objects.filter(fits).map(object=>[object.id,object.name]);
      rows.key=rows.map(([id,label])=>id+'\u0000'+label).join('\u0001');
      choiceMemo.set(name,{objects,length:objects.length,rows,items:[...objects],fields:objects.map(choiceFields)});
      return rows;
    }
    function fillChoices(select){
      const pending=choiceLists.get(select);
      if(!pending||pending.filled===pending.rows.key)return;
      const current=select.value,fragment=doc.createDocumentFragment();
      for(const [id,name]of pending.rows){const opt=doc.createElement('option');opt.value=id;opt.textContent=name;fragment.append(opt);}
      select.replaceChildren(select.options[0]||doc.createElement('option'),fragment);
      select.value=pending.rows.some(([id])=>id===current)?current:'';
      pending.filled=pending.rows.key;
    }
    function offerChoices(select,rows,placeholder){
      const pending=choiceLists.get(select);
      if(pending&&(pending.rows===rows||pending.filled===rows.key)){pending.rows=rows;return;}
      const current=select.value;
      if(!select.options.length||select.options[0].value!=='')option(select,'',placeholder);
      choiceLists.set(select,{rows,filled:null});
      if(rows.length<=EAGER_CHOICES){fillChoices(select);return;}
      // Only the placeholder and the current choice until the picker is used.
      select.replaceChildren(select.options[0]);
      const held=rows.find(([id])=>id===current);
      if(held)option(select,held[0],held[1]);
      select.value=held?current:'';
      if(!select.dataset.choicesLater){
        select.dataset.choicesLater='';
        for(const type of ['focus','pointerdown','keydown'])select.addEventListener(type,()=>fillChoices(select));
      }
    }
    const pathChoices=()=>objectChoices('path',object=>['path','polygon','line','ellipse'].includes(object.kind));
    const alignChoices=()=>objectChoices('align',object=>object.blend!=='erase');
    function refreshCaptionPaths() {
      const host=node('render-captions');if(!host)return;
      const paths=pathChoices(),aligned=alignChoices();
      host.querySelectorAll('[data-caption-path]').forEach(select=>{
        // Empty pickers have no ring or path state to refresh on a move.
        const pending=choiceLists.get(select);
        if(pending?.rows===paths && pending.empty && !select.value) return;
        offerChoices(select,paths,t('Choose a drawing'));
        choiceLists.get(select).empty=!select.value;
        const index=select.dataset.captionPath,object=select.value?studio.appearance.objects?.find(item=>item.id===select.value):null;
        const compound=!!object?.rings?.length,ring=compound?objectEditor.captionRing(object.id):null;
        const button=host.querySelector(`[data-caption-path-index="${index}"][data-caption-path-action="attach"]`);
        // A path the caption cannot hold is refused here, not after a press.
        let refusal='';
        if(object&&(!compound||ring)){try{lettering.copyPath(object,studio.catalog,ring?.index);}catch(error){refusal=error.message;}}
        if(button){
          const number=Number(index)+1;
          button.textContent=ring?t('Use Ring {ring} boundary',{ring:ring.index+1}):compound?t('Select Active ring in Draw'):t('Use drawing path');
          button.setAttribute('aria-label',ring?t('Caption {number} use ring {ring} boundary',{number,ring:ring.index+1}):compound?t('Caption {number} select active ring in draw',{number}):t('Caption {number} use drawing path',{number}));
          button.disabled=!paths.length||(compound&&!ring)||Boolean(refusal);
        }
        const note=host.querySelector(`[data-caption-path-source="${index}"]`);
        if(note){note.hidden=!compound&&!refusal;note.textContent=refusal||(!compound?'':ring?t('Copy Ring {ring} of {count} from {name}: {anchors} anchors and its closing segment. Change Active ring under Draw and arrange to choose another boundary.',{ring:ring.index+1,count:ring.count,name:object.name,anchors:ring.anchors}):t('Select {name} under Draw and arrange, then choose its Active ring. Only that boundary will be copied.',{name:object.name}));}
      });
      host.querySelectorAll('[data-caption-align-object]').forEach(select=>{
        if(choiceLists.get(select)?.rows===aligned) return;
        offerChoices(select,aligned,t('Choose artwork'));
        const button=host.querySelector(`[data-caption-align="${select.dataset.captionAlignObject}"]`);if(button)button.disabled=!aligned.length;
      });
    }
    let captionRows='';
    // The render plan's measured caption widths (map_lettering.extents): the
    // sheet is lettered with the renderer's faces, not the browser's.
    let captionExtents=[];
    /* Map furniture on the preview: each placed piece (plan.furniture_extents)
       gets a frame over the picture that drags to move it and has a corner
       that drags to resize it, the way a layout view places a north arrow.
       The frame is a button, so arrow keys move it and + and − resize it. */
    let furnitureExtents = {};
    let furnitureDrag = null;
    function furnitureName(id) {
      const layer = studio.catalog?.layers?.find(entry => entry.id === id);
      return layer ? t(layer.label) : id;
    }
    function drawFurnitureHandles() {
      const image = node('render-preview-img');
      let overlay = node('render-furniture-handles');
      const shown = image && !sceneOnly && !image.classList.contains('hidden') && image.naturalWidth > 0;
      const placed = shown ? Object.entries(furnitureExtents).filter(([id]) => studio.layers?.includes(id)) : [];
      if (!placed.length) { overlay?.remove(); return; }
      if (!overlay) {
        overlay = doc.createElement('div'); overlay.id = 'render-furniture-handles';
        overlay.className = 'render-furniture-handles';
      }
      image.parentElement.classList.add('render-preview-host');
      if (overlay.previousElementSibling !== image) image.after(overlay);
      Object.assign(overlay.style, {left: `${image.offsetLeft}px`, top: `${image.offsetTop}px`,
        width: `${image.offsetWidth}px`, height: `${image.offsetHeight}px`});
      // A preview or resize can finish while a piece is focused or being
      // dragged. Keep its actual button and pointer capture across repaints.
      const handles = new Map(Array.from(overlay.children, handle => [handle.dataset.furnitureHandle, handle]));
      const ordered = placed.map(([id, extent]) => {
        const [left, top, right, bottom] = extent.box;
        let handle = handles.get(id);
        if (handle) {
          handles.delete(id);
        } else {
          handle = doc.createElement('button'); handle.type = 'button';
          handle.className = 'render-furniture-handle'; handle.dataset.furnitureHandle = id;
          const corner = doc.createElement('span'); corner.className = 'render-furniture-resize';
          corner.dataset.furnitureResize = id; corner.setAttribute('aria-hidden', 'true');
          handle.append(corner);
        }
        const named = furnitureName(id);
        handle.setAttribute('aria-label', t('Move {piece}', {piece: named}));
        handle.title = t('Drag to move {piece}; drag its corner to resize it. It settles on the centre lines or level with another piece; hold Alt to drop it exactly. Arrow keys move it, + and − resize it.', {piece: named});
        Object.assign(handle.style, {left: `${left}%`, top: `${top}%`,
          width: `${Math.max(right - left, 1)}%`, height: `${Math.max(bottom - top, 1)}%`});
        return handle;
      });
      for (const obsolete of handles.values()) obsolete.remove();
      ordered.forEach((handle, index) => {
        const current = overlay.children[index];
        if (current !== handle) overlay.insertBefore(handle, current || null);
      });
    }
    /* A dropped piece settles on the sheet's centre lines, or level with
       another piece, when it lands within a whisker of one; Alt drops it
       exactly where it was let go. */
    const SNAP_PERCENT = 1.2;
    function snapped(id, value, axis) {
      const targets = [50, ...Object.entries(furnitureExtents)
        .filter(([other]) => other !== id && studio.layers?.includes(other))
        .map(([, extent]) => extent.anchor[axis])];
      const near = targets.filter(target => Math.abs(target - value) <= SNAP_PERCENT)
        .sort((a, b) => Math.abs(a - value) - Math.abs(b - value))[0];
      return near ?? value;
    }
    function moveFurniture(id, dx, dy, scale, snap = false) {
      const extent = furnitureExtents[id];
      if (!extent || !studio.appearance) return;
      const before = settings();
      const spec = studio.appearance.layer_styles[id] ||= {};
      const round = value => Math.round(value * 10) / 10;
      if (scale && scale !== 1) {
        spec.size = Math.round(Math.max(.25, Math.min(4, (spec.size ?? 1) * scale)) * 20) / 20;
      } else {
        let x = Math.max(0, Math.min(100, extent.anchor[0] + dx));
        let y = Math.max(0, Math.min(100, extent.anchor[1] + dy));
        if (snap) { x = snapped(id, x, 0); y = snapped(id, y, 1); }
        dx = x - extent.anchor[0]; dy = y - extent.anchor[1];
        spec.x = round(x); spec.y = round(y);
        // Stand where it was dropped until the next plan says where it settled.
        const [left, top, right, bottom] = extent.box;
        furnitureExtents[id] = {box: [left + dx, top + dy, right + dx, bottom + dy], anchor: [spec.x, spec.y]};
      }
      history.record(scale && scale !== 1 ? 'resize map ornament' : 'move map ornament', before, settings());
      renderLayers(); update(); drawFurnitureHandles();
      redrawPreview?.();
    }
    function startFurnitureDrag(event) {
      const handle = event.target.closest?.('[data-furniture-handle]');
      if (!handle || event.button !== 0) return;
      const overlay = node('render-furniture-handles');
      const id = handle.dataset.furnitureHandle;
      const extent = furnitureExtents[id];
      if (!overlay || !extent) return;
      event.preventDefault();
      const rect = overlay.getBoundingClientRect();
      furnitureDrag = {id, handle, rect, x: event.clientX, y: event.clientY,
        resize: Boolean(event.target.closest('[data-furniture-resize]')),
        anchor: [rect.left + extent.anchor[0] / 100 * rect.width, rect.top + extent.anchor[1] / 100 * rect.height]};
      const box = handle.getBoundingClientRect();
      // A piece grows from the point its position names, as it will be drawn.
      handle.style.transformOrigin = `${furnitureDrag.anchor[0] - box.left}px ${furnitureDrag.anchor[1] - box.top}px`;
      handle.setPointerCapture?.(event.pointerId);
      handle.classList.add('dragging');
    }
    function dragScale(drag, event) {
      const reach = (x, y) => Math.hypot(x - drag.anchor[0], y - drag.anchor[1]);
      return Math.max(.1, reach(event.clientX, event.clientY)) / Math.max(1, reach(drag.x, drag.y));
    }
    function followFurnitureDrag(event) {
      const drag = furnitureDrag;
      if (!drag) return;
      if (drag.resize) {
        drag.handle.style.transform = `scale(${dragScale(drag, event)})`;
      } else {
        drag.handle.style.transform = `translate(${event.clientX - drag.x}px, ${event.clientY - drag.y}px)`;
      }
    }
    function endFurnitureDrag(event) {
      const drag = furnitureDrag;
      if (!drag) return;
      furnitureDrag = null;
      drag.handle.classList.remove('dragging');
      drag.handle.style.transform = '';
      const dx = (event.clientX - drag.x) / Math.max(drag.rect.width, 1) * 100;
      const dy = (event.clientY - drag.y) / Math.max(drag.rect.height, 1) * 100;
      if (Math.hypot(event.clientX - drag.x, event.clientY - drag.y) < 3) return;
      if (drag.resize) moveFurniture(drag.id, 0, 0, dragScale(drag, event));
      else moveFurniture(drag.id, dx, dy, 1, !event.altKey);
    }
    function nudgeFurniture(event) {
      const handle = event.target.closest?.('[data-furniture-handle]');
      if (!handle) return;
      const step = event.shiftKey ? 5 : 1;
      const moves = {ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step]};
      const id = handle.dataset.furnitureHandle;
      if (moves[event.key]) { event.preventDefault(); moveFurniture(id, ...moves[event.key]); }
      else if (['+', '='].includes(event.key)) { event.preventDefault(); moveFurniture(id, 0, 0, 1.1); }
      else if (['-', '−'].includes(event.key)) { event.preventDefault(); moveFurniture(id, 0, 0, 1 / 1.1); }
      else return;
      node('render-furniture-handles')?.querySelector(`[data-furniture-handle="${id}"]`)?.focus();
    }
    function renderCaptions() {
      const host = node('render-captions'); if (!host) return;
      const signature=JSON.stringify(studio.appearance.page_labels);
      if(captionWorld!==state.activeWorldId||captionSignature!==signature){captionWorld=state.activeWorldId;captionSignature=signature;}
      const paths = pathChoices(), aligned = alignChoices();
      // Unchanged captions over unchanged artwork keep their rows (and what
      // the author has open or half-typed in them): an undo of an object edit
      // redraws fifty caption rows for nothing otherwise.
      const rows=JSON.stringify([state.activeWorldId,signature,paths.key,aligned.key]);
      if(rows===captionRows&&host.childElementCount===studio.appearance.page_labels.length){refreshCaptionPaths();return;}
      captionRows=rows;
      host.replaceChildren();
      const target = node('render-position-target'); const previous = target.value;
      target.replaceChildren(); option(target, '', t('Preview only'));
      option(target, 'place', t('Place selected place label'));
      option(target, 'compass', t('Place compass centre')); option(target, 'scale_bar', t('Place scale bar start'));
      option(target, 'cartouche', t('Place cartouche centre')); option(target, 'legend', t('Place legend centre'));
      option(target, 'inset', t('Place inset map centre'));
      studio.appearance.page_labels.forEach((caption, index) => {
        const values = {...lettering.DEFAULT,...caption};
        option(target, `caption:${index}`, t('Place caption: {text}', {text: caption.text}));
        const row = doc.createElement('div'); row.className = 'render-caption-row';
        const heading=doc.createElement('div');heading.className='render-caption-heading';
        const title=doc.createElement('strong');title.textContent=`${t(lettering.ROLES[values.role]?.label||'Caption')} · ${values.text}`;heading.append(title);row.append(heading);
        const core=doc.createElement('div');core.className='render-caption-core';
        const purposeLabel=doc.createElement('label');purposeLabel.textContent=t('Label purpose');
        const purpose=doc.createElement('select');purpose.dataset.captionIndex=index;purpose.dataset.captionKey='role';purpose.setAttribute('aria-label',t('Caption {number} label purpose',{number:index+1}));
        for(const [id,spec]of Object.entries(lettering.ROLES))option(purpose,id,t(spec.label));purpose.value=values.role;purposeLabel.append(purpose);core.append(purposeLabel);
        for (const [key, name] of [['text', 'Caption'], ['x', 'Horizontal (%)'], ['y', 'Vertical (%)'], ['size', 'Text size']]) {
          const field = doc.createElement('label'); field.textContent = t(name);
          const input = doc.createElement('input'); input.dataset.captionIndex = index; input.dataset.captionKey = key;
          input.setAttribute('aria-label', t(`Caption {number} ${name.toLowerCase()}`, {number: index+1}));
          input.type = key === 'text' ? 'text' : 'number'; input.value = values[key]; input.required = true;
          if (key === 'text') input.maxLength = 160;
          else {
            const limits={x:[0,100],y:[0,100],size:[.25,4]};
            [input.min,input.max]=limits[key];input.step='any';
          }
          field.append(input); core.append(field);
        }
        const fontLabel=doc.createElement('label');fontLabel.textContent=t('Typeface');
        const font=doc.createElement('select');font.dataset.captionIndex=index;font.dataset.captionKey='font';font.setAttribute('aria-label',t('Caption {number} typeface',{number:index+1}));
        for(const [id,name]of [['layer','Use caption layer'],['serif','Serif'],['italic','Italic'],['display','Display']])option(font,id,t(name));
        globalThis.AtlasAuthorFonts?.populateSelect?.(font, { doc });
        font.value=values.font;fontLabel.append(font);core.append(fontLabel);row.append(core);
        // Sit the caption with a piece of artwork: its name above a castle,
        // a note centred on a region, without reading percentages off a frame.
        const align=doc.createElement('div');align.className='render-caption-align';
        const alignLabel=doc.createElement('label');alignLabel.textContent=t('Align to artwork');
        const alignObject=doc.createElement('select');alignObject.dataset.captionAlignObject=index;alignObject.setAttribute('aria-label',t('Caption {number} artwork to align to',{number:index+1}));
        offerChoices(alignObject,aligned,t('Choose artwork'));
        alignLabel.append(alignObject);align.append(alignLabel);
        const where=doc.createElement('select');where.dataset.captionAlignPlacement=index;where.setAttribute('aria-label',t('Caption {number} placement beside the artwork',{number:index+1}));
        for(const [id,label]of Object.entries(lettering.ALIGNMENTS))option(where,id,t(label));where.value='above';align.append(where);
        const alignButton=doc.createElement('button');alignButton.type='button';alignButton.className='btn btn-ghost btn-sm';alignButton.dataset.captionAlign=index;alignButton.textContent=t('Align');
        alignButton.setAttribute('aria-label',t('Caption {number} align to the chosen artwork',{number:index+1}));alignButton.disabled=!aligned.length;align.append(alignButton);
        row.append(align);
        const roleHelp=doc.createElement('p');roleHelp.className='side-note';roleHelp.textContent=lettering.ROLES[values.role]?.description?t(lettering.ROLES[values.role].description):'';row.append(roleHelp);
        const recommended=doc.createElement('button');recommended.type='button';recommended.className='btn btn-ghost btn-sm';recommended.dataset.captionStyle=index;recommended.textContent=t('Apply recommended lettering');recommended.setAttribute('aria-label',t('Caption {number} apply recommended lettering',{number:index+1}));row.append(recommended);
        const advanced=doc.createElement('details');advanced.className='render-caption-advanced';advanced.open=values.role==='caption'&&Boolean(values.angle||values.curve||values.spacing||values.path.length||values.path_shift||!values.upright);
        const advancedSummary=doc.createElement('summary');advancedSummary.textContent=values.path.length?t('Path and fine tuning · following a path'):t('Path and fine tuning');advancedSummary.setAttribute('aria-label',t('Caption {number} path and fine tuning',{number:index+1}));advanced.append(advancedSummary);
        const advancedFields=doc.createElement('div');advancedFields.className='render-caption-fine-fields';
        for(const [key,name]of [['angle','Rotation (°)'],['curve','Curve (°)'],['spacing','Letter spacing (em)'],['path_offset','Along path (%)'],['path_shift','Distance from path (em)']]){
          const field=doc.createElement('label');field.textContent=t(name);const input=doc.createElement('input');input.type='number';input.required=true;input.step='any';input.dataset.captionIndex=index;input.dataset.captionKey=key;input.setAttribute('aria-label',t(`Caption {number} ${name.toLowerCase()}`,{number:index+1}));
          const limits={angle:[-180,180],curve:[-180,180],spacing:[0,1],path_offset:[0,100],path_shift:[-4,4]};[input.min,input.max]=limits[key];input.value=values[key];input.disabled=(key==='spacing'&&lettering.CONTEXTUAL.test(values.text))||(key==='curve'&&!!values.path.length)||(['path_offset','path_shift'].includes(key)&&!values.path.length);field.append(input);advancedFields.append(field);
        }
        const uprightLabel=doc.createElement('label');const upright=doc.createElement('input');upright.type='checkbox';upright.checked=values.upright;upright.dataset.captionIndex=index;upright.dataset.captionKey='upright';upright.setAttribute('aria-label',t('Caption {number} keep path lettering upright',{number:index+1}));uprightLabel.append(upright,doc.createTextNode(' '+t('Keep path lettering upright automatically')));advancedFields.append(uprightLabel);advanced.append(advancedFields);
        const pathLabel=doc.createElement('label');pathLabel.textContent=t('Copy path from drawing');pathLabel.className='render-caption-path';
        const path=doc.createElement('select');path.dataset.captionPath=index;path.setAttribute('aria-label',t('Caption {number} drawing path',{number:index+1}));
        offerChoices(path,paths,t('Choose a drawing'));
        pathLabel.append(path);advanced.append(pathLabel);
        const sourceNote=doc.createElement('p');sourceNote.className='side-note render-caption-path';sourceNote.dataset.captionPathSource=index;sourceNote.hidden=true;advanced.append(sourceNote);
        const actions=doc.createElement('div');actions.className='btn-row render-caption-path';
        for(const [action,label]of [['attach','Use drawing path'],['reverse','Reverse path'],['clear','Detach path']]){
          const button=doc.createElement('button');button.type='button';button.className='btn btn-ghost btn-sm';button.dataset.captionPathAction=action;button.dataset.captionPathIndex=index;button.textContent=t(label);
          button.setAttribute('aria-label',t(`Caption {number} ${label.toLowerCase()}`,{number:index+1}));button.disabled=action==='attach'?!paths.length:!values.path.length;actions.append(button);
        }
        advanced.append(actions);
        const status=doc.createElement('p');status.className='side-note render-caption-path';status.textContent=values.path.length?t(values.source?'Following a {count}-point path from saved geography. Distance moves the lettering beside the line; automatic upright orientation prevents upside-down names. Text shrinks only when the path is too short.':'Following a {count}-point path. Distance moves the lettering beside the line; automatic upright orientation prevents upside-down names. Text shrinks only when the path is too short.',{count:values.path.length}):t('Positive curves arch upward; negative curves bend downward. Draw a path under Draw and arrange or use a saved feature above.');if(lettering.CONTEXTUAL.test(values.text))status.textContent+=' '+t('Contextual lettering keeps joined characters together; letter spacing stays at zero.');advanced.append(status);row.append(advanced);
        const remove = doc.createElement('button'); remove.type = 'button'; remove.className = 'text-btn';
        remove.textContent = t('Remove caption'); remove.dataset.removeCaption = index;
        remove.setAttribute('aria-label', t('Remove caption {number}', {number: index+1})); row.append(remove); host.append(row);
      });
      if ([...target.options].some(x => x.value === previous)) target.value = previous;
    }
    function init() {
      alive = true; placeEditor.init(); objectEditor.init(); directionEditor.init(); showcaseEditor.init(); featureLetteringEditor.init(); rampEditor.init();
      // The layer styles' labels follow a change of interface language.
      listen(doc.defaultView, 'atlas:interface-language-changed', () => { if (studio.catalog && node('render-layers')) renderLayers(); });
      listen(doc.defaultView, 'atlas:fonts-changed', () => {
        if (studio.catalog && node('render-layers')) { renderLayers(); renderCaptions(); }
      });
      globalThis.AtlasAuthorFonts?.ensureLoaded?.(request, doc);
      listen(node('btn-render-add-caption'), 'click', () => {
        if (!studio.appearance) return;
        if (studio.appearance.page_labels.length >= 50) { message(t('A composition can contain up to 50 captions.')); return; }
        rememberCaptions();studio.appearance.page_labels.push({...lettering.DEFAULT,path:[]});captionsChanged('add caption');
        if (!studio.layers.includes('captions')) studio.layers.push('captions');
        renderCaptions(); renderLayers(); update();
        node('render-captions').lastElementChild.querySelector('input').focus();
      });
      listen(node('render-captions'), 'change', e => {
        if(e.target.matches('[data-caption-path]')){refreshCaptionPaths();return;}
        const input = e.target.closest('[data-caption-index]'); if (!input) return;
        if (!input.checkValidity() || (input.dataset.captionKey === 'text' && !input.value.trim())) { input.reportValidity(); message(t('Enter non-empty caption text and positions from 0 to 100%.')); return; }
        const caption = studio.appearance.page_labels[Number(input.dataset.captionIndex)];
        const next=input.type==='number'?Number(input.value):input.type==='checkbox'?input.checked:input.value.trim();
        const value={...caption,[input.dataset.captionKey]:next};
        if(input.dataset.captionKey==='text'&&lettering.CONTEXTUAL.test(value.text))value.spacing=0;
        try{const clean=lettering.validate([value])[0];rememberCaptions();Object.assign(caption,clean);captionsChanged('edit caption');}catch(error){input.value=({...lettering.DEFAULT,...caption})[input.dataset.captionKey];message(error.message);return;}
        if (input.dataset.captionKey === 'text') {
          const option = [...node('render-position-target').options].find(x => x.value === `caption:${input.dataset.captionIndex}`);
          if (option) option.textContent = t('Place caption: {text}', {text: caption.text});
        }
        if(['role','upright','text'].includes(input.dataset.captionKey))renderCaptions();update();
      });
      listen(node('render-captions'), 'click', e => {
        const style=e.target.closest('[data-caption-style]');
        if(style){const index=Number(style.dataset.captionStyle),caption=studio.appearance.page_labels[index];if(!caption)return;
          try{rememberCaptions();Object.assign(caption,lettering.preset(caption));captionsChanged('apply recommended lettering');renderCaptions();update();message(t('Recommended lettering applied. Position, wording and any attached feature path were preserved.'));}catch(error){message(error.message);}return;}
        const alignButton=e.target.closest('[data-caption-align]');
        if(alignButton){
          const index=Number(alignButton.dataset.captionAlign),caption=studio.appearance.page_labels[index];if(!caption)return;
          const host=node('render-captions'),id=host.querySelector(`[data-caption-align-object="${index}"]`)?.value;
          const placement=host.querySelector(`[data-caption-align-placement="${index}"]`)?.value;
          const object=(studio.appearance.objects||[]).find(item=>item.id===id);
          (async()=>{
            if(!object)throw Error(t('Choose the artwork to align the caption to.'));
            if(caption.path?.length)throw Error(t('This caption follows a path. Detach the path first to place it beside artwork.'));
            let extent=null;
            if(lettering.SIDEWAYS.has(placement)){
              if(caption.angle||caption.curve)throw Error(t('Left and right need a level caption: set its rotation and curve to 0 first.'));
              extent=lettering.measured(caption,captionExtents[index]);
              // An edit the plan has not caught up with yet: measure it now.
              if(!extent&&refreshPlan){await refreshPlan();extent=lettering.measured(caption,captionExtents[index]);}
              if(!extent)throw Error(t('The caption could not be measured. Preview the composition, then try again.'));
            }
            const at=lettering.alignTo(objectEditor.frameOf(object.id),placement,caption.size,extent);
            const clean=lettering.validate([{...lettering.DEFAULT,...caption,...at}])[0];
            rememberCaptions();Object.assign(caption,clean);captionsChanged('align caption to artwork');renderCaptions();update();
            message(t({center:'Caption placed centred on {name}. Undo takes it back.',above:'Caption placed above {name}. Undo takes it back.',below:'Caption placed below {name}. Undo takes it back.',left:'Caption placed left of {name}. Undo takes it back.',right:'Caption placed right of {name}. Undo takes it back.'}[placement],{name:object.name}));
          })().catch(error=>message(error.message));return;
        }
        const pathAction=e.target.closest('[data-caption-path-action]');
        if(pathAction){
          const index=Number(pathAction.dataset.captionPathIndex),caption=studio.appearance.page_labels[index];if(!caption)return;
          try{
            const value={...lettering.DEFAULT,...caption};let copiedRing=null,copiedName='';
            if(pathAction.dataset.captionPathAction==='attach'){
              const id=node('render-captions').querySelector(`[data-caption-path="${index}"]`).value;
              const object=studio.appearance.objects.find(item=>item.id===id);copiedRing=object?.rings?.length?objectEditor.captionRing(id):null;copiedName=object?.name||'';
              value.path=lettering.copyPath(object,studio.catalog,copiedRing?.index);value.source='';value.x=object.x;value.y=object.y;value.angle=0;value.curve=0;value.path_offset=50;
            }else if(pathAction.dataset.captionPathAction==='reverse')value.path=[...value.path].reverse();else value.path=[];
            const clean=lettering.validate([value])[0];rememberCaptions();Object.assign(caption,clean);captionsChanged('edit caption path');renderCaptions();update();message(copiedRing?t('Caption copied Ring {ring} boundary from {name}, including its closing segment. The drawing stays unchanged. Preview composition to see the lettering.',{ring:copiedRing.index+1,name:copiedName}):t('Caption path updated. Preview composition to see the lettering.'));
          }catch(error){message(error.message);}return;
        }
        const button = e.target.closest('[data-remove-caption]'); if (!button) return;
        const caption = studio.appearance.page_labels[Number(button.dataset.removeCaption)];
        confirmThen({
          eyebrow: 'Map recipes',
          title: caption?.text ? t('Remove the caption “{text}”?', {text: caption.text}) : t('Remove the caption?'),
          description: 'Undo brings it back.',
          confirmLabel: 'Remove caption',
        }, () => {
          rememberCaptions();studio.appearance.page_labels.splice(Number(button.dataset.removeCaption), 1);captionsChanged('remove caption');
          node('render-position-target').value = ''; renderCaptions(); update();
        });
      });
      listen(node('render-layers-in-use'), 'change', () => renderLayers());
      listen(node('render-preview-img'), 'load', drawFurnitureHandles);
      listen(doc.defaultView, 'resize', drawFurnitureHandles);
      listen(doc, 'pointerdown', startFurnitureDrag);
      listen(doc, 'pointermove', followFurnitureDrag);
      listen(doc, 'pointerup', endFurnitureDrag);
      listen(doc, 'pointercancel', () => { if (furnitureDrag) { furnitureDrag.handle.style.transform = ''; furnitureDrag.handle.classList.remove('dragging'); furnitureDrag = null; } });
      listen(doc, 'keydown', nudgeFurniture);
      listen(node('render-preview-img'), 'click', e => {
        const target = node('render-position-target')?.value;
        if (!target || !studio.appearance) return;
        const rect = e.target.getBoundingClientRect();
        if (!rect.width || !rect.height) return;
        const x = Math.round(Math.max(0, Math.min(100, (e.clientX-rect.left)/rect.width*100))*10)/10;
        const y = Math.round(Math.max(0, Math.min(100, (e.clientY-rect.top)/rect.height*100))*10)/10;
        if (target === 'place') { placeEditor.position(x, y); return; }
        if (target.startsWith('caption:')) {
          const caption = studio.appearance.page_labels[Number(target.split(':')[1])];
          if (!caption) return;
          rememberCaptions();Object.assign(caption, {x, y});captionsChanged('move caption');
          if (!studio.layers.includes('captions')) studio.layers.push('captions');
        } else {
          const before = settings();
          Object.assign(studio.appearance.layer_styles[target] ||= {}, {x, y});
          if (!studio.layers.includes(target)) studio.layers.push(target);
          history.record('move map ornament',before,settings());
        }
        renderCaptions(); renderLayers(); update();
        message(t('Position updated. Preview composition to see it, or refine the percentage fields.'));
      });
      listen(node('render-recipe'), 'change', e => {
        const id = e.target.value;
        if (id === 'custom') { current = id; return; }
        const definition = studio.catalog.recipes.find(x => x.id === id);
        const recipe = id.startsWith('saved:') ? recipes[Number(id.split(':')[1])]
          : {format: FORMAT, version: 1, name: definition.label, settings: definition};
        try { apply(recipe); current = id; render(); message(definition?.note || t('Loaded {name}.', {name: recipe.name})); }
        catch (error) { message(error.message); }
      });
      /* The world's style (style-packs.js), loaded with the World workspace:
         laid over the composition as one step Undo takes back, or kept from it. */
      async function stylePacks() {
        await globalThis.AtlasEditorBridge?.ensureWorkspace?.('world');
        const packs = globalThis.AtlasStylePacks;
        if (!packs?.instance) throw Error(t('Style packs are unavailable.'));
        return packs;
      }
      listen(node('btn-render-world-style-use'), 'click', async () => {
        try {
          const packs = await stylePacks();
          const style = await packs.instance.worldStyle();
          if (!style?.studio || !Object.values(style.studio).some(value => value && (typeof value !== 'object' || Object.keys(value).length))) {
            message(t('This world has no Render Studio style yet. Apply a style pack, or keep this composition as its style.'));
            return;
          }
          const designs = await globalThis.AtlasCompassDesigner?.instance?.designs?.('compass') || [];
          const borders = await globalThis.AtlasCompassDesigner?.instance?.designs?.('border') || [];
          const cartouches = await globalThis.AtlasCompassDesigner?.instance?.designs?.('cartouche') || [];
          applyDirectionSettings(packs.compositionSettings(settings(), style, studio.catalog, [...designs, ...borders, ...cartouches]),
            'use the world style');
          message(t('This composition now follows {name}.', {name: style.name ? t(style.name) : t('this world’s style')}));
        } catch (error) { message(error.message); }
      });
      listen(node('btn-render-world-style-keep'), 'click', async () => {
        try {
          const packs = await stylePacks();
          await packs.instance.keepStudio(studio.appearance);
          message(t('Kept as this world’s style. A style pack exported from this world carries it.'));
        } catch (error) { message(error.message); }
      });
      listen(node('render-symbol-pack'), 'change', e => {
        if (!studio.appearance) return;
        const before = settings();
        studio.appearance.symbol_pack = e.target.value || null; update();
        history.record('change map appearance', before, settings());
      });
      listen(doc, 'cartovox:colour-ramps-changed', () => refreshRealmPalettes());
      listen(node('render-realm-palette'), 'change', e => {
        const before = settings();
        studio.appearance.realm_palette = e.target.value || null; update();
        history.record('change map appearance', before, settings());
      });
      for (const [id, key] of [['render-palette', 'map_style'], ['render-filter', 'filter'],
        ['render-ocean-bands', 'ocean_bands'], ['render-contour-interval', 'contour_interval'],
        ['render-relief-depth', 'relief_depth'], ['render-stamp-style', 'stamp_style'],
        ['render-grid-step', 'graticule_step'], ['render-scale-unit', 'scale_unit'],
        ['render-settlement-density', 'settlement_density']]) {
        listen(node(id), 'change', e => {
          if (!e.target.checkValidity()) { e.target.reportValidity(); return; }
          const before = settings();
          studio.appearance[key] = e.target.type === 'number' ? Number(e.target.value) : e.target.value; update();
          history.record('change map appearance',before,settings());
          if (key === 'map_style') rampEditor.render();
        });
      }
      listen(node('render-layers'), 'click', e => {
        const move = e.target.closest('[data-move-layer]');
        const reset = e.target.closest('[data-reset-layer]');
        if (move) {
          const before = settings();
          const order = visibleOrder(), position = order.indexOf(move.dataset.moveLayer) + Number(move.dataset.delta);
          if (position < 0 || position >= order.length) return;
          const from = studio.layerOrder.indexOf(move.dataset.moveLayer), to = studio.layerOrder.indexOf(order[position]);
          [studio.layerOrder[from], studio.layerOrder[to]] = [studio.layerOrder[to], studio.layerOrder[from]];
          history.record('reorder export layer',before,settings());
          renderLayers(); update();
          node('render-layers').querySelector(`[data-move-layer="${move.dataset.moveLayer}"][data-delta="${move.dataset.delta}"]`)?.focus();
        } else if (reset) { const before=settings();delete studio.appearance.layer_styles[reset.dataset.resetLayer];history.record('reset layer style',before,settings());renderLayers();update(); }
      });
      listen(node('render-layers'), 'change', e => {
        const division = e.target.closest('[data-division-style]');
        if (division) {
          if (!division.checkValidity()) { division.reportValidity(); return; }
          const before = settings(); studio.appearance.division_styles ||= {};
          const id = division.dataset.divisionStyle;
          if (!Object.hasOwn(studio.appearance.division_styles, id)) Object.defineProperty(studio.appearance.division_styles, id, {value: {}, writable: true, configurable: true, enumerable: true});
          const spec = studio.appearance.division_styles[id];
          /* Every input starts at the value the sheet draws (never an unset
             #000000), so whatever the author chose is kept, the first choice
             included. */
          spec[division.dataset.styleKey] = division.type === 'checkbox' ? division.checked
            : division.type === 'color' ? division.value : Number(division.value);
          history.record('change division style', before, settings()); update(); return;
        }
        const individual = e.target.closest('[data-landmark-style]');
        if (individual) {
          if (!individual.checkValidity()) { individual.reportValidity(); return; }
          const before = settings(); studio.appearance.landmark_styles ||= {};
          const id = individual.dataset.landmarkStyle;
          if (!Object.hasOwn(studio.appearance.landmark_styles, id)) Object.defineProperty(studio.appearance.landmark_styles, id, {value: {}, writable: true, configurable: true, enumerable: true});
          const spec = studio.appearance.landmark_styles[id];
          spec[individual.dataset.styleKey] = individual.type === 'checkbox' ? individual.checked : individual.type === 'number' ? Number(individual.value) : individual.value;
          history.record('change landmark style', before, settings()); update(); return;
        }
        const omit = e.target.closest('[data-legend-omit]');
        if (omit) {
          const before = settings();
          const spec = studio.appearance.layer_styles.legend ||= {};
          const rows = [...node('render-layers').querySelectorAll('[data-legend-omit]')].filter(box => box.checked).map(box => box.dataset.legendOmit);
          if (rows.length) spec.omit = rows; else delete spec.omit;
          history.record('leave rows out of the legend', before, settings()); update(); return;
        }
        const input = e.target.closest('[data-layer-style]');
        if (!input) { if (e.target.matches('[data-render-layer]')) update(); return; }
        if (!input.checkValidity()) { input.reportValidity(); return; }
        // The value before a drag or typing began, which painted as it went.
        const before = styleGesture?.input === input ? styleGesture.before : settings();
        endStyleGesture();
        applyLayerStyle(input);
        history.record('change layer style',before,settings());update();
      });
      /* While a number is typed or stepped, or a colour dragged: what the
         browser lays on itself (opacity, a colour) is painted at once, and
         any other number (a width, a size) once the author pauses. The
         change that ends it is recorded once, from where it began. */
      let styleGesture = null;
      const LIVE_STYLE_KEYS = new Set(['opacity', 'color']);
      function endStyleGesture() {
        if (styleGesture?.timer) clearTimeout(styleGesture.timer);
        styleGesture = null;
      }
      function applyLayerStyle(input) {
        const spec = studio.appearance.layer_styles[input.dataset.layerStyle] ||= {};
        const key = input.dataset.styleKey;
        const value = input.type === 'number' || key === 'columns' ? Number(input.value) : input.value;
        // An emptied cartouche line is left out, so the title falls back to the world's name.
        if (input.type === 'text' && !value.trim()) delete spec[key]; else spec[key] = value;
      }
      listen(node('render-layers'), 'click', e => {
        const opener = e.target.closest('[data-furniture-layer]');
        const designer = globalThis.AtlasCompassDesigner?.instance;
        if (!opener || !designer) return;
        const id = opener.dataset.furnitureLayer;
        const spec = studio.appearance.layer_styles[id] || {};
        designer.open({kind: id, params: spec.design === 'custom' ? spec.custom : null, trigger: opener, use: params => {
          const before = settings();
          Object.assign(studio.appearance.layer_styles[id] ||= {}, {design: 'custom', custom: params});
          history.record(id === 'compass' ? 'use your own compass rose'
            : id === 'cartouche' ? 'use your own cartouche' : 'use your own border', before, settings());
          renderLayers(); update();
        }});
      });
      listen(node('render-layers'), 'input', e => {
        const input = e.target.closest('[data-layer-style]');
        if (!input || !['number', 'color'].includes(input.type) || input.value === '' || !input.checkValidity()) return;
        if (styleGesture?.input !== input) { endStyleGesture(); styleGesture = {input, before: settings(), timer: null}; }
        if (styleGesture.timer) { clearTimeout(styleGesture.timer); styleGesture.timer = null; }
        if (LIVE_STYLE_KEYS.has(input.dataset.styleKey)) { applyLayerStyle(input); update(); return; }
        styleGesture.timer = setTimeout(() => {
          if (!alive || styleGesture?.input !== input) return;
          styleGesture.timer = null;
          if (input.checkValidity()) { applyLayerStyle(input); update(); }
        }, STYLE_PAUSE_MS);
      });
      listen(node('btn-render-save-recipe'), 'click', () => {
        const name = node('render-recipe-name').value.trim();
        if (!name) { message(t('Give your recipe a name first.')); node('render-recipe-name').focus(); return; }
        try {
          const recipe = checked(record(name));
          const next = [...recipes.filter(x => x.name !== name), recipe].slice(-50);
          if (!saveStore({...readStore(), recipes: next})) return;
          recipes = next; current = `saved:${recipes.length - 1}`; render(); message(t('Saved {name} on this device. Custom art is embedded; map-layer texture files stay in your local library.', {name}));
        } catch (error) { message(error.message); }
      });
      listen(node('btn-render-delete-recipe'), 'click', () => {
        if (!current.startsWith('saved:')) { message(t('Select a saved recipe to remove it.')); return; }
        const index = Number(current.split(':')[1]);
        const name = recipes[index]?.name || t('this recipe');
        confirmThen({
          eyebrow: 'Map recipes',
          title: t('Remove the saved recipe “{name}”?', {name}),
          description: 'It leaves this device. The current composition stays and can be saved or exported.',
          confirmLabel: 'Remove recipe',
        }, () => {
          const next = recipes.filter((_, i) => i !== index);
          if (!saveStore({...readStore(), recipes: next})) return;
          recipes = next; current = 'custom'; render(); message(t('Recipe removed; the current composition is still available to save or export.'));
        });
      });
      listen(node('btn-render-export-recipe'), 'click', async () => {
        try {
          const recipe = checked(record(node('render-recipe-name').value.trim() || 'My map style'));
          const original = recipe.settings;
          recipe.settings = objectTools.packSettings(original, studio.catalog.object_defaults);
          const indent = recipe.settings === original ? 2 : 0;
          if(new TextEncoder().encode(JSON.stringify(recipe,null,indent)).length>32*1048576)throw Error(t('This recipe exceeds 32 MiB. Export a scene or project backup instead.'));
          // Imported artwork's originals travel beside the recipe.
          const originals = await artTools.readOriginals(request, state.activeWorldId, recipe.settings.appearance.assets);
          if (Object.keys(originals).length) recipe.originals = originals;
          const text=JSON.stringify(recipe,null,indent);
          const url = urls.createObjectURL(new BlobType([text], {type: 'application/json'}));
          const link = doc.createElement('a'); link.href = url; link.download = 'atlas-map-style.json';
          doc.body.append(link); link.click(); link.remove(); setTimeout(() => urls.revokeObjectURL(url), 1000);
          message(t('Recipe exported with custom artwork. Map-layer texture files remain in your local library.'));
        } catch (error) { message(error.message); }
      });
      listen(node('render-import-recipe'), 'change', async e => {
        const file = e.target.files?.[0]; if (!file) return;
        const worldId = state.activeWorldId;
        try {
          if (file.size > 32*1048576 + artTools.PORTABLE.originalsBytes) throw new Error(t('Recipe files must be smaller than 32 MiB, plus 128 MiB of artwork originals.'));
          const raw = JSON.parse(await file.text());
          const safe = checked(raw);
          await artTools.verifyImages(safe.settings.appearance.assets);
          for (const spec of [safe.settings.appearance.reference, ...(safe.settings.appearance.extra_references || [])]) await referenceTools.verify(spec);
          if (!alive) return;
          if (state.activeWorldId !== worldId) { message(t('The active world changed; import the recipe again for this world.')); return; }
          // Originals the recipe carries are kept with this project's maps.
          const kept = await artTools.keepOriginals(request, worldId, safe.settings.appearance.assets, raw.originals);
          if (!alive || state.activeWorldId !== worldId) return;
          if (raw.settings.appearance?.assets) raw.settings.appearance.assets = kept.assets;
          delete raw.originals;
          apply(raw); node('render-recipe-name').value = String(raw.name || '').slice(0, 80);
          message(t('Recipe loaded. Save it to keep a named copy on this device.'));
        } catch (error) { message(t('Recipe was not loaded: {reason}', {reason: error.message})); }
        finally { e.target.value = ''; }
      });
    }
    function loadDocument(settings) {
      const safe = checked({format: FORMAT, version: 1, settings}).settings;
      Object.assign(studio, {base: safe.base, layers: safe.layers, appearance: safe.appearance,
        layerOrder: safe.layer_order, detail: safe.detail, resolution: settings.resolution,
        textures: clone(settings.textures || {})});
      objectEditor.resetHistory?.();
      history.reset();
      current = 'custom';
      render();
    }
    return {init, render, persist, update, loadDocument, restoreHistory,
      timeOfDay: name => objectEditor.timeOfDay?.(name) || false,
      timeOfDayNow: () => objectEditor.timeOfDayNow?.() || 'custom',
      lightFires: () => objectEditor.lightFires?.() || false,
      objectCopies: () => objectEditor.objectCopies?.(),
      dragging: () => objectEditor.dragging?.(),
      siteSvg: () => objectEditor.siteSvg(),
      generateSite: site => objectEditor.generateSite(site),
      generateCave: kind => objectEditor.generateCave(kind),
      selectObject: id => objectEditor.selectObject?.(id),
      moveObject: (id, dx, dy) => objectEditor.moveObject?.(id, dx, dy) || false,
      setLabelCatalog: placeEditor.setCatalog,
      setLandmarkCatalog(value) { const next = Array.isArray(value) ? value.filter(record => !['__proto__', 'constructor', 'prototype'].includes(record.id)) : []; if (JSON.stringify(next) !== JSON.stringify(landmarkCatalog)) { landmarkCatalog = next; renderLayers(); } },
      setDivisionCatalog(value) { const next = Array.isArray(value) ? value.filter(record => record && !['__proto__', 'constructor', 'prototype'].includes(record.id)) : []; if (JSON.stringify(next) !== JSON.stringify(divisionCatalog)) { divisionCatalog = next; divisionPicker = null; renderLayers(); } },
      setCaptionExtents: list => { captionExtents = Array.isArray(list) ? list : []; },
      refreshFurnitureHandles: () => drawFurnitureHandles(),
      setFurnitureExtents(value) {
        furnitureExtents = value && typeof value === 'object' && !Array.isArray(value) ? value : {};
        if (!furnitureDrag) drawFurnitureHandles();
      },
      setShowcaseRenders: showcaseEditor.setRenders,
      dispose() { objectEditor.dispose(); placeEditor.dispose(); directionEditor.dispose(); showcaseEditor.dispose(); featureLetteringEditor.dispose(); alive = false; listeners.splice(0).forEach(([el, type, fn]) => el.removeEventListener(type, fn)); }};
  }
  return {create, validate, FORMAT, STORAGE_KEY, ART_KEY, STORE_LIMIT, RECENT_LIMIT, hashText, packStore, unpackStore, storeBytes, trimStore};
}));
