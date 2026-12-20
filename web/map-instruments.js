/* CartoVox tool tabs: the way back to a tool the next one hid.

   The map's tool panels share one edge and show one at a time. Open the
   Weather year with the Climate Lab up and the Lab is gone -- not closed,
   just hidden behind the rule that keeps the edge to one panel -- and there
   was nothing on screen to say it had been there or to bring it back.
   Testers described it as tool tabs they could not manage.

   So they are tabs. Every tool opened in this session gets a tab in a row
   at the top of whichever panel is showing: the current one marked, the
   others one click away, each with an × to take it off the row.
   The current panel keeps its own ×, reserved for actually closing a panel.
   With only one tool ever opened there is nothing to manage, and no row.
   Nothing here owns a panel: switching goes through the tool's own control,
   so the tool's state stays right, and the row only reads what is open. */
(function (root, factory) {
  'use strict';
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasMapInstruments = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  /* The panels that share the right edge of the map. `control` is the HUD
     button that opens the panel; the three without one open from a click on
     the map itself and are shown again directly. */
  const TOOLS = Object.freeze([
    { id: 'cell-inspector', label: 'Cell inspector' },
    { id: 'lore-feature-card', label: 'Place card' },
    { id: 'region-explorer', label: 'Area preview' },
    { id: 'deposits-panel', label: 'Deposits', control: 'btn-deposits' },
    { id: 'climate-lab-panel', label: 'Climate', control: 'btn-climate-lab' },
    { id: 'weather-year-panel', label: 'Weather', control: 'btn-weather-year' },
    { id: 'director-audit-panel', label: 'Tectonics', control: 'btn-director-audit' },
    { id: 'erosion-lab-panel', label: 'Erosion Lab', control: 'btn-erosion-lab' },
    { id: 'coast-lab-panel', label: 'Coast Lab', control: 'btn-coast-lab' },
    { id: 'slope-detail-panel', label: 'Slope detail', control: 'btn-slope-detail' },
    { id: 'cataclysm-lab-panel', label: 'Cataclysm Lab', control: 'btn-cataclysm-lab' },
    { id: 'home-fate-panel', label: 'Ruined home', control: 'btn-ruin-home' },
    { id: 'planet-advisor-panel', label: 'Advisor', control: 'btn-planet-advisor' },
    { id: 'nations-panel', label: 'Nations', control: 'btn-nations' },
    { id: 'regions-panel', label: 'Regions', control: 'btn-regions' },
    { id: 'world-facts-panel', label: 'World facts', control: 'btn-world-facts' },
  ]);

  function isOpen(doc, tool) {
    const panel = doc.getElementById(tool.id);
    return Boolean(panel) && !panel.hidden && !panel.classList.contains('hidden');
  }

  // Interface text in the reader's language (web/interface-language.js).
  const uiText = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  function createApi(doc, win) {
    let row = null;
    let observer = null;
    let frame = 0;
    let active = false;
    /* Ids in the order they were first opened this session, so a tab keeps
       its place as the author moves between tools. */
    let opened = [];
    let current = null;
    let lastVisible = [];
    let renderKey = null;

    function toolFor(id) {
      return TOOLS.find(tool => tool.id === id) || null;
    }

    function removeRecent(toolId, restoreFocus = false) {
      const tool = toolFor(toolId);
      if (tool && isOpen(doc, tool)) {
        const panel = doc.getElementById(toolId);
        panel.querySelector('[data-panel-close], button[aria-label^="Close"], button[id^="btn-close"]')?.click();
        if (isOpen(doc, tool)) panel.classList.add('hidden');
      }
      opened = opened.filter(id => id !== toolId);
      render();
      if (restoreFocus) {
        const activeTab = row?.isConnected
          ? row.querySelector('.map-tool-tab[aria-current="true"] .map-tool-tab-name')
          : null;
        const panel = current ? doc.getElementById(current) : null;
        const panelClose = panel?.querySelector('button[aria-label^="Close"], button[id^="btn-close"]');
        (activeTab || panelClose)?.focus();
      }
    }

    function show(tool) {
      current = tool.id;
      const control = tool.control ? doc.getElementById(tool.control) : null;
      if (control) {
        if (!isOpen(doc, tool)) control.click();
        render();
        return;
      }
      const panel = doc.getElementById(tool.id);
      if (!panel) return;
      /* Claiming the edge hides the others through the same manager the
         tools use, then the panel comes back with whatever it last showed. */
      doc.dispatchEvent(new win.CustomEvent('atlas:claim-world-panel', {
        detail: { panelId: tool.id }, cancelable: true,
      }));
      panel.classList.remove('hidden');
      render();
    }

    function ensureRow() {
      if (row) return row;
      row = doc.createElement('div');
      row.className = 'map-tool-tabs';
      row.setAttribute('role', 'tablist');
      row.setAttribute('aria-label', uiText('Tools opened on this map'));
      row.addEventListener('click', onClick);
      row.addEventListener('keydown', onKey);
      return row;
    }

    function render() {
      const visible = TOOLS.filter(tool => isOpen(doc, tool)).map(tool => tool.id);
      visible.forEach(id => { if (!opened.includes(id)) opened.push(id); });
      const newlyVisible = visible.filter(id => !lastVisible.includes(id));
      current = newlyVisible.at(-1) || (visible.includes(current) ? current : visible.at(-1) || null);
      lastVisible = visible;
      TOOLS.forEach(tool => {
        const panel = doc.getElementById(tool.id), wanted = opened.length >= 2;
        if (panel && panel.classList.contains('has-tool-tabs') !== wanted) panel.classList.toggle('has-tool-tabs', wanted);
      });
      const panel = current ? doc.getElementById(current) : null;
      if (!panel || opened.length < 2) {
        row?.remove();
        return;
      }
      const node = ensureRow();
      // The language is part of the key, so a switch says the tabs again.
      const language = globalThis.__atlasInterfaceLanguage?.language?.() || 'en';
      const nextKey = `${opened.join(',')}/${current}/${language}`;
      if (nextKey !== renderKey) {
        renderKey = nextKey;
        node.replaceChildren();
        opened.forEach(id => {
          const tool = toolFor(id);
          if (!tool) return;
          const tab = doc.createElement('span');
          tab.className = 'map-tool-tab';
          tab.dataset.tool = id;
          const isCurrent = id === current;
          if (isCurrent) tab.setAttribute('aria-current', 'true');
          const name = doc.createElement('button');
          name.type = 'button';
          name.className = 'map-tool-tab-name';
          name.setAttribute('role', 'tab');
          name.setAttribute('aria-selected', String(isCurrent));
          name.tabIndex = isCurrent ? 0 : -1;
          name.textContent = uiText(tool.label);
          if (!isCurrent) {
            name.setAttribute('aria-keyshortcuts', 'Delete Backspace');
            name.setAttribute('data-tip', uiText('Back to {tool}. Delete removes it from recent tools.', { tool: uiText(tool.label) }));
          }
          tab.appendChild(name);
          if (!isCurrent) {
            const forget = doc.createElement('button');
            forget.type = 'button';
            forget.className = 'map-tool-tab-forget';
            forget.tabIndex = 0;
            forget.textContent = '×';
            forget.setAttribute('aria-label', uiText('Close {name} tab', { name: uiText(tool.label) }));
            forget.setAttribute('data-tip', uiText('Close {name} tab. Reopen it from Tools.', { name: uiText(tool.label) }));
            tab.appendChild(forget);
          }
          node.appendChild(tab);
        });
      }
      if (node.parentElement !== panel || panel.firstElementChild !== node) {
        panel.prepend(node);
      }
    }

    function onClick(event) {
      event.stopPropagation();
      const tab = event.target.closest('.map-tool-tab');
      const tool = tab && toolFor(tab.dataset.tool);
      if (!tool) return;
      if (event.target.closest('.map-tool-tab-forget')) {
        removeRecent(tool.id, true);
        return;
      }
      if (tool.id !== current) {
        show(tool);
        row?.querySelector('.map-tool-tab[aria-current="true"] .map-tool-tab-name')?.focus();
      }
    }

    /* Left and right move along the row; Enter or Space opens, as a tab
       does. The row is one stop in the tab order: only the current tab is
       focusable, and the arrows are how the rest are reached. */
    function onKey(event) {
      const removable = event.target.closest('.map-tool-tab:not([aria-current="true"])');
      if (removable && ['Delete', 'Backspace'].includes(event.key)) {
        event.preventDefault();
        const tool = toolFor(removable.dataset.tool);
        if (tool) removeRecent(tool.id, true);
        return;
      }
      if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
      const names = Array.from(row.querySelectorAll('.map-tool-tab-name'));
      const index = names.indexOf(doc.activeElement);
      if (index < 0) return;
      event.preventDefault();
      let next = index;
      if (event.key === 'ArrowLeft') next = (index + names.length - 1) % names.length;
      if (event.key === 'ArrowRight') next = (index + 1) % names.length;
      if (event.key === 'Home') next = 0;
      if (event.key === 'End') next = names.length - 1;
      names.forEach((name, at) => { name.tabIndex = at === next ? 0 : -1; });
      names[next].focus();
    }

    function scheduleRender() {
      if (frame) return;
      frame = win.requestAnimationFrame(() => { frame = 0; render(); });
    }

    function init() {
      if (active) return;
      const scope = doc.getElementById('map-viewport');
      if (!scope) return;
      active = true;
      if (typeof win.MutationObserver === 'function') {
        observer = new win.MutationObserver(scheduleRender);
        observer.observe(scope, {
          subtree: true, attributes: true, attributeFilter: ['class', 'hidden'],
        });
      }
      win.addEventListener?.('atlas:interface-language-changed', scheduleRender);
      render();
    }

    function dispose() {
      if (!active) return;
      active = false;
      observer?.disconnect();
      observer = null;
      win.removeEventListener?.('atlas:interface-language-changed', scheduleRender);
      win.cancelAnimationFrame?.(frame);
      frame = 0;
      row?.remove();
      row = null;
      TOOLS.forEach(tool => doc.getElementById(tool.id)?.classList.remove('has-tool-tabs'));
      opened = [];
      current = null;
      lastVisible = [];
      renderKey = null;
    }

    return Object.freeze({
      init, dispose, render,
      opened: () => opened.slice(),
      current: () => current,
      forget: id => removeRecent(id),
    });
  }

  const api = { TOOLS, isOpen, create: createApi };
  if (typeof document !== 'undefined' && typeof window !== 'undefined') {
    const instance = createApi(document, window);
    api.instance = instance;
    const bindRuin = () => {
      document.getElementById('btn-ruin-home')?.addEventListener('click', () => {
        import('./home-fate.js').then((mod) => {
          // state is the app's classic-script binding; a module cannot see it.
          mod.useWorld(() => (typeof state !== 'undefined' ? state : globalThis.state)?.activeWorldId || ''); // eslint-disable-line no-undef
          return mod.toggle();
        });
      });
    };
    if (document.readyState === 'loading') {
      document.addEventListener('DOMContentLoaded', () => { instance.init(); bindRuin(); }, { once: true });
    } else {
      instance.init();
      bindRuin();
    }
  }
  return Object.freeze(api);
}));
