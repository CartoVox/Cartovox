/* What to put first: the workspace focus.

   CartoVox serves a novelist, a game master, a map-maker and a planet
   builder from one world, and each of them meets every other's tools on
   the way to their own. A focus is the answer to "what are you here to
   do": it puts that work's tools first and tucks the rest one click away.

   It is the second of two orthogonal preferences, and it is the gentler:

   * Tools shown (surface-depth.js) decides what is shown at all. A focus
     never hides what Tools shown shows and never shows what it holds back;
     it only orders. A tucked tool is behind an "Other tools" entry in the
     same place, and every search still finds it.
   * Nothing is disabled, nothing about a world changes, and `everything`
     (the default) is CartoVox exactly as it was.

   The lists below are the whole policy, as data, so a new tool, export,
   section or guide joins a focus by adding its id here. Each place that
   orders by focus reads them through `lead` and `order`. */
(function attachAtlasWorkspaceFocus(root, factory) {
  'use strict';
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasWorkspaceFocus = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function workspaceFocusModule() {
    'use strict';

    const FOCI = Object.freeze(['everything', 'novelist', 'gm', 'cartographer', 'worldbuilder']);
    const DEFAULT_FOCUS = 'everything';
    const CHANGE_EVENT = 'atlas:workspace-focus-changed';

    /* Per focus, in the order each place shows them:
       label    the focus's name; heading the World Tools section it leads;
       tools    World map Tools (world-workspace.js TOOL_GROUPS ids);
       exports  Export formats (the export menu's data-export-format ids;
                the menu's cards follow their first listed format);
       rail     workspace sections (tab ids), led within each workspace;
                a Write or World lead is also where that workspace opens;
       codex    Compendium sections (data-view), pinned above the groups;
       guides   Make guides (make-guides.js GUIDES ids); the first opens;
       maps     map views the command palette lifts. */
    const PLANS = Object.freeze({
      novelist: Object.freeze({
        label: 'Novelist', heading: 'For writing',
        tools: ['btn-lore-overlay', 'btn-name-forge', 'btn-nations', 'btn-map-measure',
          'btn-world-facts', 'btn-saved-child-maps', 'btn-weather-year'],
        exports: ['btn-dl-world-bible', 'btn-dl-world-website', 'btn-dl-atlas-pdf',
          'btn-dl-large-map', 'btn-dl-project-backup'],
        rail: ['manuscript', 'dossier', 'chronicle', 'studio', 'atlas', 'travel'],
        codex: ['lore', 'story_hooks', 'gazetteer', 'cultures', 'timeline', 'companion',
          'impact', 'lexicon'],
        guides: ['chapter'],
        maps: ['relief', 'natural_colour', 'realms', 'landmarks_routes', 'biomes'],
      }),
      gm: Object.freeze({
        label: 'Game master', heading: 'For running games',
        tools: ['btn-add-hotspot', 'btn-lore-overlay', 'btn-map-measure', 'btn-saved-child-maps',
          'btn-region-lens', 'btn-nations', 'btn-weather-year'],
        exports: ['btn-dl-hexcrawl', 'btn-dl-foundry-module', 'btn-dl-owlbear-pack',
          'btn-dl-roll20-pack', 'btn-dl-fgu-module', 'btn-dl-player-web-map', 'btn-dl-gm-screen',
          'btn-dl-large-map'],
        rail: ['studio', 'campaign', 'scenes', 'travel', 'dossier'],
        codex: ['story_hooks', 'gazetteer', 'places_of_power', 'realms', 'lands', 'timeline',
          'religions'],
        guides: ['region'],
        maps: ['realms', 'landmarks_routes', 'relief', 'civilization'],
      }),
      cartographer: Object.freeze({
        label: 'Cartographer', heading: 'For map-making',
        tools: ['btn-open-render', 'world-sketch-toggle', 'btn-atlas-rectangle', 'btn-continents',
          'btn-vector-editor', 'btn-map-measure', 'btn-turn-world', 'btn-day-night'],
        exports: ['btn-dl-large-map', 'btn-dl-atlas-pdf', 'btn-dl-svg', 'btn-dl-vector-map',
          'btn-dl-engine-pack', 'btn-dl-gpkg', 'btn-dl-planet-turntable'],
        rail: ['studio', 'atlas', 'scenes'],
        codex: ['gazetteer', 'lands', 'realms', 'charts', 'renames'],
        guides: ['artwork'],
        maps: ['relief', 'natural_colour', 'biomes', 'drainage', 'realms'],
      }),
      worldbuilder: Object.freeze({
        label: 'Worldbuilder', heading: 'For worldbuilding',
        tools: ['btn-climate-explain', 'btn-world-facts', 'btn-regions', 'btn-nations',
          'btn-political-hierarchy', 'btn-trade-flows', 'btn-climate-adjust', 'btn-deposits',
          'btn-planet-advisor'],
        exports: ['btn-dl-world-bible', 'btn-dl-world-website', 'btn-dl-gpkg', 'btn-dl-engine-pack',
          'btn-dl-project-backup'],
        rail: ['studio', 'atlas', 'dossier', 'chronicle'],
        codex: ['overview', 'realms', 'cultures', 'timeline', 'religions', 'trade', 'relations',
          'lexicon', 'charts'],
        guides: [],
        maps: ['tectonics', 'temperature', 'precipitation', 'koppen', 'biomes', 'civilization',
          'realms'],
      }),
    });
    // The workspaces whose landing a focus may choose: Create always opens
    // its Brief, and the Library is the Library.
    const LANDING_WORKSPACES = Object.freeze(['world', 'write']);

    function normalize(value) {
      return FOCI.includes(String(value)) ? String(value) : DEFAULT_FOCUS;
    }

    function plan(focus) {
      return PLANS[normalize(focus)] || null;
    }

    function label(focus) {
      return plan(focus)?.label || 'Everything';
    }

    /** What a focus puts first in one place, in its order. */
    function lead(focus, kind) {
      const list = plan(focus)?.[kind];
      return Array.isArray(list) ? list.slice() : [];
    }

    /** `ids` with the focus's lead first, in the focus's order; the rest
        keep their own order after them. Nothing is dropped or added. */
    function order(ids, focus, kind) {
      const rows = Array.from(ids || [], String);
      const first = lead(focus, kind);
      const rank = id => {
        const at = first.indexOf(id);
        return at < 0 ? first.length : at;
      };
      return rows.map((id, index) => ({ id, index }))
        .sort((a, b) => rank(a.id) - rank(b.id) || a.index - b.index)
        .map(row => row.id);
    }

    /** Where a workspace opens under a focus: its first lead section that
        `exists`, or '' to keep the workspace's own. */
    function landing(focus, workspace, exists = () => true) {
      if (!LANDING_WORKSPACES.includes(String(workspace))) return '';
      const tabs = typeof exists === 'function' ? exists : () => true;
      return lead(focus, 'rail').find(tab => tabs(tab, workspace)) || '';
    }

    /** Whether a command palette entry is one of the focus's: a section, a
        map tool, an export, a Compendium section or a map view it leads. */
    function favours(focus, commandId) {
      const chosen = plan(focus);
      if (!chosen) return false;
      const id = String(commandId || '');
      const [kind, ...rest] = id.split(':');
      const name = rest.join(':');
      if (kind === 'go') return chosen.rail.includes(name);
      if (kind === 'tool' || kind === 'menu') return chosen.tools.includes(name);
      if (kind === 'export') return chosen.exports.includes(name);
      if (kind === 'view') return chosen.maps.includes(name);
      if (kind === 'compendium') return chosen.codex.includes(name.replace(/^view:/, ''));
      return false;
    }

    /* --- the page ---------------------------------------------------------- */
    function create(context = {}) {
      const doc = context.document || {};
      const win = context.window || {};
      const preferences = () => (typeof context.preferences === 'function'
        ? context.preferences() : context.preferences) || null;
      const listeners = [];
      let focus = DEFAULT_FOCUS;
      let painted = null;

      function listen(target, type, handler) {
        if (!target?.addEventListener) return;
        target.addEventListener(type, handler);
        listeners.push({ target, type, handler });
      }

      /* The section tabs of each workspace, led by the focus's. They sit in
         one strip, each workspace's run together, so a run is put back in
         its own place; the strip's first order is kept to return to. */
      function arrangeTabs() {
        const strip = doc.querySelector?.('.context-nav-row .nav-tabs');
        if (!strip) return;
        const tabs = [...strip.querySelectorAll(':scope > .tab-btn[data-tab]')];
        tabs.forEach((tab, index) => {
          if (!tab.dataset.focusBase) tab.dataset.focusBase = String(index);
        });
        const runs = new Map();
        for (const tab of tabs) {
          const run = runs.get(tab.dataset.workspace) || [];
          run.push(tab);
          runs.set(tab.dataset.workspace, run);
        }
        const leads = lead(focus, 'rail');
        for (const run of runs.values()) {
          const base = run.slice().sort((a, b) => a.dataset.focusBase - b.dataset.focusBase);
          const ids = order(base.map(tab => tab.dataset.tab), focus, 'rail');
          const sorted = ids.map(id => base.find(tab => tab.dataset.tab === id));
          // The runs are contiguous: this one goes back after whatever
          // stands before its first tab.
          let cursor = run[0].previousElementSibling;
          for (const tab of sorted) {
            const next = cursor ? cursor.nextElementSibling : strip.firstElementChild;
            if (next !== tab) strip.insertBefore(tab, next);
            cursor = tab;
          }
          for (const tab of run) {
            if (leads.includes(tab.dataset.tab)) tab.dataset.focusLead = 'true';
            else delete tab.dataset.focusLead;
          }
        }
      }

      /* The export menu's cards, led by the card holding the focus's first
         format. "All formats" stays last: it is the menu's own "more". */
      function arrangeExports() {
        const host = doc.querySelector?.('#export-dropdown-menu .export-intents');
        if (!host) return;
        const cards = [...host.querySelectorAll(':scope > details.export-intent')];
        cards.forEach((card, index) => {
          if (!card.dataset.focusBase) card.dataset.focusBase = String(index);
        });
        const formats = lead(focus, 'exports');
        const rank = card => {
          const found = [...card.querySelectorAll('[data-export-format]')]
            .map(item => formats.indexOf(item.getAttribute('data-export-format')))
            .filter(at => at >= 0);
          return found.length ? Math.min(...found) : formats.length;
        };
        const sorted = cards.slice().sort((a, b) => rank(a) - rank(b)
          || a.dataset.focusBase - b.dataset.focusBase);
        sorted.forEach((card, index) => {
          if (host.children[index] !== card) host.insertBefore(card, host.children[index] || null);
          if (rank(card) < formats.length) card.dataset.focusLead = 'true';
          else delete card.dataset.focusLead;
        });
      }

      function paint() {
        const app = doc.getElementById?.('app') || doc.body;
        if (app?.dataset) {
          if (focus === DEFAULT_FOCUS) delete app.dataset.focus;
          else app.dataset.focus = focus;
        }
        // Everything was never arranged: leave the page as it was drawn.
        if (focus !== DEFAULT_FOCUS || painted) {
          arrangeTabs();
          arrangeExports();
        }
        const changed = painted !== null && painted !== focus;
        painted = focus;
        if (changed && typeof win.dispatchEvent === 'function' && typeof win.CustomEvent === 'function') {
          win.dispatchEvent(new win.CustomEvent(CHANGE_EVENT, { detail: { focus } }));
        }
      }

      function set(next, { persist = true } = {}) {
        const value = normalize(next);
        const changed = value !== focus;
        focus = value;
        const store = preferences();
        if (changed && persist && store?.set) {
          try { store.set({ workspace: { focus } }); }
          catch (_error) { /* a focus that fails to persist still applies */ }
        }
        paint();
        return focus;
      }

      // Read the stored focus without writing it back (surface-depth.js
      // explains why the store may only exist after DOMContentLoaded).
      function adopt() {
        const held = preferences()?.get?.()?.workspace?.focus;
        set(held === undefined ? focus : held, { persist: false });
      }

      function init() {
        adopt();
        if (doc.readyState !== 'complete') {
          listen(doc, 'DOMContentLoaded', adopt);
          listen(win, 'load', adopt);
        }
        listen(win, 'atlas:preferences-changed', event => {
          const next = event?.detail?.preferences?.workspace?.focus;
          if (next !== undefined) set(next, { persist: false });
        });
        return controller;
      }

      function dispose() {
        for (const entry of listeners.splice(0)) {
          entry.target.removeEventListener?.(entry.type, entry.handler);
        }
      }

      const controller = Object.freeze({
        init, dispose, set, paint, current: () => focus,
        lead: kind => lead(focus, kind),
        order: (ids, kind) => order(ids, focus, kind),
        favours: id => favours(focus, id),
        landing: (workspace, exists) => landing(focus, workspace, exists),
        label: () => label(focus),
        heading: () => plan(focus)?.heading || '',
      });
      return controller;
    }

    /** The focus in force on this page, wherever it is asked from. */
    function current() {
      return api.instance?.current?.() || DEFAULT_FOCUS;
    }

    const api = {
      create, normalize, plan, label, lead, order, landing, favours, current,
      FOCI, DEFAULT_FOCUS, PLANS, CHANGE_EVENT, LANDING_WORKSPACES, instance: null,
    };
    if (typeof document !== 'undefined' && typeof window !== 'undefined') {
      api.instance = create({ document, window, preferences: () => window.atlasAppSettings }).init();
    }
    return api;
  }));
