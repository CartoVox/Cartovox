/* The map library's question shortlist. Selection stays in map-catalog.

   The library holds about a hundred views in seven groups named for what a
   map is made of. An author arrives with a question instead -- where can I
   farm, where are the dangers, what does the climate do -- and had to read
   every title to find the five that answer it. This is a row of those
   questions above the full list: pick one and its four to eight views are
   listed with a line each on what the view shows.

   The questions and their views come from the catalogue (world/map_catalog.py
   MAP_TASKS, and the `tasks` each view's own definition carries), so the
   shortlist names only views the full list below also holds, and of those
   only the ones this world has. It is a way in, not a filter: the full list
   is never narrowed by it. Like search it crosses the Essentials depth, and
   Essentials opens it first.

   What the author was doing last picks the question it opens on: Sculpt or
   a terrain lab opens Terrain & water, a climate tool Climate & seasons,
   Campaign or Travel Travel & trade, the Write tabs Story & lore, the Atlas
   or Render Studio Print & atlas. A question the author picks (or puts away)
   while doing that is remembered for it instead. The maps opened lately on
   this world are offered beneath. */
(function attach(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasMapTasks = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';
  // A map's title in the reader's language, as the full list says it.
  const t = key => globalThis.AtlasInterfaceLanguage?.t?.(key) ?? key;
  const fallbackEscape = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#039;'}[c]));
  const CHOICE_KEY = 'cartovox.mapTaskChoice.v1';
  const RECENT_SHOWN = 4;

  /* The question each kind of work opens on. "map" is plain looking: no
     question is picked for the author there until they pick one. */
  const PLACE_TASKS = Object.freeze({
    map: null,
    sculpt: 'terrain_water',
    climate: 'climate',
    campaign: 'travel',
    write: 'story',
    print: 'print',
  });
  const TAB_PLACES = Object.freeze({
    campaign: 'campaign', travel: 'campaign', tabletop: 'campaign',
    chronicle: 'write', dossier: 'write', manuscript: 'write',
    atlas: 'print',
  });
  const TOOL_PLACES = Object.freeze({
    'btn-open-sculptor': 'sculpt',
    'btn-erosion-lab': 'sculpt',
    'btn-coast-lab': 'sculpt',
    'btn-climate-lab': 'climate',
    'btn-weather-year': 'climate',
    'btn-cataclysm-lab': 'climate',
    'btn-ruin-home': 'climate',
    'btn-open-render': 'print',
  });
  const TOOL_SELECTOR = Object.keys(TOOL_PLACES).map(id => `#${id}`).join(', ');
  const WORKBENCH_PLACES = Object.freeze({'editor-toolbar': 'sculpt', 'render-studio': 'print'});

  /* A task's views as the catalogue holds them, in the task's order. A view
     the catalogue does not list, or this world does not have, is left out
     rather than drawn as a dead button. */
  function viewsFor(task, catalog) {
    const byId = new Map((catalog || []).map(view => [view.id, view]));
    return (task?.views || [])
      .map(row => ({ view: byId.get(row.id), line: row.line }))
      .filter(row => row.view?.available);
  }

  /* Where a click says the author went to work, or null when it says
     nothing. The Map tab is where the library is, so it leaves the place
     as it was; any other tab is plain looking. */
  function placeOf(target) {
    const tab = target?.closest?.('.tab-btn[data-tab]');
    if (tab) {
      const id = tab.dataset.tab;
      return id === 'studio' ? null : (TAB_PLACES[id] || 'map');
    }
    const tool = target?.closest?.(TOOL_SELECTOR);
    return tool ? TOOL_PLACES[tool.id] : null;
  }

  function create({state, document: doc = {}, window: win = {}, storage = null,
    surfaceDepth = () => null, recentViews = () => [], selectMapView = () => false,
    escapeHtml = fallbackEscape}) {
    const node = id => doc.getElementById?.(id);
    const listeners = [];
    let place = 'map';
    let choices = readChoices();
    let active = questionFor(place);
    let searching = false;
    // The depth whose default fold was last applied. The author's own
    // open or close stands until the depth itself changes.
    let foldedFor = null;
    let initialized = false;

    function readChoices() {
      try {
        const saved = JSON.parse(storage?.getItem(CHOICE_KEY) || '{}');
        return saved && typeof saved === 'object' && !Array.isArray(saved) ? saved : {};
      } catch (_error) {
        return {};
      }
    }

    function writeChoice() {
      choices = {...choices, [place]: active || ''};
      try {
        storage?.setItem(CHOICE_KEY, JSON.stringify(choices));
      } catch (_error) { /* a full or blocked store only costs the memory */ }
    }

    // An empty string is the author putting the list away there.
    function questionFor(where) {
      const chosen = choices[where];
      return typeof chosen === 'string' ? (chosen || null) : PLACE_TASKS[where];
    }

    function enterPlace(where) {
      if (!where || where === place) return;
      place = where;
      active = questionFor(place);
      render();
    }

    /* Only questions this world answers with at least one view. */
    function tasks() {
      const list = Array.isArray(state.mapCatalogTasks) ? state.mapCatalogTasks : [];
      return list.filter(task => viewsFor(task, state.mapCatalog).length);
    }

    function renderViews(task) {
      const intro = `<p class="map-task-intro" data-i18n="${escapeHtml(task.description)}">${escapeHtml(task.description)}</p>`;
      const rows = viewsFor(task, state.mapCatalog).map(({view, line}) => {
        const selected = view.id === state.activeLayer;
        return `<li><button type="button" class="map-task-view${selected ? ' active' : ''}"
                    data-map-task-view="${escapeHtml(view.id)}" aria-pressed="${selected}" data-tip="${escapeHtml(t(line))}">
                  <span class="map-task-view-title">${escapeHtml(t(view.title))}</span>
                  <span class="map-task-view-line" data-i18n="${escapeHtml(line)}">${escapeHtml(line)}</span>
                </button></li>`;
      }).join('');
      return `${intro}<ul class="map-task-list" aria-label="${escapeHtml(task.title)}" data-i18n-attrs="aria-label">${rows}</ul>`;
    }

    /* The maps opened lately on this world, the one on screen left out. */
    function renderRecent() {
      const box = node('map-task-recent');
      if (!box) return;
      const byId = new Map((state.mapCatalog || []).map(view => [view.id, view]));
      const views = (recentViews() || [])
        .map(id => byId.get(id))
        .filter(view => view?.available && view.id !== state.activeLayer)
        .slice(0, RECENT_SHOWN);
      box.hidden = !views.length;
      const buttons = views.map(view => `<button type="button" class="map-task-btn map-task-recent-btn"
                data-map-task-view="${escapeHtml(view.id)}" data-tip="${escapeHtml(t('Switch the map to {name}.', {name: t(view.title)}))}">${escapeHtml(t(view.title))}</button>`).join('');
      box.innerHTML = views.length
        ? `<span class="map-task-recent-label" data-i18n="Opened lately">Opened lately</span>
           <div class="map-task-row" role="group" aria-label="Opened lately" data-i18n-attrs="aria-label">${buttons}</div>`
        : '';
    }

    function render(options = {}) {
      const section = node('map-tasks');
      if (!section) return;
      if ('hidden' in options) searching = Boolean(options.hidden);
      const list = tasks();
      section.hidden = searching || !list.length;
      if (!list.length) return;
      const depth = surfaceDepth()?.isEssentials?.() ? 'essentials' : 'everything';
      if (depth !== foldedFor) {
        section.open = depth === 'essentials';
        foldedFor = depth;
      }
      const row = node('map-task-row');
      if (row) {
        row.innerHTML = list.map(task => {
          const pressed = task.id === active;
          return `<button type="button" class="map-task-btn${pressed ? ' active' : ''}"
                          data-map-task="${escapeHtml(task.id)}" aria-pressed="${pressed}"
                          aria-controls="map-task-views"
                          title="${escapeHtml(task.description)}" data-i18n-attrs="title"
                          data-i18n="${escapeHtml(task.title)}">${escapeHtml(task.title)}</button>`;
        }).join('');
      }
      const views = node('map-task-views');
      if (views) {
        // A remembered question this world cannot answer shows no list,
        // and is kept for the worlds that can.
        const task = list.find(row => row.id === active);
        views.hidden = !task;
        views.innerHTML = task ? renderViews(task) : '';
      }
      renderRecent();
    }

    function handleClick(event) {
      const view = event.target?.closest?.('[data-map-task-view]');
      if (view) {
        selectMapView(view.dataset.mapTaskView);
        return;
      }
      const task = event.target?.closest?.('[data-map-task]');
      if (!task) return;
      active = active === task.dataset.mapTask ? null : task.dataset.mapTask;
      writeChoice();
      render();
    }

    // Heard in the capture phase, so a control that stops its own click
    // still says where the author went.
    function handleWorkClick(event) {
      enterPlace(placeOf(event.target));
    }

    function handleWorkbenchToggle(event) {
      const where = WORKBENCH_PLACES[event.target?.id];
      if (where && event.target.open) enterPlace(where);
    }

    function handlePreferences(event) {
      choices = event?.detail?.resetAll ? {} : readChoices();
    }

    function listen(target, type, callback, capture = false) {
      if (!target?.addEventListener) return;
      target.addEventListener(type, callback, capture);
      listeners.push(() => target.removeEventListener(type, callback, capture));
    }

    function init() {
      if (initialized) return;
      initialized = true;
      const tasks = node('map-tasks');
      const all = node('map-all-layers');
      const library = node('generated-map-library');
      const scroll = [0, null];
      let questions = false;
      function syncMode() {
        const next = tasks.open && !tasks.hidden;
        all.hidden = tasks.hidden;
        all.setAttribute('aria-pressed', String(!next));
        if (next === questions) return;
        // Closing a native details can shorten the scroll range before its
        // toggle event fires. The scroll handler already kept that position.
        if (!questions) scroll[0] = library.scrollTop;
        questions = next;
        library.classList.toggle('choosing-layer', next);
        // Enter the questions at the first choice. On a short desk the
        // title and file actions alone can fill the entire scrollport.
        const header = library.querySelector?.('.map-browser-summary');
        library.scrollTop = scroll[Number(next)] ?? header?.offsetHeight ?? 0;
      }
      if (all?.setAttribute && library && tasks) {
        const search = node('map-discovery');
        if (win.ResizeObserver && search) {
          const observer = new win.ResizeObserver(() => {
            const height = win.getComputedStyle(search).position === 'sticky' ? search.offsetHeight : 0;
            library.style.setProperty('--discovery-height', height + 'px');
          });
          observer.observe(search);
          listeners.push(() => observer.disconnect());
        }
        listen(library, 'scroll', () => {
          if (questions && tasks.open) scroll[1] = library.scrollTop;
        });
        listen(all, 'click', () => { tasks.open = false; syncMode(); });
        listen(tasks, 'toggle', syncMode);
        if (globalThis.MutationObserver) {
          const observer = new MutationObserver(syncMode);
          observer.observe(tasks, {attributes:true, attributeFilter:['hidden']});
          listeners.push(() => observer.disconnect());
        }
        syncMode();
      }
      listen(node('map-tasks'), 'click', handleClick);
      listen(doc, 'click', handleWorkClick, true);
      listen(doc, 'toggle', handleWorkbenchToggle, true);
      listen(win, 'atlas:preferences-changed', handlePreferences);
      // The library can be made while Sculpt is already open.
      if (node('editor-toolbar')?.open) enterPlace('sculpt');
    }

    function dispose() {
      for (const remove of listeners.splice(0)) remove();
      initialized = false;
    }

    return {init, dispose, render, enterPlace, active: () => active, place: () => place};
  }

  return {create, viewsFor, placeOf, PLACE_TASKS};
}));
