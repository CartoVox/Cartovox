/* The workspace focus (owner idea #15): a preference beside Tools shown
   (surface-depth.js) that only orders. It leads each place with one kind
   of work and tucks the rest one click away; it never hides, disables or
   changes a world, and `everything` (the default) is CartoVox as it was.
   PLANS is the whole policy as data, by id: tools (world-workspace.js),
   exports (data-export-format), rail (tabs; the first World or Write one
   is where it opens), codex (Compendium views), guides (Make) and maps. */
(function attachAtlasWorkspaceFocus(root, factory) {
  'use strict';
  const settings = typeof module === 'object' && module.exports ? require('./app-settings.js') : root.AtlasAppSettings;
  const api = factory(settings);
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasWorkspaceFocus = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function workspaceFocusModule(settings) {
    'use strict';

    const FOCI = settings.FOCI;
    const choices = [...FOCI, ...Object.keys(settings.WORKSPACE_FOCUS_PAIRS)];
    const DEFAULT_FOCUS = 'everything';
    const CHANGE_EVENT = 'atlas:workspace-focus-changed';
    const PLANS = Object.freeze({
      novelist: {
        heading: 'For writing',
        tools: ['btn-lore-overlay', 'btn-name-forge', 'btn-nations', 'btn-map-measure',
          'btn-world-facts', 'btn-saved-child-maps', 'btn-weather-year', 'btn-region-lens'],
        exports: ['btn-dl-world-bible', 'btn-dl-world-website', 'btn-dl-atlas-pdf',
          'btn-dl-large-map', 'btn-dl-project-backup'],
        rail: ['manuscript', 'dossier', 'chronicle', 'studio', 'atlas', 'travel'],
        codex: ['lore', 'story_hooks', 'gazetteer', 'cultures', 'timeline', 'companion',
          'impact', 'lexicon'],
        guides: ['chapter'],
        panels: ['characters', 'lore', 'snapshots'],
        maps: ['relief', 'natural_colour', 'realms', 'landmarks_routes', 'biomes'],
      },
      gm: {
        heading: 'For running games',
        tools: ['btn-add-hotspot', 'btn-lore-overlay', 'btn-map-measure', 'btn-saved-child-maps',
          'btn-region-lens', 'btn-nations', 'btn-weather-year', 'btn-trade-flows'],
        exports: ['btn-dl-hexcrawl', 'btn-dl-props', 'btn-dl-foundry-module', 'btn-dl-owlbear-pack',
          'btn-dl-roll20-pack', 'btn-dl-fgu-module', 'btn-dl-player-web-map', 'btn-dl-gm-screen',
          'btn-dl-large-map'],
        rail: ['studio', 'campaign', 'scenes', 'travel', 'dossier'],
        codex: ['story_hooks', 'gazetteer', 'places_of_power', 'lands', 'timeline',
          'religions'],
        guides: ['region'],
        panels: ['table', 'campaign-roll-tables', 'secrets', 'campaign-bestiary', 'characters', 'snapshots'],
        maps: ['realms', 'landmarks_routes', 'relief', 'civilization'],
      },
      cartographer: {
        heading: 'For map-making',
        tools: ['btn-open-render', 'world-sketch-toggle', 'btn-atlas-rectangle', 'btn-continents',
          'btn-vector-editor', 'btn-map-measure', 'btn-turn-world', 'btn-day-night'],
        exports: ['btn-dl-large-map', 'btn-dl-atlas-pdf', 'btn-dl-svg', 'btn-dl-vector-map',
          'btn-dl-style-pack', 'btn-dl-xyz-tiles', 'btn-dl-engine-pack', 'btn-dl-gpkg', 'btn-dl-planet-turntable'],
        rail: ['studio', 'atlas', 'scenes'],
        codex: ['gazetteer', 'lands', 'world', 'renames'],
        guides: ['artwork'],
        panels: ['maps', 'secrets', 'templates'],
        maps: ['relief', 'natural_colour', 'biomes', 'drainage', 'realms'],
      },
      worldbuilder: {
        heading: 'For worldbuilding',
        tools: ['btn-climate-explain', 'btn-world-facts', 'btn-regions', 'btn-nations',
          'btn-political-hierarchy', 'btn-trade-flows', 'btn-climate-lab', 'btn-cataclysm-lab',
          'btn-contagion-map'],
        exports: ['btn-dl-world-bible', 'btn-dl-world-website', 'btn-dl-gpkg', 'btn-dl-engine-pack',
          'btn-dl-project-backup'],
        rail: ['studio', 'atlas', 'dossier', 'chronicle'],
        codex: ['overview', 'cultures', 'timeline', 'religions', 'trade', 'relations',
          'lexicon', 'world'],
        guides: ['artwork'],
        panels: ['lore', 'maps', 'campaign-bestiary', 'characters'],
        maps: ['tectonics', 'temperature', 'precipitation', 'koppen', 'biomes', 'civilization',
          'realms'],
      },
    });
    // Create always opens on its Brief and the Library is the Library.
    const LANDING_WORKSPACES = Object.freeze(['world', 'write']);

    const normalize = value => choices.includes(String(value)) ? String(value) : DEFAULT_FOCUS;
    // Alternate the two lists so each profession places its first tools within reach.
    const paired = new Map();
    for (const [id, heading] of Object.entries(settings.WORKSPACE_FOCUS_PAIRS)) {
      const [first, second] = id.split('+').map(name => PLANS[name]);
      const combined = {heading};
      for (const field of Object.keys(first).filter(key => key !== 'heading')) {
        const items = new Set();
        for (let i = 0; i < Math.max(first[field].length, second[field].length); i++) {
          if (first[field][i]) items.add(first[field][i]);
          if (second[field][i]) items.add(second[field][i]);
        }
        combined[field] = [...items];
      }
      paired.set(id, combined);
    }
    const plan = focus => PLANS[normalize(focus)] || paired.get(normalize(focus)) || null;
    const lead = (focus, kind) => (plan(focus)?.[kind] || []).slice();

    /** `ids` with the focus's lead first in its order, the rest after in
        theirs. Nothing is dropped or added. */
    function order(ids, focus, kind) {
      const first = lead(focus, kind);
      const rank = id => (first.includes(id) ? first.indexOf(id) : first.length);
      return Array.from(ids || [], String).map((id, index) => ({ id, index }))
        .sort((a, b) => rank(a.id) - rank(b.id) || a.index - b.index).map(row => row.id);
    }

    // The four interests use the same canonical IDs as saved profiles.
    // Checkbox order is stable even when the second interest was chosen first.
    function readInterests(group) {
      const checked = [...group.querySelectorAll('input:checked')].map(input => input.value);
      return normalize(checked.slice(0, 2).join('+'));
    }

    function paintInterests(group, value) {
      if (!group) return;
      const t = (key, values) => globalThis.AtlasInterfaceLanguage?.t(key, values) ?? key;
      const selected = normalize(value).split('+');
      for (const input of group.querySelectorAll('input')) {
        input.checked = selected.includes(input.value);
        input.disabled = !input.checked && selected.length >= 2;
      }
      const names = {studio:'Map', atlas:'Atlas', travel:'Travel', campaign:'Campaign', scenes:'Scene Studio',
        dossier:'Compendium', manuscript:'Manuscript', chronicle:'Chronicle'};
      const first = ids => order(ids, value, 'rail').slice(0, 2).map(id => t(names[id])).join(', ');
      group.querySelector('[role="status"]').textContent = t('First tabs', {}) + ' · '
        + t('World') + ' — ' + first(['studio','atlas','travel','campaign','scenes'])
        + ' · ' + t('Write') + ' — ' + first(['chronicle','dossier','manuscript']);
    }

    /** The first lead section of `workspace` that `exists`, or '' to keep
        the workspace's own landing. */
    function landing(focus, workspace, exists = () => true) {
      if (!LANDING_WORKSPACES.includes(String(workspace))) return '';
      return lead(focus, 'rail').find(tab => exists(tab, workspace)) || '';
    }

    /** Whether a palette command is one the focus leads. */
    function favours(focus, commandId) {
      const chosen = plan(focus);
      const [kind, ...rest] = String(commandId || '').split(':');
      const name = rest.join(':');
      const list = { go: 'rail', tool: 'tools', menu: 'tools', export: 'exports', view: 'maps',
        compendium: 'codex' }[kind];
      return Boolean(chosen && list && chosen[list].includes(name.replace(/^view:/, '')));
    }

    function create(context = {}) {
      const doc = context.document || {};
      const win = context.window || {};
      const preferences = () => (typeof context.preferences === 'function'
        ? context.preferences() : context.preferences) || null;
      let focus = DEFAULT_FOCUS;
      let painted = null;

      // One run of siblings back in its first order, the focus's lead first.
      function arrange(nodes, rank) {
        if (!nodes.length) return;
        nodes.forEach((item, index) => { item.dataset.focusBase ??= String(index); });
        const parent = nodes[0].parentElement;
        let cursor = nodes[0].previousElementSibling;
        const sorted = nodes.slice().sort((a, b) => rank(a) - rank(b)
          || a.dataset.focusBase - b.dataset.focusBase);
        for (const item of sorted) {
          const next = cursor ? cursor.nextElementSibling : parent.firstElementChild;
          if (next !== item) parent.insertBefore(item, next);
          cursor = item;
          if (rank(item) < Infinity) item.dataset.focusLead = 'true';
          else delete item.dataset.focusLead;
        }
      }

      function place(list, id) {
        const at = lead(focus, list).indexOf(id);
        return at < 0 ? Infinity : at;
      }

      // Each workspace's tabs are a run; export cards follow their first format.
      function arrangePage() {
        const tabs = [...doc.querySelectorAll?.('.context-nav-row .nav-tabs > .tab-btn[data-tab]') || []];
        for (const workspace of new Set(tabs.map(tab => tab.dataset.workspace))) {
          arrange(tabs.filter(tab => tab.dataset.workspace === workspace),
            tab => place('rail', tab.dataset.tab));
        }
        arrange([...doc.querySelectorAll?.('.campaign-editor-body > .campaign-disclosure') || []],
          panel => place('panels', panel.dataset.focusPanel || panel.id));
        arrange([...doc.querySelectorAll?.('#export-dropdown-menu .export-intents > details.export-intent') || []],
          card => Math.min(...(card.dataset.formats || '').split(' ').map(id => place('exports', 'btn-dl-' + id))));
      }

      function paint() {
        const app = doc.getElementById?.('app') || doc.body;
        if (app?.dataset) {
          if (focus === DEFAULT_FOCUS) delete app.dataset.focus;
          else app.dataset.focus = focus;
        }
        // A page never arranged is left as it was drawn.
        if (focus !== DEFAULT_FOCUS || painted) arrangePage();
        const changed = painted !== null && painted !== focus;
        painted = focus;
        if (changed && typeof win.CustomEvent === 'function') {
          win.dispatchEvent?.(new win.CustomEvent(CHANGE_EVENT, { detail: { focus } }));
        }
      }

      function set(next, { persist = true } = {}) {
        const value = normalize(next);
        const store = preferences();
        if (value !== focus && persist && store?.set) {
          try { store.set({ workspace: { focus: value } }); }
          catch (_error) { /* a focus that fails to persist still applies */ }
        }
        focus = value;
        paint();
        return focus;
      }

      // Read without writing back; the store may arrive late (surface-depth.js).
      function adopt() {
        set(preferences()?.get?.()?.workspace?.focus ?? focus, { persist: false });
      }

      function init() {
        adopt();
        if (doc.readyState !== 'complete') {
          doc.addEventListener?.('DOMContentLoaded', adopt);
          win.addEventListener?.('load', adopt);
        }
        win.addEventListener?.('atlas:preferences-changed', event => {
          const next = event?.detail?.preferences?.workspace?.focus;
          if (next !== undefined) set(next, { persist: false });
        });
        return controller;
      }

      const controller = Object.freeze({
        init, set, paint, current: () => focus,
        lead: kind => lead(focus, kind),
        order: (ids, kind) => order(ids, focus, kind),
        favours: id => favours(focus, id),
        landing: (workspace, exists) => landing(focus, workspace, exists),
        heading: () => plan(focus)?.heading || '',
      });
      return controller;
    }

    const api = {
      create, normalize, plan, lead, order, landing, favours, readInterests, paintInterests,
      FOCI, choices, DEFAULT_FOCUS, PLANS, CHANGE_EVENT, LANDING_WORKSPACES, instance: null,
    };
    if (typeof document !== 'undefined' && typeof window !== 'undefined') {
      api.instance = create({ document, window, preferences: () => window.atlasAppSettings }).init();
    }
    return api;
  }));
