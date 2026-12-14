'use strict';
/* How a scene is looked at: the isometric picture's settings for each saved
   map, and named viewpoints (world/scene_views.py).

   A viewpoint is a saved map, the floor shown, and either the plan at a zoom
   and a centre or the isometric picture from a corner. Saving one records
   what is on screen; going to one puts it back. A hotspot can open one, on
   this scene or another (scene-hotspots.js), and so can a World map hotspot
   (it opens this page with ?scene=…&view=…). */
window.AtlasSceneViews = {create({json, sceneId, isometric, track, show}) {
  const node = id => document.getElementById(id);
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => window.AtlasInterfaceLanguage?.t?.(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const trackWork = (task, options) => (track ? track(task, options) : task());
  const currentDocument = () => node('map-document-select')?.value || 'composition';
  let data = {revision: 0, settings: {}, viewpoints: []}, epoch = 0, busy = false, queue = Promise.resolve();

  const panel = document.createElement('details');
  panel.id = 'scene-viewpoints';
  panel.innerHTML = `<summary data-i18n="Viewpoints">Viewpoints</summary>
    <p class="side-note" data-i18n="Name the way you are looking at this scene: the map, the floor, the plan at its zoom or the isometric picture from its corner. A hotspot can open a viewpoint.">Name the way you are looking at this scene: the map, the floor, the plan at its zoom or the isometric picture from its corner. A hotspot can open a viewpoint.</p>
    <div id="scene-viewpoint-list" class="hotspot-list"></div>
    <form id="scene-viewpoint-form" class="scene-create">
      <label data-i18n="Viewpoint name">Viewpoint name<input id="scene-viewpoint-name" maxlength="80" required placeholder="The tavern from the south-west" data-i18n-attrs="placeholder"></label>
      <button type="submit" id="scene-viewpoint-save" class="btn btn-ghost" data-i18n="Save this view">Save this view</button>
    </form>
    <p id="scene-viewpoint-status" role="status"></p>`;
  const message = text => { node('scene-viewpoint-status').textContent = text; };
  (node('scene-hotspots') || node('render-preview-img'))?.before(panel);

  function button(host, label, callback, name) {
    const control = document.createElement('button');
    control.type = 'button'; control.className = 'btn btn-ghost'; control.textContent = label;
    if (name) control.setAttribute('aria-label', name);
    control.disabled = busy;
    control.addEventListener('click', event => callback(event.currentTarget));
    host.append(control);
    return control;
  }
  const floorName = level => (level === 0 ? t('ground floor') : level > 0 ? t('floor {level}', {level}) : t('cellar {level}', {level: -level}));
  const cornerWord = corner => ({'south-east': t('south-east'), 'north-east': t('north-east'),
    'north-west': t('north-west'), 'south-west': t('south-west')})[corner];
  function describe(view) {
    const map = [...(node('map-document-select')?.options || [])].find(option => option.value === view.document)?.textContent
      || view.document;
    const corner = ['south-east', 'north-east', 'north-west', 'south-west'][view.view];
    const look = view.mode === 'iso' ? (corner ? t('isometric from the {corner}', {corner: cornerWord(corner)}) : t('isometric from its best corner'))
      : t('plan at {zoom}%', {zoom: view.zoom * 100});
    return `${map}, ${floorName(view.level)}, ${look}`;
  }
  function draw() {
    const list = node('scene-viewpoint-list');
    list.replaceChildren();
    if (!data.viewpoints.length) { list.textContent = t('No viewpoints saved yet.'); return; }
    for (const view of data.viewpoints) {
      const row = document.createElement('div'); row.className = 'hotspot-row';
      const label = document.createElement('span'); label.textContent = `${view.name} · ${describe(view)}`; row.append(label);
      const actions = document.createElement('div'); actions.className = 'btn-row'; row.append(actions);
      button(actions, t('Go to'), control => trackWork(() => goTo(view), {control, working: t('Opening…')})
        .catch(error => message(error.message)), t('Go to viewpoint {name}', {name: view.name}));
      button(actions, t('Remove'), control => save({action: 'delete_view', id: view.id}, t('Viewpoint {name} removed.', {name: view.name}), control),
        t('Remove viewpoint {name}', {name: view.name}));
      list.append(row);
    }
  }
  async function load() {
    const version = ++epoch;
    data = {revision: 0, settings: {}, viewpoints: []};
    draw();
    try {
      const latest = await json(`/api/scenes/${sceneId()}/views`);
      if (version !== epoch) return;
      data = latest;
      isometric?.restore(data.settings[currentDocument()] || null);
      draw();
    } catch (error) { if (version === epoch) message(error.message); }
  }
  let queued = 0;
  globalThis.CartoVoxClose?.watch('views', () => queued && 'Viewpoints in Scene Studio', () => queue);

  /* One write at a time, each against the revision the last one left. */
  function save(command, success, control = null) {
    const identifier = sceneId(), version = epoch;
    queued++;
    queue = queue.then(async () => {
      busy = true; draw();
      try {
        const result = await trackWork(() => json(`/api/scenes/${identifier}/views`, {revision: data.revision, ...command}),
          {control, working: control ? t('Saving…') : ''});
        if (version !== epoch) return;
        data = result;
        if (success) message(success);
        return true;
      } catch (error) {
        if (version === epoch) message(error.message);
        return false;
      } finally { queued--; busy = false; if (version === epoch) draw(); }
    });
    return queue;
  }
  const saveSettings = (map, settings) => save({action: 'settings', document: map, settings});

  function viewport() {
    const port = node('render-object-viewport'), canvas = node('render-object-canvas');
    return {port, canvas, width: canvas?.getBoundingClientRect().width || 1, height: canvas?.getBoundingClientRect().height || 1};
  }
  /* What is on screen now, as a viewpoint. */
  function capture(name) {
    const {port, width, height} = viewport(), look = isometric?.state() || {mode: 'plan', view: 'auto'};
    const clamp = value => Math.max(0, Math.min(100, Math.round(value * 100) / 100));
    return {id: crypto.randomUUID(), name, document: currentDocument(),
      level: Number(node('render-scene-level')?.value || 0), mode: look.mode === 'plan' ? 'plan' : 'iso',
      zoom: Number(node('render-object-zoom')?.value || 1),
      x: clamp(port ? 100 * (port.scrollLeft + port.clientWidth / 2) / width : 50),
      y: clamp(port ? 100 * (port.scrollTop + port.clientHeight / 2) / height : 50),
      view: look.view};
  }
  async function until(test, patience = 8000) {
    const started = performance.now();
    while (!test()) {
      if (performance.now() - started > patience) throw Error(t('The scene did not open that map in time. Try again.'));
      await new Promise(resolve => setTimeout(resolve, 60));
    }
  }
  const set = (id, value) => {
    const control = node(id);
    if (!control || control.value === String(value)) return;
    // A viewpoint saved at a wheel zoom between the stock steps (scene-desk.js).
    if (id === 'render-object-zoom' && ![...control.options].some(option => option.value === String(value))) {
      control.add(new Option(`${Math.round(Number(value) * 100)}%`, String(value)));
    }
    control.value = String(value);
    control.dispatchEvent(new Event('change', {bubbles: true}));
  };
  /* Look the way a viewpoint says: its map, its floor, then the plan or
     the picture. */
  async function goTo(view) {
    const select = node('map-document-select');
    // A scene just opened lists its maps a moment after it opens.
    if (select) await until(() => select.options.length > 0 && !select.disabled);
    if (select && select.value !== view.document) {
      if (![...select.options].some(option => option.value === view.document)) {
        throw Error(t('That viewpoint’s map is no longer in this scene.'));
      }
      set('map-document-select', view.document);
      await until(() => select.value === view.document && !select.disabled);
      data.settings && isometric?.restore(data.settings[view.document] || null);
    }
    set('render-scene-level', view.level);
    set('render-object-zoom', view.zoom);
    show?.();
    isometric?.look({mode: view.mode === 'iso' ? 'iso' : 'plan', view: view.view});
    await new Promise(resolve => requestAnimationFrame(resolve));
    const {port, width, height} = viewport();
    if (port && view.mode === 'plan') {
      port.scrollLeft = width * view.x / 100 - port.clientWidth / 2;
      port.scrollTop = height * view.y / 100 - port.clientHeight / 2;
    }
    (view.mode === 'iso' ? node('scene-iso') : port)?.scrollIntoView({block: 'nearest'});
    message(t('Looking at {name}.', {name: view.name}));
  }
  /* A viewpoint by its id, once this scene's are loaded. */
  async function open(identifier) {
    if (!data.viewpoints.length) await load();
    const view = data.viewpoints.find(row => row.id === identifier);
    if (!view) throw Error(t('That viewpoint is no longer in this scene.'));
    await goTo(view);
  }

  node('scene-viewpoint-form').addEventListener('submit', event => {
    event.preventDefault();
    const name = node('scene-viewpoint-name').value.trim();
    if (!name) return;
    save({action: 'save_view', view: capture(name)}, t('Viewpoint {name} saved.', {name}), node('scene-viewpoint-save'))
      .then(() => { node('scene-viewpoint-name').value = ''; });
  });
  node('map-document-select')?.addEventListener('change', () => {
    // Another map has its own picture settings.
    setTimeout(() => isometric?.restore(data.settings[currentDocument()] || null), 0);
    draw();
  });
  return {load, goTo, open, saveSettings, viewpoints: () => data.viewpoints};
}};
