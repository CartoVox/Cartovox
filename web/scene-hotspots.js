'use strict';
/* Navigation overlays belong to a saved map, independently of rendered artwork. */
/* A pin opens another scene, a saved viewpoint (of this scene or another,
   scene-views.js), a page of the Compendium of the world this scene is set in,
   or a file kept with that Compendium (a PDF of old campaign notes). */
const HOTSPOT_KINDS = [['scene', 'Scene'], ['view', 'Viewpoint'], ['article', 'Compendium page'], ['attachment', 'File kept with the Compendium']];
window.AtlasSceneHotspots = {create({json, sceneId, openScene, preview, openView = null, leave = null}) {
  const node = id => document.getElementById(id);
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => window.AtlasInterfaceLanguage?.t?.(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  // A control that starts a wait says so until it ends (interaction-state.js).
  const trackWork = (task, options) => window.AtlasHelpers.trackWork(task, options);
  const image = node('render-preview-img');
  const panel = document.createElement('section');
  panel.id = 'scene-hotspots'; panel.setAttribute('aria-label', t('Scene map hotspots'));
  panel.innerHTML = `
    <h3 data-i18n="Scene map hotspots">Scene map hotspots</h3>
    <p data-i18n="Pins do not appear in PNG exports.">Pins do not appear in PNG exports.</p>
    <details><summary data-i18n="Hotspot storage and limits">Hotspot storage and limits</summary><p data-i18n="Each saved map has its own pins, up to 100 per scene. Copies of a map start without pins.">Each saved map has its own pins, up to 100 per scene. Copies of a map start without pins.</p></details>
    <div id="hotspot-list" class="hotspot-list"></div>
    <div class="btn-row" id="hotspot-interior-row" hidden>
      <button type="button" id="hotspot-interior" class="btn btn-ghost" title="Click a building on the preview to make its interior a scene" data-i18n="Step inside a building" data-i18n-attrs="title">Step inside a building</button>
      <label data-i18n="Floors">Floors <select id="hotspot-interior-storeys" aria-label="Floors inside the building" data-i18n-attrs="aria-label">
        <option value="auto" data-i18n="As built">As built</option><option value="1">1</option><option value="2">2</option><option value="3">3</option><option value="4">4</option></select></label>
    </div>
    <details id="hotspot-editor"><summary data-i18n="Add or edit a hotspot">Add or edit a hotspot</summary>
    <form id="hotspot-form">
      <div class="scene-create">
        <label data-i18n="Hotspot label">Hotspot label<input id="hotspot-label" maxlength="80" required placeholder="Enter the tavern" data-i18n-attrs="placeholder"></label>
        <label data-i18n="Opens">Opens<select id="hotspot-kind" aria-label="What the hotspot opens" data-i18n-attrs="aria-label"></select></label>
        <label data-i18n="Destination">Destination<select id="hotspot-target" aria-label="Destination scene" data-i18n-attrs="aria-label" required></select></label>
      </div>
      <label class="hotspot-note-field"><span data-i18n="Note">Note</span><textarea id="hotspot-note" maxlength="400" rows="2" aria-label="Note" data-i18n-attrs="aria-label"></textarea></label>
      <button type="button" id="hotspot-place" class="btn btn-ghost" data-i18n="Place on preview">Place on preview</button>
      <details><summary data-i18n="Exact position (optional)">Exact position (optional)</summary><div class="scene-create">
        <label data-i18n="From left (%)">From left (%)<input id="hotspot-x" type="number" min="0" max="100" step="0.001" value="50" required></label>
        <label data-i18n="From top (%)">From top (%)<input id="hotspot-y" type="number" min="0" max="100" step="0.001" value="50" required></label>
      </div></details>
      <div class="btn-row">
        <button type="submit" id="hotspot-save" class="btn btn-secondary" data-i18n="Save hotspot">Save hotspot</button>
        <button type="button" id="hotspot-cancel" class="btn btn-ghost" data-i18n="Cancel hotspot edit">Cancel hotspot edit</button>
      </div>
    </form></details>
    <div class="btn-row">
      <button type="button" id="hotspot-undo" class="btn btn-ghost" disabled data-i18n="Undo hotspot change">Undo hotspot change</button>
      <button type="button" id="hotspot-reload" class="btn btn-ghost" data-i18n="Reload hotspots">Reload hotspots</button>
    </div><p id="hotspot-status" role="status"></p>`;
  image.before(panel);
  const stage = document.createElement('div'); stage.className = 'hotspot-stage';
  image.before(stage); stage.append(image);
  const overlay = document.createElement('div'); overlay.className = 'hotspot-overlay'; stage.append(overlay);
  let data = {revision: 0, pins: [], choices: [], destinations: {}}, ready = false, busy = false, epoch = 0;
  let going = false, stepping = false;
  let editing = null, dirty = false, armed = false, previous = null, draftDocument = '';
  const currentDocument = () => node('map-document-select').value;
  const message = text => {node('hotspot-status').textContent = text;};
  const cleanPins = pins => pins.map(({available, ...pin}) => pin);
  function controls() {
    for (const id of ['hotspot-save','hotspot-place','hotspot-interior','hotspot-interior-storeys']) node(id).disabled = busy || !ready;
    node('hotspot-interior-row').hidden = !data.buildings;
    node('hotspot-undo').disabled = busy || !ready || !previous || dirty;
    node('hotspot-reload').disabled = busy;
    node('hotspot-cancel').disabled = busy;
    for (const element of node('hotspot-form').querySelectorAll('input,select')) element.disabled = busy || !ready;
  }
  /* The choices for one kind of destination, each with a key to select it by. */
  function destinations(kind) {
    if (kind === 'scene') return data.choices.map(row => ({key: row.id, label: data.choice_labels?.[row.id] || row.name, target: row}));
    return (data.destinations?.[kind] || []).map(row => ({
      key: kind === 'view' ? `${row.scene?.id || ''}:${row.view}` : row.path,
      label: kind === 'view' ? `${row.scene ? (data.choice_labels?.[row.scene.id] || row.scene.name) : t('This scene')}: ${row.name}` : row.name,
      target: kind === 'view' ? row.scene : null,
      destination: kind === 'view' ? {kind: 'view', view: row.view, name: row.name}
        : {kind, world_id: row.world_id, path: row.path, name: row.name}}));
  }
  const pinKind = pin => pin.destination?.kind || 'scene';
  const pinKey = pin => (pin.destination?.kind === 'view' ? `${pin.target?.id || ''}:${pin.destination.view}`
    : pin.destination ? pin.destination.path : pin.target?.id || '');
  const pinName = pin => (pin.destination?.kind === 'view' && pin.target
    ? `${pin.target.name}: ${pin.destination.name}` : pin.destination?.name || (pin.target || pin.source_target)?.name || '');
  function targetChoices(selected = '', original = '', kind = node('hotspot-kind').value || 'scene') {
    const kinds = node('hotspot-kind');
    if (!kinds.options.length) for (const [value, label] of HOTSPOT_KINDS) kinds.append(new Option(t(label), value));
    kinds.value = kind;
    const select = node('hotspot-target'), rows = destinations(kind);
    select.setAttribute('aria-label', {scene: t('Destination scene'), view: t('Destination viewpoint'),
      article: t('Destination Compendium page'), attachment: t('Destination file')}[kind]);
    select.replaceChildren(new Option(rows.length ? t('Choose a destination')
      : kind === 'article' || kind === 'attachment' ? t('Nothing of this kind yet — link this scene to a world first')
        : t('Nothing of this kind yet'), ''));
    for (const row of rows) select.append(new Option(row.label, row.key));
    if (selected && !rows.some(row => row.key === selected)) select.append(new Option(t('Unavailable: {name}', {name: original}), selected));
    select.value = selected;
  }
  function cancel() {
    editing = null; dirty = false; armed = false; stepping = false; draftDocument = currentDocument();
    node('hotspot-form').reset(); targetChoices('', '', 'scene'); controls(); draw();
  }
  function flush() {
    if (busy || dirty || armed || stepping) {message(t('Save or cancel the hotspot edit before leaving this map.')); return false;}
    return true;
  }
  function edit(pin) {
    if (busy || !flush()) return;
    editing = pin.id; draftDocument = pin.document;
    node('hotspot-label').value = pin.label; node('hotspot-note').value = pin.note || ''; node('hotspot-x').value = pin.x; node('hotspot-y').value = pin.y;
    targetChoices(pinKey(pin), pinName(pin), pinKind(pin));
    node('hotspot-editor').open = true;
    message(pin.source_target ? t('Original destination: {name}. Choose a scene to reconnect.', {name: pin.source_target.name}) : t('Change the label, destination or position, then save.'));
    node('hotspot-label').focus();
  }
  async function navigate(pin, control = null) {
    if (going || !flush()) return;
    going = true;
    const version = epoch;
    try {
      await trackWork(async () => {
        const latest = await json(`/api/scenes/${sceneId()}/hotspots`);
        if(version !== epoch) return;
        const fresh = latest.pins.find(row => row.id === pin.id);
        if (!fresh?.available) throw Error(t('This destination is unavailable or changed. Reload hotspots to review it.'));
        const destination = fresh.destination;
        if (destination?.kind === 'attachment') {
          // A kept file is downloaded, never shown inside the app.
          const link = document.createElement('a');
          link.href = `/api/worlds/${encodeURIComponent(destination.world_id)}/file/${destination.path.split('/').map(encodeURIComponent).join('/')}`;
          link.download = destination.name; document.body.append(link); link.click(); link.remove();
          message(t('Downloading {name}.', {name: destination.name}));
          return;
        }
        if (destination?.kind === 'article') {
          // A Compendium page opens where pages are read, in the world.
          await leave?.('/?' + new URLSearchParams({scene_world: destination.world_id, scene_page: destination.path}));
          return;
        }
        if (destination?.kind === 'view') {
          if (fresh.target) await openScene(fresh.target);
          await openView?.(destination.view);
          return;
        }
        await openScene(fresh.target);
        if (sceneId() === fresh.target.id) {
          await preview();
          if (sceneId() === fresh.target.id && !image.classList.contains('hidden')) stage.scrollIntoView({block:'center'});
        }
      }, {control, working: control?.classList.contains('hotspot-pin') ? '' : t('Opening…')});
    } catch (error) {message(error.message);} finally {going = false;}
  }
  function button(host, label, callback, disabled = false) {
    const control = document.createElement('button'); control.type = 'button'; control.className = 'btn btn-ghost';
    control.textContent = label; control.disabled = disabled || busy || !ready;
    control.addEventListener('click', callback); host.append(control); return control;
  }
  function draw() {
    overlay.replaceChildren(); node('hotspot-list').replaceChildren();
    stage.classList.toggle('placing-hotspot', armed || stepping);
    overlay.hidden = image.classList.contains('hidden') || !ready;
    const pins = data.pins.filter(pin => pin.document === currentDocument());
    pins.forEach((pin, index) => {
      const row = document.createElement('div'); row.className = 'hotspot-row';
      const label = document.createElement('span'); label.textContent = `${index+1}. ${pin.label} → ${pinName(pin)}${pin.available ? '' : ` ${t('(unavailable; reconnect or restore)')}`}`; row.append(label);
      if (pin.note) { const note = document.createElement('p'); note.className = 'hotspot-note'; note.textContent = pin.note; row.append(note); }
      const actions = document.createElement('div'); actions.className = 'btn-row'; row.append(actions);
      button(actions, t('Go to {name}', {name: pin.label}), event => navigate(pin, event.currentTarget), !pin.available);
      button(actions, t('Edit {name}', {name: pin.label}), () => edit(pin));
      button(actions, t('Remove {name}', {name: pin.label}), event => {if(flush()) persist(data.pins.filter(row => row.id !== pin.id), t('Hotspot removed. Undo can restore it.'), false, event.currentTarget);});
      node('hotspot-list').append(row);
      const marker = button(overlay, String(index+1), event => navigate(pin, event.currentTarget), !pin.available || armed || stepping);
      marker.className = 'hotspot-pin'; marker.style.left = pin.x+'%'; marker.style.top = pin.y+'%';
      marker.setAttribute('aria-label', t('Open hotspot {name}', {name: pin.label})); marker.title = label.textContent;
      // Keep the entire keyboard/touch target inside the image at its edges.
      marker.style.transform = `translate(${-pin.x}%, ${-pin.y}%)`;
    });
    if (!pins.length) node('hotspot-list').textContent = t('No hotspots on this saved map yet.');
    if (armed || dirty) {
      const draft = document.createElement('span'); draft.className = 'hotspot-draft'; draft.textContent = '+';
      draft.style.left = Math.max(0,Math.min(100,Number(node('hotspot-x').value)))+'%';
      draft.style.top = Math.max(0,Math.min(100,Number(node('hotspot-y').value)))+'%'; overlay.append(draft);
    }
  }
  async function load() {
    const version = ++epoch, identifier = sceneId();
    ready = false; previous = null; data = {revision:0, pins:[], choices:[], destinations:{}};
    cancel(); message(t('Opening map hotspots…')); controls();
    try {
      const latest = await json(`/api/scenes/${identifier}/hotspots`);
      if (version !== epoch) return;
      data = latest; ready = true; cancel(); message(t('Choose a numbered pin or a Go to button to open its scene.'));
    } catch(error) {if(version === epoch) message(t('{error}. Reload hotspots to retry.', {error: error.message}));}
    finally {if(version === epoch) {controls(); draw();}}
  }
  async function persist(pins, success, undo = false, control = null) {
    if (busy || !ready) return;
    busy = true; controls(); draw();
    const before = cleanPins(data.pins);
    try {
      data = await trackWork(() => json(`/api/scenes/${sceneId()}/hotspots`, {revision: data.revision, pins: cleanPins(pins), undo}),
        {control, working: t('Saving…')});
      previous = before; cancel(); message(success);
    } catch(error) {message(error.message);}
    finally {busy = false; controls(); draw();}
  }
  node('hotspot-kind').addEventListener('change', () => targetChoices('', '', node('hotspot-kind').value));
  node('hotspot-form').addEventListener('input', () => {
    if (!dirty && !editing) draftDocument = currentDocument();
    dirty = true; controls(); draw();
  });
  globalThis.CartoVoxClose?.watch('hotspot', () => (dirty || busy) && 'Hotspot in Scene Studio', manual => {
    if (manual && dirty && !busy) node('hotspot-form').requestSubmit();
    return globalThis.CartoVoxClose.idle(() => busy);
  });
  node('hotspot-form').addEventListener('submit', event => {
    event.preventDefault();
    const old = data.pins.find(pin => pin.id === editing);
    const kind = node('hotspot-kind').value || 'scene', key = node('hotspot-target').value;
    const chosen = destinations(kind).find(row => row.key === key)
      || (old && pinKind(old) === kind && pinKey(old) === key ? {target: old.target, destination: old.destination} : null);
    if (!chosen || (kind === 'scene' && !chosen.target)) {message(t('Choose an available destination.')); return;}
    const note = node('hotspot-note').value.trim();
    const pin = {id: editing || crypto.randomUUID(), document: draftDocument || currentDocument(), label: node('hotspot-label').value.trim(),
      x: Number(node('hotspot-x').value), y: Number(node('hotspot-y').value), target: chosen.target || null, source_target: null,
      ...(note ? {note} : {}), ...(chosen.destination ? {destination: chosen.destination} : {})};
    persist([...data.pins.filter(row => row.id !== editing), pin], t('Hotspot saved with this map.'), false, node('hotspot-save'));
  });
  node('hotspot-place').addEventListener('click', () => {
    if (image.classList.contains('hidden') || !image.complete || !image.naturalWidth) {message(t('Choose Preview composition first, then Place on preview.')); return;}
    if (!editing && !dirty) draftDocument = currentDocument();
    armed = true; message(t('Click a spot on the preview, then Save hotspot. Exact position also works with a keyboard.')); draw();
    image.scrollIntoView({block:'center'});
  });
  node('hotspot-interior').addEventListener('click', () => {
    if (stepping) {stepping = false; controls(); draw(); message(t('Stepping inside cancelled.')); return;}
    if (image.classList.contains('hidden') || !image.complete || !image.naturalWidth) {message(t('Choose Preview composition first, then Step inside a building.')); return;}
    if (!flush()) return;
    stepping = true; controls(); draw();
    message(t('Click a building on the preview. Its inside becomes a new scene, with a pin here that opens it.'));
    image.scrollIntoView({block:'center'});
  });
  async function stepInside(x, y) {
    stepping = false; busy = true; controls(); draw();
    const version = epoch;
    message(t('Making a scene of that building’s inside…'));
    try {
      const floors = node('hotspot-interior-storeys').value;
      const parent = sceneId(), documentId = currentDocument();
      const appearance = window.CartoVoxSceneStudio.payload().appearance;
      const made = await trackWork(async () => {
        await window.AtlasSceneTextures.ready();
        const floor_asset = window.AtlasSceneTextures.asset('planks', undefined, appearance);
        return json(`/api/scenes/${parent}/interior`, {x, y, document: documentId, floor_asset,
          storeys: floors === 'auto' ? 'auto' : Number(floors)});
      },
        {control: node('hotspot-interior'), working: t('Making…'),
          notice: {title: t('Still making the interior scene'), detail: t('The building’s walls and doors are read from the saved map, its rooms furnished and a new scene written. It is still working.')}});
      if (version !== epoch) return;
      busy = false; await load();
      message(made.building?.storeys > 1
        ? t('Made {name} on {floors} floors. Its pin is on the building: choose it to go inside.', {name: made.scene.name, floors: made.building.storeys})
        : t('Made {name}. Its pin is on the building: choose it to go inside.', {name: made.scene.name}));
    } catch(error) {message(error.message);}
    finally {busy = false; controls(); draw();}
  }
  stage.addEventListener('click', event => {
    if (!armed && !stepping) return;
    event.preventDefault(); event.stopImmediatePropagation();
    const rect = image.getBoundingClientRect();
    if (stepping) {
      stepInside(Math.max(0,Math.min(100,100*(event.clientX-rect.left)/rect.width)), Math.max(0,Math.min(100,100*(event.clientY-rect.top)/rect.height)));
      return;
    }
    node('hotspot-x').value = Math.max(0,Math.min(100,100*(event.clientX-rect.left)/rect.width)).toFixed(2);
    node('hotspot-y').value = Math.max(0,Math.min(100,100*(event.clientY-rect.top)/rect.height)).toFixed(2);
    armed = false; dirty = true; controls(); draw(); message(t('Position chosen. Save hotspot to keep it.'));
  }, true);
  node('hotspot-cancel').addEventListener('click', () => {cancel(); message(t('Hotspot edit cancelled.'));});
  node('hotspot-reload').addEventListener('click', () => {if(flush()) load();});
  node('hotspot-undo').addEventListener('click', () => {if(previous && flush()) persist(previous, t('Previous hotspot state restored.'), true, node('hotspot-undo'));});
  for (const id of ['map-document-select', 'btn-map-document-copy', 'btn-map-document-reopen', 'btn-map-document-restore']) {
    node(id)?.addEventListener(id === 'map-document-select' ? 'change' : 'click', event => {
      if(flush()) return;
      event.stopImmediatePropagation(); event.preventDefault();
      if(id === 'map-document-select') node(id).value = draftDocument;
    }, true);
  }
  window.addEventListener('beforeunload', event => {if(dirty || armed || busy) {event.preventDefault(); event.returnValue='';}});
  new MutationObserver(draw).observe(image, {attributes:true, attributeFilter:['src','class']});
  new MutationObserver(() => {if(!dirty && !editing) draftDocument = currentDocument(); draw();}).observe(node('map-document-select'), {childList:true, subtree:true});
  node('map-document-select').addEventListener('change', draw);
  return {load, flush};
}};
