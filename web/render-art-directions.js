/* Coherent visual starting points for world maps and local scenes. */
(function (root, factory) {
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasRenderArtDirections = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';
  const Helpers = typeof module !== 'undefined' && module.exports
    ? require('./shared-helpers.js') : globalThis.AtlasHelpers;
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  const clone = Helpers.cloneJson;
  const ids = ['adventure', 'engraved', 'tabletop', 'woodcut', 'watercolour', 'portolan', 'admiralty', 'night'];
  const clamp = Helpers.clamp;

  function validateCatalog(value) {
    if (!Array.isArray(value) || value.length !== ids.length) throw Error(t('Art directions are unavailable.'));
    const seen = new Set();
    return value.map(raw => {
      if (!raw || typeof raw !== 'object' || Array.isArray(raw)
          || !ids.includes(raw.id) || seen.has(raw.id)
          || typeof raw.label !== 'string' || !raw.label
          || typeof raw.note !== 'string' || typeof raw.best_for !== 'string'
          || !Array.isArray(raw.swatches) || raw.swatches.length !== 5
          || raw.swatches.some(color => typeof color !== 'string' || !/^#[a-f0-9]{6}$/i.test(color))
          || !raw.world?.appearance || !raw.local?.appearance || !raw.object_style
          || !Number.isFinite(Number(raw.object_style.width_scale))
          || Number(raw.object_style.width_scale) <= 0) {
        throw Error(t('Invalid art direction catalogue.'));
      }
      seen.add(raw.id);
      return clone(raw);
    });
  }

  function compose(settings, direction, context = 'world', restyleObjects = true, options = {}) {
    if (!settings || !direction || !ids.includes(direction.id) || !['world', 'local'].includes(context)) {
      throw Error(t('Choose a supported art direction.'));
    }
    const patch = direction[context];
    if (!patch?.appearance) throw Error(t('This art direction does not support the current map.'));
    const result = clone(settings);
    const appearance = result.appearance ||= {};
    const values = patch.appearance;
    appearance.art_direction = direction.id;
    let previous = (options.catalog?.art_directions || []).find(item => item.id === settings.appearance?.art_direction);
    // Applied in one of its variants (known by the variant's own colours by
    // height): that variant is the baseline the author's overrides are
    // measured against.
    const ramp = JSON.stringify(settings.appearance?.custom_ramp ?? null);
    for (const [key, variant] of Object.entries(previous?.variants || {})) {
      if (JSON.stringify(variant?.world?.appearance?.custom_ramp ?? undefined) === ramp) previous = withVariant(previous, key);
    }
    const defaults = options.catalog?.appearance_defaults || {};
    const baseline = previous?.[context]?.appearance || defaults;
    const preserve = options.preserveOverrides === true;
    // Compare individual fields with their last preset (or the editor's defaults).
    // No second document is kept: the existing settings remain the source of truth,
    // so this also works after recipe import, saved-map reopen and Undo.
    const same = (a, b) => typeof a === 'number' && typeof b === 'number'
      ? Math.abs(a - b) < 1e-8 : a === b;
    function merge(target, source, before = {}) {
      for (const [key, value] of Object.entries(source)) {
        if (!preserve || target[key] === undefined || same(target[key], before[key])) target[key] = clone(value);
      }
    }
    for (const key of ['map_style', 'filter', 'ocean_bands', 'stamp_style']) {
      if (Object.hasOwn(values, key)) merge(appearance, {[key]: values[key]}, baseline);
    }
    // A variant's colours by height (the Admiralty chart's Cyan on navy) are
    // its own: they come with it and leave with it.
    if (Object.hasOwn(values, 'custom_ramp')) appearance.custom_ramp = clone(values.custom_ramp);
    else if (appearance.custom_ramp && variantRamps(options.catalog).has(JSON.stringify(appearance.custom_ramp))) {
      appearance.custom_ramp = null;
    }
    for (const key of ['label_layout', 'scene', 'lighting']) {
      if (!values[key]) continue;
      appearance[key] ||= {};
      const initial = key === 'scene' ? options.catalog?.scene_defaults : defaults[key];
      merge(appearance[key], values[key], {...initial, ...baseline[key]});
    }
    appearance.layer_styles ||= {};
    for (const [layer, style] of Object.entries(values.layer_styles || {})) {
      appearance.layer_styles[layer] ||= {};
      merge(appearance.layer_styles[layer], style, baseline.layer_styles?.[layer]);
    }
    if (restyleObjects) {
      const style = direction.object_style;
      const initial = options.catalog?.object_defaults || {};
      const before = previous?.object_style || initial;
      const sameDirection = settings.appearance?.art_direction === direction.id;
      appearance.objects = (appearance.objects || []).map(item => {
        if (item.kind === 'art') return {...item};
        const next = {...item};
        for (const key of ['stroke', 'shadow', 'shadow_blur', 'shadow_x', 'shadow_y', 'shadow_color']) {
          merge(next, {[key]: style[key]}, before);
        }
        if (item.fill !== 'none') merge(next, {fill: style.fill}, before);
        const width = Number.isFinite(Number(item.width)) ? Number(item.width) : 1.5;
        const defaultWidth = Number(initial.width) || 1.5;
        const oldScale = Number(previous?.object_style.width_scale) || 1;
        if (preserve) {
          // A custom width is authored geometry styling, not a new base to scale
          // on every click. Only preset/default weights follow the chosen family.
          if (same(width, defaultWidth * oldScale) || same(width, defaultWidth)) {
            next.width = clamp(defaultWidth * Number(style.width_scale), .25, 40);
          }
        } else if (!sameDirection) {
          next.width = clamp(width / oldScale * Number(style.width_scale), .25, 40);
        }
        return next;
      });
    }
    if (!preserve || settings.detail === undefined || same(settings.detail, previous?.[context]?.detail ?? 0)) result.detail = patch.detail;
    return result;
  }

  /* Every variant's ramp, so leaving a variant can clear its colours. */
  function variantRamps(catalog) {
    const out = new Set();
    for (const direction of catalog?.art_directions || []) {
      for (const variant of Object.values(direction.variants || {})) {
        const ramp = variant?.world?.appearance?.custom_ramp;
        if (ramp) out.add(JSON.stringify(ramp));
      }
    }
    return out;
  }

  /* A direction with one of its variants laid over it: the variant's
     appearance over the direction's, layer by layer. */
  function withVariant(direction, key) {
    const variant = key && direction?.variants?.[key];
    if (!variant) return direction;
    const result = clone(direction);
    const extra = variant.world?.appearance || {};
    const appearance = result.world.appearance;
    for (const [field, value] of Object.entries(extra)) {
      if (field !== 'layer_styles') { appearance[field] = clone(value); continue; }
      appearance.layer_styles ||= {};
      for (const [layer, style] of Object.entries(value)) {
        appearance.layer_styles[layer] = {...(appearance.layer_styles[layer] || {}), ...clone(style)};
      }
    }
    if (Array.isArray(variant.swatches) && variant.swatches.length === 5) result.swatches = clone(variant.swatches);
    return result;
  }

  const DIRECTION_NAMES = Object.freeze({adventure: 'Adventure', engraved: 'Engraved', tabletop: 'Tabletop',
    woodcut: 'Woodcut', watercolour: 'Watercolour', portolan: 'Portolan', admiralty: 'Admiralty', night: 'Night atlas'});
  /* Each card shows the direction drawn on a real world
     (tools/build_look_thumbnails.py); the palette sample below stands in
     if the picture cannot load. */
  const THUMBNAIL = id => `assets/looks/${id}.webp`;

  function mountPicker(container, directions, choose) {
    const doc = container.ownerDocument;
    const names = DIRECTION_NAMES;
    container.classList.add('map-direction-cards');
    container.setAttribute('role', 'group');
    container.setAttribute('aria-label', t('Illustrated art directions'));
    const buttons = new Map();
    container.replaceChildren();
    for (const direction of directions) {
      const button = doc.createElement('button'); button.type = 'button';
      button.className = 'map-direction-card'; button.dataset.direction = direction.id;
      // Each names its message, so a language switch says it again.
      button.setAttribute('aria-label', t(direction.label));
      button.setAttribute('data-i18n-attrs', 'aria-label');
      button.setAttribute('data-i18n-aria-label', direction.label);
      button.title = t(direction.note);
      const picture = doc.createElement('img');
      picture.src = THUMBNAIL(direction.id); picture.alt = ''; picture.width = 320; picture.height = 170;
      picture.decoding = 'async'; picture.loading = 'lazy';
      picture.addEventListener('error', () => picture.replaceWith(sample(direction)), {once: true});
      const label = doc.createElement('span'); label.textContent = t(names[direction.id] || direction.label);
      label.dataset.i18n = names[direction.id] || direction.label;
      button.append(picture, label);
      button.addEventListener('click', () => choose(direction.id));
      container.append(button); buttons.set(direction.id, button);
    }
    function sample(direction) {
      const svg = doc.createElementNS('http://www.w3.org/2000/svg', 'svg');
      svg.setAttribute('viewBox', '0 0 160 85'); svg.setAttribute('aria-hidden', 'true');
      const [sea, water, green, sand, ink] = direction.swatches;
      const land = direction.id === 'adventure' ? sand : direction.local.appearance.scene.background;
      function shape(tag, attributes) {
        const node = doc.createElementNS(svg.namespaceURI, tag);
        for (const [key, value] of Object.entries(attributes)) node.setAttribute(key, value);
        svg.append(node); return node;
      }
      shape('rect', {width: 160, height: 85, fill: sea});
      const coast = 'M0 0H108C104 16 135 20 121 34S86 29 91 48 67 62 72 85H0Z';
      shape('path', {d: coast, fill: land, stroke: water, 'stroke-width': 7});
      shape('path', {d: coast, fill: land, stroke: ink, 'stroke-width': .7});
      if (direction.id === 'tabletop') {
        for (let x = 10; x < 160; x += 15) shape('path', {d: `M${x} 0V85`, stroke: ink, opacity: .2, 'stroke-width': .6});
        for (let y = 10; y < 85; y += 15) shape('path', {d: `M0 ${y}H160`, stroke: ink, opacity: .2, 'stroke-width': .6});
      }
      if (direction.id === 'engraved') {
        for (let x = 12; x < 87; x += 7) shape('path', {d: `M${x} 7l-8 10m13 42l-8 11`, stroke: green, opacity: .55, 'stroke-width': .7});
      }
      shape('path', {d: 'M35 0C32 21 76 19 66 39S77 47 90 49', fill: 'none', stroke: direction.world.appearance.layer_styles.rivers.color, 'stroke-width': 2.2});
      shape('path', {d: 'M8 73Q27 49 67 59L84 50', fill: 'none', stroke: direction.world.appearance.layer_styles.roads.color, 'stroke-width': 1.5, 'stroke-dasharray': '3 2'});
      for (const [x, y, size] of [[20, 33, 13], [34, 30, 17], [50, 36, 12]]) {
        shape('path', {d: `M${x-size/2} ${y}l${size/2} ${-size} ${size/2} ${size}m${-size/2} ${-size}l-2 ${size-3}`, fill: direction.id === 'adventure' ? green : 'none', stroke: ink, 'stroke-width': .8});
      }
      for (const [x, y] of [[66, 53], [73, 58], [80, 53], [75, 47]]) {
        shape('path', {d: `M${x} ${y}v-5l3-3 3 3v5Z`, fill: green, stroke: ink, 'stroke-width': .8});
      }
      shape('path', {d: 'M138 55v21m-7-10h14m-7-11l-3 8 3-2 3 2Z', fill: land, stroke: land, 'stroke-width': .8});
      shape('path', {d: 'M12 77h23m-23-2v4m23-4v4', fill: 'none', stroke: ink, 'stroke-width': 1});
      return svg;
    }
    const painted = new Map();
    return {select(id) {
      for (const [key, button] of buttons) button.setAttribute('aria-pressed', String(key === id));
    },
    /* The card's picture replaced by this world drawn in the direction
       (a swatch from the Render Studio preview); the printed thumbnail
       stays until it arrives, and if it never does. */
    paint(id, blob) {
      const button = buttons.get(id);
      const urls = doc.defaultView?.URL || globalThis.URL;
      if (!button || !blob || !urls?.createObjectURL) return;
      const url = urls.createObjectURL(blob);
      let picture = button.querySelector('img');
      if (!picture) {
        picture = doc.createElement('img'); picture.alt = ''; picture.width = 320; picture.height = 170;
        button.querySelector('svg')?.replaceWith(picture);
        if (!picture.isConnected) button.prepend(picture);
      }
      picture.src = url;
      button.dataset.swatch = 'world';
      if (painted.has(id)) urls.revokeObjectURL?.(painted.get(id));
      painted.set(id, url);
    },
    release() {
      const urls = doc.defaultView?.URL || globalThis.URL;
      for (const url of painted.values()) urls?.revokeObjectURL?.(url);
      painted.clear();
    }};
  }

  /* A swatch is this world drawn small in a direction: wide enough to read
     the coasts and the ink on a card, small enough that every direction is
     drawn in a few seconds the first time and kept by the world after. */
  const SWATCH_WIDTH = 512;

  function create({document: doc, studio, settings, apply, preview, message, isLocal, swatch, owner}) {
    const node = id => doc.getElementById(id);
    const listeners = [];
    let chosen = '';
    let observedApplied = 'custom';
    let picker = null;
    // Whose swatches the cards show, and the run painting them.
    let swatchOwner = '';
    let swatchRun = 0;
    function listen(id, event, handler) {
      const target = node(id); if (!target) return;
      target.addEventListener(event, handler); listeners.push([target, event, handler]);
    }
    function context() { return isLocal() ? 'local' : 'world'; }
    function definitions() { return validateCatalog(studio.catalog?.art_directions || []); }
    function selected() {
      const direction = definitions().find(item => item.id === node('render-art-direction')?.value);
      return withVariant(direction, node('render-art-direction-variant')?.value || '');
    }
    /* The chosen direction's own colour choices, when it has any. */
    function listVariants(direction) {
      const row = node('render-art-direction-variant-row');
      const select = node('render-art-direction-variant');
      if (!row || !select) return;
      const variants = Object.entries(direction?.variants || {});
      row.hidden = !variants.length;
      const wanted = variants.map(([key]) => key).join('|');
      if (select.dataset.direction === direction?.id && select.dataset.variants === wanted) return;
      const previous = select.value;
      select.replaceChildren();
      const plain = doc.createElement('option'); plain.value = '';
      plain.textContent = t('As printed'); plain.dataset.i18n = 'As printed'; select.append(plain);
      for (const [key, variant] of variants) {
        const option = doc.createElement('option'); option.value = key;
        option.textContent = t(variant.label); option.dataset.i18n = variant.label; select.append(option);
      }
      select.value = variants.some(([key]) => key === previous) ? previous : '';
      select.dataset.direction = direction?.id || ''; select.dataset.variants = wanted;
    }
    function describe() {
      // Chosen before the catalogue came: render() describes it on arrival.
      if (!studio.catalog) return;
      const plain = definitions().find(item => item.id === node('render-art-direction')?.value);
      listVariants(plain);
      const direction = selected(); if (!direction) return;
      if (chosen && chosen !== direction.id) {
        node('render-art-direction-preview')?.querySelector('img')?.classList.add('hidden');
        node('render-art-direction-status').textContent = t('{direction} selected. Preview or apply it.', {direction: t(direction.label)});
      }
      chosen = direction.id;
      // The catalogue's English words, said in the reader's language.
      node('render-art-direction-name').textContent = t(direction.label);
      node('render-art-direction-note').textContent = t(direction.note);
      picker?.select(direction.id);
      node('render-art-direction-best').textContent = t('Best for: {use}.', {use: t(direction.best_for)});
      const swatches = node('render-art-direction-swatches'); swatches.replaceChildren();
      direction.swatches.forEach((color, index) => {
        const item = doc.createElement('span'); item.style.backgroundColor = color;
        item.title = t('{direction} colour {number}: {color}', {direction: t(direction.label), number: index + 1, color}); swatches.append(item);
      });
      const local = context() === 'local';
      node('render-art-direction-scope').textContent = local
        ? t('Changes scene paper, grid, caption styling, linework, vector colours and atmosphere. Keeps the canvas size, artwork geometry, text, layers, light sources and image assets.')
        : t('Changes palette, depth treatment, linework, label hierarchy defaults, markers and decorative grain. Keeps map layers, world data, artwork geometry, text, textures and positions.');
    }
    function render() {
      const select = node('render-art-direction'); if (!select || !studio.catalog) return;
      let definitions;
      try { definitions = validateCatalog(studio.catalog.art_directions); }
      catch (error) { node('render-art-direction-panel').hidden = true; message(error.message); return; }
      node('render-art-direction-panel').hidden = false;
      listChoices();
      const applied = studio.appearance?.art_direction;
      if (applied !== observedApplied) {
        chosen = ids.includes(applied) ? applied : context() === 'local' ? 'tabletop' : 'adventure';
        observedApplied = applied;
      } else if (!chosen || !definitions.some(item => item.id === chosen)) {
        chosen = ids.includes(applied) ? applied : context() === 'local' ? 'tabletop' : 'adventure';
      }
      if (!picker && node('render-art-direction-cards')) {
        // Choosing a card repaints the canvas in it at once: a direction
        // is chosen by looking, not by reading and then pressing Preview.
        picker = mountPicker(node('render-art-direction-cards'), definitions, id => {
          select.value = id; describe(); void previewSelected();
        });
      }
      void paintSwatches();
      select.value = chosen;
      describe();
      const current = definitions.find(item => item.id === applied);
      node('render-art-direction-status').textContent = current
        ? t('Last applied direction: {direction}. Individual controls may refine it.', {direction: t(current.label)})
        : t('No coordinated direction has been applied to this composition yet.');
    }
    /* Each card drawn as this world in its direction, one after another so
       the machine stays cool, kept by the world on the server; a new world
       paints them again. A scene keeps the printed thumbnails. */
    async function paintSwatches() {
      if (typeof swatch !== 'function' || !picker || context() === 'local') return;
      const who = String(owner?.() || '');
      if (!who || who === swatchOwner) return;
      swatchOwner = who;
      const run = ++swatchRun;
      for (const direction of definitions()) {
        if (run !== swatchRun) return;
        try {
          const blob = await swatch({...proposal(direction), resolution: SWATCH_WIDTH});
          if (run !== swatchRun || String(owner?.() || '') !== who) return;
          picker.paint(direction.id, blob);
        } catch {
          // The printed thumbnail stays on this card.
        }
      }
    }
    function proposal(direction) {
      return compose(settings(), direction, context(), node('render-art-direction-objects').checked, {
        catalog: studio.catalog, preserveOverrides: node('render-art-direction-preserve')?.checked !== false
      });
    }
    async function previewSelected() {
      try {
        const direction = selected();
        const shown = await preview(proposal(direction));
        if (!shown) return;
        if (chosen !== direction.id) {
          node('render-art-direction-preview')?.querySelector('img')?.classList.add('hidden');
          return;
        }
        node('render-art-direction-status').textContent = t('Temporary preview: {direction}. Apply it to keep these settings.', {direction: t(direction.label)});
      } catch (error) { message(error.message); }
    }
    function applySelected() {
      try {
        const direction = selected();
        apply(proposal(direction), `apply ${direction.label.toLowerCase()}`);
        chosen = direction.id;
        render();
        message(t('{direction} applied. Undo restores the previous composition.', {direction: t(direction.label)}));
      } catch (error) { message(error.message); }
    }
    /* The three directions in the menu, by the short names the cards
       carry. The menu used to stay blank for the seconds the catalogue takes
       on a cold start (fresh-eyes walk, Delta V16); the choices are known
       here, so they show at once and only the descriptions wait. */
    function listChoices() {
      const select = node('render-art-direction'); if (!select || select.options.length) return;
      for (const id of ids) {
        const option = doc.createElement('option'); option.value = id;
        option.textContent = t(DIRECTION_NAMES[id]); option.dataset.i18n = DIRECTION_NAMES[id]; select.append(option);
      }
    }
    function init() {
      listChoices();
      listen('render-art-direction', 'change', describe);
      listen('render-art-direction-variant', 'change', describe);
      listen('btn-render-art-direction-preview', 'click', previewSelected);
      listen('btn-render-art-direction-apply', 'click', applySelected);
    }
    return {init, render, compose, dispose() {
      swatchRun += 1;
      swatchOwner = '';
      picker?.release?.();
      listeners.splice(0).forEach(([target, event, handler]) => target.removeEventListener(event, handler));
    }};
  }
  return {ids, validateCatalog, compose, create, mountPicker, withVariant};
}));
