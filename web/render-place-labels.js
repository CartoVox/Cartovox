/* Per-place lettering edits belong to a saved-world composition. */
(function (root, factory) {
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasRenderPlaceLabels = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';
  function validate(value) {
    if (!value || Array.isArray(value) || typeof value !== 'object' || Object.keys(value).sort().join(',') !== 'items,world'
      || typeof value.world !== 'string' || value.world.length > 128 || (value.world && !/^[\w.-]+$/.test(value.world))
      || !Array.isArray(value.items) || value.items.length > 200 || (value.items.length && !value.world)) throw new Error('Invalid world or place label edits (maximum 200).');
    const seen = new Set();
    function number(v, low, high) {
      if (!['string', 'number'].includes(typeof v) || String(v).trim() === '' || !Number.isFinite(Number(v)) || Number(v) < low || Number(v) > high) throw new Error('Invalid place label position or size.');
      return Number(v);
    }
    return {world: value.world, items: value.items.map(item => {
      if (!item || typeof item !== 'object' || Array.isArray(item) || Object.keys(item).some(k => !['id', 'token', 'text', 'hidden', 'font', 'size', 'x', 'y'].includes(k))
        || typeof item.id !== 'string' || !/^[a-zA-Z0-9_:-]{1,80}$/.test(item.id) || seen.has(item.id)
        || typeof item.token !== 'string' || !/^[a-f0-9]{16}$/.test(item.token)) throw new Error('Invalid or duplicate place identity.');
      seen.add(item.id);
      const clean = {id: item.id, token: item.token};
      if ('text' in item) {
        if (typeof item.text !== 'string' || !item.text.trim() || item.text.length > 160 || /[\x00-\x1f]/.test(item.text)) throw new Error('Place labels need 1–160 printable characters.');
        clean.text = item.text.trim();
      }
      if ('hidden' in item) {
        if (typeof item.hidden !== 'boolean') throw new Error('Hidden must be true or false.');
        clean.hidden = item.hidden;
      }
      if ('font' in item) {
        if (!['serif', 'italic', 'display'].includes(item.font)) throw new Error('Invalid place typeface.');
        clean.font = item.font;
      }
      if (('x' in item) !== ('y' in item)) throw new Error('Set both coordinates for a place label.');
      for (const key of ['x', 'y', 'size']) if (key in item) clean[key] = number(item[key], key === 'size' ? .25 : 0, key === 'size' ? 4 : 100);
      return clean;
    })};
  }

  function create({document: doc, studio, state, changed, message, renderLayers,
                   requestConfirmation, history, settings}) {

    /* Ask before throwing work away; without a dialog, just do it. */
    function confirmThen(options, action) {
      const ask = requestConfirmation
        || (typeof globalThis !== 'undefined' ? globalThis.requestConfirmation : null);
      if (typeof ask !== 'function') { action(); return; }
      Promise.resolve(ask(options)).then((ok) => { if (ok) action(); });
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
    }
    function form() {
      const place = selected();
      const host = node('render-place-fields'); if (!host) return;
      host.disabled = !place;
      if (!place) return;
      const edit = edits().find(e => e.id === place.id && e.token === place.token) || {};
      node('render-place-text').value = edit.text ?? place.name;
      node('render-place-font').value = edit.font || '';
      node('render-place-size').value = edit.size ?? 1;
      node('render-place-hidden').checked = !!edit.hidden;
      node('render-place-position').value = 'x' in edit ? 'manual' : 'auto';
      node('render-place-x').value = edit.x ?? Math.round(place.x * 10) / 10;
      node('render-place-y').value = edit.y ?? Math.round(place.y * 10) / 10;
      positions();
    }
    function render() {
      const select = node('render-place-select'); if (!select) return;
      const previous = select.value;
      select.replaceChildren();
      const query = (node('render-place-search').value || '').trim().toLowerCase();
      const places = catalog?.world === state.activeWorldId ? catalog.places : [];
      for (const place of places.filter(p => p.name.toLowerCase().includes(query))) {
        const option = doc.createElement('option'); option.value = place.id; option.textContent = place.name; select.append(option);
      }
      if ([...select.options].some(o => o.value === previous)) select.value = previous;
      form();
    }
    function showCatalogStatus() {
      const status = node('render-place-status');
      if (status) status.textContent = catalog
        ? [catalog.note, `${catalog.places.length} of ${catalog.total} saved names available.`,
          'Edits affect this composition only.'].filter(Boolean).join(' ')
        : '';
    }
    function setCatalog(value) {
      catalog = value || null;
      const next = JSON.stringify([catalog?.world, catalog?.places]);
      if (next !== signature) { signature = next; render(); }
      showCatalogStatus();
    }
    function save(position) {
      const place = selected(); if (!place) { message('Choose a saved place in Place label editing first.'); return; }
      const fieldset = node('render-place-fields');
      if (![...fieldset.querySelectorAll('input, select')].every(input => input.reportValidity())) return;
      const item = {id: place.id, token: place.token, text: node('render-place-text').value.trim(),
        size: Number(node('render-place-size').value), hidden: node('render-place-hidden').checked};
      const font = node('render-place-font').value; if (font) item.font = font;
      if (position) Object.assign(item, position);
      else if (node('render-place-position').value === 'manual') Object.assign(item, {x: Number(node('render-place-x').value), y: Number(node('render-place-y').value)});
      try {
        const before = settings?.();
        studio.appearance.label_edits = validate({world: state.activeWorldId, items: [...edits().filter(e => e.id !== place.id), item]});
        if (!studio.layers.includes('labels')) studio.layers.push('labels');
        history?.record(position ? 'move place label' : 'edit place label', before, settings?.());
        renderLayers(); form(); changed(); message('Place lettering updated. Preview composition to see it.');
      } catch (error) { message(error.message); }
    }
    function init() {
      listen('render-place-search', 'input', render);
      listen('render-place-select', 'change', form);
      listen('render-place-position', 'change', positions);
      listen('btn-render-place-apply', 'click', () => save());
      listen('btn-render-place-clear', 'click', () => {
        if (!studio.appearance) return;
        const count = Array.isArray(studio.appearance.label_edits?.items)
          ? studio.appearance.label_edits.items.length : 0;
        if (!count) {
          showCatalogStatus();
          message('No place label has been changed.');
          return;
        }
        confirmThen({
          eyebrow: 'Place labels',
          title: `Reset ${count} edited place label${count === 1 ? '' : 's'}?`,
          description: 'Every place returns to its saved name and automatic lettering.',
          confirmLabel: 'Reset all labels',
        }, () => {
          const before = settings?.();
          studio.appearance.label_edits = {world: state.activeWorldId, items: []};
          history?.record('reset all place labels', before, settings?.());
          form(); showCatalogStatus(); changed();
          message('All place labels use their saved names and automatic lettering again.');
        });
      });
      listen('btn-render-place-reset', 'click', () => {
        const place = selected(); if (!place) return;
        if (!edits().some(e => e.id === place.id)) { message('This place has not been changed.'); return; }
        confirmThen({
          eyebrow: 'Place labels',
          title: `Reset the label for “${place.name || place.id}”?`,
          description: 'It returns to its saved name and automatic lettering.',
          confirmLabel: 'Reset label',
        }, () => {
          const before = settings?.();
          studio.appearance.label_edits = {world: state.activeWorldId, items: edits().filter(e => e.id !== place.id)};
          history?.record('reset place label', before, settings?.());
          form(); changed(); message('This place uses its saved name and automatic lettering again.');
        });
      });
    }
    return {init, render, setCatalog, position: (x, y) => save({x, y}),
      dispose() { listeners.splice(0).forEach(([el, event, fn]) => el.removeEventListener(event, fn)); }};
  }
  return {validate, create};
}));
