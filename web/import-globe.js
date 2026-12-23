/* The coastline review's globe (import-workshop.js, page 1).

   A tester with a map half drawn: "I'd rather it wouldn't generate biomes,
   rivers, etc before I even get to view it on a sphere and make adjustments
   to the topography." So the reading can be turned as a globe before
   anything is simulated. It wears the whole 2:1 world the server placed the
   reading on (placement.globe_data_url, world/import_workshop.py
   preview_world_placement), which is where a build will put it.

   The review rewrites its markup after every reading, so the canvas is made
   once and moved into each new page: the planet keeps the pose it was
   turned to, and the browser's few WebGL contexts are not used up. */
(function attachAtlasImportGlobe(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasImportGlobe = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function importGlobeModule() {
  'use strict';

  function create(context = {}) {
    const doc = context.document;
    const win = context.window || globalThis;
    let host = null;
    let globe = null;
    let observer = null;
    let wearing = '';
    let wanted = '';
    let facing = null;
    let usable = null;

    /* Whether this device draws WebGL 2, asked once before the switch is
       offered: a button that opens nothing is worse than no button. */
    function supported() {
      if (usable !== null) return usable;
      let probe = null;
      try { probe = doc?.createElement?.('canvas')?.getContext?.('webgl2') || null; } catch (_error) { probe = null; }
      usable = Boolean(probe);
      probe?.getExtension?.('WEBGL_lose_context')?.loseContext?.();
      return usable;
    }

    function build() {
      if (host) return host;
      host = doc.createElement('div');
      host.id = 'import-review-globe';
      host.className = 'import-globe';
      host.innerHTML = `<canvas id="import-review-globe-canvas" tabindex="0" role="application"
          aria-label="Your map as a globe: drag or use the arrow keys to turn it, plus and minus to zoom, R to reset"
          data-tip="Drag to turn the globe." data-i18n-attrs="aria-label data-tip"></canvas>
        <button type="button" id="import-review-globe-reset" class="import-globe-reset"
          aria-label="Recentre planet globe" data-tip="Turn the globe back to face the middle of your map, north up."
          data-i18n-attrs="aria-label data-tip"><svg class="icon" aria-hidden="true"><use href="#i-target"/></svg></button>`;
      return host;
    }

    /* Show `picture`, the placed 2:1 world, in `slot`; `latitude` is the
       middle of the author's map, which the globe opens on. False when no
       globe can be drawn. */
    async function show(slot, picture, latitude = 0) {
      if (!slot || !picture || !supported()) return false;
      wanted = picture;
      slot.prepend(build());
      if (!context.Globe) {
        slot.setAttribute('aria-busy', 'true');
        try { await context.ensurePlanet?.(); } catch (_error) { return false; }
        finally { slot.removeAttribute('aria-busy'); }
        // A newer reading, or another page, took its place meanwhile.
        if (wanted !== picture || !host?.isConnected) return true;
      }
      if (!context.Globe) return false;
      const home = { lat: Number(latitude) || 0, lon: 0 };
      if (!globe) {
        facing = home;
        try {
          globe = new context.Globe('import-review-globe-canvas', 'import-review-globe', {
            ids: { status: null, hud: null, spin: null, background: null, mode: null,
              reset: 'import-review-globe-reset', postcard: null },
            // The wheel scrolls the page the globe stands in.
            wheel: false,
            disks: false,
            home: facing,
            // Back far enough for the glow round the planet to clear the frame.
            distance: 2.7,
          });
        } catch (_error) {
          globe = null;
        }
        if (!globe?.ready) {
          globe = null;
          usable = false;
          return false;
        }
        if (win.ResizeObserver) {
          observer = new win.ResizeObserver(() => globe?.onResize?.());
          observer.observe(host);
        }
      } else if (facing.lat !== home.lat) {
        // The map moved on the planet: face it again. Otherwise a new
        // reading keeps the pose the author turned the globe to.
        Object.assign(facing, home);
        globe.resetView();
      }
      globe.onResize();
      if (wearing !== picture) {
        wearing = picture;
        host.dataset.state = 'loading';
        await globe.updateTexture(picture);
        if (wearing === picture && host) host.dataset.state = 'ready';
      }
      return true;
    }

    function dispose() {
      observer?.disconnect?.();
      observer = null;
      globe?.dispose?.();
      globe = null;
      host?.remove?.();
      host = null;
      wearing = '';
      wanted = '';
    }

    return Object.freeze({ supported, show, dispose, get globe() { return globe; } });
  }

  return { create };
}));
