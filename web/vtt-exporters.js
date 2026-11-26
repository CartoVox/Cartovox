/* Native VTT exporters beside Foundry: Fantasy Grounds Unity (.mod),
 * Owlbear Rodeo 2.0 scene + fog JSON pack, and Roll20 dynamic-lighting pack.
 * Loaded with the world workspace (zero Library startup bytes).
 */
(function attachAtlasVttExporters(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasVttExporters = api;
  if (root?.document && typeof module === 'undefined') {
    const start = () => api.init(root.document);
    if (root.document.readyState === 'loading') root.document.addEventListener('DOMContentLoaded', start, { once: true });
    else start();
  }
}(typeof globalThis !== 'undefined' ? globalThis : this, function vttExportersModule() {
  'use strict';
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  function activeWorldId() {
    const held = typeof state !== 'undefined' ? state : globalThis.state; // eslint-disable-line no-undef
    return held?.activeWorldId || '';
  }

  async function downloadEndpoint(path, kind) {
    const worldId = activeWorldId();
    if (!worldId) return;
    const res = await globalThis.fetch(`/api/worlds/${encodeURIComponent(worldId)}/export/${path}`);
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      const msg = err.error || t('Could not export VTT package.');
      if (typeof globalThis.toast === 'function') globalThis.toast(msg, 'error');
      return;
    }
    const blob = await res.blob();
    const url = globalThis.URL.createObjectURL(blob);
    const a = globalThis.document.createElement('a');
    a.href = url;
    if (kind === 'fgu') a.download = 'world-fgu.mod';
    else if (kind === 'owlbear') a.download = 'world-owlbear.zip';
    else a.download = 'world-roll20.zip';
    globalThis.document.body.append(a);
    a.click();
    a.remove();
    globalThis.setTimeout(() => globalThis.URL.revokeObjectURL(url), 1000);
  }

  function init(doc) {
    if (!doc || doc.__atlasVttExporters) return;
    doc.__atlasVttExporters = true;
    const map = [
      ['btn-dl-fgu-module', 'fgu-module', 'fgu'],
      ['btn-dl-owlbear-pack', 'owlbear-pack', 'owlbear'],
      ['btn-dl-roll20-pack', 'roll20-pack', 'roll20'],
    ];
    for (const [id, endpoint, kind] of map) {
      const el = doc.getElementById(id);
      if (!el) continue;
      el.addEventListener('click', e => {
        e.preventDefault();
        downloadEndpoint(endpoint, kind);
      });
    }
  }

  return { init };
}));
