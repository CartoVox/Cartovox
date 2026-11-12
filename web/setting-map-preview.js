/* "What does this setting change?" as two quick maps.

   For the twenty Advanced settings the quick map can show (the settings
   help's map_previewable, world/setting_preview.py MAP_FIELDS), a setting's
   open explanation gains a Preview button. It asks for two maps of one
   seed at the candidate search's smallest grid: the sheet as it is, and
   this setting changed (or, once the author has changed it, the preset's
   value), and shows them side by side. Each answer is kept, so opening it
   again is instant. This file loads with the Create workspace, not at
   Library start. */
(function attachAtlasSettingMapPreview(root, factory) {
  const api = factory(root);
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.AtlasSettingMapPreview = api;
})(typeof globalThis !== 'undefined' ? globalThis : this, function settingMapPreviewModule(root) {
  'use strict';
  // A figure as the reader's language writes it (web/formatting.js): an
  // English interface keeps the device's own, as toLocaleString() wrote it.
  const deviceNumber = (value, options) => (globalThis.AtlasFormatting?.localeString
    ?? ((number, given) => number.toLocaleString(undefined, given)))(value, options, null);

  const CACHE = 24;
  const t = (key, values = {}) => root.AtlasInterfaceLanguage?.t?.(key, values) ?? key;
  const escapeHtml = value => String(value).replace(/[&<>"']/g, char => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  })[char]);
  const cache = new Map();

  // app.js's own state and actions, read by name (top-level consts there).
  const pageState = () => root.AtlasEditorBridge?.state
    || (typeof state !== 'undefined' ? state : null);
  const actions = () => (typeof appActions !== 'undefined' ? appActions : null);

  function offered(pageStateNow, name) {
    return (pageStateNow?.settingsHelpMeta?.map_previewable || []).includes(name);
  }

  /* The seed the Advanced map shows: the chosen card's, else the seed field's. */
  function seedOf(pageStateNow, doc) {
    const chosen = pageStateNow?.candidateSelected;
    if (chosen !== null && chosen !== undefined && Number.isFinite(Number(chosen))) return Number(chosen);
    const typed = parseInt(doc?.getElementById?.('header-seed-input')?.value, 10);
    return Number.isFinite(typed) ? typed : 60613;
  }

  function requestBody(name, pageStateNow, doc, inputs) {
    return {
      field: name,
      seed: seedOf(pageStateNow, doc),
      preset: pageStateNow?.settingsPreset || pageStateNow?.activePreset || 'balanced',
      ...inputs,
    };
  }

  /* A value as the sheet says it: a choice's label, On or Off, a number. */
  function valueText(pageStateNow, name, value) {
    const field = (pageStateNow?.settingsSchema || []).flatMap(group => group.fields || [])
      .find(row => row.name === name);
    const choice = (field?.choices || []).find(row => String(row.value) === String(value));
    if (choice) return t(choice.label);
    if (typeof value === 'boolean') return t(value ? 'On' : 'Off');
    if (typeof value === 'number') return deviceNumber(value, { maximumFractionDigits: 3, signDisplay: 'negative' });
    return String(value);
  }

  function side(pageStateNow, name, label, row) {
    const facts = t('{land}% land · {continents} continents · {islands} islands', {
      land: row.land_pct, continents: row.continents, islands: row.islands });
    // The preview's own data: URL (world/preview.image_to_base64).
    const image = /^data:image\/(jpeg|png);base64,/.test(row.thumbnail || '')
      ? `<img src="${escapeHtml(row.thumbnail)}" alt="" width="120" height="60">`
      : '';
    return `<figure class="setting-map-side">${image}
      <figcaption><strong>${escapeHtml(label)}</strong> · ${
        escapeHtml(valueText(pageStateNow, name, row.value))}<span>${escapeHtml(facts)}</span></figcaption>
    </figure>`;
  }

  function render(pageStateNow, name, data) {
    const other = data.kind === 'preset' ? t('Preset') : t('Changed');
    return `<div class="setting-map-pair">${side(pageStateNow, name, t('Now'), data.now)}${
      side(pageStateNow, name, other, data.changed)}</div>
      <p class="demo-source">${escapeHtml(t('Quick maps of seed {seed}: the planet\'s land and relief only, drawn small.', { seed: data.seed }))}</p>`;
  }

  function remember(key, data) {
    cache.delete(key);
    cache.set(key, data);
    while (cache.size > CACHE) cache.delete(cache.keys().next().value);
  }

  async function show(slot, name, context = {}) {
    const doc = context.document || root.document;
    const request = context.fetch || root.fetch?.bind(root);
    const pageStateNow = context.state || pageState();
    const inputs = context.inputs || actions()?.generationInputs?.() || {};
    const body = requestBody(name, pageStateNow, doc, inputs);
    const key = JSON.stringify(body);
    const out = slot.querySelector('.setting-map-result');
    if (cache.has(key)) {
      out.innerHTML = render(pageStateNow, name, cache.get(key));
      return cache.get(key);
    }
    out.innerHTML = `<p class="help-prov" role="status">${escapeHtml(t('Drawing two quick maps…'))}</p>`;
    try {
      const response = await request('/api/setting-preview/map', {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
      });
      const data = await response.json();
      if (!response.ok || !data.available) throw new Error(data.error || response.status);
      remember(key, data);
      out.innerHTML = render(pageStateNow, name, data);
      return data;
    } catch (error) {
      out.innerHTML = `<p class="help-prov">${escapeHtml(t('Could not draw the preview: {error}', {
        error: String(error?.message || error) }))}</p>`;
      return null;
    }
  }

  /* An opened explanation of a setting the quick map shows gains the button. */
  function offer(details, pageStateNow = pageState()) {
    const name = details?.dataset?.help;
    const body = details?.querySelector?.('.setting-help-body');
    if (!name || !body || !offered(pageStateNow, name) || body.querySelector('.setting-map-preview')) return;
    const slot = details.ownerDocument.createElement('div');
    slot.className = 'setting-map-preview';
    slot.innerHTML = `<button type="button" class="text-btn demo-btn" data-setting-map-preview="${
      escapeHtml(name)}">${escapeHtml(t('Preview'))}</button>
      <span class="help-prov">${escapeHtml(t('Two quick maps: now, and with this setting changed'))}</span>
      <div class="setting-map-result" aria-live="polite"></div>`;
    body.append(slot);
  }

  function onToggle(event) {
    const details = event.target;
    if (details?.matches?.('details.setting-help[data-help]') && details.open) offer(details);
  }

  function onClick(event) {
    const button = event.target?.closest?.('[data-setting-map-preview]');
    if (!button) return;
    show(button.closest('.setting-map-preview'), button.dataset.settingMapPreview);
  }

  if (root.document?.addEventListener) {
    // toggle does not bubble: listen as it passes down.
    root.document.addEventListener('toggle', onToggle, true);
    root.document.addEventListener('click', onClick);
    root.document.querySelectorAll?.('details.setting-help[data-help][open]').forEach(details => offer(details));
  }

  return Object.freeze({ offer, show, requestBody, valueText, render });
});
