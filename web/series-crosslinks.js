/* Read-only cross-world [[World name::Place]] dossier side sheet for worlds in a Series.
 * Opens a linked place, character or lore page from another world without switching
 * the active world. Loaded with the world workspace (zero Library eager bytes).
 */
(function attachAtlasSeriesCrosslinks(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasSeriesCrosslinks = api;
  if (root?.document && typeof module === 'undefined') {
    const start = () => api.init(root.document);
    if (root.document.readyState === 'loading') root.document.addEventListener('DOMContentLoaded', start, { once: true });
    else start();
  }
}(typeof globalThis !== 'undefined' ? globalThis : this, function seriesCrosslinksModule() {
  'use strict';
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  function activeWorld() {
    const held = typeof state !== 'undefined' ? state : globalThis.state; // eslint-disable-line no-undef
    return {id: held?.activeWorldId, name: held?.activeWorldData?.name || held?.activeWorldId};
  }

  function init(doc) {
    if (!doc || doc.__atlasSeriesCrosslinks) return;
    const dialog = doc.getElementById('series-crosslink-dialog');
    if (!dialog) return;
    doc.__atlasSeriesCrosslinks = true;

    const closeBtn = doc.getElementById('series-crosslink-close');
    const worldBadge = doc.getElementById('series-crosslink-world');
    const titleEl = doc.getElementById('series-crosslink-title');
    const bodyEl = doc.getElementById('series-crosslink-body');

    closeBtn?.addEventListener('click', () => dialog.close());

    let origin;
    let request = 0;
    dialog.addEventListener('close', () => {
      request++;
      if (origin?.isConnected) origin.focus({preventScroll: true});
      origin = null;
    });

    async function openTarget(target, link = doc.activeElement) {
      const {id: worldId, name} = activeWorld();
      if (!worldId || !target || !String(target).includes('::')) return;
      const token = ++request;
      origin = link;
      const record = link?.closest?.('article')?.querySelector('h1,h2,h3')?.textContent.trim();
      const source = [name, record].filter(Boolean).join(' · ');
      if (worldBadge) worldBadge.textContent = source;
      if (titleEl) titleEl.textContent = target;
      if (bodyEl) bodyEl.textContent = t('Loading linked world page…');
      if (!dialog.open) dialog.showModal();
      try {
        const res = await globalThis.fetch(`/api/worlds/${encodeURIComponent(worldId)}/series/resolve?target=${encodeURIComponent(target)}`);
        const data = await res.json();
        if (request !== token || activeWorld().id !== worldId) return;
        if (!res.ok || !data.resolved) {
          if (bodyEl) bodyEl.textContent = data.reason || data.error || t('Linked page could not be found in this series.');
          return;
        }
        if (worldBadge) {
          worldBadge.textContent = source + ' → ' + t('{world} · {series}', {
            world: data.world_name || data.world_id,
            series: data.series_name || '',
          });
        }
        if (titleEl) titleEl.textContent = `${data.title}${data.kind ? ` (${data.kind})` : ''}`;
        if (bodyEl) bodyEl.textContent = data.markdown || data.summary || t('No notes written on this page yet.');
      } catch (err) {
        if (request !== token || activeWorld().id !== worldId) return;
        if (bodyEl) bodyEl.textContent = err.message || t('Could not load linked world page.');
      }
    }

    doc.addEventListener('click', e => {
      const link = e.target?.closest?.('[data-series-link], [data-wiki-target*="::"], a[data-target*="::"]');
      if (!link) return;
      const target = link.getAttribute('data-series-link')
        || link.getAttribute('data-wiki-target')
        || link.getAttribute('data-target')
        || '';
      if (target.includes('::')) {
        e.preventDefault();
        openTarget(target, link);
      }
    });

    globalThis.AtlasSeriesCrosslinksOpen = openTarget;
  }

  return { init };
}));
