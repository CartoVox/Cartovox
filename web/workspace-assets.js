/* Ordered, retryable loading for workspace assets and their controllers. */
(function (root, factory) {
  const api = Object.freeze(factory());
  if (typeof module === 'object' && module.exports) module.exports = api;
  if (root) root.AtlasWorkspaceAssets = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  const documents = new WeakMap();
  function whenDOMReady(doc) {
    if (!documents.has(doc)) {
      documents.set(doc, new Promise(resolve => {
        if (doc.readyState === 'complete' || !doc.addEventListener) resolve();
        else doc.addEventListener('DOMContentLoaded', resolve, {once: true});
      }));
    }
    return documents.get(doc);
  }

  function create(context = {}) {
    const doc = context.document;
    const scripts = new Map();
    const groups = new Map();
    const loaded = new Set();
    const registrations = new Map();
    // Prime during the deferred entry point, before DOMContentLoaded. An
    // interactive document can still be executing its startup scripts.
    const ready = whenDOMReady(doc);

    // A useful local timing boundary: the Library's settled state has had
    // a frame to paint. This is neither an installer nor hardware benchmark.
    const win = doc?.defaultView;
    if (win?.MutationObserver && win.performance?.mark) {
      let scheduled = false;
      const observer = new win.MutationObserver(() => {
        const outcome = doc.getElementById('tab-archive')?.dataset.libraryState;
        if (scheduled || !['ready', 'error'].includes(outcome)) return;
        scheduled = true;
        observer.disconnect();
        win.requestAnimationFrame(() => win.requestAnimationFrame(() => {
          win.performance.mark('cartovox.library.paint', {detail: {outcome}});
        }));
      });
      observer.observe(doc, {subtree: true, attributes: true, childList: true,
        attributeFilter: ['data-library-state']});
    }

    function sourceScripts(group) {
      return [...doc.querySelectorAll('script[data-workspace-asset]')]
        .filter(script => String(script.dataset.workspaceAsset || '').split(/\s+/).includes(group));
    }

    function script(source) {
      const url = new URL(source.getAttribute('src'), doc.baseURI);
      if (url.origin !== new URL(doc.baseURI).origin) {
        return Promise.reject(new Error('Workspace assets must belong to this application.'));
      }
      if (scripts.has(url.href)) return scripts.get(url.href);
      // A file that does not arrive is asked for once more before the
      // workspace gives up: one dropped answer among a workspace's twenty
      // files stopped the rest, left their read-ahead copies unused, and
      // asked the reader to open it again to get what a second request gets.
      // The second request names itself, so a failed read-ahead copy of the
      // first cannot answer it.
      const again = new URL(url.href);
      again.searchParams.set('retry', '1');
      const attempt = (retries) => new Promise((resolve, reject) => {
        const tag = doc.createElement('script');
        tag.src = retries > 0 ? url.href : again.href;
        tag.async = false;
        tag.onload = () => resolve();
        tag.onerror = () => {
          tag.remove();
          if (retries > 0) {
            resolve(attempt(retries - 1));
            return;
          }
          scripts.delete(url.href);
          reject(new Error(t('Could not load this workspace. Open it again to retry.')));
        };
        doc.head.appendChild(tag);
      });
      const pending = attempt(1);
      scripts.set(url.href, pending);
      return pending;
    }

    /* The scripts still run one after another, in the entry point's order,
       but the next few are asked for while the one before runs: fetched one
       at a time, a workspace of a hundred files waited out a hundred round
       trips before its first panel could draw. All of them asked for at
       once, Create's sixty-odd scripts (with Planet and the brief) were
       fetched long before their turn, and the browser warned about forty of
       them as "preloaded but not used". */
    const PRELOAD_AHEAD = 8;
    const preloaded = new Map();
    const prepared = new Map();
    function preload(sources) {
      if (!doc.createElement) return;
      for (const source of sources) {
        const url = new URL(source.getAttribute('src'), doc.baseURI);
        if (url.origin !== new URL(doc.baseURI).origin) continue;
        if (scripts.has(url.href) || preloaded.has(url.href)) continue;
        const link = doc.createElement('link');
        link.rel = 'preload';
        link.as = 'script';
        link.href = url.href;
        const ready = new Promise(resolve => {
          link.onload = () => resolve(true);
          link.onerror = () => { preloaded.delete(url.href); resolve(false); };
        });
        preloaded.set(url.href, ready);
        doc.head.appendChild(link);
      }
    }

    function prepareGroup(group) {
      if (!groups.has(group)) {
        const sources = sourceScripts(group);
        preload(sources);
        prepared.set(group, Promise.all(sources.map(source =>
          preloaded.get(new URL(source.getAttribute('src'), doc.baseURI).href))));
      }
      return ensure(group);
    }

    function ensure(group) {
      if (groups.has(group)) return groups.get(group);
      const pending = (async () => {
        for (const dependency of context.dependencies?.[group] || []) await ensure(dependency);
        // The same controls that were parsed in the template become live before their scripts run.
        for (const template of doc.querySelectorAll(`template[data-panel-markup="${group}"]`)) {
          if (!template.content) continue;
          const host = template.parentElement;
          template.replaceWith(template.content);
          context.enhanceMarkup?.(host);
        }
        // Preserve the entry point's dependency order, even on warm caches.
        const sources = sourceScripts(group);
        const downloads = prepared.get(group);
        prepared.delete(group);
        if (downloads && (await downloads).every(Boolean)) {
          // All bytes arrived. Native ordered classic scripts can execute
          // without a separate event-loop round trip between every pair.
          await Promise.all(sources.map(script));
        } else {
          for (let index = 0; index < sources.length; index += 1) {
            preload(sources.slice(index, index + PRELOAD_AHEAD));
            await script(sources[index]);
          }
        }
        for (const initialize of registrations.get(group) || []) await initialize();
        loaded.add(group);
      })().catch(error => {
        groups.delete(group);
        throw error;
      });
      groups.set(group, pending);
      return pending;
    }

    function register(group, initialize) {
      if (groups.has(group)) throw new Error('Register workspace controllers before opening it.');
      if (!registrations.has(group)) registrations.set(group, []);
      registrations.get(group).push(initialize);
    }

    function defer(group, factory, passive = {}) {
      let controller = null;
      let initializeArgs = null;
      function initialize() {
        if (controller) return controller;
        const next = factory();
        try {
          if (initializeArgs) next.init?.(...initializeArgs);
        } catch (error) {
          next.dispose?.();
          throw error;
        }
        controller = next;
        return controller;
      }
      register(group, initialize);
      const proxy = new Proxy({}, {
        get(_target, key) {
          // A controller is never a thenable, including during initialization.
          if (key === 'then') return undefined;
          if (key === 'ensure') return () => ensure(group).then(initialize);
          if (key === 'init') return (...args) => {
            initializeArgs = args;
            controller?.init?.(...args);
            return proxy;
          };
          if (controller) {
            const value = controller[key];
            return typeof value === 'function' ? value.bind(controller) : value;
          }
          if (Object.hasOwn(passive, key)) return passive[key];
          return (...args) => ensure(group).then(() => initialize()[key](...args));
        },
      });
      return proxy;
    }

    function prepareTab(tab) {
      const group = context.tabGroups?.[tab];
      return group && !loaded.has(group) ? ensure(group) : null;
    }

    return {ensure, defer, register, prepareGroup, ready: () => ready, prepareTab,
      isLoaded: group => loaded.has(group)};
  }

  return {create};
}));
