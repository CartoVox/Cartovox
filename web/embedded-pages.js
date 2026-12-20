/* Scenes, the city builder and Tabletop as workspaces of CartoVox.

   Both used to be separate pages: opening one replaced the whole app, and
   "Back to the world" loaded it again from nothing -- the open world, its
   map, zoom and panels. Each now runs in a frame inside its own tab, so the
   window behind it stays exactly as it was left. The pages themselves are
   unchanged and still open on their own; embedded-page.js is their half.

   A frame keeps its scene open while the author is elsewhere in the app.
   After a while away it is written and unloaded, and reopens where it was. */
(function attachAtlasEmbeddedPages(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasEmbeddedPages = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function embeddedPagesModule() {
    'use strict';

    const PAGES = Object.freeze({
      scenes: Object.freeze({ path: '/scene-studio.html', tab: 'scenes',
        frame: 'scenes-frame' }),
      // Every settlement, from a village to a metropolis, opens in the city builder.
      settlement: Object.freeze({ path: '/city-builder.html',
        tab: 'settlement', frame: 'settlement-frame' }),
      tabletop: Object.freeze({ path: '/tabletop.html', tab: 'tabletop',
        frame: 'tabletop-frame', keepAlive: true }),
      empire: Object.freeze({ path: '/empire-sim.html', tab: 'empire',
        frame: 'empire-frame', keepAlive: true }),
    });
    const WORLD_PATHS = new Set(['/', '/index.html']);
    const IDLE_UNLOAD_MS = 10 * 60 * 1000;

    function create(context = {}) {
      const doc = context.document;
      const win = context.window;
      const origin = context.origin || win?.location?.origin || 'http://localhost';
      const idleMs = context.idleUnloadMs ?? IDLE_UNLOAD_MS;
      const schedule = context.setTimeout || ((fn, ms) => setTimeout(fn, ms));
      const cancel = context.clearTimeout || (id => clearTimeout(id));
      const switchTab = context.switchTab || (() => {});
      const activeWorldId = context.activeWorldId || (() => null);
      // Where each page was, so a reopened tab (or an unloaded frame) comes
      // back to it rather than to the start.
      const lastAddress = {};
      const idleTimers = {};
      let opening = null;
      let shownTab = null;

      function parse(href) {
        try { return new URL(String(href || ''), origin + '/'); } catch (_error) { return null; }
      }

      function address(url) {
        return url ? url.pathname + url.search + url.hash : null;
      }

      function kindFor(href) {
        const url = parse(href);
        if (!url || url.origin !== origin) return null;
        return Object.keys(PAGES).find(kind => PAGES[kind].path === url.pathname) || null;
      }

      function frame(kind) {
        return doc?.getElementById?.(PAGES[kind].frame) || null;
      }

      /* The address the frame is showing now, or null when it holds nothing. */
      function loadedAddress(kind) {
        const element = frame(kind);
        if (!element) return null;
        try {
          const location = element.contentWindow?.location;
          if (location && location.pathname === PAGES[kind].path) {
            return location.pathname + location.search + location.hash;
          }
        } catch (_error) { /* not readable yet */ }
        const source = element.getAttribute?.('src');
        return source && source !== 'about:blank' ? address(parse(source)) : null;
      }

      function page(kind) {
        try { return frame(kind)?.contentWindow?.CartoVoxPage || null; } catch (_error) { return null; }
      }

      async function flush(kind) {
        const embedded = page(kind);
        return embedded ? embedded.flush() : true;
      }

      function defaultAddress(kind) {
        const world = activeWorldId();
        const params = new URLSearchParams(
          world ? (kind === 'empire' ? { world, world_id: world } : { world_id: world }) : {});
        const query = params.toString();
        return PAGES[kind].path + (query ? '?' + query : '');
      }

      /* Show `wanted` in the page's frame. A frame already showing it is left
         alone -- that is the whole point; one showing something else is
         written first, and keeps its page if it cannot be. */
      async function load(kind, wanted) {
        const element = frame(kind);
        if (!element) return false;
        const target = address(parse(wanted));
        const current = loadedAddress(kind);
        if (current === target) return true;
        if (current && !await flush(kind)) {
          context.notify?.({
            kind: 'failed',
            title: kind === 'tabletop' ? 'The tabletop has unsaved edits'
              : kind === 'scenes' ? 'The open scene is still saving'
              : 'The city builder is still planning',
            detail: kind === 'tabletop' ? 'Its forms were kept. Save or cancel the open edits, then follow the link again.'
              : kind === 'scenes'
              ? 'Its edits were kept. Save or export the scene, then follow the link again.'
              : 'Wait for the plan to finish, or save the city, then follow the link again.',
          });
          return false;
        }
        lastAddress[kind] = target;
        try {
          if (current) element.contentWindow.location.replace(target);
          else element.setAttribute('src', target);
        } catch (_error) {
          element.setAttribute('src', target);
        }
        return true;
      }

      /* Open one of the pages at an address and bring its tab forward. */
      async function open(href) {
        const kind = kindFor(href);
        if (!kind) return false;
        opening = kind;
        try {
          let wanted = href;
          if (kind === 'tabletop' && !parse(href)?.searchParams.get('scene') && parse(href)?.searchParams.get('start') !== 'new') {
            const current = loadedAddress(kind);
            if (current && (parse(current)?.searchParams.get('world_id') || '') === (parse(href)?.searchParams.get('world_id') || '')) wanted = current;
          }
          if (!await load(kind, wanted)) return false;
          switchTab(PAGES[kind].tab);
          return true;
        } finally {
          opening = null;
        }
      }

      function startIdleTimer(kind) {
        // A live table must keep following scene changes for its player display.
        if (PAGES[kind].keepAlive) return;
        if (idleTimers[kind] || !loadedAddress(kind)) return;
        idleTimers[kind] = schedule(async () => {
          idleTimers[kind] = null;
          if (shownTab === PAGES[kind].tab) return;
          const kept = loadedAddress(kind);
          if (!kept) return;
          if (!await flush(kind)) { startIdleTimer(kind); return; }
          if (shownTab === PAGES[kind].tab) return;
          lastAddress[kind] = kept;
          frame(kind)?.setAttribute('src', 'about:blank');
        }, idleMs);
      }

      function stopIdleTimer(kind) {
        if (!idleTimers[kind]) return;
        cancel(idleTimers[kind]);
        idleTimers[kind] = null;
      }

      /* Called whenever a workspace tab comes forward. */
      function tabShown(tabId) {
        const previous = shownTab;
        shownTab = tabId;
        Object.keys(PAGES).forEach(kind => {
          if (tabId !== PAGES[kind].tab) {
            if (previous === PAGES[kind].tab) {
              // Leaving used to mean saving; it still does, without leaving.
              flush(kind).catch?.(() => {});
            }
            startIdleTimer(kind);
            return;
          }
          stopIdleTimer(kind);
          if (opening === kind) return;
          const current = loadedAddress(kind);
          if (!current) {
            load(kind, lastAddress[kind] || defaultAddress(kind));
            return;
          }
          // Scenes filtered to one world follow the open world: arriving from
          // another world's tab shows this one's scenes.
          const shownWorld = parse(current)?.searchParams.get('world_id') || parse(current)?.searchParams.get('world');
          const world = activeWorldId();
          if (kind !== 'tabletop' && shownWorld && world && shownWorld !== world) {
            load(kind, defaultAddress(kind));
          }
        });
      }

      /* Every way out of an embedded page, and every link into one, comes
         here. The world's own address carries the scene return parameters
         the app has always understood; those are followed in place. */
      async function navigate(href) {
        const url = parse(href);
        if (!url) return false;
        if (kindFor(url.href)) return open(url.href);
        if (url.origin === origin && WORLD_PATHS.has(url.pathname)) {
          if (url.searchParams.get('return') === 'map') {
            switchTab('studio');
            return true;
          }
          if (url.searchParams.get('scene_world')) {
            return Boolean(await context.followWorldLink?.(url.searchParams));
          }
          switchTab('archive');
          return true;
        }
        win?.location?.assign?.(url.href);
        return true;
      }

      function init() {
        if (win) win.CartoVoxHost = Object.freeze({ navigate });
        return controller;
      }

      const controller = Object.freeze({
        init, open, navigate, tabShown, kindFor,
        flush: async () => (await Promise.all(Object.keys(PAGES).map(flush))).every(Boolean),
        loadedAddress, defaultAddress,
        tabFor: kind => PAGES[kind]?.tab || null,
      });
      return controller;
    }

    return { create, PAGES };
  }));
