/* Named bedrock authoring inside the existing saved-cell inspector. */
(function (root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasRockEditor = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';
  // A figure from toFixed in the reader's decimal mark (web/formatting.js).
  const decimalText = figure => globalThis.AtlasFormatting?.localDecimal?.(figure) ?? figure;
  // A figure as the reader's language writes it (web/formatting.js): an
  // English interface keeps the device's own, as toLocaleString() wrote it.
  const deviceNumber = (value, options) => (globalThis.AtlasFormatting?.localeString
    ?? ((number, given) => number.toLocaleString(undefined, given)))(value, options, null);
  // A figure that rounds to nothing has no sign: -0.0 reads 0.0 (web/formatting.js).
  const unsignedZero = text => (/^-[0.]+$/.test(text) ? text.slice(1) : text);
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  function create(context) {
    const fetchRequest = context.fetch;
    const escape = context.escapeHtml;
    const caves = globalThis.AtlasCaveScenes.create(context);
    let disposeMount = null;
    function dispose() { disposeMount?.(); disposeMount = null; caves.dispose(); }
    function mount(host, point, reading) {
      dispose();
      if (!host) return;
      const worldId = context.state.activeWorldId;
      let live = true, busy = false, catalogue = null, preview = null, undo = null;
      const abort = new AbortController();
      const owned = () => live && host.isConnected && context.state.activeWorldId === worldId;
      const url = `/api/worlds/${encodeURIComponent(worldId)}/geology`;
      host.innerHTML = `<div data-rock-reading></div>
        <details class="rock-editor"><summary data-i18n="Author a rock region">Author a rock region</summary>
          <p class="cell-grid-note" data-i18n="Choose bedrock around this inspected point. Later regions take priority where they overlap. Deposits and ice remain separate.">Choose bedrock around this inspected point. Later regions take priority where they overlap. Deposits and ice remain separate.</p>
          <div data-rock-form><p data-i18n="Loading rock choices…">Loading rock choices…</p></div>
          <p data-rock-status role="status" aria-live="polite"></p>
          <figure data-rock-preview hidden></figure>
          <div data-rock-regions></div>
          <button type="button" class="btn btn-ghost btn-sm" data-rock-undo hidden data-i18n="Undo removal">Undo removal</button>
        </details><div data-cave-host></div>`;
      const status = host.querySelector('[data-rock-status]');
      const formHost = host.querySelector('[data-rock-form]');
      const regionHost = host.querySelector('[data-rock-regions]');
      function showReading(value) {
        caves.mount(host.querySelector('[data-cave-host]'), point, value);
        host.querySelector('[data-rock-reading]').innerHTML = `<dl class="rock-reading">
          ${[['Named rock', `${value.rock_code || ''} · ${value.rock || t('Undifferentiated')}`],
            ['Family', value.rock_family], ['Source', value.rock_source],
            ['Surface deposits', value.surface_cover], ['Present ice', value.present_ice_cover ? t('Yes') : t('No')],
            ['Possible materials', value.material_uses]].map(([label, text]) =>
            `<div><dt>${escape(t(label))}</dt><dd>${escape(text || t('Not recorded'))}</dd></div>`).join('')}</dl>
            <p class="cell-grid-note">${escape(value.rock_reason || '')} ${escape(t('Material possibilities are not proven reserves.'))}</p>`;
      }
      showReading(reading || {});
      async function request(target, options = {}) {
        const response = await fetchRequest(target, { ...options, signal: options.method === 'POST' ? undefined : abort.signal });
        const body = await response.json();
        if (!response.ok) throw new Error(body.error || t('Could not read geology'));
        return body;
      }
      function setBusy(value) {
        busy = value;
        host.querySelectorAll('input, select, button').forEach(node => { node.disabled = value; });
        const save = host.querySelector('[data-rock-save]');
        if (save) save.disabled = value || !preview;
        host.setAttribute('aria-busy', String(value));
      }
      function renderRegions() {
        regionHost.innerHTML = `<h5>${escape(t('Saved rock regions ({count})', { count: catalogue.regions.length }))}</h5>
          ${catalogue.regions.length ? '<ol class="rock-region-list">' + catalogue.regions.map(region => {
            const rock = catalogue.rocks.find(row => row.key === region.rock);
            return `<li><span><strong>${escape(region.name)}</strong><small>${escape(rock?.name || region.rock)} · ${escape(region.radius_km)} km · ${decimalText(unsignedZero(Number(region.lat).toFixed(2)))}°, ${decimalText(unsignedZero(Number(region.lon).toFixed(2)))}°</small></span>
              <button type="button" class="btn btn-ghost btn-sm" data-rock-delete="${escape(region.id)}" aria-label="${escape(t('Remove {name}', { name: region.name }))}" data-i18n="Remove">Remove</button></li>`;
          }).join('') + '</ol>' : '<p class="cell-grid-note" data-i18n="No authored regions. Bedrock follows the model.">No authored regions. Bedrock follows the model.</p>'}`;
      }
      function renderForm() {
        const families = [...new Set(catalogue.rocks.map(row => row.family))];
        formHost.innerHTML = `<form data-rock-region-form class="rock-region-form">
          <p class="cell-grid-note">${escape(t('Centre: {lat}°, {lon}°', { lat: decimalText(unsignedZero(Number(point.lat).toFixed(2))), lon: decimalText(unsignedZero(Number(point.lon).toFixed(2))) }))}</p>
          <div class="rock-editor-field"><label for="rock-region-type" data-i18n="Rock type">Rock type</label><select id="rock-region-type" name="rock" required>${families.map(family => `<optgroup label="${escape(family)}">${catalogue.rocks.filter(row => row.family === family).map(row =>
            `<option value="${escape(row.key)}" ${row.key === reading?.rock_key ? 'selected' : ''}>${escape(row.name)}</option>`).join('')}</optgroup>`).join('')}</select></div>
          <div class="rock-editor-field"><label for="rock-region-name" data-i18n="Region name">Region name</label><input id="rock-region-name" name="name" aria-label="Region name" maxlength="100" placeholder="Optional name" data-i18n-attrs="aria-label placeholder"></div>
          <div class="rock-editor-field"><label for="rock-region-radius" data-i18n="Radius (km)">Radius (km)</label><input id="rock-region-radius" name="radius_km" aria-label="Radius (km)" type="number" min="1" max="2500" step="0.001" value="${catalogue.suggested_radius_km}" required data-i18n-attrs="aria-label"></div>
          <div class="rock-editor-actions"><button class="btn btn-ghost btn-sm" type="submit" data-i18n="Preview region">Preview region</button>
          <button class="btn btn-primary btn-sm" type="button" data-rock-save disabled data-i18n="Save region">Save region</button></div>
        </form>`;
        renderRegions();
      }
      function region() {
        const form = host.querySelector('[data-rock-region-form]');
        if (!form.reportValidity()) return null;
        const values = new FormData(form);
        return { lat: point.lat, lon: point.lon, rock: values.get('rock'),
          name: values.get('name'), radius_km: Number(values.get('radius_km')) };
      }
      async function act(action, extra) {
        if (busy || !catalogue) return;
        setBusy(true);
        status.textContent = action === 'preview' ? t('Measuring the region…') : t('Saving geology…');
        let committed = false;
        try {
          const removed = action === 'delete' ? { region: catalogue.regions.find(row => row.id === extra.id), position: catalogue.regions.findIndex(row => row.id === extra.id) } : null;
          const result = await request(url, {method: 'POST', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({ action, revision: catalogue.revision, ...extra })});
          if (!owned()) {
            if (action !== 'preview' && context.state.activeWorldId === worldId) await context.onChanged?.(worldId);
            return;
          }
          if (action === 'preview') {
            preview = {region: extra.region, revision: result.revision};
            const figure = host.querySelector('[data-rock-preview]');
            figure.hidden = false;
            figure.innerHTML = `<img src="${escape(result.image)}" alt="Proposed rock region highlighted on the world bedrock grid" data-i18n-attrs="alt"><figcaption data-i18n="Region preview · world grid">Region preview · world grid</figcaption>`;
            status.textContent = t('{count} saved cells will use this rock. Bedrock beneath water is included; cover stays unchanged.', { count: deviceNumber(result.affected_cells) });
          } else {
            committed = true;
            catalogue = result; preview = null; renderRegions();
            undo = removed;
            host.querySelector('[data-rock-undo]').hidden = !undo;
            host.querySelector('[data-rock-preview]').hidden = true;
            status.textContent = action === 'restore' ? t('Rock region restored.') : action === 'delete' ? t('Region removed. Earlier regions or modelled bedrock are visible again.') : t('Rock region saved.');
            context.announce?.('completed', status.textContent);
            const cell = await request(`/api/worlds/${encodeURIComponent(worldId)}/cell?lat=${encodeURIComponent(point.lat)}&lon=${encodeURIComponent(point.lon)}`);
            if (owned()) showReading(cell.surface_geology);
            await context.onChanged?.(worldId);
          }
        } catch (error) {
          if (owned() && error.name !== 'AbortError') {
            preview = null;
            if (!committed) {
              undo = null;
              host.querySelector('[data-rock-undo]').hidden = true;
            }
            status.textContent = committed
              ? t('Geology was saved, but the view could not refresh: {message}. Reopen the inspector to retry.', { message: error.message })
              : error.message;
            host.querySelector('[data-rock-preview]').hidden = true;
            // Refresh the revision after a conflict; preserve the author's
            // draft and require a fresh preview before another save.
            try { catalogue = await request(url); if (owned()) renderRegions(); } catch (_) { /* Keep the error visible. */ }
          }
        } finally { if (owned()) setBusy(false); }
      }
      function onSubmit(event) {
        if (!event.target.matches('[data-rock-region-form]')) return;
        event.preventDefault();
        const value = region(); if (value) void act('preview', {region: value});
      }
      function onInput() {
        preview = null;
        host.querySelector('[data-rock-preview]').hidden = true;
        const save = host.querySelector('[data-rock-save]'); if (save) save.disabled = true;
      }
      function onClick(event) {
        const remove = event.target.closest('[data-rock-delete]');
        if (remove && host.contains(remove)) void act('delete', {id: remove.dataset.rockDelete});
        if (event.target.closest('[data-rock-save]') && preview) {
          // The reviewed draft, not a later change to the form.
          void act('add', {region: preview.region});
        }
        if (event.target.closest('[data-rock-undo]') && undo) void act('restore', undo);
        if (event.target.closest('[data-rock-retry]')) void load();
      }
      async function load() {
        try {
          catalogue = await request(url);
          if (owned()) { renderForm(); status.textContent = catalogue.source; }
        } catch (error) {
          if (owned() && error.name !== 'AbortError') {
            formHost.innerHTML = '<button type="button" class="btn btn-ghost btn-sm" data-rock-retry data-i18n="Retry rock choices">Retry rock choices</button>';
            status.textContent = error.message;
          }
        }
      }
      host.addEventListener('submit', onSubmit);
      host.addEventListener('input', onInput);
      host.addEventListener('change', onInput);
      host.addEventListener('click', onClick);
      disposeMount = () => {
        live = false; abort.abort();
        host.removeEventListener('submit', onSubmit); host.removeEventListener('input', onInput);
        host.removeEventListener('change', onInput); host.removeEventListener('click', onClick);
      };
      void load();
    }
    return Object.freeze({mount, dispose});
  }
  return {create};
}));
