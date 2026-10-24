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
  const design = typeof module !== 'undefined' && module.exports ? require('./manuscript-design.js') : root.AtlasManuscriptDesign;
  const api = factory(design);
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasCommand = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function (design) {
  'use strict';
  const Helpers = typeof module !== 'undefined' && module.exports
    ? require('./shared-helpers.js') : globalThis.AtlasHelpers;
  // The world chip's words in the reader's language (web/interface-language.js).
  // Not `t`: the fuzzy match below reads its text as `t`.
  const uiText = key => globalThis.AtlasInterfaceLanguage?.t(key) ?? key;

  const RECENT_KEY = 'cartovox.commandRecent.v1';
  const WORKSPACES = Object.freeze({
    create: 'Create', world: 'World', write: 'Write', home: 'Library',
  });
  const TAB_LABELS = Object.freeze({
    explorer: 'Brief', history: 'Deep Time', studio: 'Map',
    atlas: 'Atlas', travel: 'Travel', campaign: 'Campaign', chronicle: 'Chronicle',
    dossier: 'Compendium', manuscript: 'Manuscript', archive: 'Library', settings: 'Advanced settings',
    'region-project': 'Regional project', scenes: 'Scene maps',
  });
  /* Words a section still answers to that its label no longer says: the
     Compendium was called the Codex, so "codex" still finds it. */
  const TAB_KEYWORDS = Object.freeze({
    dossier: 'codex lore encyclopedia',
    scenes: 'scenes encounter battlemap settlement interior dungeon map',
    manuscript: 'narrative chapter scenes writing prose',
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
    ['btn-region-lens', 'Regional lens', 'r'],
    ['btn-climate-lab', 'Climate Lab', 'k'],
    ['btn-weather-year', 'Weather year', 'y'],
    ['btn-day-night', 'Day and night', null,
      'day night daylight sunrise sunset twilight terminator polar day polar night midnight sun sky'],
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
    ['btn-map-split', 'Split view', 'v'],
    ['btn-map-timeline', 'Time strip', 'h'],
    ['btn-map-hd', 'HD region', 'd'],
    ['btn-map-grid', 'Map grid', 'g'],
    // R is the Regional lens; U was the free letter nearest at hand.
    ['btn-map-rivers', 'Rivers shown or hidden', 'u', 'hide rivers show rivers streams'],
    ['btn-planet-advisor', 'Planet Advisor', 'a'],
    ['btn-nations', 'Nations: rename, recolour, add or reshape', null,
      'realms kingdoms countries states empires borders territory paint colour color add a nation merge'],
    ['btn-political-hierarchy', 'Political hierarchy: states, counties and their names', null,
      'provinces divisions counties baronies duchies hierarchy titles subdivide divide realm'],
    ['btn-world-facts', 'World facts: records and statistics', null,
      'statistics stats records tallest highest prominent peaks mountains longest rivers discharge flow basins '
      + 'watersheds lakes deepest biomes climate koppen hottest coldest wettest driest windiest population '
      + 'density residents provinces markets goods trade routes faiths table csv'],
    ['btn-zoom-in', 'Zoom in', '='],
    ['btn-zoom-out', 'Zoom out', '-'],
    ['btn-zoom-reset', 'Fit and recentre the world', '0', 'actual size reset zoom'],
  ]);

  /* --- fuzzy match ---------------------------------------------------- */
  function score(query, text) {
    const q = query.toLowerCase().trim();
    const t = text.toLowerCase();
    if (!q) return 1;
    if (t === q) return 100;
    if (t.startsWith(q)) return 80 + q.length;
    const wordStart = t.split(/[\s·/—-]+/).some(word => word.startsWith(q));
    if (wordStart) return 60 + q.length;
    if (t.includes(q)) return 40 + q.length;
    // subsequence
    let ti = 0; let hits = 0; let run = 0; let best = 0;
    for (let qi = 0; qi < q.length; qi += 1) {
      const idx = t.indexOf(q[qi], ti);
      if (idx < 0) return 0;
      run = idx === ti ? run + 1 : 1;
      best = Math.max(best, run);
      hits += 1;
      ti = idx + 1;
    }
    return hits === q.length ? 10 + best : 0;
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
    let pollTimer = 0;
    let lastWorldKey = null;
    let active = false;

    const g = name => (typeof win[name] === 'function' ? win[name] : null);
    /* `state` is a top-level `const` in app.js: a shared global lexical
       binding, not a window property, so it is read by name. */
    const appState = Helpers.appState;
    const activeWorld = () => appState().activeWorldId || null;
    const worlds = () => (Array.isArray(appState().savedWorlds) ? appState().savedWorlds : []);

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

    function sectionCommands() {
      const out = [];
      doc.querySelectorAll('.tab-btn[data-tab]').forEach(button => {
        const tab = button.dataset.tab;
        if (tab === 'archive') return; // listed once, as the Library itself
        const workspace = WORKSPACES[button.dataset.workspace] || '';
        const label = TAB_LABELS[tab] || button.textContent.trim();
        out.push({
          id: `go:${tab}`, group: 'Go to', label: `${workspace} · ${label}`,
          hint: button.getAttribute('data-tip') || '',
          keywords: TAB_KEYWORDS[tab] || '',
          run: () => go(tab),
        });
      });
      out.push({ id: 'go:settings', group: 'Go to', label: 'Create · Advanced settings',
        hint: 'Every simulation and rendering setting', run: () => advanced() });
      out.push({ id: 'go:region-project', group: 'Go to', label: 'World · Regional project',
        hint: 'Child maps cut from a regional lens', run: () => go('region-project') });
      return out;
    }

    function worldCommands() {
      return worlds().map(world => ({
        id: `world:${world.id}`, group: 'Open world',
        label: world.name || world.id,
        hint: pendingStatus(world)
          || [world.preset, world.seed ? `seed ${world.seed}` : ''].filter(Boolean).join(' · '),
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
      return MAP_TOOLS.map(([id, label, key, keywords]) => ({
        id: `tool:${id}`, group: 'Map tool', label,
        hint: key ? `Key ${key.toUpperCase()}` : '', keywords: keywords || '',
        needsWorld: true,
        run: () => { go('studio'); after(() => click(id), 80); },
      }));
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
      const theme = value => () => {
        click('app-settings-launcher');
        after(() => {
          doc.querySelector(`input[name="app-theme"][value="${value}"]`)?.click();
          after(() => doc.querySelector('.app-settings-close, [data-app-settings-close]')?.click(), 120);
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
        { id: 'act:layout', group: 'Action', label: 'Open Layout', hint: 'Tools shown and hidden panels',
          run: () => click('layout-launcher') },
        { id: 'act:help', group: 'Action', label: 'Open the manual',
          run: () => doc.querySelector('[data-open-manual]')?.click() },
        { id: 'act:tour', group: 'Action', label: 'Take the tool tour',
          run: () => { doc.querySelector('[data-open-manual]')?.click(); after(() => doc.querySelector('[data-start-capability-tour]')?.click(), 120); } },
        { id: 'act:keys', group: 'Action', label: 'Keyboard shortcuts', hint: 'Press ? on the map',
          run: () => showCheat(true) },
        { id: 'set:appearance', group: 'Settings', label: 'Appearance', hint: 'Theme, density, units', run: settingsTab('appearance') },
        { id: 'set:accessibility', group: 'Settings', label: 'Accessibility', run: settingsTab('accessibility') },
        { id: 'set:workspace', group: 'Settings', label: 'Workspace & layout', run: settingsTab('workspace') },
        { id: 'set:creation', group: 'Settings', label: 'Creation defaults', run: settingsTab('creation') },
        { id: 'set:data', group: 'Settings', label: 'Data & privacy', run: settingsTab('data') },
        { id: 'set:updates', group: 'Settings', label: 'Updates & support', run: settingsTab('updates') },
        { id: 'set:theme-dark', group: 'Settings', label: 'Theme: CartoVox Dark', run: theme('cartovox-dark') },
        { id: 'set:theme-light', group: 'Settings', label: 'Theme: Parchment Light', run: theme('parchment-light') },
        { id: 'set:theme-system', group: 'Settings', label: 'Theme: Follow system', run: theme('system') },
        { id: 'go:library', group: 'Go to', label: 'Library · World Library', run: () => go('archive') },
      ];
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

    function catalogue() {
      return [
        ...sectionCommands(), ...actionCommands(), ...worldCommands(),
        ...mapViewCommands(), ...toolCommands(), ...controlCommands(),
      ];
    }

    /* --- the palette ------------------------------------------------------ */
    function ensurePalette() {
      if (palette) return palette;
      palette = doc.createElement('div');
      palette.className = 'cmdk';
      palette.hidden = true;
      palette.setAttribute('role', 'dialog');
      palette.setAttribute('aria-modal', 'true');
      palette.setAttribute('aria-label', 'Command palette');
      const box = doc.createElement('div');
      box.className = 'cmdk-box';
      const head = doc.createElement('div');
      head.className = 'cmdk-head';
      input = doc.createElement('input');
      input.type = 'text';
      input.className = 'cmdk-input';
      input.placeholder = 'Go anywhere: a world, a map, a tool, a setting…';
      input.setAttribute('aria-label', 'Search commands');
      input.autocomplete = 'off';
      input.spellcheck = false;
      const kbd = doc.createElement('kbd');
      kbd.className = 'cmdk-kbd';
      kbd.textContent = 'esc';
      head.append(input, kbd);
      list = doc.createElement('div');
      list.className = 'cmdk-list';
      list.setAttribute('role', 'listbox');
      const foot = doc.createElement('div');
      foot.className = 'cmdk-foot';
      foot.textContent = '↑↓ move · ↵ run · ⌘K anywhere';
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
        label: `Go to ${lat.toFixed(2)}°${lat < 0 ? 'S' : 'N'}, ${Math.abs(lon).toFixed(2)}°${lon < 0 ? 'W' : 'E'}`,
        hint: 'Centre the map there and open the inspector', needsWorld: true,
        run: () => { go('studio'); after(() => g('focusCoordinate')?.(lat, lon), 120); },
      };
    }
    function render() {
      const query = input.value;
      const recent = readRecent();
      const hasWorld = !!activeWorld();
      const coordinate = coordinateCommand(query);
      const scored = all.map(cmd => {
        let value = Math.max(score(query, cmd.label), score(query, cmd.group) * 0.5, score(query, cmd.hint || '') * 0.6, score(query, cmd.keywords || '') * 0.7);
        if (!query) {
          const idx = recent.indexOf(cmd.id);
          value = idx >= 0 ? 200 - idx : (cmd.group === 'Go to' ? 5 : cmd.group === 'Action' ? 4 : cmd.group === 'Open world' ? 3 : 1);
        }
        if (cmd.needsWorld && !hasWorld) value *= 0.35;
        return { cmd, value };
      }).filter(row => row.value > 0);
      scored.sort((a, b) => b.value - a.value);
      const kept = scored.slice(0, query ? 40 : 18);
      // One heading per group: groups appear in order of their best match,
      // and each keeps its own matches together under it.
      const order = [];
      for (const row of kept) {
        const group = !query && recent.includes(row.cmd.id) ? 'Recent' : row.cmd.group;
        if (!order.includes(group)) order.push(group);
      }
      kept.sort((a, b) => {
        const groupOf = row => (!query && recent.includes(row.cmd.id) ? 'Recent' : row.cmd.group);
        const rank = order.indexOf(groupOf(a)) - order.indexOf(groupOf(b));
        return rank || b.value - a.value;
      });
      items = kept.map(row => row.cmd);
      if (coordinate) items.unshift(coordinate);
      cursor = 0;
      list.replaceChildren();
      if (!items.length) {
        const empty = doc.createElement('div');
        empty.className = 'cmdk-empty';
        empty.textContent = 'Nothing matches.';
        list.appendChild(empty);
        return;
      }
      let lastGroup = null;
      items.forEach((cmd, index) => {
        const group = !query && recent.includes(cmd.id) ? 'Recent' : cmd.group;
        if (group !== lastGroup) {
          const heading = doc.createElement('div');
          heading.className = 'cmdk-group';
          heading.textContent = group;
          list.appendChild(heading);
          lastGroup = group;
        }
        const row = doc.createElement('button');
        row.type = 'button';
        row.className = 'cmdk-row';
        row.dataset.cmdIndex = String(index);
        row.setAttribute('role', 'option');
        const label = doc.createElement('span');
        label.className = 'cmdk-label';
        label.textContent = cmd.label;
        const hint = doc.createElement('span');
        hint.className = 'cmdk-hint';
        hint.textContent = cmd.needsWorld && !hasWorld ? 'Needs an open world' : (cmd.hint || '');
        row.append(label, hint);
        list.appendChild(row);
      });
      paintCursor();
    }

    function paintCursor() {
      list.querySelectorAll('.cmdk-row').forEach(row => {
        const on = Number(row.dataset.cmdIndex) === cursor;
        row.classList.toggle('is-cursor', on);
        row.setAttribute('aria-selected', String(on));
        if (on) row.scrollIntoView({ block: 'nearest' });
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
      remember(cmd.id);
      try { cmd.run(); } catch (_error) { /* a command that fails leaves the desk as it was */ }
    }

    async function openPalette() {
      const origin = doc.activeElement;
      ensurePalette();
      await ensureWorlds();
      all = catalogue();
      palette.hidden = false;
      doc.body.classList.add('cmdk-open');
      paletteReturnFocus = origin;
      input.value = '';
      render();
      win.setTimeout(() => { if (!palette.hidden) input.focus(); }, 0);
    }
    function closePalette() {
      if (!palette || palette.hidden) return;
      palette.hidden = true;
      doc.body.classList.remove('cmdk-open');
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
      heading.textContent = worlds().length ? 'Saved worlds' : 'No saved worlds yet';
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
          row.title = 'Opens after its first save';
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
        meta.textContent = [world.preset, world.seed ? `seed ${world.seed}` : ''].filter(Boolean).join(' · ');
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
      library.textContent = 'Open Library';
      const create = doc.createElement('button');
      create.type = 'button';
      create.className = 'btn btn-ghost btn-sm';
      create.dataset.chipAction = 'create';
      create.textContent = 'Create a world';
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
    function typingContext(target) {
      if (!target || target.nodeType !== 1) return false;
      return target.matches('input, textarea, select, [contenteditable="true"]') || target.isContentEditable;
    }
    function dialogOpen() {
      return !!doc.querySelector('.modal:not(.hidden), .app-settings:not([hidden]), body.layout-drawer-open, .cmdk:not([hidden])');
    }
    function onKeydown(event) {
      const meta = event.metaKey || event.ctrlKey;
      if (meta && !event.shiftKey && !event.altKey && (event.key === 'k' || event.key === 'K')) {
        event.preventDefault();
        togglePalette();
        return;
      }
      if (event.key === 'Escape') {
        if (cheat && !cheat.hidden) { showCheat(false); return; }
        // Focus inside the menu goes back to the chip rather than to the page.
        if (chipMenu && !chipMenu.hidden) closeChipMenu({ restoreFocus: true });
        return;
      }
      if (meta || event.altKey) return;
      if (typingContext(event.target) || dialogOpen()) return;
      if (event.key === '?') { event.preventDefault(); showCheat(); return; }
      const onMap = doc.body.dataset.activeWorkspace === 'world'
        && doc.getElementById('tab-studio')?.classList.contains('active');
      if (!onMap || !activeWorld()) return;
      const key = event.key.toLowerCase();
      const tool = MAP_TOOLS.find(row => row[2] === key);
      if (!tool) return;
      const button = doc.getElementById(tool[0]);
      if (!button || button.disabled) return;
      event.preventDefault();
      button.click();
    }

    function decorateTooltips() {
      MAP_TOOLS.forEach(([id, label, key]) => {
        if (!key) return;
        const button = doc.getElementById(id);
        if (!button || button.dataset.keyDecorated) return;
        button.dataset.keyDecorated = 'true';
        const base = button.getAttribute('data-tip') || button.getAttribute('title') || label;
        button.removeAttribute('title');
        button.setAttribute('data-tip', `${base}  ·  key ${key.toUpperCase()}`);
      });
    }

    function showCheat(force) {
      if (!cheat) {
        cheat = doc.createElement('div');
        cheat.className = 'cmdk cmdk-cheat';
        cheat.hidden = true;
        cheat.setAttribute('role', 'dialog');
        cheat.setAttribute('aria-label', 'Keyboard shortcuts');
        const box = doc.createElement('div');
        box.className = 'cmdk-box cmdk-cheat-box';
        const title = doc.createElement('h2');
        title.textContent = 'Keys';
        const grid = doc.createElement('dl');
        grid.className = 'cmdk-cheat-grid';
        const rows = [['⌘K / Ctrl+K', 'Command palette'], ['?', 'This sheet'], ['Esc', 'Close panels and tips']]
          .concat(MAP_TOOLS.filter(row => row[2]).map(([, label, key]) => [key.toUpperCase(), label]));
        rows.forEach(([key, label]) => {
          const dt = doc.createElement('dt'); const kbd = doc.createElement('kbd'); kbd.textContent = key; dt.appendChild(kbd);
          const dd = doc.createElement('dd'); dd.textContent = label;
          grid.append(dt, dd);
        });
        const note = doc.createElement('p');
        note.className = 'cmdk-cheat-note';
        note.textContent = 'Map keys work on the Map while you are not typing.';
        box.append(title, grid, note);
        cheat.appendChild(box);
        cheat.addEventListener('click', event => { if (event.target === cheat) showCheat(false); });
        doc.body.appendChild(cheat);
      }
      const open = force == null ? cheat.hidden : !!force;
      cheat.hidden = !open;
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
      button.setAttribute('data-tip', 'Go anywhere · ⌘K');
      button.setAttribute('aria-label', 'Open the command palette');
      const icon = doc.createElement('span');
      icon.className = 'rail-search-icon';
      const text = doc.createElement('span');
      text.textContent = 'Search';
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

    function tick() {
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
        if (event.target?.closest?.('.tab-btn, .workspace-btn')) win.requestAnimationFrame(() => { syncUnderline(); syncMeta(); });
      });
      win.addEventListener('resize', () => syncUnderline());
    }
    function dispose() {
      if (!active) return;
      active = false;
      doc.removeEventListener('keydown', onKeydown);
      win.clearInterval(pollTimer);
      closePalette();
    }

    return Object.freeze({ init, dispose, open: openPalette, close: closePalette, catalogue, showCheat });
  }

  const api = { create: createApi, score, MAP_TOOLS };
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
