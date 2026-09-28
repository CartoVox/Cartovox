/* The isometric view in Scene Studio: a live picture of the plan, and a PNG.

   Editing stays in the plan, which is what authors already know how to use.
   This panel only reads the open document (never writes it), redraws when
   the plan changes, and exports the same picture at print sizes. Clicking a
   piece in the picture selects it in the plan, for its properties. The
   choices here -- which corner, which finishes, the lamps and captions --
   are how the picture is drawn, not facts about the scene, so they are kept
   beside the map (world/scene_views.py), never in it: an author who turned
   the tavern to its best corner finds it there next time. */
(function (root) {
  'use strict';
  const iso = root.AtlasSceneIso, kit = root.AtlasSceneIsoKit;
  /* Print sizes by their longer side: A4 and A3 at 300 dpi between the
     screen sizes, so a sheet printed at either is not resampled. */
  const EXPORT_SIZES = [[2048, '2K · 2,048 px'], [3508, 'A4 at 300 dpi · 3,508 px'], [4096, '4K · 4,096 px'],
    [4961, 'A3 at 300 dpi · 4,961 px'], [8192, '8K · 8,192 px']];
  const PREVIEW_MAX = 2400;

  /* The saved settings' names, against the picture's own options. */
  const SAVED = {view: 'view', cutaway: 'cutaway', walls: 'walls', floors: 'floors', ground: 'ground', frame: 'frame',
    roofs: 'roofs', windows: 'windows', shadows: 'shadows', floors_below: 'floorsBelow', lamps: 'lamps', captions: 'captions'};
  const CONTROLS = {cutaway: 'scene-iso-cutaway', walls: 'scene-iso-walls', floors: 'scene-iso-floors', ground: 'scene-iso-ground',
    frame: 'scene-iso-frame', roofs: 'scene-iso-roofs', windows: 'scene-iso-windows', shadows: 'scene-iso-shadows',
    floorsBelow: 'scene-iso-below', lamps: 'scene-iso-lamps', captions: 'scene-iso-captions'};

  function mount({document: doc, domain, title, track, views = null, documentId = () => 'composition'}) {
    const node = id => doc.getElementById(id);
    const viewport = node('render-object-viewport');
    if (!iso || !kit || !viewport) return null;
    const make = (tag, props = {}, children = []) => {
      const el = doc.createElement(tag);
      for (const [key, value] of Object.entries(props)) {
        if (key === 'class') el.className = value;
        else if (key === 'text') el.textContent = value;
        else if (key in el && typeof value !== 'string') el[key] = value;
        else el.setAttribute(key, value);
      }
      for (const child of children) el.append(child);
      return el;
    };
    const select = (id, label, entries, value) => {
      const control = make('select', {id});
      for (const [v, text] of entries) control.append(new Option(text, v, false, v === value));
      return make('label', {}, [label + ' ', control]);
    };
    const check = (id, label, on) => make('label', {class: 'scene-iso-check'}, [make('input', {id, type: 'checkbox', checked: on}), ' ' + label]);

    // Plan, both, or the picture alone.
    const modes = [['plan', 'Plan'], ['both', 'Plan and isometric'], ['iso', 'Isometric']];
    const switcher = make('div', {class: 'scene-view-switch', role: 'radiogroup', 'aria-label': 'Scene view'});
    for (const [value, label] of modes) {
      switcher.append(make('label', {}, [make('input', {type: 'radio', name: 'scene-view', id: 'scene-view-' + value,
        value, checked: value === 'plan'}), ' ' + label]));
    }
    const canvas = make('canvas', {id: 'scene-iso-canvas', role: 'img', 'aria-label': 'Isometric view of the scene'});
    const status = make('p', {id: 'scene-iso-status', role: 'status', 'aria-live': 'polite'});
    const exportStatus = make('p', {id: 'scene-iso-export-status', role: 'status', 'aria-live': 'polite'});
    const corner = make('span', {id: 'scene-iso-corner', class: 'scene-iso-corner'});
    const turnLeft = make('button', {id: 'scene-iso-turn-left', type: 'button', class: 'btn btn-ghost', text: 'Turn left',
      title: 'See the scene from the next corner to the left'});
    const turnRight = make('button', {id: 'scene-iso-turn-right', type: 'button', class: 'btn btn-ghost', text: 'Turn right',
      title: 'See the scene from the next corner to the right'});
    const exportButton = make('button', {id: 'scene-iso-export', type: 'button', class: 'btn btn-primary', text: 'Export isometric PNG'});
    const panel = make('section', {id: 'scene-iso', class: 'scene-iso', hidden: true, 'aria-label': 'Isometric view'}, [
      make('div', {class: 'scene-iso-bar'}, [turnLeft, turnRight, corner,
        select('scene-iso-frame', 'Show', [['content', 'Drawn area'], ['canvas', 'Whole canvas']], 'content'),
        select('scene-iso-cutaway', 'Walls toward you', [['cut', 'Cut away'], ['full', 'Full height'], ['low', 'All walls low']], 'cut'),
        select('scene-iso-walls', 'Wall finish', Object.entries(kit.WALL_FINISHES), 'stone'),
        select('scene-iso-floors', 'Floors', Object.entries(kit.FLOOR_FINISHES).filter(([k]) => !['grass', 'earth'].includes(k)), 'planks'),
        select('scene-iso-ground', 'Ground', Object.entries(kit.FLOOR_FINISHES).filter(([k]) => !['planks', 'tiles'].includes(k)), 'earth'),
        check('scene-iso-roofs', 'Roofs', true), check('scene-iso-windows', 'Windows', true),
        check('scene-iso-shadows', 'Shadows', true), check('scene-iso-below', 'Floors below', true),
        check('scene-iso-lamps', 'Lamps', true), check('scene-iso-captions', 'Captions', true)]),
      make('div', {class: 'scene-iso-stage'}, [canvas]),
      status,
      make('div', {class: 'scene-iso-export btn-row'}, [
        select('scene-iso-size', 'Export size', EXPORT_SIZES.map(([v, t]) => [String(v), t]), '4096'),
        select('scene-iso-background', 'Background', [['paper', 'Paper'], ['transparent', 'Transparent']], 'paper'),
        exportButton]),
      exportStatus,
      make('p', {class: 'scene-task-help', text: 'Editing stays in the plan; this picture follows it. A shape with a height '
        + 'stands up: an outline or a line becomes a wall, a filled shape a solid block. Doors open in the wall they sit on. '
        + 'The scene sun lights every face. Named shapes become the kit piece: bed, table, bench, stool, chair, chest, crate, '
        + 'barrel, bookcase, hearth, altar, pillar, statue, well, stairs, tent, tower, house, tree, bush and rock. '
        + 'Stairs climb toward the top of their drawing. Each floor stands on the one below. The scene’s lighting '
        + 'darkens the picture round its lamps, and its captions are lettered on it. Click a piece to select it in the '
        + 'plan. The corner and these choices are kept with this map.'})]);
    // The switch shares the action bar under the plan rather than taking a
    // row of its own: the canvas column is one screen high, and every row
    // added to it is taken from the drawing.
    const actions = doc.querySelector('.scene-canvas-actions');
    if (actions) { actions.append(switcher); actions.after(panel); } else { viewport.before(switcher); viewport.after(panel); }

    const options = () => ({view: turn, cutaway: node('scene-iso-cutaway').value, walls: node('scene-iso-walls').value,
      floors: node('scene-iso-floors').value, ground: node('scene-iso-ground').value, roofs: node('scene-iso-roofs').checked,
      windows: node('scene-iso-windows').checked, shadows: node('scene-iso-shadows').checked,
      floorsBelow: node('scene-iso-below').checked, frame: node('scene-iso-frame').value,
      lamps: node('scene-iso-lamps').checked, captions: node('scene-iso-captions').checked});
    let turn = 'auto', mode = 'plan', catalog = null, pending = 0, lastSignature = '', lastModel = null, busy = false;
    let lastPixels = null, selected = new Set(), saving = 0;
    const images = new Map();

    function imagesFor(appearance) {
      for (const asset of appearance.assets || []) {
        if (images.has(asset.id) && images.get(asset.id).src === asset.data) continue;
        const image = new root.Image();
        image.onload = () => schedule(true);
        image.src = asset.data;
        images.set(asset.id, image);
      }
      return images;
    }
    /* The sheet the picture sits on: the scene's own paper, lightened, so the
       ground plate reads as a tile lying on it. */
    const paper = model => kit.mix(model.scene.background, '#ffffff', 0.55);
    function current() {
      const settings = domain()?.payload?.();
      return settings?.appearance ? settings : null;
    }
    function signature(settings) {
      const a = settings.appearance;
      return JSON.stringify([a.objects, a.object_layers, a.object_groups, a.scene, a.scene_sun, a.lighting, a.page_labels,
        (a.assets || []).map(x => x.id), options(), [...selected]]);
    }
    function describe(model, result) {
      const s = model.stats;
      const parts = [`${s.objects} object${s.objects === 1 ? '' : 's'} standing as ${model.units.length} piece${model.units.length === 1 ? '' : 's'}`];
      if (s.walls) parts.push(`${s.walls} wall${s.walls === 1 ? '' : 's'}`);
      if (s.doors) parts.push(`${s.doors} door${s.doors === 1 ? '' : 's'}`);
      if (s.props) parts.push(`${s.props} kit piece${s.props === 1 ? '' : 's'}`);
      const floors = model.drawn.length > 1 ? ` Floors ${model.drawn.join(', ')} are stacked; the floor shown in the plan is on top.` : '';
      const cycles = result.cycles ? ` ${result.cycles} overlap${result.cycles === 1 ? ' was' : 's were'} too tangled to order exactly.` : '';
      return `Drawn in ${Math.round(result.ms)} ms: ${parts.join(', ')}. Seen from the ${model.corner}.${floors}${cycles}`;
    }
    async function draw(force = false) {
      pending = 0;
      if (mode === 'plan' || busy) return;
      const settings = current();
      if (!settings) { status.textContent = 'Open a scene to see it in isometric.'; return; }
      const sig = signature(settings);
      if (!force && sig === lastSignature) return;
      lastSignature = sig;
      busy = true;
      try {
        catalog ||= await domain().load();
        const started = root.performance.now();
        const model = iso.model(settings, catalog, options());
        const stage = canvas.parentElement;
        const cssWidth = Math.max(240, stage.clientWidth || 800);
        const dpr = Math.min(2, root.devicePixelRatio || 1);
        // As wide as the panel; a tall scene is not allowed to push the
        // controls off the screen.
        const shape = iso.size(model, 1000), across = Math.min(PREVIEW_MAX, Math.round(cssWidth * dpr));
        const pixels = {width: across, height: Math.round(Math.min(across * 1.1, across * shape.height / shape.width))};
        canvas.width = pixels.width; canvas.height = pixels.height;
        const result = iso.render(canvas.getContext('2d'), model, {...pixels, background: paper(model),
          images: imagesFor(settings.appearance), selected});
        result.ms = root.performance.now() - started;
        lastModel = model; lastPixels = pixels;
        corner.textContent = `Seen from the ${model.corner}`;
        canvas.setAttribute('aria-label', `Isometric view of ${title() || 'the scene'}, seen from the ${model.corner}, `
          + `${model.stats.objects} objects.`);
        canvas.dataset.pieces = String(model.units.length);
        canvas.dataset.corner = model.corner;
        canvas.dataset.drawnMs = String(Math.round(result.ms));
        canvas.dataset.draws = String(Number(canvas.dataset.draws || 0) + 1);
        status.textContent = describe(model, result);
      } catch (error) {
        status.textContent = 'The isometric view could not be drawn: ' + error.message;
      } finally {
        busy = false;
      }
    }
    /* Edits arrive in bursts (a drag is dozens of changes); draw once the
       burst settles, and at most every animation frame. */
    function schedule(force = false) {
      if (mode === 'plan') return;
      if (force) lastSignature = '';
      if (pending) return;
      pending = root.setTimeout(() => root.requestAnimationFrame(() => draw()), 120);
    }
    /* What this map's picture is set to, in the saved file's names. */
    function settings() {
      const chosen = options(), saved = {mode, view: turn};
      for (const [name, option] of Object.entries(SAVED)) if (option !== 'view') saved[name] = chosen[option];
      return saved;
    }
    /* The author changed the picture: keep it with the map, once the
       changes settle. */
    function persist() {
      if (!views) return;
      root.clearTimeout(saving);
      const map = documentId();
      saving = root.setTimeout(() => views.save(map, settings()), 400);
    }
    /* Put a map's saved picture back, or the defaults for a map never set. */
    function restore(saved) {
      const value = saved || {};
      for (const [name, option] of Object.entries(SAVED)) {
        if (option === 'view') continue;
        const control = node(CONTROLS[option]);
        const chosen = name in value ? value[name] : iso.DEFAULTS[option];
        if (control.type === 'checkbox') control.checked = chosen !== false;
        else control.value = chosen;
      }
      turn = value.view ?? 'auto';
      setMode(value.mode || 'plan');
      schedule(true);
    }
    function setMode(value) {
      mode = value;
      panel.hidden = mode === 'plan';
      viewport.hidden = mode === 'iso';
      // The canvas column is a sticky, screen-high box built for the plan
      // alone; with the picture beside it, it becomes an ordinary column.
      viewport.parentElement?.classList.toggle('has-iso', mode !== 'plan');
      panel.classList.toggle('is-large', mode === 'iso');
      for (const [v] of modes) node('scene-view-' + v).checked = v === mode;
      if (mode !== 'plan') schedule(true);
    }
    switcher.addEventListener('change', event => {
      if (event.target.name === 'scene-view') { setMode(event.target.value); persist(); }
    });
    panel.querySelector('.scene-iso-bar').addEventListener('change', () => { schedule(true); persist(); });
    const rotate = step => {
      const now = lastModel ? lastModel.turn : 0;
      turn = ((now + step) % 4 + 4) % 4;
      schedule(true);
      persist();
    };
    // A click on a piece selects it in the plan, where its properties are.
    canvas.addEventListener('click', event => {
      if (!lastModel || !lastPixels) return;
      const box = canvas.getBoundingClientRect();
      const px = (event.clientX - box.left) * lastPixels.width / box.width;
      const py = (event.clientY - box.top) * lastPixels.height / box.height;
      const picked = iso.pick(lastModel, lastPixels, px, py);
      selected = new Set(picked ? [picked] : []);
      canvas.dataset.selected = picked || '';
      const item = picked && (current()?.appearance?.objects || []).find(o => o.id === picked);
      if (picked) domain()?.selectObject?.(picked);
      status.textContent = item ? `Selected ${item.name} in the plan.` : 'Nothing there to select.';
      draw(true);
    });
    turnLeft.addEventListener('click', () => rotate(1));
    turnRight.addEventListener('click', () => rotate(-1));

    // Follow the plan: every recorded edit, every redraw of the plan canvas
    // (drags included), and a slow check for anything that slips past both.
    const plan = node('render-object-canvas');
    const observer = new root.MutationObserver(() => schedule());
    if (plan) observer.observe(plan, {subtree: true, childList: true, attributes: true});
    const unsubscribe = domain()?.history?.subscribe?.(() => schedule()) || null;
    const poll = root.setInterval(() => { if (mode !== 'plan' && !doc.hidden) draw(); }, 1500);
    root.addEventListener('resize', () => schedule(true));

    async function exportPng() {
      const settings = current();
      if (!settings) { exportStatus.textContent = 'Open a scene to export it.'; return; }
      const edge = Number(node('scene-iso-size').value);
      exportStatus.textContent = '';
      const work = async () => {
        catalog ||= await domain().load();
        const started = root.performance.now();
        const model = iso.model(settings, catalog, options());
        const {width, height} = iso.size(model, edge);
        const sheet = doc.createElement('canvas');
        sheet.width = width; sheet.height = height;
        const background = node('scene-iso-background').value === 'paper' ? paper(model) : null;
        iso.render(sheet.getContext('2d'), model, {width, height, background, images: imagesFor(settings.appearance)});
        const blob = await new Promise((resolve, reject) => sheet.toBlob(value => (value ? resolve(value)
          : reject(Error('This browser could not encode a picture this large. Choose a smaller size.'))), 'image/png'));
        return {blob, width, height, ms: root.performance.now() - started, corner: model.corner};
      };
      try {
        const result = await (track ? track(work, {control: exportButton, working: 'Exporting…',
          notice: {title: 'Still drawing the isometric picture', detail: 'Every wall, door and piece is drawn at the chosen size. The picture is still being made.'}}) : work());
        const name = `${(title() || 'scene').replace(/[\\/:*?"<>|]+/g, ' ').trim() || 'scene'} isometric ${result.width}px.png`;
        const url = root.URL.createObjectURL(result.blob), link = doc.createElement('a');
        link.href = url; link.download = name; doc.body.append(link); link.click(); link.remove();
        root.setTimeout(() => root.URL.revokeObjectURL(url), 1000);
        exportStatus.dataset.width = String(result.width);
        exportStatus.dataset.height = String(result.height);
        exportStatus.textContent = `Exported ${result.width.toLocaleString()} × ${result.height.toLocaleString()} px, seen from the `
          + `${result.corner}, in ${(result.ms / 1000).toFixed(1)} s.`;
      } catch (error) {
        exportStatus.textContent = error.message;
      }
    }
    exportButton.addEventListener('click', exportPng);

    return {
      refresh() { lastSignature = ''; turn = 'auto'; selected = new Set(); if (mode !== 'plan') schedule(true); },
      setMode,
      restore,
      /* Where the picture is looking, for a saved viewpoint. */
      state: () => ({mode, view: turn}),
      /* Look the way a viewpoint says, without changing what is saved. */
      look({mode: value, view}) { turn = view ?? 'auto'; setMode(value); schedule(true); },
      dispose() { observer.disconnect(); unsubscribe?.(); root.clearInterval(poll); root.clearTimeout(saving); },
    };
  }

  root.AtlasSceneIsoView = {mount, EXPORT_SIZES};
}(typeof globalThis !== 'undefined' ? globalThis : this));
