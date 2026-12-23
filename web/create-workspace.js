/* Create as a stepped flow.

   One header -- the route segments (Generate, Import/Draw), the step bar
   and the route's name -- over one stage per step:

     search  1 Describe  2 Candidates  3 Build
     own     1 Import or draw  2 Coastline  3 On the planet
             4 Guide layers (optional)  5 Details (optional)
             6 Candidates (optional)  7 Build

   The Import/Draw bar waits on step 1, the choice between the two, and
   shows once a map is being reviewed.

   create-generation-controls.js owns the model: it publishes on
   #create-steps which path the work is on, how far it has got and which
   steps can be opened. This shell owns the view: which stage is on screen,
   the step bar's marks, Back and the forward links, and remembering the
   step across a reload. Going back changes nothing; every stage keeps its
   state while another is shown.

   Import/Draw's steps before Build share a stage: the two doors (step 1)
   and the map review they lead to, whose four pages are steps 2 to 5
   (#import-workshop [data-import-page]). Attaching a map opens its
   coastline; confirming the coastline opens the next page, and Build opens
   from any page once the coastline is confirmed.

   It never clones a control, so create-routing.js, creation-checklist.js,
   world-brief.js, import-workshop.js and candidate-results.js remain the
   only owners of state. The two doors the settings sheet used to keep (an
   existing map, a blank canvas) and the import workshop live at the head of
   the Candidates stage, which is the Import/Draw path's own stage. The
   route chooser is a card over the stage. */
