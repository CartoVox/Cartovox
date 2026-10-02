/* Coherent visual starting points for world maps and local scenes. */
(function (root, factory) {
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasRenderArtDirections = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';
  const Helpers = typeof module !== 'undefined' && module.exports
    ? require('./shared-helpers.js') : globalThis.AtlasHelpers;

  const clone = Helpers.cloneJson;
  const ids = ['adventure', 'engraved', 'tabletop'];
  const clamp = Helpers.clamp;

  function validateCatalog(value) {
    if (!Array.isArray(value) || value.length !== ids.length) throw Error('Art directions are unavailable.');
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
        throw Error('Invalid art direction catalog.');
      }
      seen.add(raw.id);
      return clone(raw);
    });
  }

  function compose(settings, direction, context = 'world', restyleObjects = true) {
    if (!settings || !direction || !ids.includes(direction.id) || !['world', 'local'].includes(context)) {
      throw Error('Choose a supported art direction.');
    }
    const patch = direction[context];
    if (!patch?.appearance) throw Error('This art direction does not support the current map.');
    const result = clone(settings);
    const appearance = result.appearance ||= {};
    const values = patch.appearance;
    appearance.art_direction = direction.id;
    for (const key of ['map_style', 'filter', 'ocean_bands']) {
      if (Object.hasOwn(values, key)) appearance[key] = values[key];
    }
    if (values.label_layout) appearance.label_layout = {...appearance.label_layout, ...clone(values.label_layout)};
    if (values.scene) appearance.scene = {...appearance.scene, ...clone(values.scene)};
    if (values.lighting) {
      // Mood values coordinate the palette. Authored sources and whether the
      // layer is enabled remain the author's decisions.
      appearance.lighting = {...appearance.lighting, ...clone(values.lighting)};
    }
    appearance.layer_styles ||= {};
    for (const [layer, style] of Object.entries(values.layer_styles || {})) {
      appearance.layer_styles[layer] = {...appearance.layer_styles[layer], ...clone(style)};
    }
    if (restyleObjects) {
      const style = direction.object_style;
      appearance.objects = (appearance.objects || []).map(item => {
        if (item.kind === 'art') return {...item};
        const width = Number.isFinite(Number(item.width)) ? Number(item.width) : 1.5;
        const next = {...item, stroke: style.stroke, shadow: style.shadow,
          shadow_blur: style.shadow_blur, shadow_x: style.shadow_x,
          shadow_y: style.shadow_y, shadow_color: style.shadow_color,
          width: clamp(width * Number(style.width_scale), .25, 40)};
        if (item.fill !== 'none') next.fill = style.fill;
        return next;
      });
    }
    result.detail = patch.detail;
    return result;
  }

  function create({document: doc, studio, settings, apply, preview, message, isLocal}) {
    const node = id => doc.getElementById(id);
    const listeners = [];
    let chosen = '';
    let observedApplied = 'custom';
    function listen(id, event, handler) {
      const target = node(id); if (!target) return;
      target.addEventListener(event, handler); listeners.push([target, event, handler]);
    }
    function context() { return isLocal() ? 'local' : 'world'; }
    function definitions() { return validateCatalog(studio.catalog?.art_directions || []); }
    function selected() { return definitions().find(item => item.id === node('render-art-direction')?.value); }
    function describe() {
      const direction = selected(); if (!direction) return;
      chosen = direction.id;
      node('render-art-direction-name').textContent = direction.label;
      // The swatches and the preview show the look; no description.
      node('render-art-direction-note').textContent = '';
      node('render-art-direction-best').textContent = `Best for: ${direction.best_for}.`;
      const swatches = node('render-art-direction-swatches'); swatches.replaceChildren();
      direction.swatches.forEach((color, index) => {
        const item = doc.createElement('span'); item.style.backgroundColor = color;
        item.title = `${direction.label} color ${index + 1}: ${color}`; swatches.append(item);
      });
      const local = context() === 'local';
      node('render-art-direction-scope').textContent = local
        ? 'Changes scene paper, grid, caption styling, linework, vector colors and atmosphere. Keeps the canvas size, artwork geometry, text, layers, light sources and image assets.'
        : 'Changes palette, depth treatment, linework, label hierarchy defaults, markers and decorative grain. Keeps map layers, world data, artwork geometry, text, textures and positions.';
    }
    function render() {
      const select = node('render-art-direction'); if (!select || !studio.catalog) return;
      let definitions;
      try { definitions = validateCatalog(studio.catalog.art_directions); }
      catch (error) { node('render-art-direction-panel').hidden = true; message(error.message); return; }
      node('render-art-direction-panel').hidden = false;
      if (!select.options.length) definitions.forEach(direction => {
        const option = doc.createElement('option'); option.value = direction.id;
        option.textContent = direction.label; select.append(option);
      });
      const applied = studio.appearance?.art_direction;
      if (applied !== observedApplied) {
        chosen = ids.includes(applied) ? applied : context() === 'local' ? 'tabletop' : 'adventure';
        observedApplied = applied;
      } else if (!chosen || !definitions.some(item => item.id === chosen)) {
        chosen = ids.includes(applied) ? applied : context() === 'local' ? 'tabletop' : 'adventure';
      }
      select.value = chosen;
      describe();
      const current = definitions.find(item => item.id === applied);
      node('render-art-direction-status').textContent = current
        ? `Last applied direction: ${current.label}. Individual controls may refine it.`
        : 'No coordinated direction has been applied to this composition yet.';
    }
    async function previewSelected() {
      try {
        const direction = selected();
        const proposal = compose(settings(), direction, context(), node('render-art-direction-objects').checked);
        const shown = await preview(proposal);
        if (!shown) return;
        node('render-art-direction-status').textContent = `Temporary preview: ${direction.label}. Apply it to keep these settings.`;
      } catch (error) { message(error.message); }
    }
    function applySelected() {
      try {
        const direction = selected();
        const proposal = compose(settings(), direction, context(), node('render-art-direction-objects').checked);
        apply(proposal, `apply ${direction.label.toLowerCase()}`);
        chosen = direction.id;
        render();
        message(`${direction.label} applied. Undo restores the previous composition.`);
      } catch (error) { message(error.message); }
    }
    function init() {
      listen('render-art-direction', 'change', describe);
      listen('btn-render-art-direction-preview', 'click', previewSelected);
      listen('btn-render-art-direction-apply', 'click', applySelected);
    }
    return {init, render, compose, dispose() {
      listeners.splice(0).forEach(([target, event, handler]) => target.removeEventListener(event, handler));
    }};
  }
  return {ids, validateCatalog, compose, create};
}));
