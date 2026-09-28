'use strict';
/* Navigation overlays belong to a saved map, independently of rendered artwork. */
/* A pin opens another scene, a saved viewpoint (of this scene or another,
   scene-views.js), a page of the Codex of the world this scene is set in,
   or a file kept with that Codex (a PDF of old campaign notes). */
const HOTSPOT_KINDS = [['scene', 'Scene'], ['view', 'Viewpoint'], ['article', 'Codex page'], ['attachment', 'File kept with the Codex']];
window.AtlasSceneHotspots = {create({json, sceneId, openScene, preview, openView = null, leave = null}) {
  const node = id => document.getElementById(id);
  // A control that starts a wait says so until it ends (interaction-state.js).
  const trackWork = (task, options) => window.AtlasInteractionState?.track
    ? window.AtlasInteractionState.track(document, task, options)
    : (typeof task === 'function' ? task() : task);
  const image = node('render-preview-img');
  const panel = document.createElement('section');
  panel.id = 'scene-hotspots'; panel.setAttribute('aria-label', 'Scene map hotspots');
  panel.innerHTML = `
    <h3>Scene map hotspots</h3>
    <p>Link a spot on this saved map to another scene, a viewpoint, a Codex page or a file kept with the Codex. Preview composition to see the pins. Pins are navigation overlays and do not appear in PNG exports.</p>
    <details><summary>Hotspot storage and limits</summary><p>Each saved map has its own pins. New map copies start without pins, and restoring an artwork version leaves the pins unchanged. Scene backups include pins; tree backups reconnect destinations within the package. Up to 100 pins per scene, within 64 KiB. Undo remembers the last hotspot change until you leave or reload the scene.</p></details>
    <div id="hotspot-list" class="hotspot-list"></div>
    <div class="btn-row" id="hotspot-interior-row" hidden>
      <button type="button" id="hotspot-interior" class="btn btn-ghost" title="Click a building on the preview to make a scene of its inside: its walls and doors, its rooms furnished, a floor for each storey, a pin on the building that opens it and one inside that leads back out.">Step inside a building</button>
      <label>Floors <select id="hotspot-interior-storeys" aria-label="Floors inside the building">
        <option value="auto">As built</option><option value="1">1</option><option value="2">2</option><option value="3">3</option><option value="4">4</option></select></label>
    </div>
    <details id="hotspot-editor"><summary>Add or edit a hotspot</summary>
    <form id="hotspot-form">
      <div class="scene-create">
        <label>Hotspot label<input id="hotspot-label" maxlength="80" required placeholder="Enter the tavern"></label>
        <label>Opens<select id="hotspot-kind" aria-label="What the hotspot opens"></select></label>
        <label>Destination<select id="hotspot-target" aria-label="Destination scene" required></select></label>
      </div>
      <button type="button" id="hotspot-place" class="btn btn-ghost">Place on preview</button>
      <details><summary>Exact position (optional)</summary><div class="scene-create">
        <label>From left (%)<input id="hotspot-x" type="number" min="0" max="100" step="any" value="50" required></label>
        <label>From top (%)<input id="hotspot-y" type="number" min="0" max="100" step="any" value="50" required></label>
      </div></details>
      <div class="btn-row">
        <button type="submit" id="hotspot-save" class="btn btn-primary">Save hotspot</button>
        <button type="button" id="hotspot-cancel" class="btn btn-ghost">Cancel hotspot edit</button>
      </div>
    </form></details>
    <div class="btn-row">
      <button type="button" id="hotspot-undo" class="btn btn-ghost" disabled>Undo hotspot change</button>
      <button type="button" id="hotspot-reload" class="btn btn-ghost">Reload hotspots</button>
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
      label: kind === 'view' ? `${row.scene ? (data.choice_labels?.[row.scene.id] || row.scene.name) : 'This scene'}: ${row.name}` : row.name,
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
    if (!kinds.options.length) for (const [value, label] of HOTSPOT_KINDS) kinds.append(new Option(label, value));
    kinds.value = kind;
    const select = node('hotspot-target'), rows = destinations(kind);
    select.setAttribute('aria-label', 'Destination ' + {scene: 'scene', view: 'viewpoint', article: 'Codex page', attachment: 'file'}[kind]);
    select.replaceChildren(new Option(rows.length ? 'Choose a destination' : 'Nothing of this kind yet'
      + (kind === 'article' || kind === 'attachment' ? ' — link this scene to a world first' : ''), ''));
    for (const row of rows) select.append(new Option(row.label, row.key));
    if (selected && !rows.some(row => row.key === selected)) select.append(new Option('Unavailable: '+original, selected));
    select.value = selected;
  }
  function cancel() {
    editing = null; dirty = false; armed = false; stepping = false; draftDocument = currentDocument();
    node('hotspot-form').reset(); targetChoices('', '', 'scene'); controls(); draw();
  }
  function flush() {
    if (busy || dirty || armed || stepping) {message('Save or cancel the hotspot edit before leaving this map.'); return false;}
    return true;
  }
  function edit(pin) {
    if (busy || !flush()) return;
    editing = pin.id; draftDocument = pin.document;
    node('hotspot-label').value = pin.label; node('hotspot-x').value = pin.x; node('hotspot-y').value = pin.y;
    targetChoices(pinKey(pin), pinName(pin), pinKind(pin));
    node('hotspot-editor').open = true;
    message(pin.source_target ? 'Original destination: '+pin.source_target.name+'. Choose a scene to reconnect.' : 'Change the label, destination or position, then save.');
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
        if (!fresh?.available) throw Error('This destination is unavailable or changed. Reload hotspots to review it.');
        const destination = fresh.destination;
        if (destination?.kind === 'attachment') {
          // A kept file is downloaded, never shown inside the app.
          const link = document.createElement('a');
          link.href = `/api/worlds/${encodeURIComponent(destination.world_id)}/file/${destination.path.split('/').map(encodeURIComponent).join('/')}`;
          link.download = destination.name; document.body.append(link); link.click(); link.remove();
          message(`Downloading ${destination.name}.`);
          return;
        }
        if (destination?.kind === 'article') {
          // A Codex page opens where pages are read, in the world.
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
      }, {control, working: control?.classList.contains('hotspot-pin') ? '' : 'Opening…'});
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
      const label = document.createElement('span'); label.textContent = `${index+1}. ${pin.label} → ${pinName(pin)}${pin.available ? '' : ' (unavailable; reconnect or restore)'}`; row.append(label);
      const actions = document.createElement('div'); actions.className = 'btn-row'; row.append(actions);
      button(actions, 'Go to '+pin.label, event => navigate(pin, event.currentTarget), !pin.available);
      button(actions, 'Edit '+pin.label, () => edit(pin));
      button(actions, 'Remove '+pin.label, event => {if(flush()) persist(data.pins.filter(row => row.id !== pin.id), 'Hotspot removed. Undo can restore it.', false, event.currentTarget);});
      node('hotspot-list').append(row);
      const marker = button(overlay, String(index+1), event => navigate(pin, event.currentTarget), !pin.available || armed || stepping);
      marker.className = 'hotspot-pin'; marker.style.left = pin.x+'%'; marker.style.top = pin.y+'%';
      marker.setAttribute('aria-label', 'Open hotspot '+pin.label); marker.title = label.textContent;
      // Keep the entire keyboard/touch target inside the image at its edges.
      marker.style.transform = `translate(${-pin.x}%, ${-pin.y}%)`;
    });
    if (!pins.length) node('hotspot-list').textContent = 'No hotspots on this saved map yet.';
    if (armed || dirty) {
      const draft = document.createElement('span'); draft.className = 'hotspot-draft'; draft.textContent = '+';
      draft.style.left = Math.max(0,Math.min(100,Number(node('hotspot-x').value)))+'%';
      draft.style.top = Math.max(0,Math.min(100,Number(node('hotspot-y').value)))+'%'; overlay.append(draft);
    }
  }
  async function load() {
    const version = ++epoch, identifier = sceneId();
    ready = false; previous = null; data = {revision:0, pins:[], choices:[], destinations:{}};
    cancel(); message('Opening map hotspots…'); controls();
    try {
      const latest = await json(`/api/scenes/${identifier}/hotspots`);
      if (version !== epoch) return;
      data = latest; ready = true; cancel(); message('Choose a numbered pin or a Go to button to open its scene.');
    } catch(error) {if(version === epoch) message(error.message+'. Reload hotspots to retry.');}
    finally {if(version === epoch) {controls(); draw();}}
  }
  async function persist(pins, success, undo = false, control = null) {
    if (busy || !ready) return;
    busy = true; controls(); draw();
    const before = cleanPins(data.pins);
    try {
      data = await trackWork(() => json(`/api/scenes/${sceneId()}/hotspots`, {revision: data.revision, pins: cleanPins(pins), undo}),
        {control, working: 'Saving…'});
      previous = before; cancel(); message(success);
    } catch(error) {message(error.message);}
    finally {busy = false; controls(); draw();}
  }
  node('hotspot-kind').addEventListener('change', () => targetChoices('', '', node('hotspot-kind').value));
  node('hotspot-form').addEventListener('input', () => {
    if (!dirty && !editing) draftDocument = currentDocument();
    dirty = true; controls(); draw();
  });
  node('hotspot-form').addEventListener('submit', event => {
    event.preventDefault();
    const old = data.pins.find(pin => pin.id === editing);
    const kind = node('hotspot-kind').value || 'scene', key = node('hotspot-target').value;
    const chosen = destinations(kind).find(row => row.key === key)
      || (old && pinKind(old) === kind && pinKey(old) === key ? {target: old.target, destination: old.destination} : null);
    if (!chosen || (kind === 'scene' && !chosen.target)) {message('Choose an available destination.'); return;}
    const pin = {id: editing || crypto.randomUUID(), document: draftDocument || currentDocument(), label: node('hotspot-label').value.trim(),
      x: Number(node('hotspot-x').value), y: Number(node('hotspot-y').value), target: chosen.target || null, source_target: null,
      ...(chosen.destination ? {destination: chosen.destination} : {})};
    persist([...data.pins.filter(row => row.id !== editing), pin], 'Hotspot saved with this map.', false, node('hotspot-save'));
  });
  node('hotspot-place').addEventListener('click', () => {
    if (image.classList.contains('hidden') || !image.complete || !image.naturalWidth) {message('Choose Preview composition first, then Place on preview.'); return;}
    if (!editing && !dirty) draftDocument = currentDocument();
    armed = true; message('Click a spot on the preview, then Save hotspot. Exact position also works with a keyboard.'); draw();
    image.scrollIntoView({block:'center'});
  });
  node('hotspot-interior').addEventListener('click', () => {
    if (stepping) {stepping = false; controls(); draw(); message('Stepping inside cancelled.'); return;}
    if (image.classList.contains('hidden') || !image.complete || !image.naturalWidth) {message('Choose Preview composition first, then Step inside a building.'); return;}
    if (!flush()) return;
    stepping = true; controls(); draw();
    message('Click a building on the preview. Its inside becomes a new scene, with a pin here that opens it.');
    image.scrollIntoView({block:'center'});
  });
  async function stepInside(x, y) {
    stepping = false; busy = true; controls(); draw();
    const version = epoch;
    message('Making a scene of that building’s inside…');
    try {
      const floors = node('hotspot-interior-storeys').value;
      const made = await trackWork(() => json(`/api/scenes/${sceneId()}/interior`,
        {x, y, document: currentDocument(), storeys: floors === 'auto' ? 'auto' : Number(floors)}),
        {control: node('hotspot-interior'), working: 'Making…',
          notice: {title: 'Still making the interior scene', detail: 'The building’s walls and doors are read from the saved map, its rooms furnished and a new scene written. It is still working.'}});
      if (version !== epoch) return;
      busy = false; await load();
      const floorsMade = made.building?.storeys > 1 ? ` on ${made.building.storeys} floors` : '';
      message(`Made ${made.scene.name}${floorsMade}. Its pin is on the building: choose it to go inside.`);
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
    armed = false; dirty = true; controls(); draw(); message('Position chosen. Save hotspot to keep it.');
  }, true);
  node('hotspot-cancel').addEventListener('click', () => {cancel(); message('Hotspot edit cancelled.');});
  node('hotspot-reload').addEventListener('click', () => {if(flush()) load();});
  node('hotspot-undo').addEventListener('click', () => {if(previous && flush()) persist(previous, 'Previous hotspot state restored.', true, node('hotspot-undo'));});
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
