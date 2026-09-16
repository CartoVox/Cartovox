/* CartoVox open instruments: the strip that lists what is open on the map.

   Every tool in the map's Tools menu opens something -- a panel on the right
   edge, the landmarks panel on the left, the measure panel below, the time
   strip, the minimap, a split view, an HD region -- and each closes in its
   own way: a × in its corner, its menu button pressed again, the strip's own
   close. Testers opened a tool, then another, and could neither see what was
   still open nor find the way to shut it. This strip is that list: one stamp
   per open instrument, its own × on each, and "Close all" when there are
   several. Nothing here owns a panel; every close goes through the control
   that already closes it, so the tool's own state stays right. */
(function (root, factory) {
  'use strict';
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasMapInstruments = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  /* id → how to tell it is open, what to call it, and how to close it. */
  const INSTRUMENTS = Object.freeze([
    { id: 'cell-inspector', label: 'Cell inspector', close: 'btn-close-cell-inspector' },
    { id: 'lore-feature-card', label: 'Place card', close: 'btn-close-lore-feature' },
    { id: 'region-explorer', label: 'Regional lens', close: 'btn-close-region' },
    { id: 'climate-lab-panel', label: 'Climate Lab', close: 'btn-close-climate-lab' },
    { id: 'weather-year-panel', label: 'Weather', close: 'btn-close-weather-year' },
    { id: 'director-audit-panel', label: 'Tectonics', close: 'btn-close-director-audit' },
    { id: 'erosion-lab-panel', label: 'Erosion Lab', close: 'btn-close-erosion-lab' },
    { id: 'planet-advisor-panel', label: 'Advisor', close: 'btn-close-planet-advisor' },
    { id: 'lore-overlay-panel', label: 'Landmarks', close: 'btn-close-lore-overlay' },
    { id: 'map-measure-panel', label: 'Measure', toggle: 'btn-map-measure' },
    { id: 'editor-toolbar', label: 'Sculptor', toggle: 'btn-open-sculptor' },
    { id: 'render-studio', label: 'Render Studio', toggle: 'btn-open-render' },
    { id: 'generated-map-library', label: 'Map library', toggle: 'btn-toggle-map-library', collapsedClass: 'is-panel-collapsed' },
    { pressed: 'btn-map-timeline', label: 'Time strip' },
    { pressed: 'btn-map-minimap', label: 'Minimap' },
    { pressed: 'btn-map-split', label: 'Split view' },
    { pressed: 'btn-map-hd', label: 'HD region' },
  ]);

  function isOpen(doc, spec) {
    if (spec.pressed) {
      return doc.getElementById(spec.pressed)?.getAttribute('aria-pressed') === 'true';
    }
    const panel = doc.getElementById(spec.id);
    if (!panel) return false;
    if (spec.collapsedClass) return !panel.classList.contains(spec.collapsedClass);
    if (panel.tagName === 'DETAILS') return Boolean(panel.open);
    return !panel.hidden && !panel.classList.contains('hidden');
  }

  function closeInstrument(doc, spec) {
    const button = doc.getElementById(spec.close || spec.toggle || spec.pressed);
    if (!button) return false;
    if ((spec.toggle || spec.pressed) && !isOpen(doc, spec)) return false;
    button.click();
    return true;
  }

  function createApi(doc, win) {
    let strip = null;
    let observer = null;
    let frame = 0;
    let active = false;
    let lastOpen = '';

    /* The strip floats at the top of the map, not in the dock: the panels
       it lists open over the dock's corner, so a list kept there would be
       covered by the very thing it is there to close. */
    function host() {
      return doc.getElementById('map-viewport');
    }

    function ensureStrip() {
      if (strip && strip.isConnected) return strip;
      const viewport = host();
      if (!viewport) return null;
      strip = doc.createElement('div');
      strip.className = 'map-open-instruments';
      strip.setAttribute('role', 'toolbar');
      strip.setAttribute('aria-label', 'Open instruments');
      strip.hidden = true;
      viewport.appendChild(strip);
      strip.addEventListener('click', onClick);
      return strip;
    }

    function openSpecs() {
      return INSTRUMENTS.filter(spec => isOpen(doc, spec));
    }

    function render() {
      const node = ensureStrip();
      if (!node) return;
      const open = openSpecs();
      const key = open.map(spec => spec.id || spec.pressed).join('|');
      if (key === lastOpen && !node.hidden === Boolean(open.length)) return;
      lastOpen = key;
      node.replaceChildren();
      node.hidden = !open.length;
      if (!open.length) return;
      const caption = doc.createElement('span');
      caption.className = 'map-open-instruments-caption';
      caption.textContent = open.length === 1 ? 'Open' : `Open · ${open.length}`;
      node.appendChild(caption);
      open.forEach(spec => {
        const chip = doc.createElement('span');
        chip.className = 'map-instrument-chip';
        chip.dataset.instrument = spec.id || spec.pressed;
        const name = doc.createElement('button');
        name.type = 'button';
        name.className = 'map-instrument-name';
        name.textContent = spec.label;
        name.setAttribute('data-tip', `${spec.label} is open. Click to bring it into view.`);
        const close = doc.createElement('button');
        close.type = 'button';
        close.className = 'map-instrument-close';
        close.textContent = '×';
        close.setAttribute('aria-label', `Close ${spec.label}`);
        close.setAttribute('data-tip', `Close ${spec.label}`);
        chip.append(name, close);
        node.appendChild(chip);
      });
      if (open.length > 1) {
        const all = doc.createElement('button');
        all.type = 'button';
        all.className = 'map-instrument-close-all';
        all.textContent = 'Close all';
        all.setAttribute('data-tip', 'Close every open instrument and leave the map alone on its sheet');
        node.appendChild(all);
      }
    }

    function specFor(chip) {
      const key = chip?.dataset.instrument;
      return INSTRUMENTS.find(spec => (spec.id || spec.pressed) === key) || null;
    }

    function reveal(spec) {
      const target = doc.getElementById(spec.id) || doc.querySelector('.map-timeline');
      if (!target) return;
      target.scrollIntoView?.({ block: 'nearest', inline: 'nearest' });
      const focusable = target.querySelector?.('button, [href], input, select, textarea, [tabindex]');
      focusable?.focus?.({ preventScroll: true });
    }

    function onClick(event) {
      const chip = event.target.closest('.map-instrument-chip');
      if (event.target.closest('.map-instrument-close-all')) {
        openSpecs().forEach(spec => closeInstrument(doc, spec));
        scheduleRender();
        return;
      }
      const spec = specFor(chip);
      if (!spec) return;
      if (event.target.closest('.map-instrument-close')) closeInstrument(doc, spec);
      else if (spec.pressed) reveal({ id: '' });
      else reveal(spec);
      scheduleRender();
    }

    function scheduleRender() {
      if (frame) return;
      frame = win.requestAnimationFrame(() => { frame = 0; render(); });
    }

    function init() {
      if (active) return;
      const scope = doc.getElementById('tab-studio');
      if (!scope) return;
      active = true;
      if (typeof win.MutationObserver === 'function') {
        observer = new win.MutationObserver(scheduleRender);
        observer.observe(scope, {
          subtree: true, childList: true, attributes: true,
          attributeFilter: ['class', 'hidden', 'open', 'aria-pressed'],
        });
      }
      render();
    }

    function dispose() {
      if (!active) return;
      active = false;
      observer?.disconnect();
      observer = null;
      win.cancelAnimationFrame?.(frame);
      frame = 0;
      strip?.remove();
      strip = null;
      lastOpen = '';
    }

    return Object.freeze({ init, dispose, render, open: openSpecs, closeAll: () => openSpecs().forEach(spec => closeInstrument(doc, spec)) });
  }

  const api = { INSTRUMENTS, isOpen, closeInstrument, create: createApi };
  if (typeof document !== 'undefined' && typeof window !== 'undefined') {
    const instance = createApi(document, window);
    api.instance = instance;
    if (document.readyState === 'loading') {
      document.addEventListener('DOMContentLoaded', () => instance.init(), { once: true });
    } else {
      instance.init();
    }
  }
  return Object.freeze(api);
}));
