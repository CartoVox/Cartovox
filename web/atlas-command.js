/* CartoVox command surface.

   Three things that make the desk feel like one instrument:

     * the command palette (⌘K / Ctrl+K): type to reach any section, saved
       world, generated map view, map tool, setting or named control;
     * the world switcher chip in the section bar: which world is open, and
       a menu to change it without leaving the workspace;
     * single-key shortcuts for the map tools, with a cheat sheet on `?`.

   Everything here dispatches to controls that already exist -- it clicks,
   switches tabs and reveals -- so no feature gains a second implementation.
   DOM-only; nothing is read from storage except the palette's recent list. */
(function (root, factory) {
  'use strict';
  const node = typeof module !== 'undefined' && module.exports;
  const design = node ? require('./manuscript-design.js') : root.AtlasManuscriptDesign;
  const features = node ? () => require('./command-features.js') : () => root.AtlasCommandFeatures || null;
  const api = factory(design, features);
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasCommand = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function (design, features) {
  'use strict';
  const Helpers = typeof module !== 'undefined' && module.exports
    ? require('./shared-helpers.js') : globalThis.AtlasHelpers;
  // A figure that rounds to nothing has no sign: -0.0 reads 0.0 (web/formatting.js).
  const unsignedZero = text => (/^-[0.]+$/.test(text) ? text.slice(1) : text);
  // The world chip's words in the reader's language (web/interface-language.js).
  // Not `t`: the fuzzy match below reads its text as `t`.
  const uiText = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const decimalText = figure => globalThis.AtlasFormatting?.localDecimal?.(figure) ?? figure;

  const RECENT_KEY = 'cartovox.commandRecent.v1';
  const WORKSPACES = Object.freeze({
    create: 'Create', world: 'World', write: 'Write', home: 'Library', make: 'Make',
  });
  /* App preferences the palette changes in place, each as its settings row
     reads: [legend, record section, field, value, option]. The words are the
     dialog's own, so the catalogue already says them in every language. */
  const PREFERENCE_CHOICES = Object.freeze([
    ['Theme', 'appearance', 'theme', 'cartovox-dark', 'CartoVox Dark'],
    ['Theme', 'appearance', 'theme', 'parchment-light', 'Parchment Light'],
    ['Theme', 'appearance', 'theme', 'abyssal-cartographer', 'Abyssal Cartographer'],
    ['Theme', 'appearance', 'theme', 'ember-forge', 'Ember Forge'],
    ['Theme', 'appearance', 'theme', 'sage-observatory', 'Sage Observatory'],
    ['Theme', 'appearance', 'theme', 'system', 'Follow system'],
    ['Interface density', 'appearance', 'density', 'comfortable', 'Comfortable'],
    ['Interface density', 'appearance', 'density', 'compact', 'Compact'],
    ['Display units', 'appearance', 'units', 'metric', 'Metric · km, m, °C'],
    ['Display units', 'appearance', 'units', 'imperial', 'Imperial · mi, ft, °F'],
    ['Explanations', 'appearance', 'explanations', 'folded', 'On hover'],
    ['Explanations', 'appearance', 'explanations', 'always', 'Always show'],
    ['Text size', 'appearance', 'textScale', 1, '100%'],
    ['Text size', 'appearance', 'textScale', 1.1, '110%'],
    ['Text size', 'appearance', 'textScale', 1.25, '125%'],
    ['Motion', 'appearance', 'motion', 'system', 'Follow system'],
    ['Motion', 'appearance', 'motion', 'reduced', 'Reduced'],
    ['Tools shown', 'workspace', 'surface', 'essentials', 'Essentials'],
    ['Tools shown', 'workspace', 'surface', 'everything', 'Everything'],
  ]);
  const TAB_LABELS = Object.freeze({
    explorer: 'Brief', history: 'Deep Time', studio: 'Map',
    atlas: 'Atlas', travel: 'Travel', campaign: 'Campaign', chronicle: 'Chronicle',
    dossier: 'Compendium', manuscript: 'Manuscript', archive: 'Library', settings: 'Advanced settings',
    'region-project': 'Working maps', scenes: 'Scene maps',
  });
  /* Words a section still answers to that its label no longer says: the
     Compendium was called the Codex, so "codex" still finds it. */
  const TAB_KEYWORDS = Object.freeze({
    dossier: 'codex lore encyclopedia',
    scenes: 'scenes encounter battlemap settlement interior dungeon map',
    manuscript: 'narrative chapter scenes writing prose',
    // Working maps were child maps until Delta V16.
    'region-project': 'child maps regional project',
  });
  const TAB_OF_SECTION = Object.freeze({
    'tab-explorer': 'explorer', 'tab-history': 'history',
    'tab-studio': 'studio', 'tab-atlas': 'atlas', 'tab-travel': 'travel',
    'tab-campaign': 'campaign', 'tab-chronicle': 'chronicle', 'tab-dossier': 'dossier',
    'tab-manuscript': 'manuscript',
    'tab-archive': 'archive', 'tab-region-project': 'region-project',
  });
  /* Map tools and their keys. The letter is the first sound of the tool
     wherever that was free. */
  const MAP_TOOLS = Object.freeze([
    ['btn-toggle-planet', 'Planet globe', 'p'],
    ['btn-focus-map', 'Fullscreen', 'f', 'focus map'],
    ['btn-map-measure', 'Measure distance', 'm'],
    ['btn-lore-overlay', 'Landmarks and routes', 'l'],
    ['btn-deposits', 'Deposits: metals, gems, minerals, oil and gas', 'o'],
    ['btn-climate-explain', 'Explain climate here', 'c'],
    ['btn-region-lens', 'Close-up', 'r', 'regional lens closer look zoom area'],
    ['btn-climate-lab', 'Climate Lab', 'k'],
    ['btn-weather-year', 'Weather year', 'y'],
    ['btn-day-night', 'Sky & planet', null,
      'day and night daylight sunrise sunset twilight terminator polar day polar night midnight sun sky eclipses stars'],
    ['btn-director-audit', 'Tectonics audit', 't'],
    ['btn-erosion-lab', 'Erosion Lab', 'e'],
    ['btn-coast-lab', 'Coast Lab: what the sea did to the coasts', null,
      'coast coastline shore sea waves wear erosion bays capes cliffs fjords estuary depth bathymetry sea level cross-section'],
    ['btn-report-map', 'Report this map', null],
    ['btn-open-sculptor', 'Sculpt terrain', 's'],
    ['btn-open-render', 'Render Studio', 'n', 'edit artwork oblique relief colours colors layered export'],
    ['btn-toggle-map-library', 'Map library', 'b'],
    ['btn-toggle-world-panel', 'World details panel', 'w'],
    ['btn-export-dropdown', 'Export menu', 'x'],
    ['btn-map-minimap', 'Minimap', 'i'],
    ['btn-map-split', 'Split view', 'v', 'compare two maps side by side swipe'],
    ['btn-map-timeline', 'Time strip', 'h'],
    ['btn-map-hd', 'Detail preview', 'd', 'add terrain detail finer hd region'],
    ['btn-map-grid', 'Map grid', 'g'],
    // R is the Close-up; U was the free letter nearest at hand.
    ['btn-map-rivers', 'Rivers shown or hidden', 'u', 'hide rivers show rivers streams'],
    ['btn-planet-advisor', 'Planet Advisor', 'a'],
    ['btn-nations', 'Nations: rename, recolour, add or reshape', null,
      'realms kingdoms countries states empires borders territory paint colour color add a nation merge'],
    ['btn-political-hierarchy', 'Political hierarchy: states, counties and their names', null,
      'provinces divisions counties baronies duchies hierarchy titles subdivide divide realm'],
    ['btn-name-forge', 'Name forge: names in this world\'s tongues', null,
      'names generator given names surnames family house inn tavern ship town river tongue language'],
    ['btn-trade-flows', 'Trade flows: where a good is made and sold', null,
      'trade goods commodity commodities routes caravans exports imports market markets iron salt wine furs prices'],
    ['btn-world-facts', 'World facts: records and statistics', null,
      'statistics stats records tallest highest prominent peaks mountains longest rivers discharge flow basins '
      + 'watersheds lakes deepest biomes climate koppen hottest coldest wettest driest windiest population '
      + 'density residents provinces markets goods trade routes faiths table csv'],
    ['btn-zoom-in', 'Zoom in', '='],
    ['btn-zoom-out', 'Zoom out', '-'],
    ['btn-zoom-reset', 'Fit and recentre the world', '0', 'actual size reset zoom'],
    ['btn-place-finder', 'Find places', null, 'named places geography shortlist'],
    ['btn-map-views', 'Saved views', null, 'bookmarks saved map views'],
  ]);

  /* The author's own map keys (the shortcut sheet rebinds them), saved on
     this computer as {toolId: key}; '' means the tool has no key. Only keys
     that differ from MAP_TOOLS are kept, so a reset is an empty record. */
  const KEY_STORE = 'cartovox.mapKeys.v1';
  // One unshifted character a map key may be. `?` opens the sheet, `/`
  // the Library search, and [ ] size the sculpting brush, so they stay.
  const BINDABLE_KEY = /^[a-z0-9=\-;',.`\\]$/;
  function mapKeys(saved = {}) {
    const keys = new Map();
    for (const [id, , key] of MAP_TOOLS) {
      const own = saved && Object.prototype.hasOwnProperty.call(saved, id) ? saved[id] : undefined;
      keys.set(id, typeof own === 'string' && (own === '' || BINDABLE_KEY.test(own)) ? own : (key || ''));
    }
    return keys;
  }
  /* Give one tool a key ('' clears it). A key another tool already uses is
     refused and that tool is named, so a press never opens two things. */
  function bindKey(saved, id, key) {
    const row = MAP_TOOLS.find(tool => tool[0] === id);
    const wanted = String(key || '').toLowerCase();
    if (!row) return { ok: false, reason: 'unknown' };
    if (wanted && !BINDABLE_KEY.test(wanted)) return { ok: false, reason: 'unbindable' };
    const keys = mapKeys(saved);
    const taken = wanted && [...keys].find(([other, used]) => other !== id && used === wanted);
    if (taken) return { ok: false, reason: 'taken', conflict: taken[0] };
    const next = { ...(saved || {}) };
    if (wanted === (row[2] || '')) delete next[id];
    else next[id] = wanted;
    return { ok: true, saved: next };
  }

  /* --- fuzzy match ---------------------------------------------------- */
  /* "Day & night" and "day and night" are one name, and so are "tonight's"
     and "tonights": words are compared, not their punctuation. */
  function normal(text) {
    return String(text || '').toLowerCase().replace(/&/g, ' and ').replace(/['’]/g, '')
      .replace(/[^\p{L}\p{N}]+/gu, ' ').trim();
  }
  /* How well `text` answers `query` as one phrase. A loose match also takes
     the query's letters in order, for a short abbreviation of a caption; a
     long query read that way found "tabletop" in "Harmonize editable vector
     artwork", so it is kept to short single words. */
  function score(query, text, { loose = true } = {}) {
    const q = normal(query);
    const t = normal(text);
    if (!q) return 1;
    if (!t) return 0;
    const extra = Math.min(q.length, 19);
    if (t === q) return 100;
    if (t.startsWith(q)) return 80 + extra;
    if ((' ' + t).includes(' ' + q)) return 60 + extra;
    if (t.includes(q)) return 40 + extra;
    if (!loose || q.length > 5 || q.includes(' ')) return 0;
    let ti = 0; let hits = 0; let run = 0; let best = 0; let first = -1;
    for (let qi = 0; qi < q.length; qi += 1) {
      const idx = t.indexOf(q[qi], ti);
      if (idx < 0) return 0;
      if (first < 0) first = idx;
      run = idx === ti ? run + 1 : 1;
      best = Math.max(best, run);
      hits += 1;
      ti = idx + 1;
    }
    // The letters must sit close together: "vtt" is not "vector artwork".
    if (ti - first > q.length * 3) return 0;
    return hits === q.length ? 10 + best : 0;
  }
  /* Every word of a several-word query begins some word of `text`, in any
     order: "maker settlement" still finds the settlement maker. */
  function wordsScore(query, text) {
    const wanted = normal(query).split(' ').filter(Boolean);
    if (wanted.length < 2) return 0;
    const words = normal(text).split(' ');
    return wanted.every(word => words.some(candidate => candidate.startsWith(word)))
      ? 60 + Math.min(wanted.length, 9) : 0;
  }
  /* A command's standing for a query. A tool or feature answering to its
     own name or one of its other names comes before every caption that only
     mentions the words, so a direct name always leads to the thing named.
     A tool's own name outranks the same words as another tool's other name. */
  function rank(query, cmd) {
    const names = [cmd.label, ...(cmd.aliases || [])];
    const named = Math.max(
      ...names.map(name => {
        const value = score(query, name, { loose: name === cmd.label });
        return name === cmd.label ? value : Math.min(value, 99);
      }),
      wordsScore(query, names.join(' ')));
    const value = Math.max(named, score(query, cmd.group, { loose: false }) * 0.5,
      Math.max(score(query, cmd.hint || '', { loose: false }), wordsScore(query, cmd.hint || '')) * 0.6,
      Math.max(score(query, cmd.keywords || '', { loose: false }),
        wordsScore(query, cmd.keywords || '')) * 0.7,
      score(query, cmd.purpose || '', { loose: false }) * 0.5);
    return cmd.feature && named >= 60 ? value + 100 : value;
  }

  function createApi(doc, win) {
    let palette = null;
    let paletteReturnFocus = null;
    let input = null;
    let list = null;
    let items = [];
    let cursor = 0;
    let chip = null;
    let chipMenu = null;
    let cheat = null;
    let savedKeys = {};
    let keyOf = mapKeys(savedKeys);
    let pollTimer = 0;
    let lastWorldKey = null;
    let active = false;

    const g = name => (typeof win[name] === 'function' ? win[name] : null);
    /* `state` is a top-level `const` in app.js: a shared global lexical
       binding, not a window property, so it is read by name. */
    const appState = Helpers.appState;
    const activeWorld = () => appState().activeWorldId || null;
    const worlds = () => (Array.isArray(appState().savedWorlds) ? appState().savedWorlds : []);

    function readKeys() {
      try {
        const saved = JSON.parse(win.localStorage?.getItem(KEY_STORE) || '{}');
        return saved && typeof saved === 'object' && !Array.isArray(saved) ? saved : {};
      } catch (_error) { return {}; }
    }
    function saveKeys(next) {
      savedKeys = next;
      keyOf = mapKeys(savedKeys);
      try {
        if (Object.keys(next).length) win.localStorage?.setItem(KEY_STORE, JSON.stringify(next));
        else win.localStorage?.removeItem(KEY_STORE);
      } catch (_error) { /* private mode: the keys last this session */ }
      decorateTooltips();
    }
    savedKeys = readKeys();
    keyOf = mapKeys(savedKeys);

    function readRecent() {
      try { return JSON.parse(win.localStorage.getItem(RECENT_KEY) || '[]'); }
      catch (_error) { return []; }
    }
    function remember(id) {
      try {
        const next = [id, ...readRecent().filter(row => row !== id)].slice(0, 12);
        win.localStorage.setItem(RECENT_KEY, JSON.stringify(next));
      } catch (_error) { /* private mode */ }
    }

    function go(tab) { g('switchTab')?.(tab); }
    // Advanced settings is a section of Describe (app.js opens it).
    function advanced(options) { g('openAdvancedSettings')?.(options); }
    function click(id) { doc.getElementById(id)?.click(); }
    function after(fn, ms = 40) { win.setTimeout(fn, ms); }
    // The brief shows one section at a time; open the one a control is in.
    function revealBrief(target) {
      globalThis.AtlasCreateWorkspaceController?.revealStageOf?.(target);
    }

    /* The Library's own words for a project with no committed save to open
       (library.js), or null for a world that opens. */
    const PENDING_STATUS = Object.freeze({
      generating: 'Generation in progress',
      editing: 'Rebuilding edits',
      interrupted: 'Generation interrupted',
      failed: 'Generation failed',
      incomplete: 'Incomplete project',
    });
    const pendingStatus = world => PENDING_STATUS[world?.project_status] || null;
    /* A saved world as the Library's card says it: when it was last saved
       and its seed ("Saved 11 Nov 2026 · #4242"). It said its starter
       preset's id ("balanced"), a word no screen shows. */
    function worldSummary(world) {
      const stamp = Number(world?.updated_at) || Number(world?.created_at) || 0;
      let saved = '';
      if (stamp) {
        try {
          saved = `${uiText('Saved')} ${new Date(stamp * 1000).toLocaleDateString(undefined, { dateStyle: 'medium' })}`;
        } catch (_error) { saved = ''; }
      }
      const seed = world?.seed === null || world?.seed === undefined ? '' : `#${world.seed}`;
      return [saved, seed].filter(Boolean).join(' · ');
    }

    async function ensureWorlds({ refresh = false } = {}) {
      if (worlds().length && !refresh) return worlds();
      try {
        const response = await win.fetch('/api/worlds');
        const data = await response.json();
        if (Array.isArray(data.worlds)) appState().savedWorlds = data.worlds;
      } catch (_error) { /* offline: the palette simply lists no worlds */ }
      return worlds();
    }

    /* --- the catalogue of commands ---------------------------------------- */
    /* A control's words, without the "i" mark the hint layer appends to
       it: that mark is a button for the pointer, not part of the name. Nor
       are a select's options: a label wrapping its select read as "Paint
       tool BrushEraserScatter stamps". Nor is a dock button's narrow-screen
       short name ("Map appearanceAppearance"). */
    function plainCaption(node) {
      const copy = node.cloneNode(true);
      copy.querySelectorAll?.('.hint-mark, .ui-tip, select, datalist, textarea, .world-dock-label-short')
        .forEach(mark => mark.remove());
      return String(copy.textContent || '').replace(/\s+/g, ' ').trim();
    }

    const aliasesOf = key => features()?.aliases(key) || [];
    /* What a control says it is for: its tooltip, wherever ui-hints has
       moved it. */
    const purposeOf = element => element?.getAttribute('data-tip') || element?.getAttribute('title') || '';

    function sectionCommands() {
      const out = [];
      doc.querySelectorAll('.tab-btn[data-tab]').forEach(button => {
        const tab = button.dataset.tab;
        if (tab === 'archive') return; // listed once, as the Library itself
        // Scene maps is Scene Studio's tab, listed once as the studio.
        if (tab === 'scenes' && features()) return;
        const workspace = WORKSPACES[button.dataset.workspace] || '';
        const label = TAB_LABELS[tab] || button.textContent.trim();
        out.push({
          id: `go:${tab}`, group: 'Go to', label: `${workspace} · ${label}`,
          hint: purposeOf(button),
          keywords: TAB_KEYWORDS[tab] || '',
          // The section's own name, without the workspace in front of it.
          aliases: [label, ...aliasesOf(`tab:${tab}`)], feature: true,
          run: () => go(tab),
        });
      });
      out.push({ id: 'go:settings', group: 'Go to', label: 'Create · Advanced settings',
        hint: 'Every simulation and rendering setting', run: () => advanced() });
      out.push({ id: 'go:region-project', group: 'Go to', label: 'World · Working maps',
        hint: 'Working maps cut from a close-up', keywords: TAB_KEYWORDS['region-project'],
        run: () => go('region-project') });
      return out;
    }

    function worldCommands() {
      return worlds().map(world => ({
        id: `world:${world.id}`, group: 'Open world',
        label: world.name || world.id,
        hint: pendingStatus(world)
          || worldSummary(world),
        run: () => { g('loadWorldIntoStudio')?.(world.id, { fresh: true }); after(() => go('studio'), 60); },
      }));
    }

    function mapViewCommands() {
      const views = Array.isArray(appState().mapCatalog) ? appState().mapCatalog : [];
      return views.filter(view => view.available !== false).map(view => ({
        id: `view:${view.id}`, group: 'Map view',
        label: view.title || view.id,
        hint: view.description || '',
        keywords: view.keywords || '',
        needsWorld: true,
        run: () => { go('studio'); after(() => g('selectMapView')?.(view.id), 60); },
      }));
    }

    function toolCommands() {
      return MAP_TOOLS.map(([id, label, , keywords]) => ({
        id: `tool:${id}`, group: 'Map tool', label,
        hint: [uiText('World · Map'), keyOf.get(id) ? `Key ${keyOf.get(id).toUpperCase()}` : ''].filter(Boolean).join(' · '),
        keywords: keywords || '',
        // "Coast Lab: what the sea did to the coasts" is the Coast Lab.
        aliases: [label.split(':')[0], ...aliasesOf(`tool:${id}`)], feature: true,
        purpose: purposeOf(doc.getElementById(id)).replace(/\s+·\s+key \S+$/, ''),
        needsWorld: true,
        run: () => { go('studio'); after(() => click(id), 80); },
      }));
    }

    // Studios, Sculptor tools and Make guides (command-features.js).
    function featureCommands() {
      return features()?.commands({ doc, win, go, after, click, uiText, plainCaption, purposeOf,
        keywords: TAB_KEYWORDS }) || [];
    }

    function actionCommands() {
      const settingsTab = name => () => {
        click('app-settings-launcher');
        after(() => {
          const tab = Array.from(doc.querySelectorAll('.app-settings-tab'))
            .find(button => button.textContent.trim().toLowerCase().startsWith(name));
          tab?.click();
        }, 80);
      };
      return [
        { id: 'act:generate', group: 'Action', label: 'Generate world', hint: 'Full simulation with the current brief and seed',
          run: () => { go('explorer'); after(() => click('btn-generate-full'), 80); } },
        { id: 'act:preview', group: 'Action', label: 'Preview this seed', hint: 'Approximate map, nothing saved',
          run: () => { go('explorer'); after(() => click('btn-quick-preview'), 80); } },
        { id: 'act:candidates', group: 'Action', label: 'Find 12 strong matches', hint: 'Score seeds against the brief',
          run: () => { go('explorer'); after(() => click('btn-roll-batch'), 80); } },
        { id: 'act:variations', group: 'Action', label: 'Find 24 variations',
          hint: 'Nearby coast and relief choices; needs a chosen world',
          run: () => { go('explorer'); after(() => click('btn-roll-similar'), 80); } },
        { id: 'act:compare', group: 'Action', label: 'Compare candidates', hint: 'Two to six side by side',
          run: () => {
            go('explorer');
            after(() => {
              globalThis.AtlasCreateWorkspaceController?.go?.('candidates');
              click('btn-open-compare');
            }, 80);
          } },
        { id: 'act:nations', group: 'Action', label: 'Describe an empire', hint: 'The realm roster, under Peoples in the World Brief',
          keywords: 'realm roster nations kingdoms add a realm',
          run: () => { go('explorer'); after(() => { const panel = doc.getElementById('nation-brief-panel'); revealBrief(panel); if (panel) panel.open = true; click('btn-add-realm'); }, 80); } },
        { id: 'act:realms', group: 'Action', label: 'Realms & settlements for a new world',
          hint: 'Which realms and towns the next world invents',
          keywords: 'create nations kingdoms civilization civilisation',
          run: () => {
            go('explorer');
            after(() => {
              const panel = doc.getElementById('nation-brief-panel');
              revealBrief(panel);
              if (panel) panel.open = true;
              doc.getElementById('brief-density')?.focus();
            }, 80);
          } },
        /* The open world's realms: the dashboard row (realms-control.js),
           the same control the Sculptor's Realm tool and the Lore editor
           answer to. */
        { id: 'act:world-realms', group: 'Action', label: 'Realms & settlements for this world',
          hint: 'Generated realms, or only the ones you draw',
          keywords: 'nations kingdoms borders towns civilization civilisation',
          needsWorld: true,
          run: () => win.AtlasEditorBridge?.realms?.reveal() },
        { id: 'act:clear-realms', group: 'Action', label: 'Clear generated realms',
          hint: 'Keeps the towns; draw your own borders',
          keywords: 'nations kingdoms borders civilization civilisation',
          needsWorld: true,
          run: () => { win.AtlasEditorBridge?.realms?.reveal(); win.AtlasEditorBridge?.realms?.clear(); } },
        /* Roads on a saved world: the Sculptor's Road tool draws one, and
           Realms & settlements switches the generated ones and the sea
           lanes back on for a world built without them. */
        { id: 'act:draw-road', group: 'Action', label: 'Draw a road',
          hint: 'The Sculptor\'s Road tool',
          keywords: 'route path highway track sea lane',
          needsWorld: true,
          run: () => {
            go('studio');
            after(() => {
              if (!doc.getElementById('editor-toolbar')?.open) click('btn-open-sculptor');
              after(() => doc.querySelector('#editor-toolbar .editor-tool-btn[data-tool="road"]')?.click(), 120);
            }, 80);
          } },
        /* A river laid along a line: a new course, a tributary, or a river
           kept where it runs (the Sculptor's River line tool). */
        { id: 'act:draw-river-line', group: 'Action', label: 'Draw a river line',
          hint: 'The Sculptor\'s River line tool',
          keywords: 'river course tributary stream water keep move',
          needsWorld: true,
          run: () => {
            go('studio');
            after(() => {
              if (!doc.getElementById('editor-toolbar')?.open) click('btn-open-sculptor');
              after(() => doc.querySelector('#editor-toolbar .editor-tool-btn[data-tool="river-line"]')?.click(), 120);
            }, 80);
          } },
        { id: 'act:world-roads', group: 'Action', label: 'Roads and sea lanes for this world',
          hint: 'Generated, your own, or none; rebuilds the peoples only',
          keywords: 'sea lanes routes',
          needsWorld: true,
          run: () => win.AtlasEditorBridge?.realms?.reveal() },
        /* The World export menu's handout (map-exports.js showTreasureSetup):
           a map to a hoard on the landmarks overlay or to any named place. */
        { id: 'act:treasure-map', group: 'Action', label: 'Treasure map handout',
          hint: 'A torn map with a trail to an X and clues from the world, for a hoard or any named place',
          keywords: 'treasure map hoard x marks the spot clues players handout',
          needsWorld: true,
          run: () => { go('studio'); after(() => click('btn-dl-treasure-map'), 80); } },
        /* The Export menu's pack for Unity, Unreal Engine and Godot (engine-pack.js). */
        { id: 'act:engine-pack', group: 'Action', label: 'Game engine pack',
          hint: 'A RAW heightmap at an engine\'s size, splatmaps, water and trees, river splines and settlements, with the scale and import steps',
          keywords: 'unity unreal engine godot heightmap raw splatmap terrain game',
          needsWorld: true,
          run: () => { go('studio'); after(() => click('btn-dl-engine-pack'), 80); } },
        { id: 'act:tongue', group: 'Action', label: 'Define a tongue', hint: 'Blend real-language sounds into a naming language',
          run: () => { go('explorer'); after(() => click('btn-add-tongue'), 80); } },
        { id: 'act:thesis', group: 'Action', label: 'Write what the world is about', hint: 'The thesis in the World Brief',
          run: () => { go('explorer'); after(() => { revealBrief(doc.getElementById('brief-thesis')); doc.getElementById('brief-thesis')?.focus(); }, 80); } },
        { id: 'act:guide', group: 'Action', label: 'Open the setup guide',
          run: () => { go('explorer'); after(() => click('btn-open-checklist'), 80); } },
        { id: 'act:path', group: 'Action', label: 'Change how to begin', hint: 'Generate, import, draw, or deep time',
          run: () => { go('explorer'); after(() => click('create-route-change'), 80); } },
        { id: 'act:import', group: 'Action', label: 'Import a map', hint: 'Heightfield or land-and-water image',
          run: () => doc.querySelector('[data-open-import]')?.click() },
        { id: 'act:draw', group: 'Action', label: 'Draw a world on the blank canvas',
          run: () => doc.querySelector('[data-open-draw]')?.click() },
        { id: 'act:deep-time', group: 'Action', label: 'Simulate a Deep Time cycle',
          run: () => { go('history'); after(() => click('btn-run-history'), 80); } },
        { id: 'act:advanced', group: 'Action', label: 'Open Advanced world settings',
          run: () => advanced() },
        { id: 'act:recipe-save', group: 'Action', label: 'Save the Create sheet as a recipe',
          run: () => { advanced({ group: 'recipes' }); after(() => click('btn-settings-save-recipe'), 80); } },
        { id: 'act:layout', group: 'Action', label: 'Open Layout', hint: 'Panel arrangement and hidden panels',
          run: () => click('layout-launcher') },
        { id: 'act:help', group: 'Action', label: 'Open the manual',
          run: () => doc.querySelector('[data-open-manual]')?.click() },
        { id: 'act:tour', group: 'Action', label: 'Take the tool tour',
          run: () => { doc.querySelector('[data-open-manual]')?.click(); after(() => doc.querySelector('[data-start-capability-tour]')?.click(), 120); } },
        /* The guided tutorials (guided-tutorial.js): the buttons in the
           manual start them, and load the module on the first press. */
        { id: 'act:tutorial', group: 'Action', label: 'Your first world in ten minutes',
          hint: 'A guided tutorial on the real controls',
          keywords: 'tutorial guide learn onboarding beginner start walkthrough',
          run: () => doc.querySelector('[data-start-tutorial="first-world"]')?.click() },
        { id: 'act:tutorial-resume', group: 'Action', label: 'Resume the tutorial',
          keywords: 'tutorial guide continue',
          run: () => doc.querySelector('[data-start-tutorial="resume"]')?.click() },
        { id: 'act:tutorial-gm', group: 'Action', label: 'Tutorial: for game masters',
          keywords: 'tutorial campaign calendar session gm',
          run: () => doc.querySelector('[data-start-tutorial="game-master"]')?.click() },
        { id: 'act:tutorial-novelist', group: 'Action', label: 'Tutorial: for novelists',
          keywords: 'tutorial book chapter corkboard writer',
          run: () => doc.querySelector('[data-start-tutorial="novelist"]')?.click() },
        { id: 'act:tutorial-maps', group: 'Action', label: 'Tutorial: for map-makers',
          keywords: 'tutorial render studio print cmyk large map',
          run: () => doc.querySelector('[data-start-tutorial="map-maker"]')?.click() },
        { id: 'act:keys', group: 'Action', label: 'Keyboard shortcuts', hint: 'Press ?',
          run: () => showCheat(true) },
        { id: 'act:messages', group: 'Action', label: 'Messages from this session',
          hint: 'What CartoVox said, newest first',
          keywords: 'notifications notices history toasts log errors',
          run: () => showMessages(true) },
        { id: 'set:appearance', group: 'Settings', label: 'Appearance', hint: 'Theme, density, units', run: settingsTab('appearance') },
        { id: 'set:accessibility', group: 'Settings', label: 'Accessibility', run: settingsTab('accessibility') },
        { id: 'set:workspace', group: 'Settings', label: 'Workspace & layout', run: settingsTab('workspace') },
        { id: 'set:creation', group: 'Settings', label: 'Creation defaults', run: settingsTab('creation') },
        { id: 'set:data', group: 'Settings', label: 'Data & privacy', run: settingsTab('data') },
        { id: 'set:updates', group: 'Settings', label: 'Updates & support', run: settingsTab('updates') },
        { id: 'go:library', group: 'Go to', label: 'Library · World Library', run: () => go('archive') },
      ];
    }

    /* Each app preference as a command that sets it straight away, without
       the dialog: "compact", "imperial" or "ember" is one Enter from done.
       The one already in force says so instead of offering itself. */
    function preferenceCommands() {
      const settings = win.atlasAppSettings;
      if (!settings?.get || !settings?.set) return [];
      const now = settings.get();
      return PREFERENCE_CHOICES.map(([legend, section, field, value, option]) => {
        const label = `${uiText(legend)}: ${uiText(option)}`;
        const current = now?.[section]?.[field] === value;
        return {
          id: `pref:${section}.${field}=${value}`, group: 'Settings', label,
          hint: current ? uiText('In use') : uiText('App settings'),
          keywords: `${legend} ${option} preference app settings`,
          run: () => {
            if (current) return;
            settings.set({ [section]: { [field]: value } });
            win.AtlasInteractionState?.notify?.(doc, { kind: 'completed', title: label });
          },
        };
      });
    }

    /* The manual's sections, each opened at its heading: "rivers" or
       "support" finds the page that explains it, not only the tool. */
    function manualCommands() {
      return Array.from(doc.querySelectorAll('#manual-modal :is(.manual-section, .manual-limits) > h3'))
        .map((heading, index) => ({
          id: `manual:${index}`, group: 'Manual',
          label: plainCaption(heading),
          hint: uiText('In the manual'),
          keywords: plainCaption(heading.parentElement).slice(0, 600),
          run: () => {
            doc.querySelector('[data-open-manual]')?.click();
            after(() => {
              heading.scrollIntoView({ block: 'start', behavior: 'auto' });
              heading.classList.add('route-highlight');
              win.setTimeout(() => heading.classList.remove('route-highlight'), 1600);
            }, 120);
          },
        }))
        .filter(cmd => cmd.label);
    }

    /* Every labelled control in the workspaces, reached by revealing it. */
    function controlCommands() {
      const out = [];
      const seen = new Set();
      doc.querySelectorAll('.tab-view label, .tab-view details > summary').forEach(node => {
        const section = node.closest('.tab-view');
        const tab = section ? TAB_OF_SECTION[section.id] : null;
        if (!tab) return;
        let control = null;
        let caption = '';
        if (node.tagName === 'SUMMARY') {
          const details = node.parentElement;
          if (!details.id) return;
          control = details;
          caption = plainCaption(node.querySelector('strong, h3, h2') || node);
        } else {
          control = node.querySelector('select, input:not([type=hidden]), textarea') || null;
          if (!control || !control.id) return;
          const span = node.querySelector(':scope > span, :scope > strong, :scope > .field-label');
          caption = plainCaption(span || node);
        }
        if (!caption || caption.length > 60 || seen.has(control.id)) return;
        seen.add(control.id);
        const workspace = WORKSPACES[doc.querySelector(`.tab-btn[data-tab="${tab}"]`)?.dataset.workspace] || '';
        out.push({
          id: `ctl:${control.id}`, group: 'Control',
          label: caption,
          hint: [workspace, TAB_LABELS[tab] || tab].filter(Boolean).join(' · '),
          run: () => {
            go(tab);
            const target = control;
            after(() => {
              /* The start chooser hides the whole sheet; step past it. */
              const chooser = doc.getElementById('create-start');
              if (tab === 'explorer' && chooser && !chooser.classList.contains('hidden')
                  && !chooser.contains(target)) {
                doc.getElementById('create-start-skip')?.click();
              }
              /* A collapsed group hides its controls behind a handle. */
              const collapsed = target.closest('.is-panel-collapsed');
              collapsed?.querySelector('.panel-collapse-toggle')?.click();
              g('revealControl')?.(target.id);
              if (target.tagName === 'DETAILS') target.open = true;
              after(() => target.focus?.({ preventScroll: true }), 260);
            }, 60);
          },
        });
      });
      return out;
    }

    /* A command is shown in the reader's language and found by its words
       in either language: "Planetenglobus" and "planet globe" both lead to
       the globe. A section's name is said part by part ("Welt · Karte"). */
    function said(cmd) {
      // A world's name is the author's, never a message.
      if (cmd.id.startsWith('world:')) return cmd;
      const parts = String(cmd.label).split(' · ');
      const words = parts.length === 2 && cmd.id.startsWith('go:')
        ? parts.map(part => uiText(part)).join(' · ') : uiText(cmd.label);
      if (words !== cmd.label) {
        cmd.said = words;
        cmd.aliases = [...(cmd.aliases || []), words];
      }
      return cmd;
    }

    function catalogue() {
      return [
        ...sectionCommands(), ...actionCommands(), ...preferenceCommands(),
        ...worldCommands(), ...mapViewCommands(), ...toolCommands(), ...featureCommands(),
        ...controlCommands(), ...manualCommands(),
      ].map(said);
    }

    /* The palette's other names for tools load with its first opening
       (command-features.js); until then, or offline, every command is still
       found by its caption. */
    async function ensureFeatures() {
      if (features()) return;
      try {
        // `workspaceAssets` is app.js's top-level const, read by name.
        if (typeof workspaceAssets !== 'undefined') await workspaceAssets.ensure('command');
      } catch (_error) { /* the captions alone still answer */ }
    }

    /* --- the palette ------------------------------------------------------ */
    /* A dialog whose field is a combobox over one listbox. Each group of
       answers is a labelled group of options inside it, so assistive
       technology reads "Studio, Settlement Studio" rather than a heading it
       cannot place among options; the field keeps focus and names the option
       under the cursor. While it is open the app behind it is inert, as it is
       behind every other dialog (modal-focus.js), so nothing outside it is
       offered as reachable. */
    let appInert = null;
    function ensurePalette() {
      if (palette) return palette;
      palette = doc.createElement('div');
      palette.className = 'cmdk';
      palette.hidden = true;
      palette.setAttribute('role', 'dialog');
      palette.setAttribute('aria-modal', 'true');
      palette.setAttribute('aria-label', uiText('Go anywhere'));
      const box = doc.createElement('div');
      box.className = 'cmdk-box';
      const head = doc.createElement('div');
      head.className = 'cmdk-head';
      input = doc.createElement('input');
      input.type = 'text';
      input.className = 'cmdk-input';
      input.placeholder = uiText('Go anywhere: a world, a map, a tool, a setting…');
      input.setAttribute('aria-label', uiText('Search commands'));
      input.setAttribute('role', 'combobox');
      input.setAttribute('aria-expanded', 'true');
      input.setAttribute('aria-autocomplete', 'list');
      input.setAttribute('aria-controls', 'cmdk-results');
      input.autocomplete = 'off';
      input.spellcheck = false;
      const kbd = doc.createElement('kbd');
      kbd.className = 'cmdk-kbd';
      kbd.textContent = 'esc';
      kbd.setAttribute('aria-hidden', 'true');
      head.append(input, kbd);
      list = doc.createElement('div');
      list.className = 'cmdk-list';
      list.id = 'cmdk-results';
      list.setAttribute('role', 'listbox');
      list.setAttribute('aria-label', uiText('Results'));
      const foot = doc.createElement('div');
      foot.className = 'cmdk-foot';
      foot.textContent = uiText('↑↓ move · ↵ run · ⌘K anywhere');
      box.append(head, list, foot);
      palette.appendChild(box);
      palette.addEventListener('click', event => { if (event.target === palette) closePalette(); });
      input.addEventListener('input', () => render());
      input.addEventListener('keydown', event => {
        if (event.key === 'ArrowDown') { event.preventDefault(); move(1); }
        else if (event.key === 'ArrowUp') { event.preventDefault(); move(-1); }
        else if (event.key === 'Enter') { event.preventDefault(); runCursor(); }
        else if (event.key === 'Escape') { event.preventDefault(); closePalette(); }
      });
      // Tab has nowhere to go but the field: the answers are reached with
      // the arrows, and the app behind is inert.
      palette.addEventListener('keydown', event => {
        if (event.key === 'Tab') { event.preventDefault(); input.focus(); }
      });
      list.addEventListener('click', event => {
        const row = event.target.closest('[data-cmd-index]');
        if (!row) return;
        cursor = Number(row.dataset.cmdIndex);
        runCursor();
      });
      list.addEventListener('pointermove', event => {
        const row = event.target.closest('[data-cmd-index]');
        if (!row) return;
        const index = Number(row.dataset.cmdIndex);
        if (index !== cursor) { cursor = index; paintCursor(); }
      });
      doc.body.appendChild(palette);
      return palette;
    }

    let all = [];
    /* "12.5, -40" or "12.5 -40": a place on the map, straight from the box. */
    function coordinateCommand(query) {
      const match = /^\s*(-?\d+(?:\.\d+)?)\s*[,\s]\s*(-?\d+(?:\.\d+)?)\s*$/.exec(query || '');
      if (!match) return null;
      const lat = Number(match[1]);
      const lon = Number(match[2]);
      if (!(Math.abs(lat) <= 90 && Math.abs(lon) <= 180)) return null;
      return {
        id: 'goto:coordinates', group: 'Go to',
        label: uiText('Go to {lat}°{ns}, {lon}°{ew}', {
          lat: decimalText(Math.abs(lat).toFixed(2)), ns: lat < 0 ? uiText('S') : uiText('N'),
          lon: decimalText(Math.abs(lon).toFixed(2)), ew: lon < 0 ? uiText('W') : uiText('E') }),
        hint: 'Centre the map there and open the inspector', needsWorld: true,
        run: () => { go('studio'); after(() => g('focusCoordinate')?.(lat, lon), 120); },
      };
    }
    /* The commands a query finds, best first and grouped: the palette's
       list, and what the tests read. */
    function search(query) {
      const recent = readRecent();
      const hasWorld = !!activeWorld();
      const typed = Boolean(normal(query));
      const scored = all.map(cmd => {
        let value = rank(query, cmd);
        if (!typed) {
          const idx = recent.indexOf(cmd.id);
          value = idx >= 0 ? 200 - idx : (cmd.group === 'Go to' ? 5 : cmd.group === 'Action' ? 4 : cmd.group === 'Open world' ? 3 : 1);
        }
        if (cmd.needsWorld && !hasWorld) value *= 0.35;
        return { cmd, value };
      }).filter(row => row.value > 0);
      scored.sort((a, b) => b.value - a.value);
      const kept = scored.slice(0, typed ? 40 : 18);
      // One heading per group: groups appear in order of their best match,
      // and each keeps its own matches together under it.
      const groupOf = row => (!typed && recent.includes(row.cmd.id) ? 'Recent' : row.cmd.group);
      const order = [];
      for (const row of kept) {
        if (!order.includes(groupOf(row))) order.push(groupOf(row));
      }
      kept.sort((a, b) => order.indexOf(groupOf(a)) - order.indexOf(groupOf(b)) || b.value - a.value);
      const found = kept.map(row => ({ cmd: row.cmd, group: groupOf(row) }));
      const coordinate = coordinateCommand(query);
      if (coordinate) found.unshift({ cmd: coordinate, group: coordinate.group });
      // Any typed words can be looked for in App settings too, whose
      // dialog is not part of the page until it first opens; the offer
      // joins the Settings rows, or ends the list.
      const settingsFind = typed ? settingsFindCommand(query) : null;
      if (settingsFind) {
        const last = found.map(row => row.group).lastIndexOf('Settings');
        found.splice(last >= 0 ? last + 1 : found.length, 0, { cmd: settingsFind, group: 'Settings' });
      }
      return found;
    }
    function settingsFindCommand(query) {
      const host = doc.getElementById('app-settings-host');
      if (!host?.settingsSurface) return null;
      const words = String(query).trim();
      return {
        id: 'settings:find', group: 'Settings',
        label: uiText('Find “{words}” in App settings').replace('{words}', words),
        hint: uiText('Every section at once'),
        run: () => Promise.resolve(host.settingsSurface.open()).then(() => {
          const field = doc.getElementById('app-settings-find');
          if (!field) return;
          field.value = words;
          field.dispatchEvent(new win.Event('input', { bubbles: true }));
          field.focus();
        }),
      };
    }
    function render() {
      const hasWorld = !!activeWorld();
      const found = search(input.value);
      items = found.map(row => row.cmd);
      cursor = 0;
      list.replaceChildren();
      if (!items.length) {
        const empty = doc.createElement('div');
        empty.className = 'cmdk-empty';
        empty.setAttribute('role', 'status');
        empty.textContent = uiText('Nothing matches.');
        list.appendChild(empty);
        input.removeAttribute('aria-activedescendant');
        return;
      }
      let section = null;
      found.forEach(({ cmd, group }, index) => {
        if (section?.dataset.group !== group) {
          section = doc.createElement('div');
          section.className = 'cmdk-section';
          section.dataset.group = group;
          section.setAttribute('role', 'group');
          section.setAttribute('aria-label', uiText(group));
          const heading = doc.createElement('div');
          heading.className = 'cmdk-group';
          heading.setAttribute('aria-hidden', 'true');
          heading.textContent = uiText(group);
          section.appendChild(heading);
          list.appendChild(section);
        }
        const row = doc.createElement('button');
        row.type = 'button';
        row.className = 'cmdk-row';
        row.id = `cmdk-option-${index}`;
        row.tabIndex = -1;
        row.dataset.cmdIndex = String(index);
        row.dataset.cmdId = cmd.id;
        row.setAttribute('role', 'option');
        const label = doc.createElement('span');
        label.className = 'cmdk-label';
        label.textContent = cmd.said || cmd.label;
        // What a tool is for, under its name: the destination and its
        // purpose are both read before it is chosen.
        if (cmd.purpose) {
          const purpose = doc.createElement('small');
          purpose.className = 'cmdk-purpose';
          purpose.textContent = cmd.purpose;
          label.appendChild(purpose);
        }
        const hint = doc.createElement('span');
        hint.className = 'cmdk-hint';
        hint.textContent = cmd.needsWorld && !hasWorld ? uiText('Needs an open world') : uiText(cmd.hint || '');
        row.append(label, hint);
        section.appendChild(row);
      });
      paintCursor();
    }

    function paintCursor() {
      list.querySelectorAll('.cmdk-row').forEach(row => {
        const on = Number(row.dataset.cmdIndex) === cursor;
        row.classList.toggle('is-cursor', on);
        row.setAttribute('aria-selected', String(on));
        if (on) {
          row.scrollIntoView({ block: 'nearest' });
          input.setAttribute('aria-activedescendant', row.id);
        }
      });
    }
    function move(delta) {
      if (!items.length) return;
      cursor = (cursor + delta + items.length) % items.length;
      paintCursor();
    }
    function runCursor() {
      const cmd = items[cursor];
      if (!cmd) return;
      closePalette();
      if (chipMenu) chipMenu.hidden = true;
      if (cmd.id !== 'settings:find') remember(cmd.id);
      try { cmd.run(); } catch (_error) { /* a command that fails leaves the desk as it was */ }
    }

    async function openPalette() {
      const origin = doc.activeElement;
      ensurePalette();
      await Promise.all([ensureWorlds(), ensureFeatures()]);
      all = catalogue();
      palette.hidden = false;
      doc.body.classList.add('cmdk-open');
      const app = doc.getElementById('app');
      if (app && appInert === null) {
        appInert = app.inert;
        app.inert = true;
      }
      paletteReturnFocus = origin;
      input.value = '';
      render();
      // Focus is inside the dialog the moment it shows: a screen reader
      // takes the dialog holding focus as the one that is open.
      input.focus();
    }
    function closePalette() {
      if (!palette || palette.hidden) return;
      palette.hidden = true;
      doc.body.classList.remove('cmdk-open');
      const app = doc.getElementById('app');
      if (app && appInert !== null) app.inert = appInert;
      appInert = null;
      paletteReturnFocus?.focus?.({preventScroll: true});
      paletteReturnFocus = null;
    }
    function togglePalette() {
      if (palette && !palette.hidden) closePalette(); else openPalette();
    }

    /* --- world switcher chip --------------------------------------------- */
    function ensureChip() {
      if (chip) return chip;
      const slot = doc.querySelector('.context-nav-slot');
      if (!slot) return null;
      chip = doc.createElement('div');
      chip.className = 'world-chip';
      const button = doc.createElement('button');
      button.type = 'button';
      button.className = 'world-chip-button';
      button.setAttribute('aria-haspopup', 'menu');
      button.setAttribute('aria-expanded', 'false');
      button.setAttribute('data-tip', uiText('Switch world'));
      const dot = doc.createElement('span');
      dot.className = 'world-chip-dot';
      const name = doc.createElement('span');
      name.className = 'world-chip-name';
      name.textContent = uiText('No world open');
      const caret = doc.createElement('span');
      caret.className = 'world-chip-caret';
      button.append(dot, name, caret);
      chipMenu = doc.createElement('div');
      chipMenu.className = 'world-chip-menu';
      chipMenu.hidden = true;
      chipMenu.setAttribute('role', 'menu');
      chip.append(button, chipMenu);
      button.addEventListener('click', event => {
        // A click from the keyboard (Enter or Space) has no pointer detail;
        // it opens the menu with focus on a world, as a menu button should.
        toggleChipMenu(chipMenu.hidden, event.detail === 0 ? 'current' : null);
      });
      button.addEventListener('keydown', event => {
        if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp') return;
        event.preventDefault();
        toggleChipMenu(true, event.key === 'ArrowDown' ? 'first' : 'last');
      });
      chipMenu.addEventListener('keydown', event => {
        const items = chipItems();
        const at = items.indexOf(doc.activeElement);
        let next = null;
        if (event.key === 'ArrowDown') next = items[(at + 1) % items.length];
        else if (event.key === 'ArrowUp') next = items[(at - 1 + items.length) % items.length];
        else if (event.key === 'Home') next = items[0];
        else if (event.key === 'End') next = items[items.length - 1];
        if (!next) return;
        event.preventDefault();
        next.focus();
      });
      // Tabbing out of the menu closes it, like clicking outside it does.
      chip.addEventListener('focusout', event => {
        if (!chipMenu.hidden && event.relatedTarget && !chip.contains(event.relatedTarget)) closeChipMenu();
      });
      doc.addEventListener('pointerdown', event => {
        if (!chipMenu.hidden && !chip.contains(event.target)) closeChipMenu();
      }, true);
      chipMenu.addEventListener('click', event => {
        const row = event.target.closest('[data-world-id], [data-chip-action]');
        if (!row || row.disabled) return;
        chipMenu.hidden = true;
        button.setAttribute('aria-expanded', 'false');
        if (row.dataset.worldId) {
          g('loadWorldIntoStudio')?.(row.dataset.worldId);
        } else if (row.dataset.chipAction === 'library') {
          go('archive');
        } else if (row.dataset.chipAction === 'create') {
          go('explorer');
        }
      });
      slot.appendChild(chip);
      return chip;
    }

    /* The enabled entries, in order: worlds that can be opened, then the
       two way-outs at the foot. */
    function chipItems() {
      return Array.from(chipMenu.querySelectorAll('.world-chip-row, .world-chip-foot .btn'))
        .filter(item => !item.disabled);
    }
    function closeChipMenu({ restoreFocus = false } = {}) {
      if (!chipMenu || chipMenu.hidden) return;
      const hadFocus = chipMenu.contains(doc.activeElement);
      chipMenu.hidden = true;
      const button = chip.querySelector('.world-chip-button');
      button?.setAttribute('aria-expanded', 'false');
      if (restoreFocus && hadFocus) button?.focus();
    }
    async function toggleChipMenu(open, focus = null) {
      const button = chip.querySelector('.world-chip-button');
      if (!open) { closeChipMenu(); return; }
      // The first open reads the library; the chip says so meanwhile. A list
      // holding a world that is still being built is read again, so a run
      // that has finished since is offered as openable.
      if (!worlds().length && win.AtlasInteractionState?.track) {
        await win.AtlasInteractionState.track(doc, ensureWorlds, { control: button, notice: false });
      } else if (worlds().some(pendingStatus)) {
        await ensureWorlds({ refresh: true });
      } else {
        await ensureWorlds();
      }
      renderChipMenu();
      chipMenu.hidden = false;
      button.setAttribute('aria-expanded', 'true');
      if (!focus) return;
      const items = chipItems();
      const target = focus === 'last' ? items[items.length - 1]
        : focus === 'current' ? (items.find(item => item.classList.contains('is-current')) || items[0])
          : items[0];
      target?.focus();
    }

    function renderChipMenu() {
      chipMenu.replaceChildren();
      const current = activeWorld();
      const heading = doc.createElement('div');
      heading.className = 'world-chip-heading';
      heading.textContent = worlds().length ? uiText('Saved worlds') : uiText('No saved worlds yet');
      chipMenu.appendChild(heading);
      // Every world, not the first dozen: the menu scrolls, and a world the
      // switcher leaves out cannot be switched to from here at all.
      worlds().forEach(world => {
        const row = doc.createElement('button');
        row.type = 'button';
        row.className = 'world-chip-row';
        row.dataset.worldId = world.id;
        row.setAttribute('role', 'menuitem');
        // A project still generating, rebuilding, failed or interrupted has
        // no committed save to open, and the Library says so on its card.
        // Offering it here as openable made the click do nothing at all.
        const pending = pendingStatus(world);
        if (pending) {
          row.disabled = true;
          row.classList.add('is-pending');
          row.title = uiText('Opens after its first save');
          const thumb = doc.createElement('span');
          thumb.className = 'world-chip-thumb-pending';
          thumb.setAttribute('aria-hidden', 'true');
          const text = doc.createElement('span');
          const name = doc.createElement('strong');
          name.textContent = world.name || world.id;
          const meta = doc.createElement('small');
          meta.textContent = pending;
          text.append(name, meta);
          row.append(thumb, text);
          if (world.id === current) row.classList.add('is-current');
          chipMenu.appendChild(row);
          return;
        }
        let thumb = doc.createElement('img');
        thumb.alt = '';
        thumb.loading = 'lazy';
        thumb.src = `/api/worlds/${encodeURIComponent(world.id)}/file/02_biomes.png?caption=0`;
        if (world.showcase && design) {
          if (world.showcase.kind === 'book') {
            thumb = doc.createElement('div'); thumb.className = 'world-chip-cover';
            thumb.innerHTML = design.coverHtml(world.id, world.showcase, world.showcase.style);
          } else {
            thumb.src = design.imageUrl(world.id, world.showcase.style?.cover_image) || thumb.src;
          }
        }
        const text = doc.createElement('span');
        const name = doc.createElement('strong');
        name.textContent = world.name || world.id;
        const meta = doc.createElement('small');
        meta.textContent = pendingStatus(world) ? uiText(pendingStatus(world)) : worldSummary(world);
        text.append(name, meta);
        row.append(thumb, text);
        if (world.id === current) {
          row.classList.add('is-current');
          row.setAttribute('aria-current', 'true');
        }
        chipMenu.appendChild(row);
      });
      const foot = doc.createElement('div');
      foot.className = 'world-chip-foot';
      const library = doc.createElement('button');
      library.type = 'button';
      library.className = 'btn btn-ghost btn-sm';
      library.dataset.chipAction = 'library';
      library.textContent = uiText('Open Library');
      const create = doc.createElement('button');
      create.type = 'button';
      create.className = 'btn btn-ghost btn-sm';
      create.dataset.chipAction = 'create';
      create.textContent = uiText('Create a world');
      foot.append(library, create);
      chipMenu.appendChild(foot);
    }

    function syncChip() {
      if (!ensureChip()) return;
      const id = activeWorld();
      const world = worlds().find(row => row.id === id);
      const title = doc.getElementById('active-world-title')?.textContent?.trim();
      const label = world?.name || (id && title && title !== 'World map' ? title : null) || (id ? id : uiText('No world open'));
      const key = `${id || ''}|${label}`;
      if (key === lastWorldKey) return;
      lastWorldKey = key;
      chip.querySelector('.world-chip-name').textContent = label;
      chip.classList.toggle('is-empty', !id);
    }

    /* --- keys -------------------------------------------------------------- */
    function workspaceButtons() {
      return Array.from(doc.querySelectorAll('.workspace-nav .workspace-btn[data-workspace]'))
        .filter(button => !button.disabled && !button.hidden);
    }
    function typingContext(target) {
      if (!target || target.nodeType !== 1) return false;
      return target.matches('input, textarea, select, [contenteditable="true"]') || target.isContentEditable;
    }
    function dialogOpen() {
      // A native <dialog> (Find places, Saved views, the gallery) is a modal
      // too: a letter typed in it must not open a map tool behind it.
      return !!doc.querySelector('.modal:not(.hidden), dialog[open], .app-settings:not([hidden]), body.layout-drawer-open, .cmdk:not([hidden])');
    }
    function onKeydown(event) {
      const meta = event.metaKey || event.ctrlKey;
      if (meta && !event.shiftKey && !event.altKey && (event.key === 'k' || event.key === 'K')) {
        event.preventDefault();
        togglePalette();
        return;
      }
      // Ctrl/⌘ 1-5: the workspaces in the rail's order, as a creative
      // app's numbered workspaces. Read by position on the keyboard, so a
      // layout whose digits need Shift still has them.
      const digit = /^Digit([1-9])$/.exec(event.code || '');
      if (meta && digit && !event.shiftKey && !event.altKey && !dialogOpen()) {
        const button = workspaceButtons()[Number(digit[1]) - 1];
        if (button) {
          event.preventDefault();
          button.click();
          return;
        }
      }
      if (event.key === 'Escape') {
        if (cheat?.isOpen()) { showCheat(false); return; }
        if (messages?.isOpen()) { showMessages(false); return; }
        // Focus inside the menu goes back to the chip rather than to the page.
        if (chipMenu && !chipMenu.hidden) closeChipMenu({ restoreFocus: true });
        return;
      }
      if (meta || event.altKey) return;
      if (typingContext(event.target) || dialogOpen()) return;
      if (event.key === '?') { event.preventDefault(); showCheat(); return; }
      // "/" goes to the Library's search, as it goes to a search box in a
      // code host or a mail client.
      if (event.key === '/' && doc.getElementById('tab-archive')?.classList.contains('active')) {
        const search = doc.getElementById('library-search');
        if (search?.getClientRects().length) {
          event.preventDefault();
          search.focus();
          search.select();
          return;
        }
      }
      const onMap = doc.body.dataset.activeWorkspace === 'world'
        && doc.getElementById('tab-studio')?.classList.contains('active');
      if (!onMap || !activeWorld()) return;
      // While the Sculptor is open its own letters win (editor.js ownsKey).
      if (win?.mapEditor?.ownsKey?.(event)) return;
      const key = event.key.toLowerCase();
      const tool = key && [...keyOf].find(([, used]) => used === key);
      if (!tool) return;
      const button = doc.getElementById(tool[0]);
      if (!button || button.disabled) return;
      event.preventDefault();
      button.click();
    }

    function decorateTooltips() {
      MAP_TOOLS.forEach(([id, label]) => {
        const key = keyOf.get(id);
        const button = doc.getElementById(id);
        if (!button || button.dataset.keyDecorated === (key || '-')) return;
        // The tip as the button had it before any key was added to it.
        if (button.dataset.keyBase == null) {
          if (!key) return;
          button.dataset.keyBase = button.getAttribute('data-tip') || button.getAttribute('title') || label;
          button.removeAttribute('title');
        }
        button.dataset.keyDecorated = key || '-';
        const base = button.dataset.keyBase;
        button.setAttribute('data-tip', key
          ? uiText('{tip}  ·  key {key}', { tip: uiText(base), key: key.toUpperCase() }) : base);
      });
    }

    /* The keys, grouped by where they work, in the reader's language and
       with this computer's own modifier: ⌘ on a Mac, Ctrl elsewhere. */
    const MAC = /Mac|iPhone|iPad/.test(String(win.navigator?.platform || win.navigator?.userAgent || ''));
    const mod = key => (MAC ? `⌘${key}` : `Ctrl+${key}`);
    function cheatGroups() {
      return [
        ['Anywhere', [
          [mod('K'), 'Command palette'],
          [mod('1–5'), workspaceButtons().map(button => uiText(WORKSPACES[button.dataset.workspace]
            || button.textContent.trim())).join(' · ') || 'Workspaces'],
          [mod(','), 'App settings'],
          ['?', 'Keyboard shortcuts'],
          ['Esc', 'Close panels and tips'],
        ]],
        ['On the map', MAP_TOOLS
          .map(([id, label]) => [(keyOf.get(id) || '').toUpperCase(), label, id])],
        ['While sculpting', [
          ['[ ]', 'Smaller or larger brush'],
          [MAC ? '⇧[ ⇧]' : 'Shift+[ ]', 'Weaker or stronger brush'],
        ]],
        ['In the Library', [['/', 'Search worlds'], ['← → ↑ ↓', 'Move between worlds']]],
        ['In App settings', [[mod('F'), 'Find a setting']]],
      ];
    }
    /* A small modal sheet over the desk: a title, a close button, and a
       body its caller fills. The shortcut sheet and the session's messages
       are both one of these. */
    function makeSheet(id, title, closeLabel, extraClass) {
      const root = doc.createElement('div');
      root.className = `cmdk cmdk-cheat ${extraClass}`;
      root.hidden = true;
      root.setAttribute('role', 'dialog');
      root.setAttribute('aria-modal', 'true');
      root.setAttribute('aria-labelledby', `${id}-title`);
      const box = doc.createElement('div');
      box.className = 'cmdk-box cmdk-cheat-box';
      const head = doc.createElement('div');
      head.className = 'cmdk-cheat-head';
      const heading = doc.createElement('h2');
      heading.id = `${id}-title`;
      heading.textContent = uiText(title);
      const close = doc.createElement('button');
      close.type = 'button';
      close.className = 'icon-btn cmdk-cheat-close';
      close.setAttribute('data-panel-close', '');
      close.setAttribute('aria-label', uiText(closeLabel));
      close.textContent = '×';
      head.append(heading, close);
      const body = doc.createElement('div');
      body.className = 'cmdk-sheet-body';
      box.append(head, body);
      root.appendChild(box);
      let returnFocus = null;
      const sheet = {
        root, body,
        isOpen: () => !root.hidden,
        toggle(force) {
          const open = force == null ? root.hidden : !!force;
          if (open === !root.hidden) return;
          root.hidden = !open;
          if (open) {
            returnFocus = doc.activeElement;
            close.focus();
          } else {
            returnFocus?.focus?.({ preventScroll: true });
            returnFocus = null;
          }
        },
      };
      close.addEventListener('click', () => sheet.toggle(false));
      root.addEventListener('click', event => { if (event.target === root) sheet.toggle(false); });
      // A modal keeps focus inside itself, cycling through its buttons.
      root.addEventListener('keydown', event => {
        if (event.key !== 'Tab') return;
        const stops = Array.from(root.querySelectorAll('button:not([disabled])'));
        event.preventDefault();
        const at = stops.indexOf(doc.activeElement);
        const next = (at + (event.shiftKey ? -1 : 1) + stops.length) % stops.length;
        (stops[at < 0 ? 0 : next] || close).focus();
      });
      doc.body.appendChild(root);
      return sheet;
    }

    /* The tool waiting for its new key while the sheet listens, if any. */
    let rebinding = null;
    function fillCheat() {
      cheat.body.replaceChildren();
      cheatGroups().forEach(([group, rows]) => {
        const heading = doc.createElement('h3');
        heading.className = 'cmdk-cheat-group';
        heading.textContent = uiText(group);
        const grid = doc.createElement('dl');
        grid.className = 'cmdk-cheat-grid';
        rows.forEach(([key, label, toolId]) => {
          const dt = doc.createElement('dt');
          const kbd = doc.createElement('kbd');
          kbd.textContent = toolId && rebinding === toolId ? '…' : (key || '—');
          if (toolId) {
            // A map key is a button: press it, then the new key.
            const change = doc.createElement('button');
            change.type = 'button';
            change.className = 'cmdk-key-btn';
            change.dataset.rebindTool = toolId;
            change.setAttribute('aria-pressed', String(rebinding === toolId));
            change.setAttribute('aria-label', uiText('Change the key for {tool}').replace('{tool}', uiText(label)));
            change.appendChild(kbd);
            change.addEventListener('click', () => startRebinding(toolId));
            dt.appendChild(change);
          } else {
            dt.appendChild(kbd);
          }
          const dd = doc.createElement('dd');
          dd.textContent = uiText(label);
          grid.append(dt, dd);
        });
        cheat.body.append(heading, grid);
        if (group !== 'On the map') return;
        const tools = doc.createElement('div');
        tools.className = 'cmdk-keys-tools';
        const said = doc.createElement('p');
        said.className = 'cmdk-cheat-note cmdk-keys-status';
        said.setAttribute('aria-live', 'polite');
        said.textContent = cheat.status || uiText('Click a map key to change it.');
        const reset = doc.createElement('button');
        reset.type = 'button';
        reset.className = 'btn btn-ghost btn-sm';
        reset.dataset.resetMapKeys = '';
        reset.textContent = uiText('Reset map keys');
        reset.disabled = !Object.keys(savedKeys).length;
        reset.addEventListener('click', () => {
          rebinding = null;
          saveKeys({});
          cheat.status = uiText('Map keys are back to their defaults.');
          fillCheat();
          cheat.body.querySelector('.cmdk-key-btn')?.focus();
        });
        tools.append(said, reset);
        cheat.body.appendChild(tools);
      });
      const note = doc.createElement('p');
      note.className = 'cmdk-cheat-note';
      note.textContent = uiText('Map keys work on the Map while you are not typing.');
      cheat.body.appendChild(note);
    }
    const toolLabel = id => uiText((MAP_TOOLS.find(row => row[0] === id) || [])[1] || id);
    function startRebinding(toolId) {
      rebinding = rebinding === toolId ? null : toolId;
      cheat.status = rebinding
        ? `${uiText('Press the new key for {tool}.').replace('{tool}', toolLabel(toolId))} ${uiText('Esc cancels; Delete leaves it without a key.')}`
        : '';
      fillCheat();
      cheat.body.querySelector(`[data-rebind-tool="${toolId}"]`)?.focus();
    }
    /* The key pressed while a tool waits for one. Returns true when the
       sheet used the press. */
    function rebindPress(event) {
      if (!rebinding || !cheat?.isOpen()) return false;
      if (['Shift', 'Control', 'Alt', 'Meta', 'Tab'].includes(event.key)) return false;
      event.preventDefault();
      event.stopPropagation();
      const toolId = rebinding;
      if (event.key === 'Escape') {
        rebinding = null;
        cheat.status = '';
      } else {
        const key = event.key === 'Backspace' || event.key === 'Delete' ? '' : event.key.toLowerCase();
        const done = event.metaKey || event.ctrlKey || event.altKey
          ? { ok: false, reason: 'unbindable' } : bindKey(savedKeys, toolId, key);
        if (done.ok) {
          rebinding = null;
          saveKeys(done.saved);
          cheat.status = key
            ? uiText('{tool} now opens with {key}.').replace('{tool}', toolLabel(toolId)).replace('{key}', key.toUpperCase())
            : uiText('{tool} has no key now.').replace('{tool}', toolLabel(toolId));
        } else if (done.reason === 'taken') {
          cheat.status = uiText('{key} already opens {tool}. Change that one first, or press another key.')
            .replace('{key}', key.toUpperCase()).replace('{tool}', toolLabel(done.conflict));
        } else {
          cheat.status = uiText('That key cannot open a map tool. Press a letter, a digit or a sign without Shift.');
        }
      }
      fillCheat();
      cheat.body.querySelector(`[data-rebind-tool="${toolId}"]`)?.focus();
      return true;
    }

    function showCheat(force) {
      if (!cheat) {
        cheat = makeSheet('cmdk-cheat', 'Keyboard shortcuts', 'Close keyboard shortcuts', 'is-keys');
        cheat.root.addEventListener('keydown', rebindPress);
      }
      const opening = force == null ? !cheat.isOpen() : !!force;
      if (opening && !cheat.isOpen()) {
        rebinding = null;
        cheat.status = '';
        fillCheat();
      }
      if (!opening) rebinding = null;
      cheat.toggle(force);
    }

    /* What CartoVox said this session, newest first: a message that faded
       while the author looked elsewhere is not lost (interaction-state.js
       keeps the log). */
    let messages = null;
    function showMessages(force) {
      if (!messages) messages = makeSheet('cmdk-messages', 'Messages from this session', 'Close messages', 'is-messages');
      const rows = (win.AtlasInteractionState?.notices?.() || []).reverse();
      messages.body.replaceChildren();
      if (!rows.length) {
        const empty = doc.createElement('p');
        empty.className = 'cmdk-cheat-note';
        empty.textContent = uiText('Nothing has been said yet this session.');
        messages.body.appendChild(empty);
      }
      const list = doc.createElement('ol');
      list.className = 'cmdk-messages';
      rows.forEach(row => {
        const item = doc.createElement('li');
        item.className = `cmdk-message is-${row.kind}`;
        const head = doc.createElement('p');
        head.className = 'cmdk-message-head';
        const kind = doc.createElement('span');
        kind.className = 'cmdk-message-kind';
        kind.textContent = row.label;
        const stamp = doc.createElement('time');
        const at = new Date(row.at);
        stamp.dateTime = at.toISOString();
        stamp.textContent = at.toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' });
        head.append(kind, stamp);
        item.appendChild(head);
        [['strong', row.title], ['p', row.detail], ['p', row.recovery]].forEach(([tag, text]) => {
          if (!text) return;
          const node = doc.createElement(tag);
          node.textContent = text;
          item.appendChild(node);
        });
        list.appendChild(item);
      });
      if (rows.length) messages.body.appendChild(list);
      messages.toggle(force);
    }

    /* --- rail search button ---------------------------------------------- */
    function ensureRailButton() {
      const header = doc.querySelector('.app-header');
      if (!header) return;
      // The logo is the shipped search button. Legacy pages without it
      // retain their separate entry, without adding one to this rail.
      const shipped = header.querySelector('#rail-search, .rail-search');
      if (shipped) {
        if (!shipped.dataset.wired) {
          shipped.dataset.wired = '1';
          shipped.addEventListener('click', () => openPalette());
        }
        return;
      }
      const button = doc.createElement('button');
      button.type = 'button';
      button.className = 'rail-search';
      button.setAttribute('data-tip', uiText('Go anywhere · ⌘K'));
      button.setAttribute('aria-label', uiText('Open the command palette'));
      const icon = doc.createElement('span');
      icon.className = 'rail-search-icon';
      const text = doc.createElement('span');
      text.textContent = uiText('Search');
      button.append(icon, text);
      button.addEventListener('click', () => openPalette());
      const nav = header.querySelector('.workspace-nav');
      if (nav) header.insertBefore(button, nav); else header.appendChild(button);
    }

    /* --- the title block: one sliding underline, and a meta cell -------- */
    /* The active section's brass rule is a single element that travels
       between tabs, so a section change reads as one motion. The meta cell
       carries section-level context such as the library count. Map scale
       stays in the map dock, where it remains available in fullscreen; it
       should not be repeated in the global navigation row. */
    let slider = null;
    let metaCell = null;
    let lastMetaText = null;
    function syncUnderline() {
      const tabs = doc.querySelector('.context-nav-row .nav-tabs');
      if (!tabs) return;
      if (!slider) {
        slider = doc.createElement('span');
        slider.className = 'nav-tabs-slider';
        slider.setAttribute('aria-hidden', 'true');
        tabs.appendChild(slider);
        tabs.classList.add('has-slider');
      }
      const active = tabs.querySelector('.tab-btn.active');
      if (!active || active.offsetParent === null || win.innerWidth < 821) {
        slider.style.opacity = '0';
        return;
      }
      const inset = 13;
      slider.style.transform = `translateX(${active.offsetLeft + inset}px)`;
      slider.style.width = `${Math.max(0, active.offsetWidth - inset * 2)}px`;
      slider.style.opacity = '1';
    }
    function syncMeta() {
      const slot = doc.querySelector('.context-nav-slot');
      if (!slot) return;
      if (!metaCell) {
        metaCell = doc.createElement('span');
        metaCell.className = 'sheet-meta';
        slot.prepend(metaCell);
      }
      let text = '';
      if (doc.getElementById('tab-archive')?.classList.contains('active')) {
        const count = worlds().length;
        text = !count ? '' : count === 1 ? uiText('1 world')
          : uiText('{count} worlds').replace('{count}', String(count));
      }
      if (text === lastMetaText) return;
      lastMetaText = text;
      metaCell.textContent = text;
      metaCell.hidden = !text;
    }

    /* The page's title, and in the desktop app the window's, name the open
       world and the workspace ("Aldermere · World"), as an editor's title
       bar names its document. The installed app adds its own name. */
    let lastTitle = null;
    function syncTitle() {
      const id = activeWorld();
      const world = worlds().find(row => row.id === id);
      const name = world?.name || '';
      const space = WORKSPACES[doc.body?.dataset?.activeWorkspace] || '';
      // A build in the dock leads the title, so a tab or a window in the
      // background says how far it has got, and a tick when it is done.
      const base = [name, space ? uiText(space) : ''].filter(Boolean).join(' · ');
      const mark = buildMark();
      const label = mark && base ? `${mark} ${base}` : (mark || base);
      if (label === lastTitle) return;
      lastTitle = label;
      doc.title = label ? `${label} — CartoVox` : 'CartoVox';
      win.pywebview?.api?.set_window_title?.(label)?.catch?.(() => {});
    }
    function buildMark() {
      if (!doc.body?.classList.contains('has-generation-dock')) return '';
      const dock = doc.getElementById('generation-dock');
      if (!dock || dock.hidden) return '';
      if (dock.classList.contains('is-done')) return '✓';
      if (doc.getElementById('dock-spinner')?.classList.contains('hidden')) return '';
      const percent = Number(doc.getElementById('dock-progress-bar')?.parentElement?.getAttribute('aria-valuenow'));
      return Number.isFinite(percent) ? `${Math.round(percent)}%` : '';
    }

    function tick() {
      syncTitle();
      syncChip();
      syncUnderline();
      syncMeta();
      decorateTooltips();
    }

    function init() {
      if (active) return;
      active = true;
      ensureRailButton();
      ensureChip();
      doc.addEventListener('keydown', onKeydown);
      tick();
      pollTimer = win.setInterval(tick, 1200);
      doc.addEventListener('click', event => {
        if (event.target?.closest?.('.tab-btn, .workspace-btn')) win.requestAnimationFrame(() => { syncUnderline(); syncMeta(); syncTitle(); });
      });
      win.addEventListener('resize', () => syncUnderline());
      // The chip was named before the reader's language loaded: say it again
      // in that language now, not at the next poll.
      win.addEventListener('atlas:interface-language-changed', () => {
        chip?.querySelector('.world-chip-button')?.setAttribute('data-tip', uiText('Switch world'));
        tick();
      });
    }
    function dispose() {
      if (!active) return;
      active = false;
      doc.removeEventListener('keydown', onKeydown);
      win.clearInterval(pollTimer);
      closePalette();
    }

    /* What the palette would list for a query, read from the page as it is
       now: [{id, label, group}] best first. */
    async function find(query) {
      await ensureFeatures();
      all = catalogue();
      return search(query).map(({ cmd, group }) => ({ id: cmd.id, label: cmd.label, group }));
    }

    return Object.freeze({ init, dispose, open: openPalette, close: closePalette, catalogue, find, showCheat, showMessages });
  }

  const api = { create: createApi, score, rank, normal, MAP_TOOLS, KEY_STORE, mapKeys, bindKey };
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