(function attachAtlasCreateWorkspace(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasCreateWorkspace = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function createWorkspaceModule() {
    'use strict';
    // Create's shell words in the reader's language (web/interface-language.js);
    // segment and step names are catalog messages, said as they are drawn.
    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
      ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

    /* Every way to begin, in the start cards' order: the cards
       (create-routing.js startCards) and these segments are drawn from this
       one list, which a test holds to world/workflows.py PATHS, so neither
       lacks a way in. Import and Draw share a segment; Deep Time has a tab.
       `door` opens a start with no route (the flat world's own sheet). The
       worlds that are not a globe share one segment, World shapes, a menu
       that names each with a line on what it is, so another shape is one
       more row and never a wider header. */
    const START_DOORS = Object.freeze([
      { id: 'generate', segment: 'generate', label: 'Generate', tip: 'Describe it, then choose from candidates', icon: 'i-generate' },
      { id: 'import', segment: 'own', label: 'Import/Draw', tip: 'Start with a map file or draw the coastline yourself.', icon: 'i-open' },
      { id: 'draw', segment: 'own' },
      { id: 'region', segment: 'region', label: 'Region world', tip: 'Build a standalone world at the scale of one region.', icon: 'i-target' },
      { id: 'disc', segment: 'shapes', label: 'Disc world', icon: 'i-disc',
        note: 'One flat, round world with an Edge' },
      { id: 'ringworld', segment: 'shapes', label: 'Ringworld', icon: 'i-disc', door: 'ringworld',
        note: 'The inside of a spinning band' },
      { id: 'planet_ring', segment: 'shapes', label: 'Planet + ring', icon: 'i-globe', door: 'planet_ring',
        note: 'A planet and its inhabited ring share one sky' },
      { id: 'torus', segment: 'shapes', label: 'Doughnut planet', icon: 'i-torus', door: 'torus',
        note: 'A torus that wraps both ways' },
      { id: 'flat', segment: 'shapes', label: 'Flat world', icon: 'i-map', door: 'btn-flat-world', depth: 'advanced',
        note: 'A whole world on a flat sheet' },
      { id: 'deep_time' },
    ]);
    // The segment that holds the shapes, named for all of them.
    const SHAPES_SEGMENT = Object.freeze({ id: 'shapes', label: 'World shapes', tip: 'Choose a disc, ring, doughnut or flat sheet as the surface of your world.', icon: 'i-globe' });
    const SEGMENTS = [];
    for (const row of START_DOORS) {
      const known = SEGMENTS.find(segment => segment.id === row.segment);
      if (known) {
        known.paths.push(row.id);
        known.shapes?.push(row);
      } else if (row.segment === SHAPES_SEGMENT.id) {
        SEGMENTS.push({ ...SHAPES_SEGMENT, paths: [row.id], shapes: [row] });
      } else if (row.segment) {
        SEGMENTS.push({ ...row, id: row.segment, paths: [row.id] });
      }
    }
    // The brief section on screen, so a reload lands on it.
    const SECTION_KEY = 'cartovox.createBriefSection.v1';
    /* The brief's sections, in the order the index lists them. */
    const BRIEF_SECTIONS = Object.freeze(
      ['story', 'planet', 'land', 'peoples', 'tongues', 'tectonics', 'limits', 'advanced']);
    // The step on screen for each path family, so a reload lands on it.
    const STEP_KEY = 'cartovox.createStep.v1';
    const ROUTE_KEY = 'cartovox.createRoute';
    /* The step bar's two lists. The known-seed path walks the search's own
       steps: Build opens directly with the seed field. */
    const STEPS = Object.freeze({
      search: Object.freeze(['describe', 'candidates', 'build']),
      own: Object.freeze(['map', 'review', 'placement', 'guides', 'details', 'choices', 'build']),
    });
    // The map review's pages, in order: steps of the Import/Draw path that
    // one stage shows, a page at a time (import-workshop.js data-import-page).
    const MAP_PAGES = Object.freeze(['review', 'placement', 'guides', 'details']);
    // Which stage shows a step. The Import/Draw path's first two steps are
    // the doors and the map review, which share the Candidates stage; the
    // tab says which of the two is shown (data-create-own-step).
    const STAGE_OF = Object.freeze({
      describe: 'describe', candidates: 'candidates',
      build: 'build', map: 'candidates', review: 'candidates',
      placement: 'candidates', guides: 'candidates', details: 'candidates',
      // The versions of the world the map could become have a stage of
      // their own (import-candidates.js).
      choices: 'choices',
    });
    const STEP_NAMES = Object.freeze({
      describe: 'Describe', candidates: 'Choose a map',
      build: 'Build', map: 'Import or draw', review: 'Coastline',
      placement: 'On the planet', guides: 'Guide layers', details: "Your map's details",
      choices: 'Candidates',
    });
    // Why a step ahead of the work cannot be opened yet, on hover.
    const NOT_YET = Object.freeze({
      search: Object.freeze({
        candidates: 'Find matches first',
        build: 'Pick a candidate or enter a seed first',
      }),
      own: Object.freeze({
        review: 'Bring in a map first',
        placement: 'Bring in a map first',
        guides: 'Bring in a map first',
        details: 'Bring in a map first',
        choices: 'Confirm the coastline first',
        build: 'Confirm the coastline first',
      }),
    });
    // The server's own default purpose (world/workflows.py DEFAULT_PURPOSE).
    const DEFAULT_PURPOSE = 'campaign';
    const SKIPPED = 'skipped';
    const DOOR_PATHS = Object.freeze(['import', 'draw']);
    // Both doors, no route chosen: what the merged segment opens.
    const DOORS_ANY = 'any';
    // The door controls a next action or a tour step can name.
    const DOOR_ELEMENTS = Object.freeze({
      'terrain-heightfield-file': 'import',
      'heightfield-drop': 'import',
      'btn-draw-world': 'draw',
    });

    function create(context = {}) {
      const doc = context.document || {};
      const win = context.window || {};
      const storage = context.storage || null;
      const node = id => doc.getElementById?.(id) || null;
      const listeners = [];
      let active = false;
      let strip = null;
      let routes = null;
      let stepBar = null;
      let doors = null;
      let doorsSummoned = null;
      let observer = null;
      let stripObserver = null;
      let stepObserver = null;
      let workshopObserver = null;
      let paneObserver = null;
      let paneMutations = null;
      const layoutObservers = [];
      let paneFrame = 0;
      let pendingPath = null;
      // Which of Import/Draw's two steps the shared stage shows, or null
      // while that path is not on screen.
      let ownStep = null;

      function listen(target, type, handler, options) {
        if (!target?.addEventListener) return;
        target.addEventListener(type, handler, options);
        listeners.push({ target, type, handler, options });
      }

      function element(tag, className, text) {
        const item = doc.createElement(tag);
        if (className) item.className = className;
        if (text != null) item.textContent = text;
        return item;
      }

      function icon(id) {
        const svg = doc.createElementNS('http://www.w3.org/2000/svg', 'svg');
        svg.setAttribute('class', 'icon');
        svg.setAttribute('aria-hidden', 'true');
        const use = doc.createElementNS('http://www.w3.org/2000/svg', 'use');
        use.setAttribute('href', `#${id}`);
        svg.appendChild(use);
        return svg;
      }

      function tab() { return node('tab-explorer'); }

      /* Route segments ---------------------------------------------------- */
      function choice(pathId) {
        return doc.querySelector?.(
          `#create-start-choices [data-route-choice="${pathId}"]`) || null;
      }

      /* The purpose the author already gave, or the server's default on a
         first visit. A segment never re-asks it; Change still does. */
      let lastPurpose = '';

      function rememberedPurpose() {
        return knownPurpose() || DEFAULT_PURPOSE;
      }

      /* The purpose the author has actually given, or nothing: unlike
         rememberedPurpose, no default stands in for an answer never made. */
      function knownPurpose() {
        const current = tab()?.dataset.createPurpose || '';
        if (current && current !== SKIPPED) return current;
        if (lastPurpose) return lastPurpose;
        try {
          const saved = JSON.parse(storage?.getItem?.(ROUTE_KEY) || 'null');
          if (saved?.purpose && saved.purpose !== SKIPPED) return String(saved.purpose);
        } catch (_error) { /* no saved route */ }
        return '';
      }

      /* Answer the purpose question the chooser has just rendered. The
         answer is read before anything is clicked: Change clears it. */
      function answerPurpose(wanted) {
        const button = choice(wanted)
          || doc.querySelector?.('#create-start-choices [data-route-choice]');
        button?.click();
      }

      /* A segment is the whole answer: it names the path, keeps the purpose
         already given, and lands on that route's surface. Every click lands
         on the chooser's own buttons, so the routing controller keeps owning
         the state machine; only Change shows the purpose card again. */
      let switchTimer = null;

      /* Between a segment click and the server's answer the chooser would
         flash its cards for a frame or two. The tab wears this class for
         that moment, and the sheet hides the chooser while it does. */
      function beginSwitch(pathId) {
        const host = tab();
        if (!host) return;
        host.classList.add('create-route-switching');
        // The route being answered decides the stage meanwhile. Without it
        // the chooser's own "asking" state reports a seed search as live and
        // the empty candidates box paints for those frames.
        host.dataset.createPendingPath = pathId || '';
        if (switchTimer) win.clearTimeout?.(switchTimer);
        switchTimer = win.setTimeout?.(endSwitch, 5000);
      }

      function endSwitch() {
        if (switchTimer) win.clearTimeout?.(switchTimer);
        switchTimer = null;
        const host = tab();
        if (!host) return;
        host.classList.remove('create-route-switching');
        delete host.dataset.createPendingPath;
      }

      /* Generate with a map still attached would keep building from the map
         under a Generate label. The bridge asks first: keep the map (and
         stay on Import/Draw) or start a clean generated world. */
      function chooseSegment(pathId) {
        const bridge = win.AtlasEditorBridge;
        if (pathId === 'generate' && bridge?.state?.terrainImportUpload
            && DOOR_PATHS.includes(tab()?.dataset.createPath || '')
            && typeof bridge.leaveImportDraft === 'function') {
          Promise.resolve(bridge.leaveImportDraft()).then((leave) => {
            if (leave) switchSegment(pathId);
            else syncSegments();
          });
          return;
        }
        switchSegment(pathId);
      }

      function switchSegment(pathId) {
        const state = tab()?.dataset.createRouteState;
        const purpose = rememberedPurpose();
        if (tab()?.dataset.createPath === pathId && state !== 'asking') {
          if (pathId === 'deep_time') context.switchTab?.('history');
          else if (DOOR_PATHS.includes(pathId)) openDoor(pathId);
          else {
            // Back to the route's own stage: a segment for a route with a
            // seed search dismisses doors summoned over it.
            doorsSummoned = null;
            // Re-light the segments too: Import/Draw stayed lit after the
            // author came back to Generate (a tester saw both "on").
            syncSegments();
          }
          return;
        }
        pendingPath = pathId;
        // One step, no questions: the segment already carries both answers.
        // app.js publishes this on its one bridge, not as a global of its own.
        const answerRoute = win.AtlasEditorBridge?.answerCreateRoute;
        if (typeof answerRoute === 'function') {
          beginSwitch(pathId);
          syncSegments();
          answerRoute(pathId, purpose);
          return;
        }
        syncSegments();
        // Without that hook (the layout fixture), drive the chooser's own
        // buttons and keep it hidden for the frames in between.
        beginSwitch(pathId);
        if (state === 'asking') {
          if (!choice(pathId)) node('create-start-back')?.click();
        } else {
          node('create-route-change')?.click();
        }
        choice(pathId)?.click();
        answerPurpose(purpose);
      }

      let lastPath = '';

      function syncSegments() {
        const current = tab()?.dataset.createPath || '';
        const state = tab()?.dataset.createRouteState || '';
        for (const actions of doc.querySelectorAll?.(
          '#tab-explorer :is(.create-describe-actions, .create-describe-foot)') || []) {
          actions.inert = state === 'asking';
          actions.setAttribute('aria-hidden', String(actions.inert));
        }
        // A newly chosen route forgets a door that was summoned on the last
        // one; a map on the bench keeps the doors on screen regardless.
        if (current && current !== lastPath) doorsSummoned = null;
        lastPath = current;
        const shown = state === 'asking'
          ? (pendingPath || tab()?.dataset.createAskingPath || '')
          : (current || pendingPath || '');
        // Doors summoned over a route with a seed search are what the author
        // is looking at, so their segment is the live one until they pick a
        // card or go back — one segment is lit, never two.
        const summoned = Boolean(doorsSummoned);
        for (const button of routes?.querySelectorAll('[data-create-segment]') || []) {
          const paths = (button.dataset.createPaths || '').split(' ').filter(Boolean);
          // A segment stands for every route it opens, so Import/Draw reads
          // as the live one on either of them.
          const selected = summoned
            ? paths.some(path => DOOR_PATHS.includes(path))
            : paths.includes(shown);
          button.classList.toggle('is-active', selected);
          button.setAttribute('aria-pressed', String(selected));
          if (button.dataset.createSegment === SHAPES_SEGMENT.id) syncShapes(selected ? shown : '');
        }
        if (state === 'resolved' || state === 'manual') {
          pendingPath = null;
          endSwitch();
        }
        const purpose = tab()?.dataset.createPurpose || '';
        if (purpose && purpose !== SKIPPED) lastPurpose = purpose;
        syncDoors();
        renderSteps();
      }

      function segmentButton(segment) {
        const button = element('button', 'create-route-segment');
        button.type = 'button';
        button.dataset.createSegment = segment.id;
        button.dataset.tip = segment.tip;
        button.dataset.createPaths = segment.paths.join(' ');
        button.setAttribute('aria-pressed', 'false');
        const label = element('span', 'create-route-segment-label', t(segment.label));
        label.dataset.i18n = segment.label;
        button.append(icon(segment.icon), label);
        // An experimental start follows the depth, as its card does.
        if (segment.depth) button.dataset.depth = segment.depth;
        if (segment.shapes) return shapesSegment(segment, button);
        // A segment that stands for one route sets it. The one that stands
        // for the pair opens them and lets the author answer.
        listen(button, 'click', () => {
          if (segment.paths.length === 1) chooseSegment(segment.paths[0]);
          else openDoor(null);
        });
        return button;
      }

      /* World shapes: one segment that opens a menu of the shapes. A row
         does what its own segment did: the ringworld and the doughnut open
         their workshops, a door with no route (the flat world) opens its
         own sheet, as its card does, and the disc sets its route. */
      function openShape(row) {
        if (row.id === 'ringworld') globalThis.AtlasRingworldCreate?.open();
        else if (row.id === 'planet_ring') globalThis.AtlasRingworldCreate?.open(null, 'planet_ring');
        else if (row.id === 'torus') globalThis.AtlasTorusCreate?.open();
        else if (row.door) node(row.door)?.click();
        else chooseSegment(row.id);
      }

      let shapesButton = null;
      let shapesMenu = null;

      // The rows the depth leaves on screen, in order.
      function shapeItems() {
        return [...(shapesMenu?.querySelectorAll('[data-create-shape]') || [])]
          .filter(item => item.getClientRects().length > 0);
      }

      function setShapesOpen(open, { focus = '' } = {}) {
        if (!shapesMenu || !shapesButton) return;
        shapesMenu.hidden = !open;
        shapesButton.setAttribute('aria-expanded', String(open));
        if (open) {
          const items = shapeItems();
          const chosen = items.find(item => item.classList.contains('is-active'));
          const target = focus === 'last' ? items.at(-1) : (chosen || items[0]);
          target?.focus({ preventScroll: true });
        } else if (focus === 'button') {
          shapesButton.focus({ preventScroll: true });
        }
      }

      function shapesSegment(segment, button) {
        const wrap = element('div', 'create-route-shapes');
        const menu = element('div', 'create-shapes-menu');
        menu.id = 'create-shapes-menu';
        menu.setAttribute('role', 'menu');
        menu.setAttribute('aria-label', t(segment.label));
        menu.hidden = true;
        button.setAttribute('aria-haspopup', 'menu');
        button.setAttribute('aria-expanded', 'false');
        button.setAttribute('aria-controls', menu.id);
        for (const row of segment.shapes) {
          const item = element('button', 'create-shape-item');
          item.type = 'button';
          item.tabIndex = -1;
          item.setAttribute('role', 'menuitem');
          item.dataset.createShape = row.id;
          item.dataset.tip = row.note;
          if (row.depth) item.dataset.depth = row.depth;
          const words = element('span', 'create-shape-words');
          const name = element('strong', '', t(row.label));
          name.dataset.i18n = row.label;
          const note = element('span', 'create-shape-note', t(row.note));
          note.dataset.i18n = row.note;
          words.append(name, note);
          item.append(icon(row.icon), words);
          listen(item, 'click', () => {
            // The keyboard waits on World shapes, so a workshop dialog that
            // closes gives it back there; the hidden row would leave it on
            // the page.
            setShapesOpen(false, { focus: 'button' });
            openShape(row);
          });
          menu.appendChild(item);
        }
        shapesButton = button;
        shapesMenu = menu;
        listen(button, 'click', () => setShapesOpen(menu.hidden));
        listen(button, 'keydown', event => {
          if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp') return;
          event.preventDefault();
          setShapesOpen(true, { focus: event.key === 'ArrowUp' ? 'last' : '' });
        });
        listen(menu, 'keydown', event => {
          const items = shapeItems();
          const at = items.indexOf(doc.activeElement);
          let next = null;
          if (event.key === 'ArrowDown') next = items[(at + 1) % items.length];
          else if (event.key === 'ArrowUp') next = items[(at - 1 + items.length) % items.length];
          else if (event.key === 'Home') next = items[0];
          else if (event.key === 'End') next = items.at(-1);
          else if (event.key === 'Escape') {
            event.preventDefault();
            event.stopPropagation();
            setShapesOpen(false, { focus: 'button' });
            return;
          } else if (event.key === 'Tab') {
            setShapesOpen(false);
            return;
          }
          if (!next) return;
          event.preventDefault();
          next.focus({ preventScroll: true });
        });
        // A press anywhere else puts the menu away.
        listen(doc, 'pointerdown', event => {
          if (!menu.hidden && !wrap.contains(event.target)) setShapesOpen(false);
        });
        wrap.append(button, menu);
        return wrap;
      }

      /* The shapes segment names the shape on screen, when one is, and the
         menu marks it; otherwise it names them all. */
      function syncShapes(shown) {
        const segment = SEGMENTS.find(row => row.id === SHAPES_SEGMENT.id);
        const row = segment?.shapes.find(shape => shape.id === shown);
        const label = shapesButton?.querySelector('.create-route-segment-label');
        const text = row ? row.label : SHAPES_SEGMENT.label;
        if (label && label.dataset.i18n !== text) {
          label.dataset.i18n = text;
          label.textContent = t(text);
        }
        for (const item of shapesMenu?.querySelectorAll('[data-create-shape]') || []) {
          const chosen = item.dataset.createShape === shown;
          item.classList.toggle('is-active', chosen);
          if (chosen) item.setAttribute('aria-current', 'true');
          else item.removeAttribute('aria-current');
        }
      }

      /* Strip ------------------------------------------------------------- */
      /* The one header: route segments, the step bar, and the route's name
         with Change. Everything a step needs lives on its own stage. */
      function buildStrip() {
        const contract = node('create-contract');
        const route = node('create-route');
        if (!contract) return false;
        contract.classList.add('create-strip');
        strip = element('div', 'create-strip-row');
        strip.id = 'create-strip';

        routes = element('nav', 'create-strip-routes');
        routes.setAttribute('aria-label', t('Ways to begin'));
        for (const segment of SEGMENTS) routes.appendChild(segmentButton(segment));
        strip.appendChild(routes);

        stepBar = node('create-steps');
        if (stepBar) strip.appendChild(stepBar);

        const routeCell = element('div', 'create-strip-route');
        for (const id of ['create-route-title', 'btn-create-earth', 'create-route-change']) {
          const item = node(id);
          if (item) routeCell.appendChild(item);
        }
        strip.appendChild(routeCell);

        contract.insertBefore(strip, contract.firstChild);

        // The numbered step bar is the visible route navigation; the legacy
        // route summary stays in its hidden source container.
        if (route) route.classList.add('create-route-emptied');
        return true;
      }

      function measureStrip() {
        const host = tab();
        const contract = node('create-contract');
        if (!host || !contract) return;
        host.style.setProperty(
          '--create-strip-h',
          `${Math.ceil(contract.getBoundingClientRect().height)}px`);
      }

      /* Steps ------------------------------------------------------------- */
      // The step on screen per path family; what a reload or a click asked
      // for that the work has not reached yet; whether a search was asked
      // for in this session (its stage opens before the first result does).
      const views = { search: 'describe', own: 'map' };
      let wanted = null;
      let restoring = null;
      let searching = false;
      let detour = false;
      const lastProgress = { search: '', own: '' };
      const stageScroll = {};

      function readSteps() {
        try {
          const raw = storage?.getItem?.(STEP_KEY);
          const value = raw ? JSON.parse(raw) : null;
          if (!value || typeof value !== 'object') return null;
          // Older sessions stored the preview as a separate Choose step.
          if (value.search === 'choose') value.search = 'build';
          return value;
        } catch (_error) { return null; }
      }

      function writeSteps(model) {
        try {
          storage?.setItem?.(STEP_KEY, JSON.stringify({
            search: views.search, own: views.own,
            seed: model?.path === 'seed',
          }));
        } catch (_error) { /* private browsing: steps still work this session */ }
      }

      /* What the generation controls last published. Before they have, the
         sheet is on its first step. */
      function readModel() {
        const host = stepBar || node('create-steps');
        let path = host?.dataset?.createPath || 'search';
        let published = String(host?.dataset?.createReachable || '')
          .split(' ').filter(Boolean);
        // The route can change before the controls publish again: an
        // Import/Draw route -- or one being answered -- is that path's
        // first step until they do.
        const route = tab()?.dataset.createPendingPath || tab()?.dataset.createPath;
        if (path !== 'own' && DOOR_PATHS.includes(route)) {
          path = 'own';
          published = [];
        }
        const family = path === 'own' ? 'own' : 'search';
        const reachable = new Set([STEPS[family][0], ...published]);
        if (family === 'search') reachable.add('candidates');
        return {
          path, family, reachable,
          ready: Boolean(host?.dataset?.createReachable),
          progress: host?.dataset?.createStep || '',
        };
      }

      /* A step that cannot be opened falls back to the nearest one before it
         that can; never forward. */
      function settle(family, step, reachable) {
        const list = STEPS[family];
        let index = list.indexOf(step);
        if (index < 0) index = list.length - 1;
        for (; index >= 0; index -= 1) {
          if (reachable.has(list[index])) return list[index];
        }
        return list[0];
      }

      function stages() {
        return [...(doc.querySelectorAll?.('#create-foundry .create-stage') || [])];
      }

      function stageNamed(name) {
        return stages().find(stage => stage.dataset.createStage === name) || null;
      }

      // Each stage scrolls on its own; a hidden one forgets where it was, so
      // the offset is kept for it and handed back when it returns.
      function scrollerOf(stage) {
        const host = tab();
        return host && win.getComputedStyle?.(host)?.overflowY === 'auto'
          && host.scrollHeight > host.clientHeight + 1 ? host : stage;
      }

      function showStage(name) {
        const host = tab();
        const before = host?.dataset.createView || '';
        if (before === name) return false;
        const leaving = stageNamed(before);
        if (leaving && !leaving.hidden) stageScroll[before] = leaving.scrollTop;
        if (host) host.dataset.createView = name;
        if (doc.body?.dataset) doc.body.dataset.createView = name;
        for (const stage of stages()) stage.hidden = stage.dataset.createStage !== name;
        const arriving = stageNamed(name);
        if (arriving) arriving.scrollTop = stageScroll[name] || 0;
        // A phone scrolls the whole page; a new stage starts at its top.
        if (host && before && scrollerOf(arriving) === host) {
          host.scrollTop = Math.min(host.scrollTop, (arriving?.offsetTop || 0) - 8);
        }
        return true;
      }

      function stepButtons() {
        return [...(stepBar?.querySelectorAll?.('.create-step') || [])];
      }

      /* Returns whether the bar came or went, which moves the strip. */
      function renderStepBar(shownFamily, current, reachable) {
        if (!stepBar) return false;
        // Import/Draw's first page is the choice between them; its steps
        // are the chosen flow's, so the bar shows once a flow is open.
        const choosing = shownFamily === 'own' && current === 'map';
        const toggled = stepBar.hidden !== choosing;
        stepBar.hidden = choosing;
        for (const list of stepBar.querySelectorAll('[data-steps-for]')) {
          list.hidden = list.dataset.stepsFor !== shownFamily;
        }
        const list = STEPS[shownFamily];
        const currentIndex = list.indexOf(current);
        for (const item of stepBar.querySelectorAll(
          `[data-steps-for="${shownFamily}"] [data-create-step]`)) {
          const step = item.dataset.createStep;
          const button = item.querySelector('.create-step');
          const index = list.indexOf(step);
          const open = reachable.has(step);
          if (step === 'choices') item.hidden = reachable.has('build') && !open;
          const mark = step === current ? 'current'
            : !open ? 'ahead' : index < currentIndex ? 'done' : 'open';
          item.dataset.stepState = mark;
          if (!button) continue;
          if (mark === 'current') button.setAttribute('aria-current', 'step');
          else button.removeAttribute('aria-current');
          button.setAttribute('aria-disabled', String(!open));
          const reason = open ? '' : (NOT_YET[shownFamily][step] || '');
          button.dataset.tip = reason || t('Open the {step} step to review your choices.', {step: t(STEP_NAMES[step])});
        }
        // The other list says nothing: one current step on the sheet.
        for (const item of stepBar.querySelectorAll(
          `[data-steps-for]:not([data-steps-for="${shownFamily}"]) [data-create-step]`)) {
          delete item.dataset.stepState;
          item.querySelector('.create-step')?.removeAttribute('aria-current');
        }
        return toggled;
      }

      /* Back goes to the nearest step before this one that can be opened;
         from the brief opened off the Import/Draw path, back to that path. */
      function backTarget(family, current, reachable) {
        if (detour) return views.own;
        if (family === 'search' && current === 'build'
            && stepBar?.dataset?.createPath === 'seed') return 'describe';
        const list = STEPS[family];
        for (let index = list.indexOf(current) - 1; index >= 0; index -= 1) {
          if (reachable.has(list[index])) return list[index];
        }
        return '';
      }

      function renderStageLinks(family, current, reachable) {
        const back = backTarget(family, current, reachable);
        for (const button of doc.querySelectorAll?.('#create-foundry [data-create-back]') || []) {
          button.hidden = !back;
          button.dataset.createTarget = back;
          if (back) {
            button.textContent = `← ${t(STEP_NAMES[back])}`;
            button.dataset.tip = t('Open the {step} step to review your choices.', {step: t(STEP_NAMES[back])});
          }
        }
        for (const button of doc.querySelectorAll?.(
          '#create-foundry .create-stage-next[data-create-go]:not([data-import-next])') || []) {
          const target = button.dataset.createGo;
          button.dataset.tip = t('Open the {step} step to review your choices.', {step: t(STEP_NAMES[target])});
          button.hidden = detour || !STEPS[family].includes(target) || !reachable.has(target);
        }
        labelMapPages(family, current, reachable);
      }

      /* The map review's action bar, for the page on screen: Next names the
         page after this one, shown on the coastline once it is confirmed and
         on every later page; after the last it is the Candidates step, and
         Continue to Build stays the quiet way past it. The review draws
         itself again after each reading, so this runs after it does too. */
      function labelMapPages(family, current, reachable) {
        const page = family === 'own' && !detour ? current : '';
        const index = MAP_PAGES.indexOf(page);
        const nextStep = reachable.has('build') && !reachable.has('choices') ? 'build' : 'choices';
        const target = index >= 0 ? MAP_PAGES[index + 1] || nextStep : '';
        const confirmed = reachable.has('build');
        for (const next of doc.querySelectorAll?.('#create-foundry [data-import-next]') || []) {
          next.hidden = !target || (!confirmed && (page === 'review' || target === 'choices'));
          if (target) {
            next.dataset.createGo = target;
            next.dataset.tip = t('Open the {step} step to review your choices.', {step: t(STEP_NAMES[target])});
            const label = t('Next: {step} →', { step: t(STEP_NAMES[target]) });
            if (next.textContent !== label) next.textContent = label;
          }
        }
      }

      function relabelMapPages() {
        const model = readModel();
        const current = detour ? '' : views[model.family];
        renderStageLinks(model.family, current, model.reachable);
      }

      function renderSteps() {
        if (!stepBar) return;
        const model = readModel();
        const { family, reachable } = model;
        // The step a reload left on: as near to it as the restored work
        // reaches, until it is reached or the author goes somewhere else.
        if (restoring && model.ready) {
          const saved = restoring;
          if (saved.seed && model.path !== 'seed' && family === 'search') {
            restoreSeedPath();
          }
          if (saved[family]) {
            views[family] = saved[family];
            if (reachable.has(saved[family])) delete saved[family];
          }
        }
        let focusAfter = null;
        if (wanted && wanted.family === family && reachable.has(wanted.step)) {
          views[family] = wanted.step;
          focusAfter = wanted.focus || null;
          wanted = null;
          detour = false;
        }
        // A map arriving opens its coastline. Confirming it opens the next
        // page (coastlineConfirmed), not Build: the progress can step back
        // and forth on its own while a confirmed map is read again, and a
        // reload that finds a confirmed map stays where it was left.
        if (family === 'own' && model.progress !== lastProgress.own
            && model.progress === 'review' && lastProgress.own !== 'build') {
          views.own = 'review';
        }
        lastProgress[family] = model.progress;
        if (family !== 'own') detour = false;
        views[family] = settle(family, views[family], reachable);
        let shown = family;
        let current = views[family];
        let stage = STAGE_OF[current];
        if (detour) {
          stage = 'describe';
          current = '';
        } else if (family === 'search' && doorsSummoned) {
          // The doors asked for over the search: the Import/Draw bar, on its
          // first step, until a door is chosen or the author goes back.
          shown = 'own';
          current = 'map';
          stage = 'candidates';
        }
        const changed = showStage(stage);
        // The brief opened from the Import/Draw path: the map is the world's
        // geography, so the seed search beneath it steps aside.
        const host = tab();
        ownStep = !detour && shown === 'own' ? current : null;
        if (host) {
          if (detour) host.dataset.createDetour = 'true';
          else delete host.dataset.createDetour;
          if (ownStep) host.dataset.createOwnStep = ownStep;
          else delete host.dataset.createOwnStep;
        }
        syncBench();
        const barMoved = renderStepBar(
          shown, current, shown === family ? reachable : new Set(['map']));
        renderStageLinks(family, current, reachable);
        if (model.ready) writeSteps(model);
        if (changed || barMoved) measureStrip();
        if (stage === 'describe') queueBrief();
        syncAdvanced();
        // The control the author asked for, now that its stage is shown.
        if (focusAfter && !focusAfter.closest?.('[hidden]')) {
          focusAfter.focus?.({ preventScroll: true });
          focusAfter.select?.();
        }
      }

      /* Restore the known-seed context without navigating away from the
         saved step, once the generation controls are listening. */
      let seedRestoreTries = 0;
      function restoreSeedPath() {
        if (!restoring?.seed) return;
        restoring.seed = false;
        const attempt = () => {
          if (readModel().path === 'seed' || seedRestoreTries > 20) return;
          seedRestoreTries += 1;
          node('create-step-build')?.dispatchEvent?.(new win.Event('cartovox:restore-seed'));
          win.setTimeout?.(attempt, 150);
        };
        win.setTimeout?.(attempt, 0);
      }

      /* Focus lands on the step's first meaningful control when the stage
         names one (data-create-autofocus), or on its heading. A page of the
         map review is focused by its own title. */
      function focusStage(name) {
        const page = name === 'candidates' && MAP_PAGES.includes(ownStep)
          ? node('import-workshop')?.querySelector?.(`[data-import-page-title="${ownStep}"]`) : null;
        if (page) {
          page.focus?.({ preventScroll: true });
          return;
        }
        const stage = stageNamed(name);
        const wanted = [...(stage?.querySelectorAll?.('[data-create-autofocus]') || [])]
          .find(item => !item.closest?.('[hidden]') && !item.disabled);
        const seed = name === 'build' && readModel().path === 'seed'
          ? node('header-seed-input') : null;
        const target = seed || wanted || stage?.querySelector?.('[tabindex="-1"]');
        target?.focus?.({ preventScroll: true });
        if (seed) seed.select?.();
      }

      /* The action bar's middle: one line saying what the step needs or
         has. Every stage foot gets the line; a step's controller writes it
         through setStepStatus(name, text), name being the step or stage. */
      function addStatusLines() {
        for (const foot of doc.querySelectorAll?.('#create-foundry .create-stage-foot') || []) {
          if (foot.querySelector?.(':scope > .create-actionbar-status')) continue;
          const line = element('p', 'create-actionbar-status');
          line.setAttribute('role', 'status');
          line.setAttribute('aria-live', 'polite');
          line.dataset.createStatus = foot.dataset.createStatusFor
            || foot.closest?.('.create-stage')?.dataset.createStage || '';
          const back = foot.querySelector?.(':scope > .create-stage-back');
          if (back) back.insertAdjacentElement('afterend', line);
          else foot.insertBefore(line, foot.firstChild);
        }
      }

      function setStepStatus(name, text) {
        const step = STAGE_OF[name] && !doc.querySelector?.(
          `.create-actionbar-status[data-create-status="${name}"]`) ? STAGE_OF[name] : name;
        const line = doc.querySelector?.(
          `.create-actionbar-status[data-create-status="${step}"]`);
        if (!line) return false;
        const value = t(String(text || ''));
        if (line.textContent !== value) line.textContent = value;
        return true;
      }

      /* Open a step. Unreachable steps say why on hover and do nothing. The
         brief can be opened from the Import/Draw path too; it is not one of
         that path's steps, so it is a detour that Back returns from. */
      function go(step, options = {}) {
        const model = readModel();
        if (!step) return false;
        if (step === 'choose') step = 'build';
        if (step === 'describe' && model.family === 'own') {
          detour = true;
        } else {
          if (!STEPS[model.family].includes(step) || !model.reachable.has(step)) {
            return false;
          }
          detour = false;
          views[model.family] = step;
          wanted = null;
          if (restoring) delete restoring[model.family];
        }
        if (model.family === 'search' && doorsSummoned) {
          doorsSummoned = null;
          syncSegments();
        }
        renderSteps();
        if (options.focus) focusStage(STAGE_OF[step] || step);
        return true;
      }

      /* A fresh way in (the title screen's New world): Generate's brief,
         whatever way in was used last, with Planet showing and focus on
         the brief heading. An earlier search's candidates stay one
         click on, on the step bar. A remembered route still loading is
         waited for, so it cannot answer over this one. */
      async function startAtFirstStep({ section = 'planet' } = {}) {
        for (let tries = 0; tab()?.dataset.createRouteState === 'loading' && tries < 50; tries += 1) {
          await new Promise(resolve => win.setTimeout(resolve, 100));
        }
        restoring = null;
        wanted = null;
        detour = false;
        views.search = STEPS.search[0];
        views.own = STEPS.own[0];
        doorsSummoned = null;
        const state = tab()?.dataset.createRouteState;
        if (tab()?.dataset.createPath !== 'generate' && state !== 'manual') {
          const answerRoute = win.AtlasEditorBridge?.answerCreateRoute;
          if (typeof answerRoute === 'function') {
            beginSwitch('generate');
            syncSegments();
            await answerRoute('generate', rememberedPurpose(), { revealNext: false });
          } else {
            switchSegment('generate');
          }
        }
        syncSegments();
        renderSteps();
        showBriefSection(section);
        focusStage(STAGE_OF[views.search]);
        return true;
      }

      /* Ask for a step the work is about to reach: a search opens its
         stage, Build can also open directly for a known seed. */
      function want(step, family = 'search', focus = null) {
        wanted = { family, step, focus };
        if (restoring) delete restoring[family];
        renderSteps();
      }

      /* The stage that holds an element, opened -- for the guide, the tour
         and anything else that reveals a control by id. A stage ahead of the
         work opens the furthest one that can be. Inside the map review the
         page that holds it is opened; the review itself keeps the page on
         screen, unless ``options.page`` asks for one (a new map opens on its
         coastline). */
      function revealStageOf(target, options = {}) {
        const stage = target?.closest?.('#create-foundry .create-stage');
        if (!stage) return false;
        // Palette and tutorial links may target a brief hidden by the picker.
        if (tab()?.dataset.createRouteState === 'asking') node('create-start-skip')?.click();
        const name = stage.dataset.createStage;
        // A brief control lives in one of the brief's sections: that one.
        const section = target.closest?.('.brief-section');
        if (section) showBriefSection(section.dataset.briefSection);
        const model = readModel();
        // The doors and the review share a stage, so the one asked for is
        // the step: the review as soon as its map is reachable.
        if (name === 'candidates' && model.family === 'own') {
          const inReview = target.closest?.('#import-workshop');
          const holder = inReview ? target.closest?.('[data-import-page]') : null;
          const asked = MAP_PAGES.includes(options?.page) ? options.page : null;
          const page = String(holder?.dataset?.importPage || '').split(' ')[0];
          const step = !inReview ? 'map'
            : asked || (MAP_PAGES.includes(page) ? page
              : (MAP_PAGES.includes(views.own) ? views.own : 'review'));
          if (stage.hidden || views.own !== step) want(step, 'own');
          return true;
        }
        if (!stage.hidden) return true;
        if (name === 'describe') return go('describe');
        // The furthest reachable step the stage shows: the map review rather
        // than the doors above it.
        const step = STEPS[model.family].filter(item => STAGE_OF[item] === name
          && model.reachable.has(item)).pop();
        if (step) return go(step);
        return go(settle(model.family, 'build', model.reachable));
      }

      function onStepKey(event) {
        const button = event.target?.closest?.('.create-step');
        if (!button) return;
        const visible = stepButtons().filter(item => !item.closest('[hidden]'));
        const index = visible.indexOf(button);
        const next = {
          ArrowRight: visible[index + 1], ArrowLeft: visible[index - 1],
          Home: visible[0], End: visible[visible.length - 1],
        }[event.key];
        if (!next) return;
        event.preventDefault?.();
        next.focus?.();
      }

      function wireSteps() {
        listen(stepBar, 'click', event => {
          const button = event.target?.closest?.('.create-step');
          if (!button || button.getAttribute('aria-disabled') === 'true') return;
          const seedEntry = button.dataset.createGo === 'build' && readModel().path === 'seed';
          go(button.dataset.createGo, { focus: seedEntry });
          // Back to Import/Draw's choice the bar goes, and the button with
          // it: the choice's heading takes the focus.
          if (stepBar.hidden) focusStage(STAGE_OF[button.dataset.createGo]);
        });
        listen(stepBar, 'keydown', onStepKey);
        listen(node('create-foundry'), 'click', event => {
          const back = event.target?.closest?.('[data-create-back]');
          if (back) {
            // A Back drawn after the bar was last labelled (the map review
            // re-renders itself) asks where back is now.
            const model = readModel();
            const target = back.dataset.createTarget
              || backTarget(model.family, views[model.family], model.reachable);
            if (detour) {
              detour = false;
              renderSteps();
              focusStage(STAGE_OF[views.own]);
            } else {
              go(target, { focus: true });
            }
            return;
          }
          const forward = event.target?.closest?.('[data-create-go]');
          if (forward && !forward.classList.contains('create-step')) {
            go(forward.dataset.createGo, { focus: true });
          }
        });
        // The search opens its stage at once; the scan shows there. It
        // refuses an invalid seed, so that sends the author to the field.
        listen(node('btn-roll-batch'), 'click', () => {
          if (node('header-seed-input')?.getAttribute('aria-invalid') === 'true') {
            go('build');
            return;
          }
          searching = true;
          want('candidates');
        });
        listen(node('btn-create-seed-exit'), 'click', () => want('describe'));
        // The review's way on to Build, from any page once the coastline is
        // confirmed.
        listen(node('import-workshop'), 'click', event => {
          if (event.target?.closest?.('[data-import-continue]:not([disabled])')) {
            want('build', 'own');
          }
        });
        if (win.MutationObserver && stepBar) {
          stepObserver = new win.MutationObserver(renderSteps);
          stepObserver.observe(stepBar, {
            attributes: true,
            attributeFilter: ['data-create-path', 'data-create-step',
              'data-create-reachable'],
          });
        }
      }

      /* Doors: an existing map and a blank canvas ------------------------- */
      function workshopOpen() {
        const workshop = node('import-workshop');
        return Boolean(workshop && !workshop.classList.contains('hidden'));
      }

      function cardKind(target) {
        const card = target?.closest?.('.create-door');
        // The flat world's door opens its own sheet; it is neither route.
        if (!card || card.classList.contains('flat-world-entry')) return null;
        return card.classList.contains('blank-canvas-entry') ? 'draw' : 'import';
      }

      /* The two cards and the workshop stand in the markup's holder
         (#create-doors-source) and are composed here into the path's first
         two steps. They show for the Import and Draw routes, whenever a map
         is on the bench, and whenever a door was asked for from elsewhere
         (the tour, the Library's start cards). */
      function buildDoors() {
        const stage = doc.querySelector?.('#tab-explorer .candidate-stage');
        if (!stage) return false;
        const source = node('create-doors-source');
        const upload = source?.querySelector?.('.heightfield-upload:not(.blank-canvas-entry):not(.flat-world-entry)') || null;
        const canvas = source?.querySelector?.('.blank-canvas-entry') || null;
        // The flat world's door and its sheet (flat-world-create.js) stood in
        // the holder too, and went with it when it was removed below: the
        // sheet could not be opened at all.
        const flat = source?.querySelector?.('.flat-world-entry') || null;
        const flatSheet = node('flat-world-dialog');
        const workshop = node('import-workshop');
        if (!upload && !canvas && !workshop) return false;
        doors = element('section', 'create-doors');
        doors.id = 'create-doors';
        doors.setAttribute('aria-label', t('Begin from your own geography'));
        doors.hidden = true;
        const cards = element('div', 'create-doors-cards');
        if (upload) { upload.classList.add('create-door'); cards.appendChild(upload); }
        if (canvas) { canvas.classList.add('create-door'); cards.appendChild(canvas); }
        if (flat) { flat.classList.add('create-door'); cards.appendChild(flat); }
        // Step 1 in the shared frame: its head, the two cards, and the
        // action bar, whose way on is the review of a map already kept.
        const first = element('div', 'create-doors-step');
        const head = element('header', 'create-stage-head create-doors-head');
        const title = element('h2', '', t('Import or draw'));
        // Composed at start, often before the interface language is in:
        // marked, so it is said again in it (as the route segments are).
        title.dataset.i18n = 'Import or draw';
        title.id = 'create-doors-title';
        title.tabIndex = -1;
        head.appendChild(title);
        const foot = element('div', 'create-stage-foot create-doors-foot');
        foot.dataset.createStatusFor = 'map';
        const next = element('button', 'btn btn-primary create-stage-next', t('Next: review coastline →'));
        next.dataset.i18n = 'Next: review coastline →';
        next.type = 'button';
        next.id = 'btn-create-doors-next';
        next.dataset.createGo = 'review';
        next.hidden = true;
        foot.appendChild(next);
        first.append(head, cards, foot);
        doors.appendChild(first);
        if (workshop) doors.appendChild(workshop);
        // Not inside the doors, which are hidden on other routes: a modal
        // opened inside a hidden section is open but never drawn.
        if (flatSheet) (node('tab-explorer') || doc.body)?.appendChild?.(flatSheet);
        stage.insertBefore(doors, stage.firstChild);
        source?.remove?.();
        // A card is the route, and so is acting on one. Clicking a card
        // switches to it; reaching for its own control does the same without
        // making the author say so first. Removing a map is not an answer.
        listen(cards, 'click', event => {
          const kind = cardKind(event.target);
          if (!kind) return;
          const control = event.target.closest(
            'button, a, label, input, select, summary');
          if (control) {
            if (control.id !== 'btn-clear-heightfield') adoptRoute(kind);
            return;
          }
          if (tab()?.dataset.createPath === kind) return;
          chooseSegment(kind);
        });
        // A file can arrive without a click: chosen through the input a
        // label hides, or dropped straight onto the card.
        for (const name of ['change', 'drop']) {
          listen(cards, name, event => {
            const kind = cardKind(event.target);
            if (kind) adoptRoute(kind);
          });
        }
        if (workshop && win.MutationObserver) {
          workshopObserver = new win.MutationObserver(() => {
            syncDoors();
            // Drawn again after a reading: its Back and Next say where.
            relabelMapPages();
          });
          workshopObserver.observe(workshop, {
            attributes: true, attributeFilter: ['class', 'aria-busy'],
          });
        }
        return true;
      }

      let benchWasOpen = false;
      let benchScrollPending = false;
      let benchPage = null;

      function syncDoors() {
        if (!doors) return;
        const host = tab();
        const path = host?.dataset.createPendingPath || host?.dataset.createPath || '';
        const attached = workshopOpen();
        const show = DOOR_PATHS.includes(path) || attached || Boolean(doorsSummoned);
        doors.hidden = !show;
        tab()?.classList.toggle('create-doors-open', show);
        syncBench();
        // The routing controller makes the whole candidate area inert on a
        // route without a seed search. The doors live in that area now, so
        // while they are on screen it has to take pointer and keyboard again.
        const foundry = node('create-foundry');
        if (foundry && show && foundry.inert) {
          foundry.inert = false;
          foundry.setAttribute('aria-hidden', 'false');
        }
      }

      /* The review is on the bench while its map is attached and the step
         is the review; step 1 shows the doors with the map still kept. */
      function syncBench() {
        if (!doors) return;
        const kept = workshopOpen();
        const next = node('btn-create-doors-next');
        if (next) {
          next.classList.toggle('btn-primary', kept);
          next.classList.toggle('btn-ghost', !kept);
        }
        setStepStatus('map', kept ? 'Your map and its answers are kept' : '');
        const bench = workshopOpen() && (ownStep === null || MAP_PAGES.includes(ownStep));
        tab()?.classList.toggle('create-bench-open', bench);
        // On a phone the page scrolls: another page of the review starts at
        // its own top, not wherever the last one was left.
        if (bench && ownStep && benchPage && ownStep !== benchPage) {
          const workshop = node('import-workshop');
          const host = tab();
          if (workshop && host && scrollerOf(stageNamed('candidates')) === host) {
            workshop.scrollIntoView?.({ block: 'start' });
          }
        }
        benchPage = bench ? ownStep : null;
        // A map has just arrived: once the review has finished drawing, it
        // starts at the top of whatever scrolls, so its confirmation is the
        // first thing in view.
        if (bench && !benchWasOpen) benchScrollPending = true;
        if (!bench) benchScrollPending = false;
        const workshop = node('import-workshop');
        if (benchScrollPending && workshop
            && workshop.getAttribute('aria-busy') !== 'true'
            && workshop.querySelector('[data-confirm-import]')) {
          benchScrollPending = false;
          const stage = doc.querySelector?.('#tab-explorer .candidate-stage');
          if (stage) stage.scrollTop = 0;
          const host = tab();
          if (host) host.scrollTop = 0;
          workshop.scrollIntoView?.({ block: 'start' });
        }
        benchWasOpen = bench;
      }

      /* Open the pair. A kind aims at that card's own control; without one
         the pair opens with neither card claimed, which is the whole point
         of the merged segment. */
      function openDoor(kind, options = {}) {
        doorsSummoned = kind || DOORS_ANY;
        syncSegments();
        // Re-activating the tab already on screen repaints the whole sheet.
        if (!node('tab-explorer')?.classList.contains('active')) {
          context.switchTab?.('explorer');
        }
        const target = kind === 'draw' ? node('btn-draw-world')
          : kind === 'import' ? node('heightfield-drop') : doors;
        win.requestAnimationFrame?.(() => {
          target?.scrollIntoView?.({ block: kind ? 'center' : 'start' });
          if (kind && options.focus !== false) {
            target?.focus?.({ preventScroll: true });
          }
        });
      }

      /* The author has already acted on a card, so the route follows them
         rather than the other way round — and the door they are walking
         through is not opened underneath them again. */
      let adopting = false;
      let adoptTimer = null;

      function adoptRoute(kind) {
        if (tab()?.dataset.createPath === kind) return;
        adopting = true;
        if (adoptTimer) win.clearTimeout?.(adoptTimer);
        // A route that never resolves (an offline catalog) must not leave the
        // next door sealed.
        adoptTimer = win.setTimeout?.(() => {
          adopting = false;
          adoptTimer = null;
        }, 5000);
        chooseSegment(kind);
      }

      /* A tour task naming either door opens the pair with that card
         claimed, rather than revealing a control inside a stage that the
         route does not show. */
      /* The coastline was just confirmed on its page: on to the next one.
         From anywhere else (a page that gave it again) the author stays. */
      function coastlineConfirmed() {
        const model = readModel();
        if (model.family !== 'own' || detour || views.own !== 'review') return false;
        want('placement', 'own');
        return true;
      }

      function claimCapabilityTask(task) {
        const kind = DOOR_ELEMENTS[task?.element];
        if (!kind || !doors) return false;
        openDoor(kind);
        return true;
      }

      /* The routing controller asks before it leaves for a next action. A
         door's action opens the pair on this sheet. */
      function claimNextAction(next) {
        if (next?.element === 'create-describe-title') {
          startAtFirstStep({ section: 'story' });
          return true;
        }
        const kind = DOOR_ELEMENTS[next?.element];
        if (!kind) return false;
        if (adopting) {
          // The author opened this door themselves a moment ago; scrolling
          // and focusing it now would pull them back out of it.
          adopting = false;
          if (adoptTimer) win.clearTimeout?.(adoptTimer);
          adoptTimer = null;
          syncSegments();
          return true;
        }
        openDoor(kind);
        return true;
      }

      /* Deep Time: the one action goes where the eye lands ----------------- */
      function placeDeepTimeRun() {
        const controls = doc.querySelector?.('#tab-history .history-controls');
        const head = controls?.querySelector(':scope > .side-head');
        const run = node('btn-run-history');
        const status = node('history-run-status');
        if (!controls || !head || !run) return;
        const block = element('div', 'history-run-block');
        block.append(run);
        // The bar and Cancel go with the button: left where they were, a
        // running cycle's only feedback sat under the starting-crust card,
        // below the fold on a laptop.
        for (const id of ['history-job-progress', 'btn-cancel-history']) {
          const part = node(id);
          if (part) block.append(part);
        }
        if (status) block.append(status);
        head.insertAdjacentElement('afterend', block);
      }

      /* Brief sections ---------------------------------------------------- */
      /* The brief is seven sections, one on screen at a time, listed down
         the left with a word each for what it holds. Every control is the
         brief's own and keeps its id: a section is shown, never rebuilt. */
      let briefSection = 'planet';
      let briefObserver = null;

      function briefTabs() {
        return [...(doc.querySelectorAll?.('#brief-index [role="tab"]') || [])];
      }

      function briefSectionNamed(name) {
        return doc.querySelector?.(`#tab-explorer .brief-section[data-brief-section="${name}"]`) || null;
      }

      function readSection() {
        try {
          const saved = storage?.getItem?.(SECTION_KEY);
          return BRIEF_SECTIONS.includes(saved) ? saved : null;
        } catch (_error) { return null; }
      }

      /* Show one section. The index marks it; the pane starts at its top. */
      function showBriefSection(name, options = {}) {
        if (!BRIEF_SECTIONS.includes(name) || !briefSectionNamed(name)) return false;
        const changed = briefSection !== name;
        for (const entry of doc.querySelectorAll?.('[data-brief-entry]') || []) {
          entry.setAttribute('aria-pressed', String((entry.dataset.briefEntry === 'story') === (name === 'story')));
        }
        briefSection = name;
        for (const tabButton of briefTabs()) {
          const selected = tabButton.dataset.briefSection === name;
          tabButton.setAttribute('aria-selected', String(selected));
          tabButton.tabIndex = selected ? 0 : -1;
        }
        for (const section of doc.querySelectorAll?.('#tab-explorer .brief-section') || []) {
          section.hidden = section.dataset.briefSection !== name;
        }
        const host = tab();
        if (host) host.dataset.briefSection = name;
        if (['peoples', 'tongues'].includes(name) && doc.defaultView?.Event) {
          doc.dispatchEvent?.(new doc.defaultView.Event('atlas:preview-settlements'));
        }
        if (changed && name === 'advanced' && doc.defaultView?.Event) {
          briefSectionNamed(name).dispatchEvent?.(new doc.defaultView.Event('atlas:advanced-open'));
        }
        if (changed) {
          const pane = doc.querySelector?.('#tab-explorer .brief-panel');
          if (pane) pane.scrollTop = 0;
          // On a phone the whole Create page scrolls, not the brief's pane:
          // a section the author chooses starts at the top of the page, not
          // wherever the route questions left it, where its first settings
          // sat behind the search footer. The section itself goes to the
          // top: with an icon on every tab the tabs alone fill a third of a
          // phone, and they are one scroll up.
          const section = briefSectionNamed(name);
          if (options.reveal && host && section && host.scrollHeight > host.clientHeight + 1) {
            host.scrollTop += section.getBoundingClientRect().top - host.getBoundingClientRect().top;
          }
        }
        if (options.remember !== false) {
          try { storage?.setItem?.(SECTION_KEY, name); }
          catch (_error) { /* private browsing: the section holds for the session */ }
        }
        if (options.focus) {
          doc.getElementById?.(`brief-tab-${name}`)?.focus?.({ preventScroll: true });
        }
        queueBrief();
        syncAdvanced();
        return true;
      }

      /* Advanced is on screen when Describe is and its section is chosen.
         "Your world so far" turns into what the settings do for exactly as
         long; app.js hears the change and wakes the preview. */
      let advancedOpen = false;
      function syncAdvanced() {
        const host = tab();
        const open = Boolean(host) && host.dataset.createView === 'describe'
          && briefSection === 'advanced';
        if (open === advancedOpen) return;
        advancedOpen = open;
        const consequence = node('advanced-consequence');
        if (consequence) consequence.hidden = !open;
        if (host) {
          if (open) host.dataset.advancedOpen = 'true';
          else delete host.dataset.advancedOpen;
        }
        if (typeof win.CustomEvent === 'function') {
          host?.dispatchEvent?.(new win.CustomEvent('cartovox:advanced', { detail: { open } }));
        }
      }

      /* Every way into Advanced settings lands here: Describe, its Advanced
         section, from any step or path (on Import/Draw the brief is a
         detour that Back returns from). */
      function openAdvanced(options = {}) {
        if (stageNamed('describe')?.hidden || tab()?.dataset.createView !== 'describe') {
          go('describe');
        }
        showBriefSection('advanced', { focus: options.focus !== false, reveal: true });
        return true;
      }

      /* A vertical list on a desk, a row on a phone: both arrow pairs move,
         and moving is choosing. */
      function onBriefKey(event) {
        const tabs = briefTabs();
        const index = tabs.indexOf(event.target?.closest?.('[role="tab"]'));
        if (index < 0) return;
        const next = {
          ArrowDown: tabs[index + 1], ArrowRight: tabs[index + 1],
          ArrowUp: tabs[index - 1], ArrowLeft: tabs[index - 1],
          Home: tabs[0], End: tabs[tabs.length - 1],
        }[event.key];
        if (!next) return;
        event.preventDefault?.();
        showBriefSection(next.dataset.briefSection, { focus: true, reveal: true });
      }

      /* What a section holds, in a word or two: "default" until something in
         it differs from the sheet's own defaults, then how much does. Read
         from the controls on every change, so it cannot drift from them. */
      function changedFields(section) {
        let count = 0;
        for (const control of section?.querySelectorAll?.('select, input') || []) {
          if (control.closest?.('[hidden]') && !control.hidden) continue;
          if (control.tagName === 'SELECT') {
            if (control.multiple) continue;
            const initial = [...(control.options || [])].find(option => option.defaultSelected)
              || control.options?.[0];
            if (initial && control.value !== initial.value) count += 1;
          } else if (control.type === 'checkbox') {
            if (control.checked !== control.defaultChecked) count += 1;
          } else if (control.type === 'text' && String(control.value || '').trim()) {
            count += 1;
          }
        }
        return count;
      }

      function activePill(id, key) {
        return node(id)?.querySelector?.('.pill-btn.active')?.dataset?.[key] || '';
      }

      function listCount(id) {
        return String(node(id)?.value || '').split(',')
          .map(item => item.trim()).filter(Boolean).length;
      }

      function numberIn(id) {
        const match = String(node(id)?.textContent || '').match(/\d+/);
        return match ? Number(match[0]) : 0;
      }

      // A count in the reader's language: "1 realm", "3 realms".
      function counted(count, one, many) {
        return count === 1 ? t(one) : t(many, { count });
      }

      function setOrDefault(count) {
        return count ? t('{count} set', { count }) : t('default');
      }

      /* How much each section holds, as numbers: the index's words and the
         reading's counts line are both said from these. */
      function briefCounts() {
        const planet = activePill('planet-pills', 'profile');
        const land = activePill('preset-pills', 'preset');
        return {
          words: String(node('brief-thesis')?.value || '').trim()
            .split(/\s+/).filter(Boolean).length,
          planet: changedFields(briefSectionNamed('planet'))
            + (planet && planet !== 'earthlike' ? 1 : 0),
          land: changedFields(briefSectionNamed('land'))
            + (land && land !== 'balanced' ? 1 : 0),
          peoples: changedFields(briefSectionNamed('peoples')),
          tongueFields: changedFields(briefSectionNamed('tongues')),
          rules: listCount('brief-must-have') + listCount('brief-prefer')
            + listCount('brief-avoid'),
          realms: node('nation-brief-realms')?.querySelectorAll?.('[data-realm-index]')?.length || 0,
          tongues: node('brief-tongues')?.querySelectorAll?.('.tongue-card')?.length || 0,
          pinned: /nothing/i.test(node('director-count')?.textContent || '')
            ? 0 : numberIn('director-count'),
        };
      }

      function briefStates(count = briefCounts()) {
        return {
          story: count.words ? counted(count.words, '1 word', '{count} words') : t('empty'),
          planet: setOrDefault(count.planet),
          land: setOrDefault(count.land),
          peoples: count.realms ? counted(count.realms, '1 realm', '{count} realms')
            : setOrDefault(count.peoples),
          tongues: count.tongues ? counted(count.tongues, '1 tongue', '{count} tongues')
            : setOrDefault(count.tongueFields),
          tectonics: count.pinned ? t('{count} pinned', { count: count.pinned }) : t('none'),
          limits: count.rules ? counted(count.rules, '1 search rule', '{count} search rules') : t('none'),
        };
      }

      /* Your world so far: the land's picture and the planet's, the shape
         and planet names under them (create-presets.js writes those), and
         how much the brief asks for. */
      function syncWorldSoFar(count) {
        const land = activePill('preset-pills', 'preset');
        const planet = activePill('planet-pills', 'profile');
        const picture = (id, src, label) => {
          const image = node(id);
          if (!image) return;
          if (src && image.getAttribute('src') !== src) image.setAttribute('src', src);
          image.closest?.('.brief-reading-picture')?.classList?.toggle('is-empty', !src);
          image.alt = label || '';
        };
        const name = (id, key, value) => String(node(id)?.querySelector?.(
          `.pill-btn[data-${key}="${value}"]`)?.textContent || '').replace(/\s+/g, ' ').trim();
        // On Import/Draw the land is the author's map, as placed on the planet.
        const placed = DOOR_PATHS.includes(tab()?.dataset.createPath || '')
          ? doc.querySelector?.('#import-workshop img[data-import-placement-preview]')?.getAttribute?.('src') || ''
          : '';
        // Once the brief has been drawn (brief-live-preview.js), the land
        // picture is that map, not the land shape's example.
        const live = node('brief-reading-land-img')?.dataset?.live === '1';
        if (placed || !live) {
          picture('brief-reading-land-img', placed || (land ? `shapes/${land}.jpg` : ''),
            placed ? t('Your map on the planet') : land ? name('preset-pills', 'preset', land) : '');
          if (placed) delete node('brief-reading-land-img')?.dataset?.live;
        }
        picture('brief-reading-planet-img',
          planet ? `assets/create/planets/${planet}.webp` : '',
          planet ? name('planet-pills', 'profile', planet) : '');
        const counts = node('brief-reading-counts');
        if (counts) {
          // advanced-settings.js publishes the change count beside its
          // words; the words lead with how many settings there are.
          const advanced = Number(node('advanced-settings-count')?.dataset?.changed) || 0;
          // In words, not the mono tally "1 limit" it was.
          const parts = [
            count.rules ? counted(count.rules, '1 search rule you set', '{count} search rules you set') : '',
            count.realms ? counted(count.realms, '1 realm', '{count} realms') : '',
            count.tongues ? counted(count.tongues, '1 tongue', '{count} tongues') : '',
            count.pinned ? counted(count.pinned, '1 plate pinned', '{count} plates pinned') : '',
            advanced ? counted(advanced, '1 Advanced change', '{count} Advanced changes') : '',
          ].filter(Boolean);
          const text = parts.join(' · ');
          if (counts.textContent !== text) counts.textContent = text;
        }
      }

      function syncBrief() {
        const count = briefCounts();
        const states = briefStates(count);
        for (const [name, fallback] of Object.entries(states)) {
          const fromStory = win.AtlasCreateBriefControls?.count(doc, name);
          const text = fromStory ? t('{count} from your story', { count: fromStory }) : fallback;
          const slot = doc.querySelector?.(`#brief-index [data-brief-state="${name}"]`);
          if (slot && slot.textContent !== text) slot.textContent = text;
          const button = slot?.closest?.('[role="tab"]');
          if (button) {
            // The tab's name alone repeated the state ("Story: empty"). Say
            // what opening the section covers, then its current state.
            const section = button.querySelector('.brief-index-name')?.textContent.trim() || name;
            const describe = {
              story: t('Open {section} to describe the world’s past and peoples.', { section }),
              planet: t('Open {section} to choose the world’s shape, size and orbit.', { section }),
              land: t('Open {section} to shape the continents, coasts and terrain.', { section }),
              peoples: t('Open {section} to choose who lives here and how they are organised.', { section }),
              tongues: t('Open {section} to name the languages this world speaks.', { section }),
              tectonics: t('Open {section} to move the plates and raise mountain belts.', { section }),
              limits: t('Open {section} to set the checks a candidate must pass.', { section }),
            }[name] || t('Open {section} in the brief.', { section });
            button.dataset.tip = `${describe} ${t('Current state: {state}.', { state: text })}`;
          }
        }
        const next = node('btn-create-to-candidates');
        if (next) {
          const label = count.words ? 'Find matching worlds' : 'Search with these settings';
          if (next.dataset.i18n !== label) next.dataset.i18n = label;
          const text = t(label);
          if (next.textContent !== text) next.textContent = text;
        }
        syncWorldSoFar(count);
        // The brief reading already carries search guidance.
        setStepStatus('describe', '');
      }

      // Chips are buttons, so clicks count as changes too; the states read
      // after the control's own handler has run. A brief restored after load
      // sets values without events, but it redraws the brief's chips and
      // readouts, which the observer hears.
      let briefQueued = false;
      function queueBrief() {
        if (briefQueued) return;
        briefQueued = true;
        const run = () => { briefQueued = false; syncBrief(); };
        if (win.requestAnimationFrame) win.requestAnimationFrame(run); else run();
      }

      function wireBrief() {
        const index = node('brief-index');
        if (!index) return;
        // A grouped section rail on a desktop, wrapping rows on smaller
        // screens. The original controls keep owning selection and focus.
        const orientation = () => index.setAttribute('aria-orientation',
          win.matchMedia?.('(min-width: 1100px)')?.matches ? 'vertical' : 'horizontal');
        orientation();
        listen(win, 'resize', orientation);
        let previewShown = !win.matchMedia?.('(max-width: 899px)')?.matches;
        const previewToggle = node('btn-advanced-preview');
        if (tab()) tab().dataset.previewCollapsed = String(!previewShown);
        if (previewToggle) {
          previewToggle.setAttribute('aria-expanded', String(previewShown));
          previewToggle.textContent = previewShown ? t('Hide preview') : t('Show preview');
        }
        listen(previewToggle, 'click', () => {
          previewShown = !previewShown;
          if (tab()) tab().dataset.previewCollapsed = String(!previewShown);
          previewToggle.setAttribute('aria-expanded', String(previewShown));
          previewToggle.textContent = previewShown ? t('Hide preview') : t('Show preview');
          measureStrip();
        });
        listen(index, 'click', event => {
          const button = event.target?.closest?.('[role="tab"]');
          if (button) showBriefSection(button.dataset.briefSection, { reveal: true });
        });
        listen(index, 'keydown', onBriefKey);
        for (const entry of doc.querySelectorAll?.('[data-brief-entry]') || []) {
          listen(entry, 'click', () => {
            const section = entry.dataset.briefEntry;
            showBriefSection(section, { focus: section !== 'story', reveal: true });
            if (section === 'story') node('brief-thesis')?.focus();
          });
        }
        // The pictures and names in "Your world so far" open their section.
        listen(node('brief-reading'), 'click', event => {
          const go = event.target?.closest?.('[data-brief-go]');
          if (go) showBriefSection(go.dataset.briefGo, { focus: true, reveal: true });
        });
        const panel = doc.querySelector?.('#tab-explorer .brief-panel');
        /* Inside a section a group is a headed column, not a fold: the
           section is what opens and closes. Its summary stays as the
           group's heading; the Star, orbit & moon tile still opens. */
        const standing = '.brief-section :is(.brief-group, .nation-brief-panel, .director-panel)';
        for (const group of doc.querySelectorAll?.(`#tab-explorer ${standing}`) || []) {
          group.open = true;
          listen(group, 'toggle', () => { if (!group.open) group.open = true; });
          const summary = group.querySelector?.(':scope > summary');
          if (summary) {
            summary.tabIndex = -1;
            listen(summary, 'click', event => event.preventDefault?.());
          }
        }
        const reading = node('brief-reading');
        for (const host of [panel, reading]) {
          for (const type of ['input', 'change', 'click']) listen(host, type, queueBrief);
        }
        if (win.MutationObserver) {
          briefObserver = new win.MutationObserver(queueBrief);
          for (const host of [panel, reading, node('advanced-settings-count')]) {
            if (!host) continue;
            briefObserver.observe(host, {
              subtree: true, childList: true, characterData: true,
              attributes: true, attributeFilter: ['class', 'data-changed'],
            });
          }
        }
        showBriefSection(readSection() || 'planet', { remember: false });
      }

      /* A framed pane that scrolls marks the edges with more beyond them
         (create-workspace.css fades the content there). It is measured
         again when it scrolls, resizes or its content changes. */
      function shadePanes() {
        paneFrame = 0;
        if (!tab()?.classList.contains('active')) return;
        const edges = [...tab().querySelectorAll('.create-frame-pane')].map(pane => ({
          pane, above: pane.scrollTop, below: pane.scrollHeight - pane.clientHeight - pane.scrollTop,
        }));
        for (const { pane, above, below } of edges) {
          pane.classList.toggle('can-scroll-up', above > 2);
          pane.classList.toggle('can-scroll-down', below > 2);
        }
      }
      function queuePanes() {
        if (paneFrame) return;
        paneFrame = win.requestAnimationFrame?.(shadePanes) || 0;
        if (!paneFrame) shadePanes();
      }
      // Watch the owning controls only. In particular, candidate images,
      // changes in the preview and the generation log are not layout state.
      function reflectLayout() {
        if (!win.MutationObserver) return;
        const watch = (id, change, options = { attributes: true, attributeFilter: ['hidden'] }) => {
          const source = node(id);
          if (!source) return;
          const sync = () => change(source);
          const watcher = new win.MutationObserver(sync);
          layoutObservers.push(watcher);
          watcher.observe(source, options);
          sync();
        };
        const classes = { attributes: true, attributeFilter: ['class', 'hidden'] };
        watch('creation-checklist', list => tab().classList.toggle('checklist-open', !list.hidden));
        watch('create-earth-card', earth => {
          tab().classList.toggle('earth-open', !earth.hidden);
          node('create-stage-describe')?.classList.toggle('earth-open', !earth.hidden);
        });
        watch('history-editor-closed', empty => empty.closest('.history-layout')?.classList.toggle(
          'history-closed', !empty.hidden && !empty.classList.contains('hidden')), classes);
        watch('create-choose-neighbours', row => row.closest('.create-choose-main')?.classList.toggle(
          'neighbours-hidden', row.hidden));
        watch('candidate-detail', card => card.closest('.candidate-rail')?.classList.toggle(
          'detail-set', card.dataset.detail === 'set'), { attributes: true, attributeFilter: ['data-detail'] });
        for (const id of ['seed-grid', 'import-choices-grid']) {
          watch(id, grid => grid.classList.toggle('candidates-loading',
            Boolean(grid.querySelector('.candidate-search-loading'))), { childList: true });
        }
        watch('build-next-steps', steps => node('generation-modal')?.classList.toggle(
          'next-steps-open', !steps.classList.contains('hidden')), classes);
        watch('build-source-note', note => node('generation-modal')?.classList.toggle(
          'source-note-open', !note.hidden));
        watch('generation-preview', preview => preview.parentElement.classList.toggle(
          'showing-preview', !preview.classList.contains('hidden')), classes);
      }

      function paneEdges() {
        const panes = [...(tab()?.querySelectorAll('.create-frame-pane') || [])];
        for (const pane of panes) listen(pane, 'scroll', queuePanes, { passive: true });
        if (win.ResizeObserver) {
          paneObserver = new win.ResizeObserver(queuePanes);
          for (const pane of panes) paneObserver.observe(pane);
        }
        if (win.MutationObserver) {
          paneMutations = new win.MutationObserver(queuePanes);
          for (const pane of panes) {
            paneMutations.observe(pane, {
              childList: true, subtree: true, characterData: true,
              attributes: true, attributeFilter: ['hidden', 'open'],
            });
          }
        }
        queuePanes();
      }

      function init() {
        if (active || !buildStrip()) return controller;
        active = true;
        doc.body?.classList.add('create-workspace-ready');
        restoring = readSteps();
        buildDoors();
        addStatusLines();
        wireBrief();
        placeDeepTimeRun();
        wireSteps();
        syncSegments();
        measureStrip();
        if (win.MutationObserver) {
          observer = new win.MutationObserver(syncSegments);
          observer.observe(tab(), {
            attributes: true,
            attributeFilter: [
              'data-create-route-state', 'data-create-path', 'data-create-purpose',
              'data-create-asking-path'],
          });
        }
        if (win.ResizeObserver) {
          stripObserver = new win.ResizeObserver(measureStrip);
          stripObserver.observe(node('create-contract'));
        }
        listen(win, 'resize', measureStrip);
        // Built before the reader's language loaded, the strip's and the
        // doors' names are said again once it arrives.
        listen(win, 'atlas:interface-language-changed', () => {
          routes?.setAttribute('aria-label', t('Ways to begin'));
          doors?.setAttribute('aria-label', t('Begin from your own geography'));
          queueBrief();
        });
        reflectLayout();
        paneEdges();
        return controller;
      }

      function dispose() {
        for (const entry of listeners.splice(0).reverse()) {
          entry.target.removeEventListener?.(
            entry.type, entry.handler, entry.options);
        }
        endSwitch();
        if (adoptTimer) win.clearTimeout?.(adoptTimer);
        adoptTimer = null;
        adopting = false;
        observer?.disconnect?.();
        observer = null;
        stripObserver?.disconnect?.();
        stripObserver = null;
        stepObserver?.disconnect?.();
        stepObserver = null;
        briefObserver?.disconnect?.();
        briefObserver = null;
        workshopObserver?.disconnect?.();
        workshopObserver = null;
        paneObserver?.disconnect?.();
        paneObserver = null;
        for (const watcher of layoutObservers.splice(0)) watcher.disconnect();
        paneMutations?.disconnect?.();
        paneMutations = null;
        if (paneFrame) win.cancelAnimationFrame?.(paneFrame);
        paneFrame = 0;
        doc.body?.classList.remove('create-workspace-ready');
        active = false;
      }

      const controller = Object.freeze({
        init,
        dispose,
        chooseSegment,
        knownPurpose,
        syncSegments,
        openDoor,
        claimNextAction,
        claimCapabilityTask,
        coastlineConfirmed,
        go,
        startAtFirstStep,
        revealStageOf,
        setStepStatus,
        showBriefSection,
        openAdvanced,
        isAdvancedOpen: () => advancedOpen,
        briefSection: () => briefSection,
        currentStep: () => {
          const model = readModel();
          return detour ? 'describe' : views[model.family];
        },
        isInitialized: () => active,
      });
      return controller;
    }

    return { create, START_DOORS, SEGMENTS, SECTION_KEY, BRIEF_SECTIONS, STEP_KEY, STEPS, MAP_PAGES, DOOR_ELEMENTS };
  }));

if (typeof document !== 'undefined') {
  const start = () => {
    let storage = null;
    try { storage = window.localStorage; }
    catch (_error) { /* an opaque origin: the steps still work for the session */ }
    const controller = globalThis.AtlasCreateWorkspace.create({
      document,
      window,
      storage,
      switchTab: id => globalThis.switchTab?.(id),
    });
    globalThis.AtlasCreateWorkspaceController = controller;
    controller.init();
  };
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', start, { once: true });
  } else {
    start();
  }
}
