/* Sheet-first Create workspace.

   This shell moves the original Create controls into three regions and
   never clones one, so create-routing.js, creation-checklist.js,
   world-brief.js, import-workshop.js and candidate-results.js remain the
   only owners of state.

   - A strip at the top: two route segments (Generate, Import/Draw), the
     route's name and Change, the setup guide and the primary actions on one
     line; shape, seed, inputs, output and cost on a second.
   - The brief, a full-height drawer whose numbered steps fold.
   - The stage beside it: the candidates, and the two doors the settings
     sheet used to keep (an existing map, a blank canvas) with the import
     workshop beneath them, so no route leaves Create to begin.
   The route chooser becomes a card over the stage instead of a screen of
   its own, and the setup guide a card that overlays rather than pushes. */
(function attachAtlasCreateWorkspace(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasCreateWorkspace = api;
}(typeof globalThis !== 'undefined' ? globalThis : this,
  function createWorkspaceModule() {
    'use strict';

    /* Import and Draw are two routes but one surface: both land on the same
       pair of cards. Separate segments made the author answer the same
       question twice, so they are one segment that opens the pair and
       chooses nothing — the card they then reach for is the answer. */
    const SEGMENTS = Object.freeze([
      Object.freeze({
        id: 'generate', label: 'Generate', icon: 'i-generate',
        paths: Object.freeze(['generate']),
      }),
      Object.freeze({
        id: 'own', label: 'Import/Draw', icon: 'i-open',
        paths: Object.freeze(['import', 'draw']),
      }),
      // Deep Time is a section of its own in the tabs above; a segment for
      // it would be the same door twice.
    ]);
    const FOLD_KEY = 'cartovox.createBriefFolds.v1';
    // Whether the strip's second line -- the readouts -- is folded away.
    const STRIP_KEY = 'cartovox.createStripFolded.v1';
    const ROUTE_KEY = 'cartovox.createRoute';
    // The server's own default purpose (world/workflows.py DEFAULT_PURPOSE).
    const DEFAULT_PURPOSE = 'campaign';
    const SKIPPED = 'skipped';
    const DOOR_PATHS = Object.freeze(['import', 'draw']);
    // Both doors, no route chosen: what the merged segment opens.
    const DOORS_ANY = 'any';
    /* Things that sit after the last numbered step without being part of it:
       the sheet's actions and its message line. They stay outside the folds;
       the actions row becomes the brief's pinned dock. */
    const FOLD_EXCLUDED = '.brief-actions, #brief-messages';
    // The settings-sheet elements each door's next action used to reveal.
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
      let doors = null;
      let doorsSummoned = null;
      let observer = null;
      let stripObserver = null;
      let digestObserver = null;
      let workshopObserver = null;
      let pendingPath = null;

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

      function chooseSegment(pathId) {
        const state = tab()?.dataset.createRouteState;
        const purpose = rememberedPurpose();
        if (tab()?.dataset.createPath === pathId && state !== 'asking') {
          if (pathId === 'deep_time') context.switchTab?.('history');
          else if (DOOR_PATHS.includes(pathId)) openDoor(pathId);
          else {
            // Back to the route's own stage: a segment for a route with a
            // seed search dismisses doors summoned over it.
            doorsSummoned = null;
            syncDoors();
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
        }
        if (state === 'resolved' || state === 'manual') {
          pendingPath = null;
          endSwitch();
        }
        const purpose = tab()?.dataset.createPurpose || '';
        if (purpose && purpose !== SKIPPED) lastPurpose = purpose;
        syncDoors();
      }

      function segmentButton(segment) {
        const button = element('button', 'create-route-segment');
        button.type = 'button';
        button.dataset.createSegment = segment.id;
        button.dataset.createPaths = segment.paths.join(' ');
        button.setAttribute('aria-pressed', 'false');
        button.append(icon(segment.icon), element('span', '', segment.label));
        // A segment that stands for one route sets it. The one that stands
        // for the pair opens them and lets the author answer.
        listen(button, 'click', () => {
          if (segment.paths.length === 1) chooseSegment(segment.paths[0]);
          else openDoor(null);
        });
        return button;
      }

      /* Folding the strip ------------------------------------------------- */
      /* The strip carries two lines. The first holds every control -- the
         route segments, the setup guide, Advanced settings and the two
         primaries -- and the second holds readouts: the inputs sentence, the
         shape and seed, what the run will output and what it will cost. With
         a map attached the second line runs past 150px, which is a fifth of
         the sheet given over to things an author reads once and then works
         beneath for an hour.

         So the second line folds and the first does not. Folding away the
         buttons would leave a sheet that cannot be acted on; folding away
         the readouts only costs a click to check one. */
      function stripFolded() {
        try { return storage?.getItem?.(STRIP_KEY) === 'true'; }
        catch (_error) { return false; }
      }

      function setStripFolded(folded) {
        const host = tab();
        const contract = node('create-contract');
        if (!host || !contract) return;
        host.classList.toggle('create-strip-folded', folded);
        const toggle = node('create-strip-toggle');
        if (toggle) {
          toggle.setAttribute('aria-expanded', String(!folded));
          const label = folded ? 'Show setup details' : 'Hide setup details';
          toggle.setAttribute('aria-label', label);
          toggle.title = label;
        }
        try { storage?.setItem?.(STRIP_KEY, String(folded)); }
        catch (_error) { /* private browsing: it still folds this session */ }
        measureStrip();
      }

      function stripToggle() {
        const button = element('button', 'create-strip-toggle');
        button.type = 'button';
        button.id = 'create-strip-toggle';
        button.setAttribute('aria-controls', 'create-contract');
        button.appendChild(icon('i-chevron'));
        listen(button, 'click', () => setStripFolded(
          !tab()?.classList.contains('create-strip-folded')));
        return button;
      }

      /* Strip ------------------------------------------------------------- */
      function buildStrip() {
        const contract = node('create-contract');
        const route = node('create-route');
        const toolbar = contract?.querySelector('.create-toolbar');
        if (!contract || !toolbar) return false;
        contract.classList.add('create-strip');
        strip = element('div', 'create-strip-row');
        strip.id = 'create-strip';

        routes = element('nav', 'create-strip-routes');
        routes.setAttribute('aria-label', 'Ways to begin');
        for (const segment of SEGMENTS) routes.appendChild(segmentButton(segment));
        strip.appendChild(routes);

        const routeCell = element('div', 'create-strip-route');
        for (const id of ['create-route-title', 'create-route-why',
          'create-route-detail', 'create-route-change']) {
          const item = node(id);
          if (item) routeCell.appendChild(item);
        }
        strip.appendChild(routeCell);

        // The step line says where the author is on the way to a saved
        // world. It sits on the strip because the strip is the one thing on
        // screen in every state of the sheet.
        // The step line and the fold toggle end the line together: alone,
        // the toggle wrapped to a row of its own whenever the route's name
        // ran long.
        const stripEnd = element('div', 'create-strip-end');
        const stepLine = node('create-steps');
        if (stepLine) stripEnd.appendChild(stepLine);

        // The seed row stays on the ledger line beneath, first in reading
        // order: shape and seed, then what they add up to and what it costs.
        toolbar.querySelector('.composer')?.classList.add('create-strip-composer');

        const actions = element('div', 'create-strip-actions');
        const guide = node('btn-open-checklist');
        if (guide) actions.appendChild(guide);
        // Advanced settings is the door to the other 329 controls, and it
        // sat at the bottom of the brief behind the last step's fold: closing
        // "Tectonic intent" closed it too. It stays with this sheet's other
        // decisions, never inside a fold.
        const advanced = node('btn-advanced-settings');
        if (advanced) {
          advanced.classList.add('btn-sm');
          actions.appendChild(advanced);
        }
        // What the build makes, costs and where it goes stands directly
        // above the button that builds it.
        const buildDetails = node('create-build-details');
        if (buildDetails) actions.appendChild(buildDetails);
        const primary = toolbar.querySelector('.create-primary-actions');
        if (primary) actions.appendChild(primary);
        // The actions follow the five numbered steps they act on (Delta V1
        // feedback: above the previews they read as a second, unrelated set
        // of steps). The brief's own action row sits after step 5, outside
        // every fold, and is pinned to the bottom of the brief so Generate
        // never scrolls away. Without a brief they keep the strip.
        const dock = doc.querySelector?.('#tab-explorer .brief-panel > .brief-actions');
        if (dock) {
          dock.classList.add('create-brief-dock');
          dock.appendChild(actions);
        } else {
          strip.appendChild(actions);
        }
        stripEnd.appendChild(stripToggle());
        strip.appendChild(stripEnd);

        contract.insertBefore(strip, contract.firstChild);
        toolbar.classList.add('create-strip-line');

        // The step chain belongs with the guide it summarises. It keeps its
        // id and handlers.
        const steps = node('create-route-steps');
        const checklist = node('creation-checklist');
        if (steps && checklist) {
          const head = element('div', 'create-guide-route');
          head.appendChild(steps);
          checklist.insertBefore(head, checklist.firstChild);
        }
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

      /* Doors: an existing map and a blank canvas ------------------------- */
      function workshopOpen() {
        const workshop = node('import-workshop');
        return Boolean(workshop && !workshop.classList.contains('hidden'));
      }

      function cardKind(target) {
        const card = target?.closest?.('.create-door');
        if (!card) return null;
        return card.classList.contains('blank-canvas-entry') ? 'draw' : 'import';
      }

      /* The two cards and the workshop are the settings sheet's own
         elements, moved. They show for the Import and Draw routes, whenever
         a map is on the bench, and whenever a door was asked for from
         elsewhere (the tour, the Library's start cards). */
      function buildDoors() {
        const stage = doc.querySelector?.('#tab-explorer .candidate-stage');
        if (!stage) return false;
        const upload = doc.querySelector?.('#tab-settings .heightfield-upload:not(.blank-canvas-entry)');
        const canvas = doc.querySelector?.('#tab-settings .blank-canvas-entry');
        const workshop = node('import-workshop');
        if (!upload && !canvas && !workshop) return false;
        doors = element('section', 'create-doors');
        doors.id = 'create-doors';
        doors.setAttribute('aria-label', 'Begin from your own geography');
        doors.hidden = true;
        const cards = element('div', 'create-doors-cards');
        if (upload) { upload.classList.add('create-door'); cards.appendChild(upload); }
        if (canvas) { canvas.classList.add('create-door'); cards.appendChild(canvas); }
        doors.appendChild(cards);
        if (workshop) doors.appendChild(workshop);
        stage.insertBefore(doors, stage.firstChild);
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
          workshopObserver = new win.MutationObserver(syncDoors);
          workshopObserver.observe(workshop, {
            attributes: true, attributeFilter: ['class', 'aria-busy'],
          });
        }
        return true;
      }

      let benchWasOpen = false;
      let benchScrollPending = false;

      function syncDoors() {
        if (!doors) return;
        const host = tab();
        const path = host?.dataset.createPendingPath || host?.dataset.createPath || '';
        const bench = workshopOpen();
        const show = DOOR_PATHS.includes(path) || bench || Boolean(doorsSummoned);
        doors.hidden = !show;
        tab()?.classList.toggle('create-doors-open', show);
        tab()?.classList.toggle('create-bench-open', bench);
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
        // The routing controller makes the whole candidate area inert on a
        // route without a seed search. The doors live in that area now, so
        // while they are on screen it has to take pointer and keyboard again.
        const foundry = node('create-foundry');
        if (foundry && show && foundry.inert) {
          foundry.inert = false;
          foundry.setAttribute('aria-hidden', 'false');
        }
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

      /* The capability tour catalogues its steps by the sheet the control
         sits on in the markup, and this shell moves two of them: the
         existing-map door and the blank canvas left Advanced settings for
         the Create stage. A task naming either one therefore opens it here.

         Without this the tour's "Bring in an existing map" switched to the
         settings sheet and revealed a control that was no longer on it —
         329 controls, none of them the door, and nothing focused. The
         catalogue stays as it is, because it is still right when this shell
         has not built the doors. */
      function claimCapabilityTask(task) {
        const kind = DOOR_ELEMENTS[task?.element];
        if (!kind || !doors) return false;
        openDoor(kind);
        return true;
      }

      /* The routing controller asks before it leaves for a next action. The
         settings sheet used to hold both doors; they are in the stage now,
         so those two actions stay on this sheet. */
      function claimNextAction(next) {
        const kind = DOOR_ELEMENTS[next?.element];
        if (!kind || next?.tab !== 'settings') return false;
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
        if (status) block.append(status);
        head.insertAdjacentElement('afterend', block);
      }

      /* Brief folds --------------------------------------------------------- */
      function readFolds() {
        try {
          const raw = storage?.getItem?.(FOLD_KEY);
          const value = raw ? JSON.parse(raw) : null;
          return value && typeof value === 'object' ? value : {};
        } catch (_error) { return {}; }
      }

      function writeFolds(folds) {
        try { storage?.setItem?.(FOLD_KEY, JSON.stringify(folds)); }
        catch (_error) { /* private browsing: folds still work this session */ }
      }

      /* A folded step says what is chosen inside it, so folding a finished
         step costs the author nothing: the column shrinks to five lines and
         every decision is still on screen. Read from the step's own
         controls on every change, so it cannot drift from them. */
      function chosen(scope, selector) {
        return [...(scope?.querySelectorAll?.(selector) || [])]
          .map(item => String(item.textContent || '').replace(/\s+/g, ' ').trim())
          .filter(Boolean);
      }

      function picked(id) {
        const select = node(id);
        const option = select?.selectedOptions?.[0]
          || select?.options?.[select.selectedIndex];
        return String(option?.textContent || '').replace(/\s+/g, ' ').trim();
      }

      function typed(id, limit = 48) {
        const text = String(node(id)?.value || '').replace(/\s+/g, ' ').trim();
        return text.length > limit ? `${text.slice(0, limit - 1)}…` : text;
      }

      function foldDigest(key, fold) {
        const parts = {
          'step-1': () => [typed('brief-thesis') ? `“${typed('brief-thesis')}”` : 'Not described yet',
            picked('brief-story-frame')],
          'step-2': () => chosen(fold, '.pill-btn.active').slice(0, 2),
          'step-3': () => {
            const realms = String(node('nation-brief-count')?.textContent || '').trim();
            return [picked('brief-density'),
              /^none\b/i.test(realms) ? 'no realms named yet' : realms];
          },
          'step-4': () => [typed('brief-must-have', 28) && `Must have ${typed('brief-must-have', 28)}`,
            typed('brief-avoid', 28) && `Avoid ${typed('brief-avoid', 28)}`],
          'step-5': () => [String(node('director-count')?.textContent || '').trim()],
        }[key];
        const text = (parts ? parts() : []).filter(Boolean).join(' · ');
        const fallback = { 'step-4': 'No must-haves or avoids' }[key] || 'Nothing set';
        return text ? text.charAt(0).toUpperCase() + text.slice(1) : fallback;
      }

      function syncDigests() {
        for (const fold of doc.querySelectorAll?.('#tab-explorer .brief-fold') || []) {
          const digest = fold.querySelector?.(':scope > .brief-fold-summary .brief-fold-digest');
          if (!digest || fold.open) continue;
          const text = foldDigest(fold.dataset.briefFold, fold);
          // Unchanged text is not rewritten, or the observer below would
          // hear its own write and never settle.
          if (digest.textContent !== text) digest.textContent = text;
        }
      }

      /* Each numbered step becomes a fold whose summary is the step's own
         head. Everything between one head and the next moves inside. A
         fold's state is remembered; all open is the default, so nothing an
         author or a test reaches by id goes missing. */
      function foldBriefSteps() {
        const panel = doc.querySelector?.('#tab-explorer .brief-panel');
        if (!panel) return;
        const heads = [...panel.querySelectorAll(':scope > .brief-section-head')];
        if (!heads.length) return;
        const folds = readFolds();
        heads.forEach((head, index) => {
          const fold = element('details', 'brief-fold');
          const key = `step-${index + 1}`;
          fold.dataset.briefFold = key;
          fold.open = folds[key] !== false;
          const summary = element('summary', 'brief-fold-summary');
          const next = heads[index + 1] || null;
          const members = [];
          let cursor = head.nextElementSibling;
          while (cursor && cursor !== next) {
            // The sheet's own actions trail the last step without belonging
            // to it. Swept in, folding "Tectonic intent" took Advanced
            // settings -- 329 controls, and the door to all of them -- off
            // the screen with it.
            if (!cursor.matches?.(FOLD_EXCLUDED)) members.push(cursor);
            cursor = cursor.nextElementSibling;
          }
          panel.insertBefore(fold, head);
          summary.appendChild(head);
          head.appendChild(element('span', 'brief-fold-digest'));
          fold.appendChild(summary);
          const body = element('div', 'brief-fold-body');
          for (const member of members) body.appendChild(member);
          fold.appendChild(body);
          listen(fold, 'toggle', () => {
            const state = readFolds();
            state[key] = fold.open;
            writeFolds(state);
            syncDigests();
          });
        });
        // Chips are buttons, so clicks count as changes too; the digest
        // reads after the control's own handler has run. A brief restored
        // after load sets values without events, but it redraws the
        // column's chips and readouts, which the observer hears.
        let queued = false;
        const queue = () => {
          if (queued) return;
          queued = true;
          const run = () => { queued = false; syncDigests(); };
          if (win.requestAnimationFrame) win.requestAnimationFrame(run); else run();
        };
        for (const type of ['input', 'change', 'click']) listen(panel, type, queue);
        if (win.MutationObserver) {
          digestObserver = new win.MutationObserver(queue);
          digestObserver.observe(panel, {
            subtree: true, childList: true, characterData: true,
            attributes: true, attributeFilter: ['class'],
          });
        }
        syncDigests();
      }

      function init() {
        if (active || !buildStrip()) return controller;
        active = true;
        doc.body?.classList.add('create-workspace-ready');
        foldBriefSteps();
        buildDoors();
        placeDeepTimeRun();
        syncSegments();
        setStripFolded(stripFolded());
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
        return controller;
      }

      function dispose() {
        for (const entry of listeners.splice(0).reverse()) {
          entry.target.removeEventListener?.(
            entry.type, entry.handler, entry.options);
        }
        endSwitch();
        tab()?.classList.remove('create-strip-folded');
        if (adoptTimer) win.clearTimeout?.(adoptTimer);
        adoptTimer = null;
        adopting = false;
        observer?.disconnect?.();
        observer = null;
        stripObserver?.disconnect?.();
        stripObserver = null;
        digestObserver?.disconnect?.();
        digestObserver = null;
        workshopObserver?.disconnect?.();
        workshopObserver = null;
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
        setStripFolded,
        isStripFolded: () => Boolean(tab()?.classList.contains('create-strip-folded')),
        isInitialized: () => active,
      });
      return controller;
    }

    return { create, SEGMENTS, FOLD_KEY, DOOR_ELEMENTS };
  }));

if (typeof document !== 'undefined') {
  const start = () => {
    let storage = null;
    try { storage = window.localStorage; }
    catch (_error) { /* an opaque origin: folds still work for the session */ }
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
