'use strict';
/* Fog of war for running a scene at the table (world/scene_fog.py). The game
   master reveals the saved map as the party explores -- what a point can see,
   or an area -- and the players watch it in their own window. */
window.AtlasSceneFog = {create({json, sceneId, changed = () => {}}) {
  const node = id => document.getElementById(id);
  // A control that starts a wait says so until it ends (interaction-state.js).
  const trackWork = (task, options) => window.AtlasHelpers.trackWork(task, options);
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => window.AtlasInterfaceLanguage?.t?.(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const paint = window.AtlasFogPaint;
  const image = node('render-preview-img');
  const panel = document.createElement('section');
  panel.id = 'scene-fog'; panel.setAttribute('aria-label', t('Fog of war'));
  panel.innerHTML = `
    <h3 data-i18n="Fog of war">Fog of war</h3>
    <label class="check-row" data-i18n="Show the fog on this preview"><input type="checkbox" id="fog-show"> Show the fog on this preview</label>
    <div class="btn-row">
      <button type="button" id="fog-sight" class="btn btn-ghost" aria-pressed="false" data-i18n="Reveal what a point sees">Reveal what a point sees</button>
      <button type="button" id="fog-reveal" class="btn btn-ghost" aria-pressed="false" data-i18n="Reveal an area">Reveal an area</button>
      <button type="button" id="fog-cover" class="btn btn-ghost" aria-pressed="false" data-i18n="Cover an area">Cover an area</button>
    </div>
    <details><summary data-i18n="Exact point (optional)">Exact point (optional)</summary><div class="scene-create">
      <label data-i18n="From left (%)">From left (%)<input id="fog-x" type="number" min="0" max="100" step="0.001" value="50"></label>
      <label data-i18n="From top (%)">From top (%)<input id="fog-y" type="number" min="0" max="100" step="0.001" value="50"></label>
    </div><button type="button" id="fog-sight-exact" class="btn btn-ghost" data-i18n="Reveal what this point sees">Reveal what this point sees</button></details>
    <div class="btn-row">
      <button type="button" id="fog-undo" class="btn btn-ghost" disabled data-i18n="Undo fog change">Undo fog change</button>
      <button type="button" id="fog-reveal-all" class="btn btn-ghost" data-i18n="Reveal everything">Reveal everything</button>
      <button type="button" id="fog-cover-all" class="btn btn-ghost" data-i18n="Cover everything">Cover everything</button>
    </div>
    <div class="btn-row">
      <button type="button" id="fog-players" class="btn btn-secondary" data-i18n="Open the players' view">Open the players' view</button>
      <button type="button" id="fog-download" class="btn btn-ghost" data-i18n="Download the players' picture">Download the players' picture</button>
    </div>
    <details><summary data-i18n="How the fog works">How the fog works</summary><p data-i18n="Shapes 1.5 m or taller and closed doors block sight; save the map after moving them. Fog is not in scene backups or PNG exports.">Shapes 1.5 m or taller and closed doors block sight; save the map after moving them. Fog is not in scene backups or PNG exports.</p></details>
    <p id="fog-status" role="status"></p>`;
  (node('scene-hotspots') || image).after(panel);
  const stage = image.parentElement;
  const overlay = document.createElement('canvas');
  overlay.className = 'fog-overlay'; overlay.setAttribute('aria-hidden', 'true'); overlay.hidden = true;
  stage.append(overlay);
  let data = null, busy = false, tool = null, drag = null, epoch = 0;
  const history = [];
  const currentDocument = () => node('map-document-select')?.value || 'composition';
  const message = text => {node('fog-status').textContent = text;};
  const showing = () => node('fog-show').checked && data && !image.classList.contains('hidden') && image.naturalWidth;
  const tools = {sight: 'fog-sight', reveal: 'fog-reveal', cover: 'fog-cover'};
  function controls() {
    for (const id of ['fog-sight', 'fog-reveal', 'fog-cover', 'fog-sight-exact', 'fog-reveal-all', 'fog-cover-all', 'fog-players', 'fog-download'])
      node(id).disabled = busy || !data;
    node('fog-undo').disabled = busy || !data || !history.length;
    for (const [name, id] of Object.entries(tools)) node(id).setAttribute('aria-pressed', String(tool === name));
    stage.classList.toggle('fog-armed', Boolean(tool));
  }
  function draw() {
    // The isometric picture shows the same fog (scene-iso-view.js).
    changed();
    overlay.hidden = !showing();
    if (overlay.hidden) return;
    const width = image.clientWidth, height = image.clientHeight;
    overlay.style.left = image.offsetLeft + 'px'; overlay.style.top = image.offsetTop + 'px';
    overlay.style.width = width + 'px'; overlay.style.height = height + 'px';
    overlay.width = Math.max(1, Math.round(width)); overlay.height = Math.max(1, Math.round(height));
    const context = overlay.getContext('2d');
    paint.paint(context, overlay.width, overlay.height, data.steps);
    const last = [...data.steps].reverse().find(step => step.from);
    if (last) {
      context.fillStyle = '#ffd58a'; context.beginPath();
      context.arc(last.from[0] / 100 * overlay.width, last.from[1] / 100 * overlay.height, 5, 0, Math.PI * 2); context.fill();
    }
    if (drag?.to) {
      const [[left, top], , [right, bottom]] = paint.rectangle(drag.from, drag.to);
      context.setLineDash([6, 4]); context.lineWidth = 2;
      context.strokeStyle = tool === 'cover' ? '#e58f6b' : '#ffd58a';
      context.strokeRect(left / 100 * overlay.width, top / 100 * overlay.height,
                         (right - left) / 100 * overlay.width, (bottom - top) / 100 * overlay.height);
    }
  }
  function summary() {
    if (!data) return '';
    const probe = document.createElement('canvas'); probe.width = 200; probe.height = 200;
    const context = probe.getContext('2d');
    paint.paint(context, 200, 200, data.steps);
    const share = Math.round(paint.revealed(context, 200, 200) * 100);
    return data.steps.length === 1
      ? t('Floor {floor} of this saved map: {share}% revealed in 1 step.', {floor: data.floor, share})
      : t('Floor {floor} of this saved map: {share}% revealed in {count} steps.', {floor: data.floor, share, count: data.steps.length});
  }
  async function load() {
    const version = ++epoch; data = null; history.length = 0; tool = null; controls(); draw();
    message(t('Reading the fog for this map…'));
    try {
      const latest = await json(`/api/scenes/${sceneId()}/fog?document=${encodeURIComponent(currentDocument())}`);
      if (version !== epoch) return;
      data = latest; message(summary());
    } catch (error) {if (version === epoch) message(t('{error}. Reload the scene to try again.', {error: error.message}));}
    finally {if (version === epoch) {controls(); draw();}}
  }
  // ``control`` is the button that asked, or the armed tool for a click on
  // the map; sight is worked out on the server, so it shows the wait.
  globalThis.CartoVoxClose?.watch('fog', () => busy && 'Fog in Scene Studio',
    () => globalThis.CartoVoxClose.idle(() => busy));

  async function change(command, success, remember = true, control = null) {
    if (busy || !data) return false;
    busy = true; controls();
    const before = data.steps;
    try {
      data = await trackWork(() => json(`/api/scenes/${sceneId()}/fog`, {revision: data.revision, document: currentDocument(), ...command}),
        {control, working: !remember ? t('Undoing…')
          : command.action === 'cover' || (command.action === 'replace' && !command.steps.length) ? t('Covering…') : t('Revealing…')});
      if (remember) {history.push(before); if (history.length > (globalThis.AtlasUndoDepth?.steps?.(30) ?? 30)) history.shift();}
      node('fog-show').checked = true;
      message(`${success} ${summary()}`);
      return true;
    } catch (error) {message(error.message); return false;}
    finally {busy = false; controls(); draw();}
  }
  function arm(name) {
    if (image.classList.contains('hidden') || !image.naturalWidth) {message(t('Open the scene map first, then choose a fog tool.')); return;}
    tool = tool === name ? null : name; drag = null;
    if (tool) node('fog-show').checked = true;
    message(tool === 'sight' ? t('Click where the party stands: everything it can see is revealed.')
      : tool === 'reveal' ? t('Drag across the map to reveal an area.')
      : tool === 'cover' ? t('Drag across the map to cover an area again.') : summary());
    controls(); draw();
  }
  const sheetPoint = event => {
    const rect = image.getBoundingClientRect();
    return {x: Math.max(0, Math.min(100, 100 * (event.clientX - rect.left) / rect.width)),
            y: Math.max(0, Math.min(100, 100 * (event.clientY - rect.top) / rect.height))};
  };
  stage.addEventListener('pointerdown', event => {
    if (!tool || busy) return;
    event.preventDefault(); event.stopImmediatePropagation();
    if (tool === 'sight') return;
    drag = {from: sheetPoint(event), to: null};
    stage.setPointerCapture?.(event.pointerId);
  }, true);
  stage.addEventListener('pointermove', event => {
    if (!tool || !drag) return;
    drag.to = sheetPoint(event); draw();
  }, true);
  stage.addEventListener('pointerup', event => {
    if (!tool || !drag) return;
    event.preventDefault(); event.stopImmediatePropagation();
    const area = {...drag, to: sheetPoint(event)}; drag = null;
    const points = paint.rectangle(area.from, area.to);
    change({action: tool, points}, tool === 'reveal' ? t('Area revealed.') : t('Area covered.'), true, node(tools[tool]));
  }, true);
  stage.addEventListener('click', event => {
    if (!tool) return;
    event.preventDefault(); event.stopImmediatePropagation();
    if (tool !== 'sight' || busy) return;
    const point = sheetPoint(event);
    change({action: 'sight', x: Math.round(point.x * 1000) / 1000, y: Math.round(point.y * 1000) / 1000}, t('Revealed what that point sees.'), true, node('fog-sight'));
  }, true);
  for (const [name, id] of Object.entries(tools)) node(id).addEventListener('click', () => arm(name));
  node('fog-sight-exact').addEventListener('click', () => {
    const x = Number(node('fog-x').value), y = Number(node('fog-y').value);
    if (![x, y].every(v => Number.isFinite(v) && v >= 0 && v <= 100)) {message(t('Give a point from 0 to 100% across and down.')); return;}
    change({action: 'sight', x, y}, t('Revealed what that point sees.'), true, node('fog-sight-exact'));
  });
  node('fog-undo').addEventListener('click', () => {
    if (!history.length || !data) return;
    change({action: 'replace', steps: history[history.length - 1]}, t('Fog change undone.'), false, node('fog-undo'))
      .then(done => {if (done) {history.pop(); controls();}});
  });
  node('fog-reveal-all').addEventListener('click', () => change({action: 'replace', steps: [{op: 'reveal', points: [[0, 0], [100, 0], [100, 100], [0, 100]]}]}, t('Everything revealed.'), true, node('fog-reveal-all')));
  node('fog-cover-all').addEventListener('click', () => change({action: 'replace', steps: []}, t('Everything covered.'), true, node('fog-cover-all')));
  node('fog-show').addEventListener('change', draw);
  node('fog-players').addEventListener('click', async () => {
    const address = `/scene-player.html?scene=${encodeURIComponent(sceneId())}&document=${encodeURIComponent(currentDocument())}`;
    // The desktop bridge is given to the app window only; Scenes runs in a
    // frame inside it (embedded-page.js).
    let bridge = window.pywebview?.api;
    try { bridge = bridge || (window.parent !== window ? window.parent.pywebview?.api : null); } catch (_error) { /* no bridge */ }
    if (bridge?.open_players_view) {
      const result = await bridge.open_players_view(sceneId(), currentDocument());
      message(result?.ok ? t("The players' view is open in its own window. Move it to the players' screen.") : (result?.error || t("The players' view did not open.")));
    } else if (window.open(address, 'cartovox-players-' + sceneId())) message(t("The players' view is open in its own window. Move it to the players' screen."));
    else message(t("Allow this page to open windows to show the players' view."));
  });
  node('fog-download').addEventListener('click', async () => {
    if (!data || image.classList.contains('hidden') || !image.naturalWidth) {message(t('Open the scene map first.')); return;}
    // The picture is painted at the map's full size, which holds the page;
    // a frame goes by first so the button can show it is working.
    const blob = await trackWork(async () => {
      await new Promise(resolve => requestAnimationFrame(() => setTimeout(resolve, 0)));
      const picture = document.createElement('canvas');
      picture.width = image.naturalWidth; picture.height = image.naturalHeight;
      const context = picture.getContext('2d');
      context.drawImage(image, 0, 0);
      const fog = document.createElement('canvas'); fog.width = picture.width; fog.height = picture.height;
      paint.paint(fog.getContext('2d'), fog.width, fog.height, data.steps);
      context.drawImage(fog, 0, 0);
      return new Promise(resolve => picture.toBlob(resolve, 'image/png'));
    }, {control: node('fog-download'), working: t('Preparing…'), notice: false});
    const link = document.createElement('a');
    link.href = URL.createObjectURL(blob); link.download = `${t('players-view')}.png`;
    document.body.append(link); link.click(); link.remove();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
    message(t('Downloaded the preview with the fog as the players see it.'));
  });
  new MutationObserver(draw).observe(image, {attributes: true, attributeFilter: ['src', 'class']});
  image.addEventListener('load', draw);
  window.addEventListener('resize', draw);
  node('map-document-select')?.addEventListener('change', load);
  return {load, flush: () => true,
    /* The fog as shown, for another view of the map: null while it is off. */
    shown: () => (node('fog-show').checked && data ? {steps: data.steps, floor: data.floor, revision: data.revision} : null)};
}};
