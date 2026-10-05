/* Ordered, retryable loading for workspace assets and their controllers. */
(function (root, factory) {
  const api = Object.freeze(factory());
  if (typeof module === 'object' && module.exports) module.exports = api;
  if (root) root.AtlasWorkspaceAssets = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  function create(context = {}) {
    const doc = context.document;
    const scripts = new Map();
    const groups = new Map();
    const loaded = new Set();
    const registrations = new Map();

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
        .filter(script => script.dataset.workspaceAsset === group);
    }

    function script(source) {
      const url = new URL(source.getAttribute('src'), doc.baseURI);
      if (url.origin !== new URL(doc.baseURI).origin) {
        return Promise.reject(new Error('Workspace assets must belong to this application.'));
      }
      if (scripts.has(url.href)) return scripts.get(url.href);
      const pending = new Promise((resolve, reject) => {
        const tag = doc.createElement('script');
        tag.src = url.href;
        tag.async = false;
        tag.onload = () => resolve();
        tag.onerror = () => {
          scripts.delete(url.href);
          tag.remove();
          reject(new Error('Could not load this workspace. Open it again to retry.'));
        };
        doc.head.appendChild(tag);
      });
      scripts.set(url.href, pending);
      return pending;
    }

    function ensure(group) {
      if (groups.has(group)) return groups.get(group);
      const pending = (async () => {
        // Preserve the entry point's dependency order, even on warm caches.
        for (const source of sourceScripts(group)) await script(source);
        for (const initialize of registrations.get(group) || []) initialize();
        loaded.add(group);
      })().catch(error => {
        groups.delete(group);
        throw error;
      });
      groups.set(group, pending);
      return pending;
    }

    function defer(group, factory, passive = {}) {
      let controller = null;
      let initializeRequested = false;
      function initialize() {
        if (controller) return controller;
        const next = factory();
        try {
          if (initializeRequested) next.init?.();
        } catch (error) {
          next.dispose?.();
          throw error;
        }
        controller = next;
        return controller;
      }
      if (!registrations.has(group)) registrations.set(group, []);
      registrations.get(group).push(initialize);
      const proxy = new Proxy({}, {
        get(_target, key) {
          // A controller is never a thenable, including during initialization.
          if (key === 'then') return undefined;
          if (key === 'ensure') return () => ensure(group).then(initialize);
          if (key === 'init') return () => {
            initializeRequested = true;
            controller?.init?.();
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

    return {ensure, defer, prepareTab, isLoaded: group => loaded.has(group)};
  }

  return {create};
}));
