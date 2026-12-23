/* CartoVox command surface.

   Three things that make the desk feel like one instrument:

     * the command palette (⌘K / Ctrl+K), always on screen as the ask bar
       in the section bar: type a noun ("rivers", a place's name) or a verb
       ("rename", "export pdf") to reach any section, saved world, map view
       (with a picture of it), named place, map tool, export, setting or
       named control;
     * the world switcher chip in the section bar: which world is open, and
       a menu to change it without leaving the workspace;
     * single-key shortcuts for the map tools, with a cheat sheet on `?`
       that leads with the ten worth knowing and folds the rest by area.

   Everything here dispatches to controls that already exist -- it clicks,
   switches tabs and reveals -- so no feature gains a second implementation.
   DOM-only; nothing is read from storage except the palette's recent list. */
(function (root, factory) {
  'use strict';
  const node = typeof module !== 'undefined' && module.exports;
  const design = node ? require('./manuscript-design.js') : root.AtlasManuscriptDesign;
  const features = node ? () => require('./command-features.js') : () => root.AtlasCommandFeatures || null;
  const lists = node ? () => require('./command-actions.js') : () => root.AtlasCommandActions || null;
  const api = factory(design, features, lists);
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasCommand = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function (design, features, lists) {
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
    create: 'Create', world: 'World', write: 'Write', home: 'Library', discover: 'Discover', make: 'Make',
  });
  const TAB_LABELS = Object.freeze({
    explorer: 'Brief', history: 'Deep Time', studio: 'Map',
    atlas: 'Atlas', travel: 'Travel', campaign: 'Campaign', chronicle: 'Chronicle',
    dossier: 'Compendium', manuscript: 'Manuscript', archive: 'Library', settings: 'Advanced settings',
    'region-project': 'Working maps', scenes: 'Scene Studio',
  });
  /* Words a section still answers to that its label no longer says: the
     Compendium was called the Codex, so "codex" still finds it. */
  const TAB_KEYWORDS = Object.freeze({
    dossier: 'codex lore encyclopedia',
    scenes: 'scene maps scenes encounter battlemap settlement interior dungeon map',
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
    ['btn-map-measure', 'Measure distance', 'm', 'profile cutaway block viewshed cross-section'],
    ['btn-lore-overlay', 'Landmarks and routes', 'l'],
    ['btn-deposits', 'Deposits: metals, gems, minerals, oil and gas', 'o'],
    ['btn-climate-explain', 'Explain climate here', 'c'],
    ['btn-region-lens', 'Area preview or zoom to a spot', 'r', 'close-up regional lens closer look zoom area'],
    ['btn-climate-lab', 'Climate', 'k'],
    ['btn-weather-year', 'Weather year', 'y'],
    ['btn-day-night', 'Sky & planet', null,
      'day and night daylight sunrise sunset twilight terminator polar day polar night midnight sun sky eclipses stars '
      + 'orrery planets second sun rings night sky'],
    ['btn-director-audit', 'Tectonics audit', 't'],
    ['btn-erosion-lab', 'Erosion Lab', 'e'],
    ['btn-coast-lab', 'Coast Lab: what the sea did to the coasts', null,
      'coast coastline shore sea waves wear erosion bays capes cliffs fjords estuary depth bathymetry sea level cross-section'],
    ['btn-slope-detail', 'Slope Detail Curve: finer cells where the ground is steep', null,
      'slope detail curve finer cells steep cliffs canyons gorges coasts shoreline resolution grain flat world ringworld'],
    ['btn-cataclysm-lab', 'Cataclysm Lab', null,
      'disaster cataclysm volcano supervolcano eruption ash volcanic winter asteroid meteor impact crater earthquake quake megathrust tsunami flood sea level rise'],
    ['btn-ruin-home', 'Ruined home', null,
      'ruins scorched ash wasteland recovering home fall'],
    ['btn-report-map', 'Report this map', null],
    ['btn-open-sculptor', 'Sculpt terrain', 's'],
    ['btn-open-render', 'Render Studio', 'n', 'edit artwork oblique relief colours colors layered export psd photoshop your fonts'],
    ['btn-toggle-map-library', 'Map library', 'b'],
    ['btn-toggle-world-panel', 'World details panel', 'w'],
    ['btn-export-dropdown', 'Export menu', 'x'],
    ['btn-map-minimap', 'Minimap', 'i'],
    ['btn-map-split', 'Split view', 'v', 'compare two maps side by side swipe'],
    ['btn-map-timeline', 'Time strip', 'h'],
    ['btn-map-hd', 'Detail preview', 'd', 'add terrain detail finer hd region'],
    ['btn-map-grid', 'Map grid', 'g', 'hex hexes hexcrawl hex grid graticule'],
    ['btn-map-true-size', 'True size: real places at their real size', null,
      'true size real scale compare earth europe britain japan mediterranean usa america texas australia india france italy how big'],
    // R is the Close-up; U was the free letter nearest at hand.
    ['btn-map-rivers', 'Rivers shown or hidden', 'u', 'hide rivers show rivers streams'],
    ['btn-planet-advisor', 'Planet Advisor', 'a'],
    ['btn-regions', 'Regions: draw your own and edit the natural ones', null,
      'regions region west coast cultural political historical informal lasso polygon brush paint natural regions physiography rename merge split hide'],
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
    // These used to be discovered only after Tools had mounted. Keep their
    // menu: IDs as aliases for native calls and previously used commands.
    ['btn-add-hotspot', 'Hotspot', null, 'link this place pin scene article chapter'],
    ['btn-continents', 'Continents & regions', null, 'continents and regions local maps'],
    ['btn-atlas-rectangle', 'Atlas plate frame', null, 'frame an area corners'],
    ['btn-saved-child-maps', 'Working maps', null, 'saved child maps submaps'],
    ['btn-turn-world', 'Turn view', null, 'turn the world rotate meridian'],
    ['btn-open-voxels', '3D terrain', null, 'landscape voxel model planet'],
    ['btn-flat-explore3d', 'Explore in 3D', null, 'fly over in 3D flat world'],
    ['btn-ringworld-arch', 'View the Arch', null, 'look up at the arch ringworld'],
    ['world-sketch-toggle', 'Sketches', null, 'sketch drawing overlay'],
    ['btn-vector-editor', 'Edit vectors', null, 'vector editor bezier nodes'],
    ['btn-contagion-map', 'Contagion map', null, 'spread map diffusion'],
  ].map(Object.freeze));

  // The button is still the sole owner of its state and click behaviour.
  // Consult it at use time: a different map can change the available tools.
  const PICK_MODES = Object.freeze({
    'btn-add-hotspot': 'Hotspot',
    'btn-atlas-rectangle': 'Atlas plate frame',
    'btn-turn-world': 'Turn view',
    'btn-region-lens': 'Area preview',
    'btn-climate-explain': 'Explain climate',
  });
  const TOOL_INDEX = new Map(MAP_TOOLS.map(([id, label, shortcut, keywords]) => [id, Object.freeze({
    id, label, shortcut, keywords: keywords || '', mode: PICK_MODES[id] || '',
    previousId: 'menu:' + id, commandId: 'tool:' + id,
  })]));
  function mapCommand(id, button) {
    const item = TOOL_INDEX.get(id);
    if (!item) return null;
    const caption = button?.dataset?.i18n || button?.getAttribute?.('aria-label');
    const alias = globalThis.AtlasSurfaceRegistry?.get?.(item.commandId)?.label;
    const aliases = [...new Set([item.label.split(':')[0], caption, alias].filter(Boolean))];
    const available = Boolean(button && !button.disabled && !button.hidden
      && button.getAttribute('aria-disabled') !== 'true' && !button.classList.contains('hidden'));
    const panel = button?.getAttribute?.('aria-controls')?.split(/\s+/)[0];
    const scope = globalThis.AtlasWorldWorkspace?.TOOL_SCOPES?.[panel]?.kind
      || (id === 'btn-vector-editor' || id === 'world-sketch-toggle' ? 'drawing' : 'view');
    const destination = id === 'btn-political-hierarchy' ? 'dossier'
      : id === 'btn-saved-child-maps' ? 'region-project' : panel || 'studio';
    return { ...item, aliases, available, scope, destination, effect: button?.dataset?.keyBase
      || button?.getAttribute?.('data-tip') || button?.getAttribute?.('title') || '' };
  }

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
    // A row folded under a grouped result (command-actions.js: the nine
    // projections under one) answers only to its own name.
    if (cmd.onlyByName && Math.max(...cmd.onlyByName.map(name => score(query, name, { loose: false }))) < 60) {
      return 0;
    }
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
    // Whether the reader moved the cursor with the arrows since they last
    // typed: only then does a late answer keep it where they put it.
    let cursorMoved = false;
    let chip = null;
    let chipMenu = null;
    let askBar = null;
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

    function go(tab) { return g('switchTab')?.(tab); }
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
          saved = `${uiText('Saved')} ${new Date(stamp * 1000).toLocaleDateString(globalThis.AtlasInterfaceLanguage?.locale?.(), { dateStyle: 'medium' })}`;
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
    const NOT_CAPTION = '.hint-mark, .ui-tip, select, datalist, textarea, .world-dock-label-short';
    /* Read from the control itself, not a copy: a deep copy of a section
       holding pictures fetched them, and the first ⌘K fetched seven of
       Create's "What to make" pictures from its keywords' copy. */
    function plainCaption(node) {
      const parts = [];
      const read = parent => {
        for (const child of parent?.childNodes || []) {
          if (child.nodeType === 3) parts.push(child.nodeValue);
          else if (child.nodeType === 1 && !child.matches?.(NOT_CAPTION)) read(child);
        }
      };
      read(node);
      return parts.join('').replace(/\s+/g, ' ').trim();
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
        // The Scene Studio tab is listed once, as the studio.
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

    /* Each map as the Map layers drawer shows it: a picture of this world's
       own map (map-catalog.js thumbnailUrl), its plain line, and where it
       sits ("World · Map · Climate & seasons"). Its description and the
       catalogue's search words ("rain" for rainfall) are what it answers to. */
    function mapViewCommands() {
      const views = Array.isArray(appState().mapCatalog) ? appState().mapCatalog : [];
      const groups = new Map((appState().mapCatalogGroups || []).map(group => [group.id, group.title]));
      const thumbnail = globalThis.AtlasMapCatalog?.thumbnailUrl;
      return views.filter(view => view.available !== false).map(view => ({
        id: `view:${view.id}`, group: 'Map view',
        label: view.title || view.id,
        purpose: uiText(view.line || view.description || ''),
        hint: [uiText('World · Map'), groups.has(view.group) ? uiText(groups.get(view.group)) : '']
          .filter(Boolean).join(' · '),
        keywords: [view.keywords, view.search_terms, view.description].filter(Boolean).join(' '),
        thumb: thumbnail?.(activeWorld(), view) || '',
        // A map with no picture of its own shows its key's colours, as the
        // Map layers drawer does, so its row lines up with the rest.
        bands: globalThis.AtlasMapCatalog?.keyColours?.(view) || [],
        needsWorld: true,
        run: () => {
          win.AtlasSurfaceDepth?.instance?.revealEntry(`map:${view.id}`);
          go('studio');
          after(() => {
            // An open continent or region map takes the view when it has it.
            const near = win.AtlasContinentMaps?.instance;
            if (near?.isOpen?.() && near.showMapView(view.id, uiText(view.title || view.id))) return;
            g('selectMapView')?.(view.id);
          }, 60);
        },
      }));
    }

    /* The open world's named places (the Compendium's gazetteer index): a
       town, a range, a sea or the highest point, by its name. Read once per
       world in the background; the palette lists them when they arrive. */
    let places = { world: null, rules: null, rows: [], pending: null };
    function ensurePlaces() {
      const world = activeWorld();
      const rules = appState().mapCatalog?.find(row => row.id === 'species_ranges')?.dynamic
        ?.parameters?.find(row => row.key === 'species')?.rules_revision || '';
      if (!world || (places.world === world && places.rules === rules) || places.pending) return;
      places.pending = win.fetch(`/api/worlds/${encodeURIComponent(world)}/gazetteer`)
        .then(response => (response.ok ? response.json() : null))
        .then(data => {
          const rows = (Array.isArray(data?.entries) ? data.entries : [])
            .filter(row => row?.name && (row.kind === 'species' || (Number.isFinite(row.lat) && Number.isFinite(row.lon))));
          places = { world, rules, rows, pending: null };
          if (palette && !palette.hidden && normal(input.value)) {
            all = catalogue();
            render({ keepCursor: true });
          }
        })
        .catch(() => { places = { world, rules, rows: [], pending: null }; });
    }
    function placeCommands() {
      if (places.world !== activeWorld()) return [];
      return places.rows.map(row => {
        const located = row.kind !== 'species' && Number.isFinite(row.lat) && Number.isFinite(row.lon);
        const purpose = [row.ring_name, row.subtitle].filter(Boolean).join(' · ');
        return {
          id: `place:${row.id}`, group: row.kind === 'species' ? 'Species' : 'Place', label: row.name,
          // A species' name is the catalogue's ("Wolves"), a place's its own.
          ...(row.kind === 'species' ? { said: uiText(row.name) } : {}),
          purpose, tip: located ? uiText('Centre the map on this place.') : uiText('Read the Compendium page for {name}.', {name: uiText(row.name)}),
          hint: row.kind_label || '',
          keywords: [row.search || '', row.ring_name || ''].filter(Boolean).join(' '),
          needsWorld: true,
          preview: { kind: row.kind_label, title: row.name, subtitle: purpose, lat: row.lat, lon: row.lon },
          run: () => (located ? showPlace(row.lat, row.lon, row.ring_id, { label: row.name, detail: row.subtitle || '' }) : openDossier(row.id)),
          runLabel: located ? 'Show on map' : 'Open',
          // ⇧↵ opens its page in the Compendium; ↵ flies the map there.
          alt: located ? () => openDossier(row.id) : null,
          altLabel: 'Open its page',
        };
      });
    }
    async function showPlace(lat, lon, ringId = '', marker = null) {
      go('studio');
      const activeRing = appState().activeWorldData?.ring_system?.active_ring_id || '';
      if (ringId && ringId !== activeRing && win.AtlasFlatWorldMap?.instance?.switchRing) {
        try { await win.AtlasFlatWorldMap.instance.switchRing(ringId); } catch (_) { /* keep going */ }
      }
      after(() => {
        if (typeof appActions !== 'undefined') appActions.focusWorldMapCoordinate(lat, lon, 'relief', true, marker);
      }, 120);
    }
    function openDossier(id) {
      if (typeof appActions !== 'undefined') appActions.openGazetteerEntry(id);
    }

    /* Everything else the open world holds, searched by the server
       (world/omni_search.py): the author's chapters at the passage, the
       Chronicle's events, the Underworld, the streets, inns and shops of
       their cities, characters, lore, saved views and story canvases. Asked
       a moment after the typing stops, the earlier question cancelled, so
       the commands above answer at once and these join them. */
    const FOUND_GROUPS = Object.freeze({
      places: 'Place', species: 'Species', underworld: 'Underworld', city: 'In the cities',
      characters: 'Character', realms: 'Realms and peoples', faiths: 'Faith', magic: 'Magic or law',
      factions: 'Faction', lore: 'Your lore', chronicle: 'Chronicle', manuscript: 'Manuscript',
      views: 'Saved view', canvases: 'Story canvas', tags: 'Tag',
    });
    const FOUND_DELAY_MS = 110;
    /* Not `found`: a search's own rows are called that, and hid this one from
       the "Searching this world…" line, which was never shown. */
    let answers = { query: '', world: null, rows: [], busy: false };
    let foundTimer = 0;
    let foundAbort = null;
    let foundTicket = 0;
    function askWorld(query) {
      win.clearTimeout(foundTimer);
      foundAbort?.abort?.();
      foundAbort = null;
      const world = activeWorld();
      const words = String(query || '').trim();
      const ticket = ++foundTicket;
      if (!world || normal(words).length < 2) {
        answers = { query: words, world, rows: [], busy: false };
        return;
      }
      // A query that only grows keeps the answers it had until the new ones
      // come, so the list does not blink at every letter.
      const keep = answers.world === world && answers.query && words.startsWith(answers.query);
      answers = { query: words, world, rows: keep ? answers.rows : [], busy: true };
      foundTimer = win.setTimeout(() => {
        const controller = typeof win.AbortController === 'function' ? new win.AbortController() : null;
        foundAbort = controller;
        const address = `/api/worlds/${encodeURIComponent(world)}/omni-search?${new URLSearchParams({ q: words, limit: '40' })}`;
        Promise.resolve(win.fetch(address, controller ? { signal: controller.signal } : {}))
          .then(response => (response?.ok ? response.json() : null))
          .then(data => {
            if (ticket !== foundTicket) return;
            answers = { query: words, world, rows: Array.isArray(data?.results) ? data.results : [], busy: false };
            showAnswers();
          })
          .catch(() => {
            if (ticket !== foundTicket) return;
            answers = { ...answers, busy: false };
            showAnswers();
          });
      }, FOUND_DELAY_MS);
    }
    /* Return pressed before the world has answered: with nothing but the App
       settings offer listed, it waits for the answer (a cold search of a large
       world takes seconds) and opens what was found. */
    let heldRun = null;
    const onlySettingsOffer = () => items.length === 1 && items[0].id === 'settings:find';
    function runTyped(options) {
      if (answers.busy && !cursorMoved && onlySettingsOffer()) heldRun = options;
      else runCursor(options);
    }
    function showAnswers() {
      if (!palette || palette.hidden) return;
      render({ keepCursor: true });
      const held = heldRun;
      heldRun = null;
      if (held) runCursor(held);
    }
    /* Read the world's search as the palette opens (once a world), so the
       first word typed is answered at once. */
    let warmed = null;
    function warmWorld() {
      const world = activeWorld();
      if (!world || warmed === world) return;
      warmed = world;
      Promise.resolve(win.fetch(`/api/worlds/${encodeURIComponent(world)}/omni-search?warm=1`))
        .catch(() => { warmed = null; });
    }
    function foundCommands() {
      if (!answers.rows.length || answers.world !== activeWorld()) return [];
      return answers.rows.map(row => {
        const target = row.open || {};
        const located = Number.isFinite(row.lat) && Number.isFinite(row.lon);
        const ringId = row.ring_id || target.ring_id || '';
        const ringName = row.ring_name || target.ring_name || '';
        const purpose = [ringName, row.subtitle, ...(row.tags || []).map(name => `#${name}`)].filter(Boolean).join(' · ');
        // A place flies the map there, as the gazetteer's rows always have;
        // anything else opens where it is kept.
        const place = target.type === 'gazetteer' && located;
        return {
          id: `find:${row.id}`, group: FOUND_GROUPS[row.group] || 'Your lore', label: row.title,
          tip: uiText(place ? 'Centre the map on this place.' : 'Open this result where it is kept in your world.'),
          purpose, hint: row.kind_label || '',
          found: Number(row.quality) || 1, needsWorld: true,
          gazetteerId: target.type === 'gazetteer' ? target.id : '',
          preview: { kind: row.kind_label, title: row.title, subtitle: purpose, snippet: row.snippet,
            lat: row.lat, lon: row.lon, near: row.near },
          run: () => (place ? showPlace(row.lat, row.lon, ringId, { label: row.title, detail: row.subtitle || '' }) : openFound(target)),
          runLabel: place ? 'Show on map' : 'Open',
          alt: place ? () => openFound(target) : located ? () => showPlace(row.lat, row.lon, ringId, { label: row.title, detail: row.subtitle || '' }) : null,
          altLabel: place ? 'Open its page' : 'Show on map',
        };
      });
    }
    function openFound(target) {
      if (typeof appActions === 'undefined') return null;
      if (target.type === 'gazetteer') return appActions.openGazetteerEntry(target.id);
      return appActions.openSearchResult?.(target);
    }

    /* The tools this author has never used (untried-tools.js): after the
       first session they leave the map and are offered here and in Help. */
    function untriedCommands() {
      // `untriedToolsDomain` is app.js's top-level const, read by name.
      const domain = typeof untriedToolsDomain !== 'undefined' ? untriedToolsDomain : null;
      return (domain?.remaining?.() || []).map(task => ({
        id: `try:${task.id}`, group: 'Not tried yet', label: task.label,
        purpose: uiText(task.summary || ''),
        hint: uiText('Show me'),
        keywords: task.summary || '',
        run: () => domain.open(task.id),
      }));
    }

    function triggerTool(id) {
      const button = doc.getElementById(id);
      if (!mapCommand(id, button)?.available) return false;
      const depth = win.AtlasSurfaceDepth?.instance;
      if (depth?.hidesTool?.(id)) depth.revealEntry('tool:' + id);
      button.click();
      return true;
    }

    async function openTool(id) {
      // A cold World workspace may need to load scripts and construct its
      // buttons. Never race that work with an arbitrary timer.
      await go('studio');
      return triggerTool(id);
    }

    function toolCommands() {
      return MAP_TOOLS.flatMap(([id]) => {
        const button = doc.getElementById(id);
        const tool = mapCommand(id, button);
        // Only a mounted map can say which tools its shape supports.
        // A tool merely tucked into More or Other tools stays searchable.
        if (button?.classList.contains('world-task-action') && !tool.available) return [];
        const key = keyOf.get(id);
        const aliases = [...tool.aliases, ...aliasesOf(tool.commandId)];
        return [{
          id: tool.commandId, previousId: tool.previousId, group: 'Map tool', label: tool.label,
          hint: [uiText('World · Map'), uiText(win.AtlasWorldWorkspace?.SCOPE_NAMES?.[tool.scope] || ''), key ? 'Key ' + key.toUpperCase() : ''].filter(Boolean).join(' · '),
          keywords: tool.keywords,
          aliases: [...new Set(aliases.flatMap(name => [name, uiText(name)]))], feature: true,
          purpose: tool.effect.replace(/\s+·\s+key \S+$/, ''),
          needsWorld: true,
          run: () => openTool(id),
        }];
      });
    }

    // Studios, Sculptor tools and Make guides (command-features.js).
    function featureCommands() {
      return features()?.commands({ doc, win, go, after, click, uiText, plainCaption, purposeOf,
        keywords: TAB_KEYWORDS }) || [];
    }

    /* The palette's long lists load with its first opening
       (command-actions.js), each made from these helpers. */
    function listed(name) {
      return lists()?.[name]?.({ doc, win, go, after, click, advanced, revealBrief, showCheat, showMessages,
        uiText, plainCaption, purposeOf, g, aliases: aliasesOf, WORKSPACES, TAB_LABELS, TAB_OF_SECTION,
        MAP_TOOL_IDS: MAP_TOOLS.map(row => row[0]) }) || [];
    }

    /* A command is shown in the reader's language and found by its words
       in either language: "Planetenglobus" and "planet globe" both lead to
       the globe. A section's name is said part by part ("Welt · Karte"). */
    function said(cmd) {
      // A world's or a place's name is the author's, never a message.
      if (cmd.id.startsWith('world:') || cmd.id.startsWith('place:') || cmd.id.startsWith('find:')) return cmd;
      const parts = String(cmd.label).split(' · ');
      const words = parts.length === 2 && cmd.id.startsWith('go:')
        ? parts.map(part => uiText(part)).join(' · ') : uiText(cmd.label);
      if (words !== cmd.label) {
        cmd.said = words;
        cmd.aliases = [...(cmd.aliases || []), words];
      }
      return cmd;
    }

    function hiddenSurfaceCommands() {
      const depth = win.AtlasSurfaceDepth?.instance;
      const registry = win.AtlasSurfaceRegistry;
      if (!depth || !registry) return [];
      const maps = win.AtlasSurfaceCustomise?.mapRows(appState().mapCatalog) || [];
      return [...registry.ENTRIES, ...maps].filter(row => depth.hidesEntry(row.id)).map(row => ({
        id: `show:${row.id}`, group: 'Hidden tools',
        label: uiText('Show {tool}', { tool: uiText(row.label) }),
        aliases: [row.label], hint: uiText('Show these items for this session.'),
        needsWorld: ['world', 'write'].includes(win.AtlasSurfaceCustomise?.workspaceOf(row)),
        run: () => depth.openEntry(row.id, row.kind === 'codex'),
      }));
    }

    function catalogue() {
      return [
        ...hiddenSurfaceCommands(),
        ...sectionCommands(), ...listed('actionCommands'), ...listed('preferenceCommands'),
        ...worldCommands(), ...mapViewCommands(), ...placeCommands(), ...toolCommands(),
        ...featureCommands(), ...listed('menuCommands'), ...listed('extraCommands'),
        ...listed('exportCommands'), ...untriedCommands(),
        ...listed('controlCommands'), ...listed('manualCommands'),
      ].map(said);
    }

    /* The palette's other names for tools and its long lists load with its
       first opening (command-features.js, command-actions.js); until then,
       or offline, every section, world, map view and tool is still found by
       its caption. */
    async function ensureFeatures() {
      if (features() && lists()) return;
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
    let paletteBox = null;
    let preview = null;
    let footStatus = null;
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
      paletteBox = box;
      list = doc.createElement('div');
      list.className = 'cmdk-list';
      list.id = 'cmdk-results';
      list.setAttribute('role', 'listbox');
      list.setAttribute('aria-label', uiText('Results'));
      const foot = doc.createElement('div');
      foot.className = 'cmdk-foot';
      const keys = doc.createElement('span');
      keys.textContent = uiText('↑↓ move · ↵ run · ⌘K anywhere');
      // Whether the world's own search is still answering.
      footStatus = doc.createElement('span');
      footStatus.className = 'cmdk-foot-status';
      footStatus.setAttribute('role', 'status');
      foot.append(keys, footStatus);
      // The answer under the cursor, at more length: what it is, the words
      // around the match and, for a place, where it lies on the world.
      preview = doc.createElement('aside');
      preview.className = 'cmdk-preview';
      preview.hidden = true;
      preview.setAttribute('aria-label', uiText('Preview'));
      preview.addEventListener('click', event => {
        const action = event.target.closest('[data-preview-action]')?.dataset.previewAction;
        if (action) runCursor({ alt: action === 'alt' });
      });
      const body = doc.createElement('div');
      body.className = 'cmdk-body';
      body.append(list, preview);
      box.append(head, body, foot);
      palette.appendChild(box);
      palette.addEventListener('click', event => { if (event.target === palette) closePalette(); });
      input.addEventListener('input', () => {
        cursorMoved = false;
        heldRun = null;
        askWorld(input.value);
        render();
      });
      input.addEventListener('keydown', event => {
        if (event.key === 'ArrowDown') { event.preventDefault(); move(1); }
        else if (event.key === 'ArrowUp') { event.preventDefault(); move(-1); }
        else if (event.key === 'Enter') { event.preventDefault(); runTyped({ alt: event.shiftKey }); }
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
      const point = { lat, lon };
      const onDisc = globalThis.AtlasMapGeometry?.discPointText?.(point);
      const sheet = globalThis.AtlasFlatSheet;
      let shaped = onDisc || null;
      if (!shaped && sheet && Number(sheet.width_km) > 0 && Number(sheet.height_km) > 0) {
        const east = (lon + 180) / 360 * Number(sheet.width_km) - Number(sheet.width_km) / 2;
        const north = lat / 90 * (Number(sheet.height_km) / 2);
        const values = { east: Math.round(Math.abs(east)), north: Math.round(Math.abs(north)) };
        shaped = east >= 0
          ? (north >= 0
            ? uiText('{east} km east and {north} km north of the middle', values)
            : uiText('{east} km east and {north} km south of the middle', values))
          : (north >= 0
            ? uiText('{east} km west and {north} km north of the middle', values)
            : uiText('{east} km west and {north} km south of the middle', values));
      }
      return {
        id: 'goto:coordinates', group: 'Go to',
        label: shaped
          ? uiText('Go to {place}', { place: shaped })
          : uiText('Go to {lat}°{ns}, {lon}°{ew}', {
          lat: decimalText(Math.abs(lat).toFixed(2)), ns: lat < 0 ? uiText('S') : uiText('N'),
          lon: decimalText(Math.abs(lon).toFixed(2)), ew: lon < 0 ? uiText('W') : uiText('E') }),
        hint: 'Centre the map there and open the inspector', needsWorld: true,
        run: () => { go('studio'); after(() => g('focusCoordinate')?.(lat, lon), 120); },
      };
    }
    /* The commands a query finds, best first and grouped: the palette's
       list, and what the tests read. */
    function search(query) {
      const recent = readRecent().map(id => all.find(cmd => cmd.previousId === id)?.id || id);
      const hasWorld = !!activeWorld();
      const typed = Boolean(normal(query));
      // "rain" is a thing to look at, "export pdf" a thing to do: a noun
      // lifts maps, places and worlds above controls, a verb lifts actions
      // and tools (command-features.js weigh).
      const weigh = features()?.weigh || ((_query, _group, value) => value);
      let untriedShown = 0;
      // A workspace focus lifts its commands a little, and offers five in
      // an empty palette after the recent ones.
      const focus = globalThis.AtlasWorkspaceFocus?.instance || null;
      const favoured = cmd => Boolean(focus?.favours?.(cmd.id));
      let focusShown = 0;
      const focusOffers = new Set();
      // A place the world's search found is listed once, as it found it.
      const answered = typed ? foundCommands().map(said) : [];
      const shadowed = new Set(answered.filter(cmd => cmd.gazetteerId).map(cmd => `place:${cmd.gazetteerId}`));
      const pool = shadowed.size ? all.filter(cmd => !shadowed.has(cmd.id)) : all;
      const scored = [...pool, ...answered].map(cmd => {
        let value = typed ? weigh(query, cmd.group, cmd.found ?? rank(query, cmd)) : 0;
        if (typed && value > 0 && favoured(cmd)) value *= 1.15;
        if (!typed) {
          const idx = recent.indexOf(cmd.id);
          const lifted = idx < 0 && focusShown < 5 && (hasWorld || !cmd.needsWorld) && favoured(cmd);
          if (lifted) { focusShown += 1; focusOffers.add(cmd.id); }
          // Three tools not yet tried lead an empty palette after the recent
          // ones: the ask bar is where the map's old "Discover" line went.
          const offer = !lifted && cmd.group === 'Not tried yet' && untriedShown < 3;
          if (offer) untriedShown += 1;
          value = idx >= 0 ? 200 - idx : lifted ? 150 - focusShown : offer ? 100 - untriedShown
            : (cmd.group === 'Go to' ? 5 : cmd.group === 'Action' ? 4 : cmd.group === 'Open world' ? 3 : 0.5);
        }
        if (cmd.needsWorld && !hasWorld) value *= 0.35;
        return { cmd, value };
      }).filter(row => row.value > 0);
      scored.sort((a, b) => b.value - a.value);
      const kept = scored.slice(0, typed ? 60 : 18);
      // One heading per group: groups appear in order of their best match,
      // and each keeps its own matches together under it.
      const groupOf = row => (!typed && recent.includes(row.cmd.id) ? 'Recent'
        : focusOffers.has(row.cmd.id) ? 'For your focus' : row.cmd.group);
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
        tip: uiText('Search every settings section at once.'),
        run: () => Promise.resolve(host.settingsSurface.open()).then(() => {
          const field = doc.getElementById('app-settings-find');
          if (!field) return;
          field.value = words;
          field.dispatchEvent(new win.Event('input', { bubbles: true }));
          field.focus();
        }),
      };
    }
    function render({ keepCursor = false } = {}) {
      const hasWorld = !!activeWorld();
      const found = search(input.value);
      // Late world answers arrive under the typed words; the cursor stays
      // on the first row unless the reader arrowed somewhere themselves.
      const was = keepCursor && cursorMoved ? items[cursor]?.id : null;
      items = found.map(row => row.cmd);
      const at = was ? items.findIndex(cmd => cmd.id === was) : -1;
      cursor = Math.max(0, at);
      if (at < 0) cursorMoved = false;
      list.replaceChildren();
      if (footStatus) footStatus.textContent = answers.busy && hasWorld ? uiText('Searching this world…') : '';
      if (!items.length) {
        paintPreview(null);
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
        if (cmd.id.startsWith('set:')) row.dataset.tip = uiText('Open the {name} section of app settings.', {name: cmd.said || cmd.label});
        else if (cmd.id === 'goto:coordinates') row.dataset.tip = uiText(cmd.hint);
        else if (cmd.group === 'Open world') row.dataset.tip = uiText('Reopen {name}', {name: cmd.label});
        else if (cmd.group === 'Go to') row.dataset.tip = cmd.tip
          ? uiText(cmd.tip) : uiText('Open {name}', {name: cmd.said || cmd.label});
        else if (cmd.tip || cmd.purpose || cmd.hint) row.dataset.tip = uiText(cmd.tip || cmd.purpose || cmd.hint);
        // A map shows itself: this world's own picture of it, or, for a map
        // without one, its key's colours in the same frame. A row with no
        // frame at all started its name a column early and broke the list.
        if ((cmd.thumb || cmd.bands) && hasWorld) {
          row.classList.add('has-thumb');
          const frame = doc.createElement('span');
          frame.className = 'cmdk-thumb';
          frame.setAttribute('aria-hidden', 'true');
          const colours = cmd.bands || [];
          if (colours.length > 1) {
            frame.style.background = `linear-gradient(90deg, ${colours.map((colour, at) =>
              `${colour} ${Math.round(at * 100 / colours.length)}% ${Math.round((at + 1) * 100 / colours.length)}%`).join(', ')})`;
          }
          if (cmd.thumb) {
            const picture = doc.createElement('img');
            picture.alt = '';
            picture.loading = 'lazy';
            picture.decoding = 'async';
            picture.addEventListener('error', () => frame.classList.add('is-missing'), { once: true });
            picture.src = cmd.thumb;
            frame.appendChild(picture);
          }
          row.appendChild(frame);
        }
        const label = doc.createElement('span');
        label.className = 'cmdk-label';
        label.textContent = cmd.said || cmd.label;
        // What a tool is for, under its name: the destination and its
        // purpose are both read before it is chosen.
        if (cmd.purpose) {
          const purpose = doc.createElement('small');
          purpose.className = 'cmdk-purpose';
          purpose.textContent = uiText(cmd.purpose);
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
          // The first row shows its group heading too.
          if (cursor === 0) list.scrollTop = 0;
          else row.scrollIntoView({ block: 'nearest' });
          input.setAttribute('aria-activedescendant', row.id);
        }
      });
      paintPreview(items[cursor]);
    }

    /* A small picture of the world to put a place on: the first of its
       whole-world maps that has one (map-catalog.js thumbnailUrl). */
    function worldPicture() {
      const views = Array.isArray(appState().mapCatalog) ? appState().mapCatalog : [];
      const thumbnail = globalThis.AtlasMapCatalog?.thumbnailUrl;
      if (!thumbnail || !activeWorld()) return '';
      for (const id of ['relief', 'biomes', 'political', 'realms']) {
        const view = views.find(row => row.id === id && row.available !== false);
        const url = view ? thumbnail(activeWorld(), view) : '';
        if (url) return url;
      }
      return '';
    }
    /* Text with its matched words marked, built as nodes (never markup). */
    function markedText(parent, text, marks) {
      let at = 0;
      for (const [start, end] of (Array.isArray(marks) ? marks : [])) {
        if (!(start >= at && end > start && end <= text.length)) continue;
        if (start > at) parent.append(doc.createTextNode(text.slice(at, start)));
        const mark = doc.createElement('mark');
        mark.textContent = text.slice(start, end);
        parent.append(mark);
        at = end;
      }
      if (at < text.length) parent.append(doc.createTextNode(text.slice(at)));
    }
    function paintPreview(cmd) {
      if (!preview) return;
      const shown = items.some(item => item.preview);
      paletteBox.classList.toggle('has-preview', shown);
      preview.hidden = !shown;
      preview.replaceChildren();
      if (!shown || !cmd) return;
      const info = cmd.preview || { title: cmd.said || cmd.label, subtitle: cmd.purpose || '', kind: cmd.hint || cmd.group };
      const kind = doc.createElement('small');
      kind.className = 'cmdk-preview-kind';
      kind.textContent = uiText(info.kind || cmd.group);
      const title = doc.createElement('strong');
      title.className = 'cmdk-preview-title';
      title.textContent = info.title || cmd.said || cmd.label;
      preview.append(kind, title);
      if (info.subtitle) {
        const line = doc.createElement('span');
        line.className = 'cmdk-preview-line';
        line.textContent = info.subtitle;
        preview.append(line);
      }
      if (info.near) {
        const near = doc.createElement('small');
        near.className = 'cmdk-preview-near';
        near.textContent = uiText('A close spelling of what you typed');
        preview.append(near);
      }
      // A thing with no text of its own has only its line, shown above.
      if (info.snippet?.text && info.snippet.text !== info.subtitle) {
        const snippet = doc.createElement('p');
        snippet.className = 'cmdk-preview-snippet';
        markedText(snippet, String(info.snippet.text), info.snippet.marks);
        preview.append(snippet);
      }
      const picture = cmd.thumb || (Number.isFinite(info.lat) && Number.isFinite(info.lon) ? worldPicture() : '');
      if (picture) {
        const frame = doc.createElement('span');
        frame.className = 'cmdk-preview-map';
        frame.setAttribute('aria-hidden', 'true');
        const image = doc.createElement('img');
        image.alt = '';
        image.decoding = 'async';
        image.addEventListener('error', () => frame.remove(), { once: true });
        image.src = picture;
        frame.append(image);
        if (!cmd.thumb) {
          // The world's pictures are drawn plate carrée: longitude across,
          // latitude down.
          const dot = doc.createElement('span');
          dot.className = 'cmdk-preview-dot';
          dot.style.left = `${((info.lon + 180) / 360) * 100}%`;
          dot.style.top = `${((90 - info.lat) / 180) * 100}%`;
          frame.append(dot);
        }
        preview.append(frame);
      }
      const actions = doc.createElement('div');
      actions.className = 'cmdk-preview-actions';
      const action = (name, words, key) => {
        const button = doc.createElement('button');
        button.type = 'button';
        button.tabIndex = -1;
        button.className = 'btn btn-ghost btn-sm';
        button.dataset.previewAction = name;
        button.dataset.tip = name === 'run' ? uiText('Run the selected search result.')
          : uiText('Locate this search result on the map.');
        button.textContent = uiText(words);
        const kbd = doc.createElement('kbd');
        kbd.textContent = key;
        kbd.setAttribute('aria-hidden', 'true');
        button.append(' ', kbd);
        actions.append(button);
      };
      action('run', cmd.runLabel || 'Open', '↵');
      if (cmd.alt) action('alt', cmd.altLabel || 'Show on map', '⇧↵');
      preview.append(actions);
    }
    function move(delta) {
      if (!items.length) return;
      cursor = (cursor + delta + items.length) % items.length;
      cursorMoved = true;
      paintCursor();
    }
    function runCursor({ alt = false } = {}) {
      const cmd = items[cursor];
      if (!cmd) return;
      const run = alt && cmd.alt ? cmd.alt : cmd.run;
      closePalette();
      if (chipMenu) chipMenu.hidden = true;
      // The world's search answers one question; its rows are not kept as recent.
      if (cmd.id !== 'settings:find' && !cmd.id.startsWith('find:')) remember(cmd.id);
      try {
        Promise.resolve(run()).catch(() => { /* a command that fails leaves the desk as it was */ });
      } catch (_error) { /* a command that fails leaves the desk as it was */ }
    }

    /* Under the ask bar when opened from it, so the palette grows out of
       the field the author pressed; centred over the desk otherwise. */
    function placePalette(anchor) {
      const rect = anchor?.getBoundingClientRect?.();
      if (!rect?.width || win.innerWidth < 821) {
        palette.classList.remove('is-anchored');
        palette.style.paddingTop = '';
        paletteBox.style.marginInlineStart = '';
        return;
      }
      // Room beside the answers for the preview, when a world is open.
      const width = Math.min(Math.max(rect.width, activeWorld() ? 880 : 640), win.innerWidth - 32);
      const left = Math.min(Math.max(16, rect.right - width), win.innerWidth - width - 16);
      palette.classList.add('is-anchored');
      palette.style.paddingTop = `${Math.round(rect.top)}px`;
      paletteBox.style.marginInlineStart = `${Math.round(left)}px`;
      paletteBox.style.width = `${Math.round(width)}px`;
    }
    async function openPalette({ anchor = null, seed = '' } = {}) {
      const origin = doc.activeElement;
      ensurePalette();
      ensurePlaces();
      warmWorld();
      await Promise.all([ensureWorlds(), ensureFeatures()]);
      all = catalogue();
      placePalette(anchor);
      if (!anchor) paletteBox.style.width = '';
      // The palette can reopen over a shortcut sheet created after it.
      // Both share the dialog layer; the front dialog paints last.
      doc.body.appendChild(palette);
      palette.hidden = false;
      doc.body.classList.add('cmdk-open');
      const app = doc.getElementById('app');
      if (app && appInert === null) {
        appInert = app.inert;
        app.inert = true;
      }
      paletteReturnFocus = origin;
      input.value = typeof seed === 'string' ? seed : '';
      askWorld(input.value);
      render();
      // Focus is inside the dialog the moment it shows: a screen reader
      // takes the dialog holding focus as the one that is open.
      input.focus();
    }
    function closePalette() {
      if (!palette || palette.hidden) return;
      askWorld('');
      palette.hidden = true;
      doc.body.classList.remove('cmdk-open');
      const app = doc.getElementById('app');
      if (app && appInert !== null) app.inert = appInert;
      appInert = null;
      paletteReturnFocus?.focus?.({preventScroll: true});
      paletteReturnFocus = null;
    }
    function togglePalette() {
      if (palette && !palette.hidden) closePalette();
      else openPalette({ anchor: askBar?.getClientRects().length ? askBar : null });
    }

    /* --- the ask bar ------------------------------------------------------ */
    /* The palette, on screen (1.0 polish item 18). It was reached only from
       ⌘K and a rail icon, so most authors never found it. A slim field in
       the section bar of every workspace opens it in place, under itself;
       a letter typed on the field starts the search with that letter. */
    function ensureAskBar() {
      if (askBar) return askBar;
      const slot = doc.querySelector('.context-nav-slot');
      if (!slot) return null;
      askBar = doc.createElement('button');
      askBar.type = 'button';
      askBar.id = 'ask-bar';
      askBar.dataset.tip = 'Search for places, maps and actions, then open a result.';
      askBar.className = 'ask-bar';
      askBar.setAttribute('aria-haspopup', 'dialog');
      const icon = doc.createElement('span');
      icon.className = 'ask-bar-icon';
      icon.setAttribute('aria-hidden', 'true');
      const words = doc.createElement('span');
      words.className = 'ask-bar-text';
      const kbd = doc.createElement('kbd');
      kbd.className = 'ask-bar-kbd';
      kbd.setAttribute('aria-hidden', 'true');
      askBar.append(icon, words, kbd);
      sayAskBar();
      askBar.addEventListener('click', () => openPalette({ anchor: askBar }));
      askBar.addEventListener('keydown', event => {
        if (event.metaKey || event.ctrlKey || event.altKey) return;
        if (event.key.length !== 1 || event.key === ' ') return;
        event.preventDefault();
        openPalette({ anchor: askBar, seed: event.key });
      });
      slot.insertBefore(askBar, chip && chip.parentNode === slot ? chip : null);
      watchSlot();
      return askBar;
    }
    /* The section bar's right end (ask bar, focus, world chip) sits beside
       the workspace's tabs. In German or Polish, at 1024 px or with the
       largest text, the three did not fit the room the tabs left and
       spilled leftwards over them. Where they do not fit, the focus switch
       steps out first (it is in App settings and the palette too), then the
       ask bar keeps only its icon and key; its accessible name is whole. */
    let slotObserver = null;
    const watched = new WeakSet();
    function fitSlot() {
      const slot = askBar?.parentElement;
      if (!slot || !slot.isConnected) return;
      // A part added later (the focus switch) or renamed (the chip) is
      // watched too, so its arrival or new width fits the bar again.
      for (const child of slot.children) {
        if (slotObserver && !watched.has(child)) { watched.add(child); slotObserver.observe(child); }
      }
      const needed = () => [...slot.children].reduce((sum, child) => {
        if (!(child.checkVisibility?.() ?? child.offsetWidth)) return sum;
        const style = win.getComputedStyle(child);
        return sum + child.getBoundingClientRect().width
          + (parseFloat(style.marginLeft) || 0) + (parseFloat(style.marginRight) || 0);
      }, 0);
      const style = win.getComputedStyle(slot);
      const room = slot.clientWidth - (parseFloat(style.paddingLeft) || 0) - (parseFloat(style.paddingRight) || 0);
      slot.classList.remove('is-tight', 'is-tighter', 'is-icon-only');
      if (needed() <= room + 0.5) return;
      slot.classList.add('is-tight');
      if (needed() > room + 0.5) slot.classList.add('is-tighter');
      if (needed() > room + 0.5) slot.classList.add('is-icon-only');
    }
    function watchSlot() {
      const slot = askBar?.parentElement;
      if (!slot || slotObserver || typeof win.ResizeObserver !== 'function') return;
      // Fitting changes the widths of the observed chip and metadata.
      // WebKit cannot deliver a second measurement in the same layout.
      let pending = false;
      slotObserver = new win.ResizeObserver(() => {
        if (pending) return;
        pending = true;
        win.requestAnimationFrame(() => {
          pending = false;
          if (slotObserver) fitSlot();
        });
      });
      slotObserver.observe(slot);
      fitSlot();
    }
    function sayAskBar() {
      if (!askBar) return;
      askBar.querySelector('.ask-bar-text').textContent = uiText('Ask or do anything');
      askBar.querySelector('.ask-bar-kbd').textContent = mod('K');
      askBar.setAttribute('aria-label', uiText('Ask or do anything: open the command palette'));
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
      button.setAttribute('data-tip', 'Choose a saved world to open, or start a new one.');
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
      const status = doc.getElementById('world-record-status');
      if (status) chip.append(status);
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
        row.dataset.tip = uiText('Reopen {name}', {name: world.name || world.id});
        let thumb = doc.createElement('img');
        thumb.alt = '';
        thumb.loading = 'lazy';
        // The world's one picture, as its Library card shows it
        // (world/card_picture.py); a world listed without one keeps its sheet.
        thumb.src = world.card
          ? `/api/worlds/${encodeURIComponent(world.id)}/card-picture?size=720&v=${encodeURIComponent(String(world.card.v || ''))}`
          : `/api/worlds/${encodeURIComponent(world.id)}/file/02_biomes.png?caption=0`;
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
      library.dataset.tip = 'Browse and reopen your saved worlds.';
      library.textContent = uiText('Open Library');
      const create = doc.createElement('button');
      create.type = 'button';
      create.className = 'btn btn-ghost btn-sm';
      create.dataset.chipAction = 'create';
      create.dataset.tip = 'Describe it, then choose from candidates';
      create.textContent = uiText('Create a world');
      foot.append(library, create);
      chipMenu.appendChild(foot);
    }

    /* With nothing open: a choice to make when the Library has worlds. Before
       the list has arrived, the last world opened (kept as the Library
       keeps it) says there are some, so the first paint is already right
       rather than "No world open" for a second. */
    function emptyChipLabel() {
      let remembered = null;
      if (!worlds().length) {
        try { remembered = win.localStorage?.getItem?.('fantasymap.activeWorldId') || null; } catch (_error) { remembered = null; }
      }
      return worlds().length || (remembered && !worldsListed) ? uiText('Choose a world') : uiText('No world open');
    }

    /* The chip follows the open world as it changes rather than at the next
       poll: the fields it reads are watched on the app's state, where every
       open, quiet reopen and Library listing writes them, and a change
       there names the world at once (one sync per task). */
    const CHIP_FIELDS = Object.freeze(['activeWorldId', 'openingWorldId', 'quietWorldId', 'savedWorlds']);
    let chipQueued = false;
    let chipWatched = null;
    // Whether the Library's list has been written since the watch began.
    let worldsListed = false;
    function queueChipSync() {
      if (chipQueued || !active) return;
      chipQueued = true;
      Promise.resolve().then(() => {
        chipQueued = false;
        if (active) syncChip();
      });
    }
    function watchChipFields() {
      const target = appState();
      // Before app.js has made its state there is nothing to watch yet.
      if (!target || target === chipWatched || !('savedWorlds' in target)) return;
      chipWatched = target;
      for (const name of CHIP_FIELDS) {
        const own = Object.getOwnPropertyDescriptor(target, name);
        if (own && (own.get || own.set || own.configurable === false)) continue;
        let value = own ? own.value : undefined;
        Object.defineProperty(target, name, {
          configurable: true,
          enumerable: true,
          get: () => value,
          set: (next) => {
            const changed = next !== value;
            value = next;
            if (name === 'savedWorlds') worldsListed = true;
            if (changed) queueChipSync();
          },
        });
      }
    }

    /* The chip names the open world, or the one opening (app-library.js
       openingWorldId): it said "No world open" while the app was reopening
       the last world, and beside a Library offering to continue one (1.0
       polish audit). With nothing open it asks for a choice when the
       Library has worlds to choose from. */
    function syncChip() {
      if (!ensureChip()) return;
      // The launch reopen of the last world is silent until the author
      // chooses it (app-library.js): the chip does not name it meanwhile.
      const quiet = appState().quietWorldId || null;
      const shown = activeWorld();
      const open = shown && shown !== quiet ? shown : null;
      const opening = appState().openingWorldId;
      const id = open || (opening && opening !== quiet ? opening : null);
      const world = worlds().find(row => row.id === id);
      const title = open ? doc.getElementById('active-world-title')?.textContent?.trim() : '';
      const empty = emptyChipLabel();
      const label = world?.name || (title && title !== 'World map' ? title : null) || id || empty;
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
        // A modal <dialog> (the Story canvas, a studio) is in the top layer:
        // the palette would open behind it and the dialog would take what
        // was typed for the palette (a canvas turned "s" into a note).
        if ((!palette || palette.hidden) && doc.querySelector('dialog:modal')) return;
        togglePalette();
        return;
      }
      // Ctrl/⌘ 1-9: the workspaces in the rail's order, as a creative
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
      // Ctrl/⌘ Shift H: the start screen, as the rail's logo opens it.
      if (meta && event.shiftKey && !event.altKey && event.code === 'KeyH' && !dialogOpen()) {
        const start = doc.querySelector('[data-open-start-screen]');
        if (start) {
          event.preventDefault();
          start.click();
          return;
        }
      }
      if (event.key === 'Escape') {
        if (event.defaultPrevented) return;
        if (chipMenu && !chipMenu.hidden) {
          event.preventDefault();
          closeChipMenu({ restoreFocus: true });
        }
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
      if (triggerTool(tool[0])) event.preventDefault();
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
    /* The ten keys most worth knowing lead the sheet (1.0 polish item 45):
       it listed about forty single letters in one block. The rest fold by
       where they work. Map keys stay rebindable wherever they are listed. */
    const TOP_MAP_TOOLS = Object.freeze([
      'btn-focus-map', 'btn-map-measure', 'btn-toggle-map-library',
      'btn-open-sculptor', 'btn-open-render', 'btn-export-dropdown',
    ]);
    const mapRow = id => [(keyOf.get(id) || '').toUpperCase(),
      (MAP_TOOLS.find(row => row[0] === id) || [])[1] || id, id];
    function cheatGroups() {
      // The digit range follows the rail, so a sixth workspace (Make, after
      // Discover joined) is listed as the ⌘6 it already answers to.
      const rail = workspaceButtons();
      const workspaces = rail.map(button => uiText(WORKSPACES[button.dataset.workspace]
        || button.textContent.trim())).join(' · ') || 'Workspaces';
      return [
        ['Most used', [
          [mod('K'), 'Command palette'],
          [mod(`1–${Math.min(9, Math.max(1, rail.length))}`), workspaces],
          ['?', 'Keyboard shortcuts'],
          ['Esc', 'Close panels and tips'],
          ...TOP_MAP_TOOLS.map(mapRow),
        ]],
        ['Anywhere', [
          [mod(','), 'App settings'],
          [MAC ? '⌘⇧H' : 'Ctrl+Shift+H', 'Start screen'],
        ]],
        ['On the map', MAP_TOOLS
          .filter(([id]) => !TOP_MAP_TOOLS.includes(id))
          .map(([id]) => mapRow(id))],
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
        if (event.defaultPrevented) return;
        if (event.key === 'Escape') {
          event.preventDefault();
          sheet.toggle(false);
          return;
        }
        if (event.key !== 'Tab') return;
        const stops = Array.from(root.querySelectorAll('button:not([disabled]), summary'))
          .filter(stop => stop.getClientRects().length);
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
    /* One group's keys as a grid; a map key is a button that rebinds it. */
    function cheatGrid(rows) {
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
      return grid;
    }
    function fillCheat() {
      cheat.body.replaceChildren();
      cheat.unfolded ||= new Set();
      cheatGroups().forEach(([group, rows], index) => {
        if (index === 0) {
          const heading = doc.createElement('h3');
          heading.className = 'cmdk-cheat-group';
          heading.textContent = uiText(group);
          cheat.body.append(heading, cheatGrid(rows));
          return;
        }
        // The rest, folded by area; a fold stays open while the sheet is.
        const fold = doc.createElement('details');
        fold.className = 'cmdk-cheat-fold';
        fold.dataset.group = group;
        fold.open = cheat.unfolded.has(group) || rows.some(row => row[2] && row[2] === rebinding);
        const summary = doc.createElement('summary');
        const heading = doc.createElement('span');
        heading.className = 'cmdk-cheat-group';
        heading.textContent = uiText(group);
        const count = doc.createElement('span');
        count.className = 'cmdk-cheat-count';
        count.textContent = rows.length === 1 ? uiText('1 key')
          : uiText('{count} keys').replace('{count}', String(rows.length));
        summary.append(heading, count);
        fold.append(summary, cheatGrid(rows));
        fold.addEventListener('toggle', () => {
          if (fold.open) cheat.unfolded.add(group); else cheat.unfolded.delete(group);
        });
        cheat.body.appendChild(fold);
      });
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
      if (activeWorld()) {
        const keyboardMap = doc.createElement('button');
        keyboardMap.type = 'button';
        keyboardMap.className = 'btn btn-ghost btn-sm';
        keyboardMap.textContent = uiText('Keyboard map');
        keyboardMap.addEventListener('click', async () => {
          cheat.toggle(false);
          await go('studio');
          const control = doc.getElementById('keyboard-map-control');
          if (!control?.closest('#tab-studio.active')) return;
          control.open = true;
          control.querySelector('summary')?.focus({ preventScroll: true });
        });
        tools.append(keyboardMap);
      }
      const note = doc.createElement('p');
      note.className = 'cmdk-cheat-note';
      note.textContent = uiText('Map keys work on the Map while you are not typing.');
      cheat.body.append(tools, note);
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
        cheat.root.addEventListener('keydown', rebindPress, true);
      }
      const opening = force == null ? !cheat.isOpen() : !!force;
      if (opening && !cheat.isOpen()) {
        rebinding = null;
        cheat.status = '';
        cheat.unfolded = new Set();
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
        stamp.textContent = at.toLocaleTimeString(globalThis.AtlasInterfaceLanguage?.locale?.(), { hour: '2-digit', minute: '2-digit' });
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
      // The rail ships its own Search button. Legacy pages without it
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
      button.setAttribute('data-tip', 'Find commands, tools and places in your world (⌘K).');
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
          : uiText('{count} worlds', {count});
      }
      if (text === lastMetaText) return;
      lastMetaText = text;
      metaCell.textContent = text;
      metaCell.hidden = !text;
    }

    function tick() {
      watchChipFields();
      syncChip();
      ensureAskBar();
      syncUnderline();
      syncMeta();
      decorateTooltips();
    }

    function init() {
      if (active) return;
      active = true;
      ensureRailButton();
      ensureChip();
      ensureAskBar();
      doc.addEventListener('keydown', onKeydown);
      tick();
      pollTimer = win.setInterval(tick, 1200);
      doc.addEventListener('click', event => {
        if (event.target?.closest?.('.tab-btn, .workspace-btn')) win.requestAnimationFrame(() => { syncUnderline(); syncMeta(); });
      });
      win.addEventListener('resize', () => syncUnderline());
      win.addEventListener('atlas:interface-language-changed', () => {
        sayAskBar();
        fitSlot();
        // The map tools' tips were given their keys before the language
        // loaded, in English; the next pass says them again (from the same
        // base) in the reader's language. Map aids kept "The whole world
        // with your view on it  ·  key I" in German until now.
        MAP_TOOLS.forEach(([id]) => {
          const button = doc.getElementById(id);
          if (button) delete button.dataset.keyDecorated;
        });
        tick();
      });
    }
    function dispose() {
      if (!active) return;
      active = false;
      doc.removeEventListener('keydown', onKeydown);
      win.clearInterval(pollTimer);
      slotObserver?.disconnect();
      slotObserver = null;
      closePalette();
    }

    /* What the palette would list for a query, read from the page as it is
       now: [{id, label, group}] best first. */
    async function find(query) {
      await ensureFeatures();
      all = catalogue();
      return search(query).map(({ cmd, group }) => ({ id: cmd.id, label: cmd.label, group }));
    }

    /* Run a command by its id (the desktop menu's page:act:… items), its
       list loaded first when it is one of the long ones. */
    async function run(id) {
      await ensureFeatures();
      all = catalogue();
      const command = all.find(cmd => cmd.id === id || cmd.previousId === id);
      if (command) return command.run();
      // A native or saved command can arrive before the world mounts.
      const tool = /^(?:menu|tool):(.+)$/.exec(id);
      if (tool && TOOL_INDEX.has(tool[1])) return openTool(tool[1]);
    }

    return Object.freeze({ init, dispose, open: openPalette, close: closePalette, catalogue, find, run, showCheat, showMessages });
  }

  const api = { create: createApi, score, rank, normal, MAP_TOOLS, mapCommand, KEY_STORE, mapKeys, bindKey };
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
