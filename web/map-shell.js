/* One map shell (docs/design/one-map-shell.md): the World map's chrome --
   zoom, Map aids, Sculpt terrain, Export, Find places, Map layers -- acts
   on the map that is showing.

   The World map is the default engine: with no other engine attached, a
   click reaches the World map's own handlers. A continent, region or disc
   map (continent-maps.js) attaches an engine while it is open; a click on
   a routed control calls the engine's verb and goes no further. An engine
   is an object of optional verbs:

     isOpen()         whether its map is showing;
     zoomIn(), zoomOut(), fit();
     grid(), measure(), sculpt(), exports(), compare(), minimap(),
     rivers(), find(), render()   each the control of the same name;
     offers(layerId)  whether Map layers lists a catalogue layer.

   A verb the engine does not have leaves the click to the World map. The
   shell's toggles say the open map's state through press(id, on); the
   World map's states come back when the engine lets go (release), and
   worldClick(id) passes one click on to the World map's own handler. */
(function attachAtlasMapShell(root, factory) {
  'use strict';
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasMapShell = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function mapShellModule() {
  'use strict';

  /* Each shell control and the verb it calls on the open map. */
  const ROUTES = Object.freeze([
    ['#btn-zoom-in', 'zoomIn'],
    ['#btn-zoom-out', 'zoomOut'],
    ['#btn-zoom-reset', 'fit'],
    ['#btn-map-grid', 'grid'],
    ['#btn-map-measure', 'measure'],
    ['[data-world-edit-map]', 'sculpt'],
    ['#btn-export-dropdown', 'exports'],
    ['#btn-map-split', 'compare'],
    ['#btn-map-minimap', 'minimap'],
    ['#btn-map-rivers', 'rivers'],
    ['#btn-place-finder', 'find'],
    ['#btn-open-render', 'render'],
  ]);

  function create(doc, win) {
    let engine = null;
    // A click passed on to the World map's own handler (worldClick).
    let passing = false;
    // The World map's own states of the toggles an engine pressed.
    const kept = new Map();

    function active() {
      return engine && engine.isOpen?.() ? engine : null;
    }

    /* The route a click takes, or null for the World map's own. */
    function routeFor(target) {
      for (const [selector, verb] of ROUTES) {
        const control = target?.closest?.(selector);
        if (control) return { control, verb };
      }
      return null;
    }

    function onClick(event) {
      const shown = active();
      if (!shown || passing) return;
      const route = routeFor(event.target);
      if (!route || typeof shown[route.verb] !== 'function') return;
      event.preventDefault();
      event.stopImmediatePropagation();
      // A tool chosen from the dock's Tools menu closes the menu, as it does
      // on the World map; the dock never hears this click, so on a closer
      // map Render Studio and Measure opened under a menu left standing.
      const menu = route.control.closest?.('.map-dock-tool-list')?.closest?.('details[open]');
      if (menu) menu.open = false;
      shown[route.verb](route.control);
    }

    /* A routed control's World map handler, asked for while a closer map
       is open (its Find places' way into the place finder). */
    function worldClick(id) {
      passing = true;
      try { doc.getElementById(id)?.click(); } finally { passing = false; }
    }

    function attach(next) {
      engine = next || null;
    }

    function detach(owner) {
      if (!owner || engine === owner) engine = null;
      release();
    }

    /* A toggle says the open map's state; the World map's own is kept to
       come back with release(). */
    function press(id, on) {
      const control = doc.getElementById(id);
      if (!control) return;
      if (!kept.has(id)) kept.set(id, control.getAttribute('aria-pressed'));
      control.setAttribute('aria-pressed', String(Boolean(on)));
    }

    function release() {
      for (const [id, value] of kept) {
        const control = doc.getElementById(id);
        if (!control) continue;
        if (value === null) control.removeAttribute('aria-pressed');
        else control.setAttribute('aria-pressed', value);
      }
      kept.clear();
    }

    /* Whether Map layers lists a catalogue layer: every layer on the World
       map, the open map's own on a closer map. */
    function offers(layerId) {
      const shown = active();
      return !shown || typeof shown.offers !== 'function' || Boolean(shown.offers(layerId));
    }

    // Taken before the World map's own handlers, which listen on the
    // controls themselves.
    doc.addEventListener('click', onClick, true);

    return Object.freeze({ attach, detach, active, press, release, offers, routeFor, worldClick });
  }

  const api = { create, ROUTES };
  if (typeof document !== 'undefined' && typeof window !== 'undefined') {
    api.instance = create(document, window);
  }
  return Object.freeze(api);
}));
