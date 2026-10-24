/* The map library's question shortlist. Selection stays in map-catalog.

   The library holds about a hundred views in seven groups named for what a
   map is made of. An author arrives with a question instead -- where can I
   farm, where are the dangers, what does the climate do -- and had to read
   every title to find the five that answer it. This is a row of those
   questions above the full list: pick one and its four to eight views are
   listed with a line each on what the view shows.

   The questions and their views come from the catalogue (world/map_catalog.py
   MAP_TASKS, and the `tasks` each view's own definition carries), so the
   shortlist names only views the full list below also holds. It is a way in,
   not a filter: the full list is never narrowed by it. Like search it
   crosses the Essentials depth, and Essentials opens it first. */
(function attach(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasMapTasks = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';
  const fallbackEscape = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#039;'}[c]));

  /* A task's views as the catalogue holds them, in the task's order. A
     task naming a view the catalogue does not list is skipped rather than
     drawn as a dead button; the catalogue tests keep that from happening. */
  function viewsFor(task, catalog) {
    const byId = new Map((catalog || []).map(view => [view.id, view]));
    return (task?.views || [])
      .map(row => ({ view: byId.get(row.id), line: row.line }))
      .filter(row => row.view);
  }

  function create({state, document: doc = {}, surfaceDepth = () => null,
    selectMapView = () => false, escapeHtml = fallbackEscape}) {
    const node = id => doc.getElementById?.(id);
    const listeners = [];
    let active = null;
    // The depth whose default fold was last applied. The author's own
    // open or close stands until the depth itself changes.
    let foldedFor = null;
    let initialized = false;

    function tasks() {
      return Array.isArray(state.mapCatalogTasks) ? state.mapCatalogTasks : [];
    }

    function renderViews(task) {
      const intro = `<p class="map-task-intro" data-i18n="${escapeHtml(task.description)}">${escapeHtml(task.description)}</p>`;
      const rows = viewsFor(task, state.mapCatalog).map(({view, line}) => {
        const selected = view.id === state.activeLayer;
        const reason = view.available ? ''
          : (view.contract?.availability?.message
            || `${view.title} is not present in this saved world.`);
        return `<li><button type="button" class="map-task-view${selected ? ' active' : ''}"
                    data-map-task-view="${escapeHtml(view.id)}" aria-pressed="${selected}"
                    ${view.available ? '' : `disabled title="${escapeHtml(reason)}"`}>
                  <span class="map-task-view-title">${escapeHtml(view.title)}</span>
                  <span class="map-task-view-line" data-i18n="${escapeHtml(line)}">${escapeHtml(line)}</span>
                </button></li>`;
      }).join('');
      return `${intro}<ul class="map-task-list" aria-label="${escapeHtml(task.title)}" data-i18n-attrs="aria-label">${rows}</ul>`;
    }

    function render({hidden = false} = {}) {
      const section = node('map-tasks');
      if (!section) return;
      const list = tasks();
      section.hidden = hidden || !list.length;
      if (!list.length) {
        active = null;
        return;
      }
      const depth = surfaceDepth()?.isEssentials?.() ? 'essentials' : 'everything';
      if (depth !== foldedFor) {
        section.open = depth === 'essentials';
        foldedFor = depth;
      }
      if (active && !list.some(task => task.id === active)) active = null;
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
        const task = list.find(row => row.id === active);
        views.hidden = !task;
        views.innerHTML = task ? renderViews(task) : '';
      }
    }

    function handleClick(event) {
      const view = event.target?.closest?.('[data-map-task-view]');
      if (view) {
        if (!view.disabled) selectMapView(view.dataset.mapTaskView);
        return;
      }
      const task = event.target?.closest?.('[data-map-task]');
      if (!task) return;
      active = active === task.dataset.mapTask ? null : task.dataset.mapTask;
      render();
    }

    function init() {
      if (initialized) return;
      initialized = true;
      const section = node('map-tasks');
      if (section?.addEventListener) {
        section.addEventListener('click', handleClick);
        listeners.push(() => section.removeEventListener('click', handleClick));
      }
    }

    function dispose() {
      for (const remove of listeners.splice(0)) remove();
      initialized = false;
    }

    return {init, dispose, render, active: () => active};
  }

  return {create, viewsFor};
}));
