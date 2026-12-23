/* Export -> World website (static multi-page HTML site).
 * Loaded with the world workspace so Library startup stays untouched.
 */
(function attachAtlasWorldWebsite(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasWorldWebsite = api;
  if (root?.document && typeof module === 'undefined') {
    const start = () => api.init(root.document);
    if (root.document.readyState === 'loading') root.document.addEventListener('DOMContentLoaded', start, { once: true });
    else start();
  }
}(typeof globalThis !== 'undefined' ? globalThis : this, function worldWebsiteModule() {
  'use strict';
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  function activeWorldId() {
    const held = typeof state !== 'undefined' ? state : globalThis.state; // eslint-disable-line no-undef
    return held?.activeWorldId || '';
  }

  function init(doc) {
    if (!doc || doc.__atlasWorldWebsite) return;
    const trigger = doc.getElementById('btn-dl-world-website');
    const dialog = doc.getElementById('world-website-dialog');
    if (!trigger || !dialog) return;
    doc.__atlasWorldWebsite = true;

    const closeBtn = doc.getElementById('world-website-close');
    const form = doc.getElementById('world-website-form');
    const themeSel = doc.getElementById('world-website-theme');
    const zoomSel = doc.getElementById('world-website-zoom');
    const playersBox = doc.getElementById('world-website-players');
    const estimateEl = doc.getElementById('world-website-estimate');
    const progressEl = doc.getElementById('world-website-progress');
    const statusEl = doc.getElementById('world-website-status');
    const timeEl = doc.getElementById('world-website-time');
    const website = globalThis.AtlasWebExports.createExport({
      nodes: {
        bar: progressEl, status: statusEl, start: doc.getElementById('world-website-download'),
        stop: doc.getElementById('world-website-stop'), link: doc.getElementById('world-website-file'),
      },
      finished: (state, detail) => {
        const notify = globalThis.AtlasEditorBridge?.notify;
        if (state === 'completed') {
          statusEl.textContent = t('World website downloaded. Unzip and open index.html, or upload the folder to GitHub Pages, Netlify or itch.io.');
          if (!dialog.open) notify?.('completed', t('World website downloaded.'), detail);
        } else if (state === 'failed' && !dialog.open) {
          notify?.('failed', t('Could not export the world website.'), detail);
        }
      },
    });
    let campaignId = '';
    let madeFor = '';
    let estimateSeq = 0;

    function params(extra = {}) {
      const q = new URLSearchParams({
        theme: themeSel?.value || 'parchment',
        max_level: zoomSel?.value || '3',
        players: playersBox?.checked ? '1' : '0',
        language: doc.documentElement?.lang || 'en',
        ...extra,
      });
      if (playersBox?.checked && campaignId) q.set('campaign', campaignId);
      return q;
    }

    async function refreshEstimate() {
      const worldId = activeWorldId();
      if (!worldId || !estimateEl) return;
      const ticket = ++estimateSeq;
      campaignId = '';
      const preview = doc.getElementById('world-website-pages');
      if (preview) {
        preview.hidden = true;
        preview.querySelector('ul').replaceChildren();
      }
      estimateEl.textContent = t('Estimating website size…');
      if (timeEl) timeEl.textContent = '';
      try {
        const res = await globalThis.fetch(
          `/api/worlds/${encodeURIComponent(worldId)}/export/world-website?${params({ estimate: '1' })}`);
        const data = await res.json().catch(() => ({}));
        if (ticket !== estimateSeq) return;
        if (!res.ok) {
          estimateEl.textContent = globalThis.AtlasInterfaceLanguage?.say?.(data.i18n?.error, data.error)
            || data.error || t('Could not estimate the world website.');
          return;
        }
        if (data.campaign) campaignId = data.campaign;
        if (preview && data.page_sample?.length) {
          preview.hidden = false;
          const list = preview.querySelector('ul');
          for (const name of data.page_sample) {
            const item = doc.createElement('li');
            item.textContent = name;
            list.append(item);
          }
        }
        estimateEl.textContent = t('Estimated ZIP size: {low}–{high} MB ({tiles} map tiles across {layers} layers, {pages} wiki pages, {graphs} trees and charts).', {
          low: data.low_mib, high: data.high_mib, tiles: data.tiles, layers: data.layers,
          pages: data.pages, graphs: data.graphs,
        });
        if (timeEl) timeEl.textContent = globalThis.AtlasWebExports.timeText(data);
      } catch (err) {
        if (ticket === estimateSeq) estimateEl.textContent = err.message || t('Could not estimate the world website.');
      }
    }

    trigger.addEventListener('click', event => {
      event.preventDefault();
      if (!activeWorldId()) return;
      if (!dialog.open) dialog.showModal();
      if (website.running()) return;
      if (statusEl) statusEl.textContent = '';
      // The finished file on offer is this world's, never the last one's.
      if (madeFor !== activeWorldId()) website.forget();
      refreshEstimate();
    });

    closeBtn?.addEventListener('click', () => dialog.close());
    zoomSel?.addEventListener('change', refreshEstimate);
    playersBox?.addEventListener('change', refreshEstimate);

    form?.addEventListener('submit', event => {
      event.preventDefault();
      const worldId = activeWorldId();
      if (!worldId) return;
      if (!website.running()) madeFor = worldId;
      website.start(worldId, {
        kind: 'website', theme: themeSel?.value || 'parchment', max_level: zoomSel?.value || '3',
        players: Boolean(playersBox?.checked), campaign: playersBox?.checked ? campaignId : '',
        language: doc.documentElement?.lang || 'en',
      });
    });
  }

  return { init };
}));
