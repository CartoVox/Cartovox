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

  /* The name the server gave the file ("Vellmora_fgu.mod"), read from
     its Content-Disposition; the fallback only when it gave none. */
  function attachmentName(response, fallback) {
    const header = response?.headers?.get?.('Content-Disposition') || '';
    const extended = /(?:^|;)\s*filename\*=UTF-8''([^;]+)/i.exec(header);
    if (extended) {
      try { return decodeURIComponent(extended[1].trim()); } catch (_) { /* the plain name below */ }
    }
    const named = /(?:^|;)\s*filename="([^"]+)"/i.exec(header);
    return named ? named[1] : fallback;
  }

  const FALLBACK_NAMES = { fgu: 'world-fgu.mod', owlbear: 'world-owlbear.zip', roll20: 'world-roll20.zip' };

  async function downloadEndpoint(path, kind) {
    const worldId = activeWorldId();
    if (!worldId) return;
    const doc = globalThis.document;
    const notices = globalThis.AtlasInteractionState;
    // A pack takes several seconds to write; say so until it is saved.
    const working = notices?.notify?.(doc, {
      kind: 'loading', title: 'Preparing your export…',
      detail: 'A large world can take a minute. It saves as soon as it is ready; you can keep working.',
    }, { duration: 0 });
    try {
      const res = await globalThis.fetch(`/api/worlds/${encodeURIComponent(worldId)}/export/${path}`);
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(globalThis.AtlasInterfaceLanguage?.say?.(err.i18n?.error, err.error)
          || err.error || t('Could not export VTT package.'));
      }
      const blob = await res.blob();
      const url = globalThis.URL.createObjectURL(blob);
      const a = doc.createElement('a');
      a.href = url;
      a.download = attachmentName(res, FALLBACK_NAMES[kind] || 'world-roll20.zip');
      doc.body.append(a);
      a.click();
      a.remove();
      // Revoked later: the save may still be reading it after click returns.
      globalThis.setTimeout(() => globalThis.URL.revokeObjectURL(url), 60000);
    } catch (error) {
      notices?.notify?.(doc, {
        kind: 'failed', title: 'Could not export VTT package.',
        detail: error?.message || String(error),
      });
    } finally {
      working?.remove?.();
    }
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
