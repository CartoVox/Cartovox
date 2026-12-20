/* Short routes to finished work. Editors retain every document and decision. */
(function attach(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasMakeGuides = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';
  const t = (key, values) => globalThis.AtlasInterfaceLanguage?.t?.(key, values) ?? key;
  const REGION_STEPS = [
    {title:'Find your patch of ground', text:'Pick a centre on the world map. Set the lens radius, then choose Open as working map.', action:'region-pick', label:'Choose on the map'},
    {title:'Give the adventure a shape', text:'Keep local pins, routes and notes in a working map. Refine or sculpt its ground, then save.', action:'region-edit', label:'Open working maps'},
    {title:'Bring it to the table', text:'Make an illustrated hex map, or choose a saved working-map reference for a VTT bundle. Review the region and scale before downloading.', action:'region-export', label:'Prepare a play map'},
  ];
  /* For the table was one route, a playable region, so a town, a furnished
     room or tonight's session had no way in from Make (hands-on report,
     2026-10-24). Each is a route of its own, numbered like the region's, and
     each step opens its usual studio. "Open" opens a studio, "Play on
     tabletop" opens a scene at the table, as on the scene cards. */
  const TABLE_ROUTES = [
    {id:'region', title:'A playable region', note:'Take one corner of the world from a place to explore to a map you can play.', steps:REGION_STEPS},
    {id:'town', title:'Make a town', note:'Grow a town from its own ground, then play it as a scene.', steps:[
      {title:'Plan the town', text:'The city builder grows streets, plots and buildings on the town’s own ground, rivers and roads. Open the town from the map, or start a blank one.', action:'town-plan', label:'Open the city builder'},
      {title:'Make it a scene', text:'Save the plan as a scene to add labels, interiors and hotspots in Scene Studio.', action:'scene-library', label:'Open Scene Studio'},
      {title:'Play it', text:'Choose the saved scene at the table for tokens, dice and fog.', action:'table-open', label:'Open tabletop'},
    ]},
    {id:'room', title:'Furnish a room or draw an encounter', note:'Draw one room, cave or battlefield at the scale you play it.', steps:[
      {title:'Start the scene', text:'Set up a blank scene in feet or metres, or bring a map image of your own.', action:'scene-new', label:'Set up a blank scene'},
      {title:'Furnish it', text:'Add walls, doors and named furniture. The isometric view raises them.', action:'scene-library', label:'Open Scene Studio'},
      {title:'Play it', text:'Choose the scene at the table for tokens, dice and fog.', action:'table-open', label:'Open tabletop'},
    ]},
    {id:'session', title:'Run tonight’s session', note:'Keep the party’s journey in Campaign and run each scene at the table.', steps:[
      {title:'Plan the session', text:'Campaign keeps the party, journeys, hooks and the player-safe map.', action:'campaign-open', label:'Open Campaign'},
      {title:'Set the table', text:'Choose a saved scene, place tokens and reveal only what the players should see.', action:'table-open', label:'Open tabletop'},
    ]},
  ];
  const GUIDES = [
    {id:'region', title:'For the table', subtitle:'Regions, towns, rooms and sessions', icon:'i-dice',
      note:'Take one corner of the world from a place to explore to a map you can play.', steps:REGION_STEPS,
      routes:TABLE_ROUTES},
    {id:'chapter', title:'For the book', subtitle:'Maps inside a chapter', icon:'i-book',
      note:'Let a map sit beside the words, with its own caption and a place on the page.', steps:[
        {title:'Open the chapter', text:'Choose or create a book and chapter in the writing desk. Your existing draft stays with its chapter.', action:'chapter-open', label:'Open writing desk'},
        {title:'Put a map on the page', text:'Place the cursor and choose a saved map or city plan. Set its caption and placement in the dialog, or edit the inserted map reference in a Markdown chapter.', action:'chapter-map', label:'Choose a chapter map'},
        {title:'Read it as a book', text:'Review the pages, then choose Print / PDF or another book format from Export.', action:'chapter-read', label:'Read the book', secondary:[{action:'chapter-export',label:'Book export formats'}]},
      ]},
    {id:'artwork', title:'For sharing', subtitle:'A finished map', icon:'i-export',
      note:'Compose a map with a point of view, then take the finished artwork with you.', steps:[
        {title:'Find the map’s character', text:'Compare illustrated art directions and adjust terrain, water and ink in Render Studio.', action:'artwork-look', label:'Choose the look'},
        {title:'Make it yours', text:'Add titles, captions, symbols and other artwork. Existing custom details stay editable.', action:'artwork-edit', label:'Arrange the artwork'},
        {title:'Preview, then export', text:'Check the composition and output sizes. Create a render bundle, then download its finished files.', action:'artwork-export', label:'Preview & export', secondary:[{action:'atlas-export',label:'Or bind an atlas PDF'}, {action:'sea-chart',label:'Sea chart poster'}]},
      ]},
  ];
  const stepsOf = guide => [guide.steps, ...(guide.routes || []).map(route => route.steps)].flat();
  const actions = new Set(['library','create', ...GUIDES.flatMap(guide => stepsOf(guide).flatMap(step => [step.action, ...(step.secondary || []).map(link => link.action)]))]);

  function illustration(id) {
    const ground = '<path d="M8 47 31 35 52 43 78 29 103 37 126 23 152 30" fill="none" stroke="currentColor" opacity=".35"/><path d="m28 31 8-14 9 14m33-9 8-13 10 14" fill="none" stroke="currentColor"/>';
    const sketch = id === 'region'
      ? `${ground}<path d="M26 47c12-20 43 16 50-8s27-16 52-27" fill="none" stroke="currentColor" stroke-dasharray="3 3"/><circle cx="26" cy="47" r="3" fill="currentColor"/><path d="M128 12v18m0-18 13 5-13 4" stroke="currentColor" fill="none"/>`
      : id === 'chapter' ? '<path d="M29 10q28-6 51 4 22-10 51-4v46q-29-6-51 4-23-10-51-4zM80 14v46" stroke="currentColor" fill="none"/><path d="m37 42 9-14 8 10 9-19 9 23M91 24h27m-27 8h22m-22 8h26m-26 8h18" stroke="currentColor" fill="none" opacity=".7"/>'
      : `<g transform="translate(5 -3) rotate(-5 80 35)"><path d="M15 9h133v51H15z" fill="none" stroke="currentColor"/>${ground}<path d="M108 16h28m-28 5h18" stroke="currentColor"/></g><path d="m114 46 8-4 7 12-8 4zm11 3 13-7 9 16-13 7z" fill="var(--sheet)" stroke="currentColor"/>`;
    return `<svg viewBox="0 0 160 70" aria-hidden="true" focusable="false">${sketch}</svg>`;
  }

  function create({document: doc, state, escapeHtml: esc, flush, openTarget, openWorkspace}) {
    const node = id => doc.getElementById(`make-${id}`);
    const surface = () => doc.getElementById('make-guides');
    const visible = () => doc.getElementById('tab-make').classList.contains('active');
    let selected = 'region', route = 'region', world = null, generation = 0, busy = false, initialized = false;
    const listeners = [];
    function listen(target, type, handler) { target?.addEventListener(type, handler); if (target) listeners.push([target,type,handler]); }
    /* The world the author chose. The app's quiet reopen of the last one
       at launch is not a choice (app-library.js quietWorldId): the world
       menu says "Choose a world" until the author opens one, and Make
       names nothing and asks for a world the same way. */
    function chosenWorld() {
      const id = state.activeWorldId || null;
      return id && state.quietWorldId === id ? null : id;
    }
    function render() {
      const guide = GUIDES.find(row => row.id === selected);
      const chosen = guide.routes?.find(row => row.id === route) || guide.routes?.[0] || null;
      node('world').textContent = (world && state.activeWorldData?.name) || t('Start with a saved world');
      node('prerequisite').hidden = Boolean(world);
      node('intro').textContent = [t('Guides for a book, a game or a finished map.'), t(chosen ? chosen.note : guide.note)].join(' ');
      for (const button of node('choices').querySelectorAll('[data-make-guide]')) {
        button.setAttribute('aria-pressed', String(button.dataset.makeGuide === selected));
      }
      const routes = node('routes');
      if (routes) {
        routes.hidden = !chosen;
        routes.innerHTML = (guide.routes || []).map(row => `<button type="button" class="make-route" data-tip="${esc(t(row.note))}" data-make-route="${row.id}"
          aria-pressed="${row.id === chosen.id}">${esc(t(row.title))}</button>`).join('');
      }
      node('steps').innerHTML = (chosen ? chosen.steps : guide.steps).map((step, index) => `<li>
        <span class="make-step-number" aria-hidden="true">0${index + 1}</span>
        <div><h3>${esc(t(step.title))}</h3><p>${esc(t(step.text))}</p><div class="make-step-actions">
        <button type="button" class="btn btn-ghost btn-sm" data-tip="${esc(t(step.text))}" data-make-action="${step.action}" ${!world || busy ? 'disabled' : ''}>${esc(t(step.label))} <span aria-hidden="true">↗</span></button>
        ${(step.secondary || []).map(link => `<button type="button" class="text-btn" data-make-action="${link.action}" ${!world || busy ? 'disabled' : ''}>${esc(t(link.label))}</button>`).join('')}
        </div></div></li>`).join('');
      surface().dataset.guide = selected;
    }
    // A workspace focus leads with its guide, open until one is picked.
    let picked = false;
    function followFocus() {
      const focus = globalThis.AtlasWorkspaceFocus?.instance;
      const ids = GUIDES.map(row => row.id);
      const ordered = focus?.order ? focus.order(ids, 'guides') : ids;
      const choices = node('choices');
      for (const id of ordered) {
        const button = choices?.querySelector?.(`[data-make-guide="${id}"]`);
        if (button) choices.appendChild(button);
      }
      const first = focus?.lead?.('guides')?.[0];
      if (!picked) selected = ids.includes(first) ? first : 'region';
    }
    function tabShown(tabId) {
      if (tabId !== 'make') return;
      followFocus();
      generation += 1; busy = false; world = chosenWorld();
      node('notice').textContent = ''; render();
    }
    async function follow(action) {
      if (busy || !visible() || !actions.has(action)) return;
      const requiresWorld = !['library','create'].includes(action);
      if (requiresWorld && (!world || world !== chosenWorld())) {
        tabShown('make');
        node('notice').textContent = t('The active world changed. Choose a step for this world.'); return;
      }
      const token = ++generation, worldId = world;
      const navigation = state.primaryNavigationRevision || 0;
      let handingOff = false;
      busy = true; render(); node('notice').textContent = t('Opening the workspace…');
      try {
        if (!await flush()) throw Error(t('Save or resolve the open draft before following this guide.'));
        if (token !== generation || !visible()
            || (state.primaryNavigationRevision || 0) !== navigation) return;
        if (requiresWorld && worldId !== state.activeWorldId) throw Error(t('The active world changed. Reopen Make.'));
        handingOff = true;
        await openTarget(action, worldId, () => token === generation);
      } catch (error) {
        if (token === generation && error.name !== 'AbortError') {
          // A failed handoff returns to its guide. An unrelated navigation
          // while a save was pending keeps the workspace the author chose.
          if (!handingOff && (!visible() || (state.primaryNavigationRevision || 0) !== navigation)) return;
          if (!visible()) await openWorkspace();
          node('notice').textContent = error.message;
        }
      } finally {
        if (token === generation) { busy = false; render(); }
      }
    }
    function init() {
      if (initialized) return controller;
      initialized = true;
      node('choices').innerHTML = GUIDES.map(guide => `<button type="button" class="make-choice" data-tip="${esc(t(guide.note))}" data-make-guide="${guide.id}" aria-pressed="false">
        ${illustration(guide.id)}<span>${esc(t(guide.title))}</span><small>${esc(t(guide.subtitle))}</small></button>`).join('');
      listen(surface(), 'click', event => {
        const choice = event.target.closest('[data-make-guide]');
        if (choice && !busy) { selected = choice.dataset.makeGuide; picked = true; node('notice').textContent = ''; render(); }
        const chosen = event.target.closest('[data-make-route]');
        if (chosen && !busy) { route = chosen.dataset.makeRoute; node('notice').textContent = ''; render(); }
        const action = event.target.closest('[data-make-action]');
        if (action) return follow(action.dataset.makeAction);
      });
      // The choices are drawn once, often before the reader's language has
      // loaded, so they say their words again when it arrives or changes.
      listen(doc.defaultView, 'atlas:interface-language-changed', () => {
        for (const button of node('choices').querySelectorAll('[data-make-guide]')) {
          const guide = GUIDES.find(row => row.id === button.dataset.makeGuide);
          button.querySelector('span').textContent = t(guide.title);
          button.querySelector('small').textContent = t(guide.subtitle);
        }
        render();
      });
      return controller;
    }
    function dispose() {
      generation += 1; busy = false; initialized = false;
      for (const [target,type,handler] of listeners.splice(0)) target.removeEventListener(type, handler);
    }
    const controller = Object.freeze({init, tabShown, dispose});
    return controller;
  }
  return {create, GUIDES};
}));
