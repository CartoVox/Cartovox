/* The isometric view in Scene Studio: a live picture of the plan, and a PNG.

   Editing stays in the plan, which is what authors already know how to use.
   This panel reads the open document, redraws when the plan changes, and
   exports the same picture at print sizes. Clicking a piece in the picture
   selects it in the plan, for its properties; dragging it moves it there,
   through the plan's own move (one undo step), since a step across a level
   floor in the picture maps back to exactly one step on the plan. With the
   fog of war shown, the picture is what the players see. The
   choices here -- which corner, which finishes, the lamps and captions --
   are how the picture is drawn, not facts about the scene, so they are kept
   beside the map (world/scene_views.py), never in it: an author who turned
   the tavern to its best corner finds it there next time. */
(function (root) {
  'use strict';
  // A figure from toFixed in the reader's decimal mark (web/formatting.js).
  const decimalText = figure => globalThis.AtlasFormatting?.localDecimal?.(figure) ?? figure;
  // A figure as the reader's language writes it (web/formatting.js): an
  // English interface keeps the device's own, as toLocaleString() wrote it.
  const deviceNumber = (value, options) => (globalThis.AtlasFormatting?.localeString
    ?? ((number, given) => number.toLocaleString(undefined, given)))(value, options, null);
  const iso = root.AtlasSceneIso, kit = root.AtlasSceneIsoKit;
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => root.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  // The corner a picture is seen from, as a reader's word.
  const cornerWord = corner => ({'south-east': t('south-east'), 'north-east': t('north-east'),
    'north-west': t('north-west'), 'south-west': t('south-west')})[corner] || corner;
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

  function mount({document: doc, domain, title, track, views = null, documentId = () => 'composition', fog = () => null}) {
    const node = id => doc.getElementById(id);
    const viewport = node('render-object-viewport');
    if (!iso || !kit || !viewport) return null;
    const make = (tag, props = {}, children = []) => {
      const el = doc.createElement(tag);
      for (const [key, value] of Object.entries(props)) {
        if (key === 'class') el.className = value;
        else if (key === 'text') el.textContent = t(value);
        else if (['title', 'aria-label'].includes(key)) el.setAttribute(key, t(value));
        else if (key in el && typeof value !== 'string') el[key] = value;
        else el.setAttribute(key, value);
      }
      for (const child of children) el.append(child);
      return el;
    };
    const select = (id, label, entries, value) => {
      const control = make('select', {id});
      for (const [v, text] of entries) control.append(new Option(t(text), v, false, v === value));
      return make('label', {}, [t(label) + ' ', control]);
    };
    const check = (id, label, on) => make('label', {class: 'scene-iso-check'}, [make('input', {id, type: 'checkbox', checked: on}), ' ' + t(label)]);

    // Plan, both, or the picture alone.
    const modes = [['plan', 'Plan'], ['both', 'Plan and isometric'], ['iso', 'Isometric']];
    const switcher = make('div', {class: 'scene-view-switch', role: 'radiogroup', 'aria-label': t('Scene view')});
    for (const [value, label] of modes) {
      switcher.append(make('label', {}, [make('input', {type: 'radio', name: 'scene-view', id: 'scene-view-' + value,
        value, checked: value === 'plan'}), ' ' + t(label)]));
    }
    const canvas = make('canvas', {id: 'scene-iso-canvas', role: 'img', 'aria-label': t('Isometric view of the scene')});
    canvas.tabIndex = 0;
    const status = make('p', {id: 'scene-iso-status', role: 'status', 'aria-live': 'polite'});
    const exportStatus = make('p', {id: 'scene-iso-export-status', role: 'status', 'aria-live': 'polite'});
    const corner = make('span', {id: 'scene-iso-corner', class: 'scene-iso-corner'});
    const turnLeft = make('button', {id: 'scene-iso-turn-left', type: 'button', class: 'btn btn-ghost', text: 'Turn left',
      title: 'See the scene from the next corner to the left'});
    const turnRight = make('button', {id: 'scene-iso-turn-right', type: 'button', class: 'btn btn-ghost', text: 'Turn right',
      title: 'See the scene from the next corner to the right'});
    const exportButton = make('button', {id: 'scene-iso-export', type: 'button', class: 'btn btn-secondary', text: 'Export isometric PNG'});
    const panel = make('section', {id: 'scene-iso', class: 'scene-iso', hidden: true, 'aria-label': t('Isometric view')}, [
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
        select('scene-iso-size', 'Export size', EXPORT_SIZES.map(([v, label]) => [String(v), label]), '4096'),
        select('scene-iso-background', 'Background', [['paper', 'Paper'], ['transparent', 'Transparent']], 'paper'),
        exportButton]),
      exportStatus,
      make('p', {class: 'scene-task-help', text: 'Drag a piece to move it; everything else is edited in the plan, and this '
        + 'picture follows it. A shape with a height '
        + 'stands up: an outline or a line becomes a wall, a filled shape a solid block. Doors open in the wall they sit on. '
        + 'The scene sun lights every face. Named shapes become the kit piece: bed, table, bench, stool, chair, chest, crate, '
        + 'barrel, bookcase, hearth, altar, pillar, statue, well, stairs, tent, tower, house, tree, bush and rock. '
        + 'Stairs climb toward the top of their drawing. Each floor stands on the one below. The scene’s lighting '
        + 'darkens the picture round its lamps, and its captions are lettered on it. Click a piece to select it in the '
        + 'plan. With the fog of war shown on the preview, this picture is the players’ view: only the floor the fog '
        + 'belongs to, and nothing the fog still covers. The corner and these choices are kept with this map.'})]);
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
    let turn = 'auto', mode = 'plan', catalog = null, delay = 0, frame = 0, lastSignature = '', lastModel = null, busy = false;
    let lastPixels = null, selected = new Set(), saving = 0, press = null, dragged = false;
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
    /* The fog as the table has it (scene-fog.js), when it is shown and is
       kept for the floor this picture draws. */
    function fogFor(settings) {
      const value = fog();
      if (!value) return {steps: null, note: ''};
      const floor = Number(settings.appearance.scene?.level || 0);
      if (Number(value.floor) !== floor) {
        return {steps: null, note: ' ' + t('The fog is kept for floor {kept} of the saved map; this picture shows floor {floor}, so it is drawn without it.', {kept: value.floor, floor})};
      }
      return {steps: value.steps, note: ''};
    }
    function signature(settings) {
      const a = settings.appearance, shown = fog();
      return JSON.stringify([a.objects, a.object_layers, a.object_groups, a.scene, a.scene_sun, a.lighting, a.page_labels,
        (a.assets || []).map(x => x.id), options(), [...selected], shown ? [shown.revision, shown.floor] : null]);
    }
    // A count in a whole message, the one and the many each its own.
    const counted = (count, one, many) => (count === 1 ? t(one) : t(many, {count}));
    function describe(model, result) {
      const s = model.stats;
      const parts = [t('{objects} standing as {pieces}', {objects: counted(s.objects, '1 object', '{count} objects'),
        pieces: counted(model.units.length, '1 piece', '{count} pieces')})];
      if (s.walls) parts.push(counted(s.walls, '1 wall', '{count} walls'));
      if (s.doors) parts.push(counted(s.doors, '1 door', '{count} doors'));
      if (s.props) parts.push(counted(s.props, '1 kit piece', '{count} kit pieces'));
      const floors = model.drawn.length > 1 ? ' ' + t('Floors {floors} are stacked; the floor shown in the plan is on top.', {floors: model.drawn.join(', ')}) : '';
      const cycles = result.cycles ? ' ' + counted(result.cycles, '1 overlap was too tangled to order exactly.', '{count} overlaps were too tangled to order exactly.') : '';
      const hidden = !model.fog ? '' : ' ' + (model.fog.hidden
        ? counted(model.fog.hidden, 'As the players see it: the fog covers the rest, and 1 piece under it is left out.',
          'As the players see it: the fog covers the rest, and {count} pieces under it are left out.')
        : t('As the players see it: the fog covers the rest.'));
      return t('Drawn in {ms} ms: {parts}. Seen from the {corner}.', {ms: Math.round(result.ms), parts: parts.join(', '), corner: cornerWord(model.corner)})
        + floors + cycles + hidden;
    }
    async function draw(force = false) {
      if (mode === 'plan' || busy) return;
      const settings = current();
      if (!settings) { status.textContent = t('Open a scene to see it in isometric.'); return; }
      const sig = signature(settings);
      if (!force && sig === lastSignature) return;
      lastSignature = sig;
      busy = true;
      try {
        catalog ||= await domain().load();
        const started = root.performance.now();
        const fogged = fogFor(settings);
        const model = iso.model(settings, catalog, {...options(), fog: fogged.steps});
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
        corner.textContent = t('Seen from the {corner}', {corner: cornerWord(model.corner)});
        canvas.setAttribute('aria-label', t('Isometric view of {name}, seen from the {corner}, {objects}.', {name: title() || t('the scene'),
          corner: cornerWord(model.corner), objects: counted(model.stats.objects, '1 object', '{count} objects')}));
        canvas.dataset.pieces = String(model.units.length);
        canvas.dataset.corner = model.corner;
        canvas.dataset.drawnMs = String(Math.round(result.ms));
        canvas.dataset.fog = model.fog ? 'shown' : '';
        canvas.dataset.lamps = model.lighting ? 'shown' : '';
        canvas.dataset.captions = model.captions.length ? 'shown' : '';
        canvas.dataset.draws = String(Number(canvas.dataset.draws || 0) + 1);
        status.textContent = describe(model, result) + fogged.note;
      } catch (error) {
        status.textContent = t('The isometric view could not be drawn: {error}', {error: error.message});
      } finally {
        busy = false;
      }
    }
    /* Edits arrive in bursts (a drag is dozens of changes); draw once the
       burst settles, and at most every animation frame. */
    function schedule(force = false) {
      if (mode === 'plan') return;
      if (force) lastSignature = '';
      if (frame) return;
      const queue = () => {
        delay = 0;
        frame = root.requestAnimationFrame(() => { frame = 0; draw(); });
      };
      if (force) {
        root.clearTimeout(delay);
        queue();
      } else if (!delay) delay = root.setTimeout(queue, 120);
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
      pendingView = {map: documentId(), settings: settings()};
      saving = root.setTimeout(saveView, 400);
    }
    let pendingView = null;
    const stopWatching = root.CartoVoxClose?.watch('scene-look', () =>
      pendingView && 'View settings in Scene Studio', saveView);
    async function saveView() {
      root.clearTimeout(saving);
      const view = pendingView;
      if (!view) return;
      if (view.task) return view.task;
      view.task = views.save(view.map, view.settings);
      try {
        if (await view.task !== false && view === pendingView) pendingView = null;
      } finally { view.task = null; }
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
      viewport.closest('.scene-canvas-column')?.classList.toggle('plan-hidden', viewport.hidden);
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
      const now = turn === 'auto' ? (lastModel?.turn ?? 0) : Number(turn);
      turn = ((now + step) % 4 + 4) % 4;
      schedule(true);
      persist();
    };
    const pixelAt = event => {
      const box = canvas.getBoundingClientRect();
      return [(event.clientX - box.left) * lastPixels.width / box.width, (event.clientY - box.top) * lastPixels.height / box.height];
    };
    // A click on a piece selects it in the plan, where its properties are.
    canvas.addEventListener('click', event => {
      if (!lastModel || !lastPixels) return;
      if (dragged) { dragged = false; return; }
      const [px, py] = pixelAt(event);
      const picked = iso.pick(lastModel, lastPixels, px, py);
      selected = new Set(picked ? [picked] : []);
      canvas.dataset.selected = picked || '';
      const item = picked && (current()?.appearance?.objects || []).find(o => o.id === picked);
      if (picked) domain()?.selectObject?.(picked);
      status.textContent = item ? t('Selected {name} in the plan.', {name: item.name}) : t('Nothing there to select.');
      draw(true);
    });
    /* Dragging a piece moves it on its floor. While the pointer is down the
       picture is the one already drawn, with the piece's outline following
       the pointer; the move is made once, on release. */
    canvas.addEventListener('pointerdown', event => {
      if (event.button !== 0 || !lastModel || !lastPixels || busy) return;
      // Keep document Undo/Redo with the drawing after a pointer edit, even
      // when the last focused control was a checkbox in the inspector.
      canvas.focus({preventScroll: true});
      const [px, py] = pixelAt(event);
      const picked = iso.pick(lastModel, lastPixels, px, py);
      const id = picked && lastModel.units.some(u => u.object === picked) ? picked : null;
      if (!id) return;
      press = {id, px, py, dx: 0, dy: 0, moving: false, model: lastModel, pixels: lastPixels, still: null};
      canvas.setPointerCapture?.(event.pointerId);
    });
    canvas.addEventListener('pointermove', event => {
      if (!press) return;
      const [px, py] = pixelAt(event);
      press.dx = px - press.px; press.dy = py - press.py;
      const box = canvas.getBoundingClientRect(), css = Math.hypot(press.dx, press.dy) * box.width / press.pixels.width;
      if (!press.moving && css < 4) return;
      if (!press.moving) {
        press.moving = true;
        press.still = canvas.getContext('2d').getImageData(0, 0, canvas.width, canvas.height);
        canvas.classList.add('is-dragging');
      }
      const ctx = canvas.getContext('2d');
      ctx.putImageData(press.still, 0, 0);
      ctx.save();
      ctx.strokeStyle = '#2879cd'; ctx.lineWidth = 2; ctx.setLineDash([6, 4]);
      for (const ring of iso.outline(press.model, press.pixels, press.id)) {
        ctx.beginPath();
        ring.forEach(([x, y], i) => (i ? ctx.lineTo(x + press.dx, y + press.dy) : ctx.moveTo(x + press.dx, y + press.dy)));
        ctx.closePath(); ctx.stroke();
      }
      ctx.restore();
    });
    const release = event => {
      const done = press;
      press = null;
      canvas.classList.remove('is-dragging');
      if (!done?.moving) return;
      // The click that follows this release is the drag's, not a pick; if
      // none comes (released off the picture), the next click is a pick.
      dragged = event.type === 'pointerup';
      root.setTimeout(() => { dragged = false; }, 0);
      if (event.type !== 'pointerup') { draw(true); return; }
      const move = iso.dragDelta(done.model, done.pixels, done.dx, done.dy);
      const item = (current()?.appearance?.objects || []).find(o => o.id === done.id);
      const moved = domain()?.moveObject?.(done.id, move.x, move.y);
      selected = new Set([done.id]);
      canvas.dataset.selected = done.id;
      draw(true).then(() => {
        status.textContent = moved ? t('Moved {name} in the plan. Undo takes it back.', {name: item?.name || t('the piece')})
          : t('{name} could not be moved: it is locked, or on a locked layer, in the plan.', {name: item?.name || t('That piece')});
      });
    };
    canvas.addEventListener('pointerup', release);
    canvas.addEventListener('pointercancel', release);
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
      if (!settings) { exportStatus.textContent = t('Open a scene to export it.'); return; }
      const edge = Number(node('scene-iso-size').value);
      exportStatus.textContent = '';
      const work = async () => {
        catalog ||= await domain().load();
        const started = root.performance.now();
        const model = iso.model(settings, catalog, {...options(), fog: fogFor(settings).steps});
        const {width, height} = iso.size(model, edge);
        const sheet = doc.createElement('canvas');
        sheet.width = width; sheet.height = height;
        const background = node('scene-iso-background').value === 'paper' ? paper(model) : null;
        iso.render(sheet.getContext('2d'), model, {width, height, background, images: imagesFor(settings.appearance)});
        const blob = await new Promise((resolve, reject) => sheet.toBlob(value => (value ? resolve(value)
          : reject(Error(t('This browser could not encode a picture this large. Choose a smaller size.')))), 'image/png'));
        return {blob, width, height, ms: root.performance.now() - started, corner: model.corner, fogged: Boolean(model.fog)};
      };
      try {
        const result = await (track ? track(work, {control: exportButton, working: t('Exporting…'),
          notice: {title: t('Still drawing the isometric picture'), detail: t('Every wall, door and piece is drawn at the chosen size. The picture is still being made.')}}) : work());
        const stem = (title() || '').replace(/[\\/:*?"<>|]+/g, ' ').trim() || t('scene');
        const name = `${t('{title} isometric {width}px', {title: stem, width: result.width})}.png`;
        const url = root.URL.createObjectURL(result.blob), link = doc.createElement('a');
        link.href = url; link.download = name; doc.body.append(link); link.click(); link.remove();
        root.setTimeout(() => root.URL.revokeObjectURL(url), 1000);
        exportStatus.dataset.width = String(result.width);
        exportStatus.dataset.height = String(result.height);
        exportStatus.textContent = t('Exported {width} × {height} px, seen from the {corner}, in {seconds} s.', {width: deviceNumber(result.width),
          height: deviceNumber(result.height), corner: cornerWord(result.corner), seconds: decimalText((result.ms / 1000).toFixed(1))})
          + (result.fogged ? ' ' + t('The fog is on it, as the players see it.') : '');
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
      /* The fog changed or was shown or hidden (scene-fog.js). */
      fogChanged() { schedule(); },
      dispose() { stopWatching?.(); observer.disconnect(); unsubscribe?.(); root.clearInterval(poll); root.clearTimeout(saving); root.clearTimeout(delay); root.cancelAnimationFrame(frame); },
    };
  }

  root.AtlasSceneIsoView = {mount, EXPORT_SIZES};
}(typeof globalThis !== 'undefined' ? globalThis : this));
