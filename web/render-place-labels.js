/* Per-place lettering edits belong to a saved-world composition. */
(function (root, factory) {
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasRenderPlaceLabels = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';
  const Helpers = typeof module !== 'undefined' && module.exports
    ? require('./shared-helpers.js') : globalThis.AtlasHelpers;
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  const layoutDefaults = {density: 'balanced'};
  const priorities = ['primary', 'secondary', 'supporting'];
  const placements = ['n', 'ne', 'e', 'se', 's', 'sw', 'w', 'nw'];
  function validateLayout(value) {
    if (value == null) value = {};
    if (typeof value !== 'object' || Array.isArray(value) || Object.keys(value).some(key => !Object.hasOwn(layoutDefaults, key))) throw new Error(t('Invalid place label layout.'));
    const result = {...layoutDefaults, ...value};
    if (!['spacious', 'balanced', 'detailed'].includes(result.density)) throw new Error(t('Invalid place label density.'));
    return result;
  }
  function validate(value) {
    if (!value || Array.isArray(value) || typeof value !== 'object' || Object.keys(value).sort().join(',') !== 'items,world'
      || typeof value.world !== 'string' || value.world.length > 128 || (value.world && !/^[\w.-]+$/.test(value.world))
      || !Array.isArray(value.items) || value.items.length > 200 || (value.items.length && !value.world)) throw new Error(t('Invalid world or place label edits (maximum 200).'));
    const seen = new Set();
    function number(v, low, high) {
      if (!['string', 'number'].includes(typeof v) || String(v).trim() === '' || !Number.isFinite(Number(v)) || Number(v) < low || Number(v) > high) throw new Error(t('Invalid place label position or size.'));
      return Number(v);
    }
    return {world: value.world, items: value.items.map(item => {
      if (!item || typeof item !== 'object' || Array.isArray(item) || Object.keys(item).some(k => !['id', 'token', 'text', 'hidden', 'font', 'size', 'x', 'y', 'angle', 'priority', 'placement', 'force', 'leader'].includes(k))
        || typeof item.id !== 'string' || !/^[a-zA-Z0-9_:-]{1,80}$/.test(item.id) || seen.has(item.id)
        || typeof item.token !== 'string' || !/^[a-f0-9]{16}$/.test(item.token)) throw new Error(t('Invalid or duplicate place identity.'));
      seen.add(item.id);
      const clean = {id: item.id, token: item.token};
      if ('text' in item) {
        if (typeof item.text !== 'string' || !item.text.trim() || item.text.length > 160 || /[\x00-\x1f]/.test(item.text)) throw new Error(t('Place labels need 1–160 printable characters.'));
        clean.text = item.text.trim();
      }
      if ('hidden' in item) {
        if (typeof item.hidden !== 'boolean') throw new Error(t('Hidden must be true or false.'));
        clean.hidden = item.hidden;
      }
      if ('font' in item) {
        if (!['serif', 'italic', 'display'].includes(item.font) && !/^font:font_[0-9a-f]{16}$/.test(item.font || '')) throw new Error(t('Invalid place typeface.'));
        clean.font = item.font;
      }
      if ('priority' in item) {
        if (!priorities.includes(item.priority)) throw new Error(t('Invalid place label hierarchy.'));
        clean.priority = item.priority;
      }
      if ('placement' in item) {
        if (!placements.includes(item.placement)) throw new Error(t('Invalid preferred label side.'));
        clean.placement = item.placement;
      }
      for (const key of ['force', 'leader']) if (key in item) {
        if (typeof item[key] !== 'boolean') throw new Error(t('{field} must be true or false.', { field: key }));
        clean[key] = item[key];
      }
      if (('x' in item) !== ('y' in item)) throw new Error(t('Set both coordinates for a place label.'));
      for (const key of ['x', 'y', 'size']) if (key in item) clean[key] = number(item[key], key === 'size' ? .25 : 0, key === 'size' ? 4 : 100);
      // A turned name: degrees anticlockwise, upright at 0.
      if ('angle' in item) clean.angle = number(item.angle, -90, 90);
      return clean;
    })};
  }

  function create({document: doc, studio, state, changed, message, renderLayers,
                   requestConfirmation, history, settings}) {

    /* Ask before throwing work away; without a dialog, just do it. */
    function confirmThen(options, action) {
      Helpers.confirmThen(requestConfirmation, options, action);
    }
    const node = id => doc.getElementById(id);
    const listeners = [];
    let catalog = null;
    let signature = '';
    const selected = () => catalog?.world === state.activeWorldId && catalog.places.find(p => p.id === node('render-place-select')?.value);
    const edits = () => studio.appearance?.label_edits?.world === state.activeWorldId ? studio.appearance.label_edits.items : [];
    function listen(id, event, fn) {
      const el = node(id); if (!el) return;
      el.addEventListener(event, fn); listeners.push([el, event, fn]);
    }
    function positions() {
      const manual = node('render-place-position').value === 'manual';
      for (const id of ['render-place-x', 'render-place-y']) node(id).disabled = !manual;
      node('render-place-side').disabled = manual;
    }
    function form() {
      const place = selected();
      const host = node('render-place-fields'); if (!host) return;
      host.disabled = !place;
      if (!place) return;
      const edit = edits().find(e => e.id === place.id && e.token === place.token) || {};
      node('render-place-text').value = edit.text ?? place.name;
      globalThis.AtlasAuthorFonts?.populateSelect?.(node('render-place-font'), { doc });
      node('render-place-font').value = edit.font || '';
      node('render-place-size').value = edit.size ?? 1;
      const turn = node('render-place-angle'); if (turn) turn.value = edit.angle ?? 0;
      node('render-place-priority').value = edit.priority || '';
      node('render-place-side').value = edit.placement || '';
      node('render-place-force').checked = !!edit.force;
      node('render-place-leader').checked = !!edit.leader;
      node('render-place-hidden').checked = !!edit.hidden;
      node('render-place-position').value = 'x' in edit ? 'manual' : 'auto';
      node('render-place-x').value = edit.x ?? Math.round(place.x * 10) / 10;
      node('render-place-y').value = edit.y ?? Math.round(place.y * 10) / 10;
      positions();
    }
    function render() {
      // The amount of labels is this composition's own setting: shown from
      // it at once, not only when the next plan comes back from the server.
      if (node('render-place-density') && studio.appearance) node('render-place-density').value = validateLayout(studio.appearance.label_layout).density;
      const select = node('render-place-select'); if (!select) return;
      const previous = select.value;
      select.replaceChildren();
      const query = (node('render-place-search').value || '').trim().toLowerCase();
      const filter = node('render-place-filter').value;
      const places = catalog?.world === state.activeWorldId ? catalog.places : [];
      const visible = places.filter(place => {
        const matches = `${place.name} ${place.hierarchy} ${place.status || ''}`.toLowerCase().includes(query);
        if (!matches) return false;
        if (filter === 'placed') return place.status === 'placed';
        if (filter === 'omitted') return place.status === 'omitted';
        if (filter === 'edited') return place.edited;
        if (filter === 'primary') return place.hierarchy === 'primary';
        return true;
      });
      for (const place of visible) {
        const option = doc.createElement('option'); option.value = place.id;
        const stateLabel = place.status === 'placed' ? 'placed' : place.status === 'hidden' ? 'hidden' : place.status === 'omitted' ? `omitted: ${place.reason}` : 'not evaluated';
        option.textContent = `${place.hierarchy} · ${place.name} — ${stateLabel}`; select.append(option);
      }
      if ([...select.options].some(o => o.value === previous)) select.value = previous;
      form();
    }
    function showCatalogStatus() {
      const status = node('render-place-status');
      if (status) status.textContent = catalog
        ? [catalog.note, t('{placed} placed · {spacing} omitted for spacing · {sparse} omitted by {density} density · {hidden} hidden.',
            {placed: catalog.placed || 0, spacing: catalog.omitted_spacing || 0, sparse: catalog.omitted_density || 0, density: catalog.density, hidden: catalog.hidden || 0}),
          catalog.overlaps ? (catalog.overlaps === 1 ? t('1 manually placed or always-show label overlap another name.') : t('{count} manually placed or always-show labels overlap another name.', {count: catalog.overlaps})) : '',
          t('{count} of {total} saved names available. Edits affect this composition only.', {count: catalog.places.length, total: catalog.total})].filter(Boolean).join(' ')
        : '';
    }
    function setCatalog(value) {
      if (value) {
        const placements = new Map((value.placements || []).map(item => [item.id, item]));
        catalog = {...value, places: (value.places || []).map(place => ({...place, ...(placements.get(place.id) || {})}))};
      } else catalog = null;
      if (node('render-place-density') && catalog?.density) node('render-place-density').value = catalog.density;
      const next = JSON.stringify([catalog?.world, catalog?.places]);
      if (next !== signature) { signature = next; render(); }
      showCatalogStatus();
    }
    function save(position) {
      const place = selected(); if (!place) { message(t('Choose a saved place in Place label editing first.')); return; }
      const fieldset = node('render-place-fields');
      if (![...fieldset.querySelectorAll('input, select')].every(input => input.reportValidity())) return;
      const item = {id: place.id, token: place.token, text: node('render-place-text').value.trim(),
        size: Number(node('render-place-size').value), hidden: node('render-place-hidden').checked};
      const font = node('render-place-font').value; if (font) item.font = font;
      const angle = Number(node('render-place-angle')?.value || 0); if (angle) item.angle = angle;
      const priority = node('render-place-priority').value; if (priority) item.priority = priority;
      const side = node('render-place-side').value;
      // Keep the automatic preference while exact placement is active, so an
      // author can return to automatic layout without reconstructing it.
      if (side) item.placement = side;
      if (node('render-place-force').checked) item.force = true;
      if (node('render-place-leader').checked) item.leader = true;
      if (position) Object.assign(item, position);
      else if (node('render-place-position').value === 'manual') Object.assign(item, {x: Number(node('render-place-x').value), y: Number(node('render-place-y').value)});
      try {
        const before = settings?.();
        studio.appearance.label_edits = validate({world: state.activeWorldId, items: [...edits().filter(e => e.id !== place.id), item]});
        if (!studio.layers.includes('labels')) studio.layers.push('labels');
        history?.record(position ? 'move place label' : 'edit place label', before, settings?.());
        renderLayers(); form(); changed(); message(t('Place lettering updated. Preview composition to see it.'));
      } catch (error) { message(error.message); }
    }
    function init() {
      globalThis.AtlasAuthorFonts?.populateSelect?.(node('render-place-font'), { doc });
      if (doc.defaultView?.addEventListener) {
        const onFonts = () => {
          globalThis.AtlasAuthorFonts?.populateSelect?.(node('render-place-font'), { doc });
          form();
        };
        doc.defaultView.addEventListener('atlas:fonts-changed', onFonts);
        listeners.push([doc.defaultView, 'atlas:fonts-changed', onFonts]);
      }
      listen('render-place-search', 'input', render);
      listen('render-place-filter', 'change', render);
      listen('render-place-select', 'change', form);
      listen('render-place-position', 'change', positions);
      listen('render-place-density', 'change', event => {
        if (!studio.appearance) return;
        try {
          const before = settings?.();
          studio.appearance.label_layout = validateLayout({density: event.target.value});
          history?.record('change place label density', before, settings?.());
          changed(); message(t('Label amount changed to {amount}. The next preview will recalculate every automatic label.', {amount: event.target.selectedOptions[0].textContent}));
        } catch (error) { event.target.value = validateLayout(studio.appearance.label_layout).density; message(error.message); }
      });
      listen('btn-render-place-apply', 'click', () => save());
      listen('btn-render-place-preview-position', 'click', () => {
        const place = selected();
        if (!place) { message(t('Choose a saved place before moving its label.')); return; }
        const target = node('render-position-target');
        target.value = 'place';
        node('btn-render-preview').click();
        message(t('Previewing {name}. Click the preview where its text centre should move; the settlement itself stays fixed.', {name: place.name}));
      });
      listen('btn-render-place-clear', 'click', () => {
        if (!studio.appearance) return;
        const count = Array.isArray(studio.appearance.label_edits?.items)
          ? studio.appearance.label_edits.items.length : 0;
        if (!count) {
          showCatalogStatus();
          message(t('No place label has been changed.'));
          return;
        }
        confirmThen({
          eyebrow: 'Place labels',
          title: count === 1 ? t('Reset 1 edited place label?') : t('Reset {count} edited place labels?', {count}),
          description: 'Every place returns to its saved name and automatic lettering.',
          confirmLabel: 'Reset all labels',
        }, () => {
          const before = settings?.();
          studio.appearance.label_edits = {world: state.activeWorldId, items: []};
          history?.record('reset all place labels', before, settings?.());
          form(); showCatalogStatus(); changed();
          message(t('All place labels use their saved names and automatic lettering again.'));
        });
      });
      listen('btn-render-place-reset', 'click', () => {
        const place = selected(); if (!place) return;
        if (!edits().some(e => e.id === place.id)) { message(t('This place has not been changed.')); return; }
        confirmThen({
          eyebrow: 'Place labels',
          title: t('Reset the label for “{name}”?', {name: place.name || place.id}),
          description: 'It returns to its saved name and automatic lettering.',
          confirmLabel: 'Reset label',
        }, () => {
          const before = settings?.();
          studio.appearance.label_edits = {world: state.activeWorldId, items: edits().filter(e => e.id !== place.id)};
          history?.record('reset place label', before, settings?.());
          form(); changed(); message(t('This place uses its saved name and automatic lettering again.'));
        });
      });
    }
    return {init, render, setCatalog, position: (x, y) => save({x, y}),
      dispose() { listeners.splice(0).forEach(([el, event, fn]) => el.removeEventListener(event, fn)); }};
  }
  return {validate, validateLayout, layoutDefaults, create};
}));
