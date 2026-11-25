/* Borders and places as layers on whichever map sheet is showing.

   The realms' borders, each level of their divisions (provinces, and the
   counties, baronies and so on of a world divided deeper) and the capitals
   and settlements are categories of the landmarks overlay
   (world/lore_map.py, world/divisions.py), drawn in degrees through the
   sheet's projection and turn. A tester looked for them among the map's own
   choices, to see a realm's borders over the biomes or the relief, so they
   are offered in the View menu too: ticking one there shows the overlay with
   that layer on, and the Landmarks panel's own boxes follow. Editing the
   nations and their hierarchy are Tools (the owner, 16 October 2026: Map
   appearance only changes how the map looks); this module still answers
   the Tools grid's Political hierarchy button. */
(function attachAtlasPoliticalLayers(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasPoliticalLayers = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function politicalLayersModule() {
  'use strict';

  const LAYERS = Object.freeze(['realm_borders', 'provinces', 'divisions_2', 'divisions_3', 'divisions_4',
    'languages', 'religions', 'cultures', 'capitals', 'settlements', 'ports', 'roads']);

  /* The layers this world has, in the order a map reader wants them. */
  function layersOf(data) {
    const byId = new Map((data?.categories || []).map(row => [row.id, row]));
    return LAYERS.map(id => byId.get(id)).filter(Boolean);
  }

  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  // A layer's name in the reader's language: a division level's from the
  // message the server sent beside it (world/divisions.py level_label), a
  // fixed layer's from the catalogue. Inside a sentence it is lower case,
  // but German keeps its nouns' capitals.
  function layerName(row) {
    const said = globalThis.AtlasInterfaceLanguage?.say;
    return row.i18n?.label && said ? said(row.i18n.label, row.label) : t(row.label);
  }
  function inSentence(name) {
    return globalThis.__atlasInterfaceLanguage?.language?.() === 'de' ? name : name.toLocaleLowerCase();
  }

  function create({ document: doc, state, escapeHtml = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#039;'}[c])),
    load = async () => {}, setLayer = () => {}, openHierarchy = null,
    enabled = () => state.loreOverlayEnabled, categories = () => state.loreOverlayCategories }) {
    let host = null;
    // Folded by default: the boxes are a choice made now and then, not
    // something to look at every time the menu opens (a tester). The
    // summary says how many layers are on, so a closed fold still answers.
    let foldOpen = false;

    function render() {
      host = host || doc.getElementById('map-political-layers');
      if (!host) return;
      const rows = layersOf(state.loreMapData);
      const on = id => Boolean(enabled() && categories()?.has?.(id));
      const shown = rows.filter(row => row.count && on(row.id)).length;
      // A fold opened a moment ago is open already; its toggle event, which
      // records it, comes later. A redraw in between (the borders arriving)
      // closed it again.
      const fold = host.querySelector?.('.map-political-fold');
      if (fold) foldOpen = fold.open;
      host.innerHTML = `<details class="map-political-fold"${foldOpen ? ' open' : ''}>
        <summary><strong class="map-political-title" data-i18n="Borders and places">Borders and places</strong>${shown ? `<span class="map-political-count">${escapeHtml(t('{count} shown', { count: shown }))}</span>` : ''}</summary>
        ${rows.length ? `<div class="map-political-list">${rows.map(row => `
          <label title="${escapeHtml(row.count ? t('Draw {layer} over this map', { layer: inSentence(layerName(row)) }) : t('No {layer} in this world', { layer: inSentence(layerName(row)) }))}"${row.count ? '' : ` data-disabled-hint="${escapeHtml(t('No {layer} in this world', { layer: inSentence(layerName(row)) }))}"`}>
            <input type="checkbox" data-political-layer="${escapeHtml(row.id)}"${on(row.id) ? ' checked' : ''}${row.count ? '' : ' disabled'}>
            <i class="${row.geometry === 'line' ? 'is-route' : row.geometry === 'area' ? 'is-area' : ''}" style="--marker-colour:${escapeHtml(row.colour)}"></i>
            <span>${escapeHtml(layerName(row))}</span>
          </label>`).join('')}</div>`
          : `<p class="side-note">${escapeHtml(state.activeWorldId ? t('Reading the world’s borders…') : t('Open a world to lay its borders and settlements over the map.'))}</p>`}
        </details>`;
    }

    async function refresh() {
      if (state.activeWorldId && !state.loreMapData) {
        render();
        await load();
      }
      render();
    }

    async function showHierarchy() {
      await refresh();
      for (const row of layersOf(state.loreMapData)) {
        if (row.count && ['realm_borders', 'provinces', 'divisions_2', 'divisions_3', 'divisions_4',
          'capitals', 'settlements', 'ports'].includes(row.id)) setLayer(row.id, true);
      }
      foldOpen = true;
      const fold = host?.querySelector?.('.map-political-fold');
      if (fold) fold.open = true;
      render();
    }

    function init() {
      host = doc.getElementById('map-political-layers');
      if (!host) return;
      host.addEventListener('toggle', event => {
        if (event.target?.classList?.contains('map-political-fold')) foldOpen = event.target.open;
      }, true);
      host.addEventListener('change', event => {
        const input = event.target.closest?.('[data-political-layer]');
        if (!input) return;
        setLayer(input.dataset.politicalLayer, input.checked);
        render();
      });
      doc.getElementById('btn-political-hierarchy')?.addEventListener('click', () => openHierarchy?.());
      // The View menu is built by the dock after this runs; its opening is
      // when the choices are read again.
      doc.addEventListener('toggle', event => {
        if (event.target?.id === 'map-view-menu' && event.target.open) refresh();
      }, true);
      render();
    }

    return Object.freeze({ init, render, refresh, showHierarchy });
  }

  return { create, layersOf, LAYERS };
}));
