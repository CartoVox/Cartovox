/* CartoVox Stamp sketcher: draw a map symbol on a small grid and keep it in
   one of your symbol packs (world/stamp_sketches.py, /api/stamp-sketches).

   "a lightweight in-app vector/ink stamp pad where cartographers can draw
   or tweak a custom mountain peak, pagoda, standing stone, monolith, or
   airship icon, set its baseline anchor + tint/ink rules, preview it live
   on their map, and save it directly into a Symbol Pack" (UI-UX follow-up
   5.2).

   A sketch is paths of points on the grid, each open or closed, filled and
   lined in the ink or the fill colour; a left-right mirror; an anchor, the
   point that stands on the map; and whether its colours follow the map
   look or stay its own. The grid answers the pointer (Draw, Move points,
   Anchor) and the keyboard: arrows move a cursor, Enter acts at it, Escape
   finishes a path. The picture beside it is the server's own drawing of
   the stamp standing on a window of the map in the world's look, tinted as
   the map tints it. Saved, the stamp is a picture in a symbol pack, used
   wherever pack pictures are: the World map's symbols and Render Studio.

   Opened by any [data-stamp-sketcher-open] control. Loads with the World
   workspace. */
(function attachAtlasStampSketcher(root, factory) {
  'use strict';
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasStampSketcher = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function stampSketcherModule() {
  'use strict';

  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const escape = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#039;'}[c]));
  const SVG = 'http://www.w3.org/2000/svg';
  const KINDS = Object.freeze([['mountains', 'Mountains'], ['hills', 'Hills'], ['volcanoes', 'Volcanoes'],
    ['trees', 'Trees'], ['towns', 'Towns'], ['symbols', 'Symbols']]);
  const PAINTS = Object.freeze([['none', 'None'], ['ink', 'Ink'], ['fill', 'Fill colour']]);
  //: world/stamp_sketches.py LOOK_INK and LOOK_FILL: a look stamp is drawn grey.
  const LOOK = Object.freeze({ ink: '#262626', fill: '#d9d9d9' });
  const HISTORY = 60;

  function blank(grid = 32) {
    return { grid, paths: [], anchor: [grid / 2, grid], mirror: 'none', tint: 'look', kind: 'symbols',
      ink: '#2b241c', fill: '#efe6d2', name: '', group: '' };
  }

  /* The sketch's paths with their mirror images, as the server draws them. */
  function allPaths(sketch) {
    const paths = sketch.paths.slice();
    if (sketch.mirror === 'vertical') {
      for (const path of sketch.paths) paths.push({ ...path, points: path.points.map(([x, y]) => [sketch.grid - x, y]) });
    }
    return paths;
  }

  /* A sketch as the server keeps it: paths of fewer than two points left
     out, a fill only on a closed shape of three points or more. */
  function finished(sketch) {
    const paths = sketch.paths.filter(path => path.points.length >= 2).map(path => ({
      ...path, fill: path.closed && path.points.length >= 3 ? path.fill : 'none',
    })).filter(path => path.fill !== 'none' || path.stroke !== 'none');
    return { ...sketch, paths };
  }

  function snap(value, grid) {
    return Math.max(0, Math.min(grid, Math.round(value * 2) / 2));
  }

  function create({ doc, win }) {
    const state = () => win.AtlasEditorBridge?.state || globalThis.AtlasHelpers?.appState?.() || {};
    const fetcher = (...args) => (win.AtlasEditorBridge?.fetch || win.fetch.bind(win))(...args);
    const session = { sketch: blank(), current: -1, tool: 'draw', cursor: [16, 16], history: [], dragging: null,
      editing: null, catalog: null, status: '', previewTimer: 0, busy: false };
    let host = null;
    let returnFocus = null;

    function remember() {
      session.history.push(JSON.stringify(session.sketch));
      if (session.history.length > (globalThis.AtlasUndoDepth?.steps?.(HISTORY) ?? HISTORY)) session.history.shift();
    }

    function say(text) {
      session.status = text || '';
      const line = host?.querySelector('#stamp-sketcher-status');
      if (line) line.textContent = session.status;
    }

    function build() {
      if (host?.isConnected) return host;
      host = doc.createElement('dialog');
      host.id = 'stamp-sketcher';
      host.className = 'stamp-sketcher';
      host.setAttribute('aria-labelledby', 'stamp-sketcher-title');
      const options = rows => rows.map(([value, label]) => `<option value="${escape(value)}">${escape(t(label))}</option>`).join('');
      host.innerHTML = `<div class="modal-head"><div><span class="eyebrow">${escape(t('Your symbol packs'))}</span>
          <h2 id="stamp-sketcher-title">${escape(t('Stamp sketcher'))}</h2></div>
          <button type="button" class="close-modal" data-panel-close aria-label="${escape(t('Close Stamp sketcher'))}">&times;</button></div>
        <div class="modal-body stamp-sketcher-body">
          <div class="stamp-sketcher-pad">
            <div class="stamp-sketcher-tools" role="toolbar" aria-label="${escape(t('Sketch tools'))}">
              <button type="button" class="btn btn-ghost btn-sm" data-sketch-tool="draw" aria-pressed="true">${escape(t('Draw'))}</button>
              <button type="button" class="btn btn-ghost btn-sm" data-sketch-tool="move" aria-pressed="false">${escape(t('Move points'))}</button>
              <button type="button" class="btn btn-ghost btn-sm" data-sketch-tool="anchor" aria-pressed="false">${escape(t('Anchor'))}</button>
              <button type="button" class="btn btn-ghost btn-sm" data-sketch-action="close-shape">${escape(t('Close shape'))}</button>
              <button type="button" class="btn btn-ghost btn-sm" data-sketch-action="finish">${escape(t('New path'))}</button>
              <button type="button" class="btn btn-ghost btn-sm" data-sketch-action="undo">${escape(t('Undo'))}</button>
              <button type="button" class="btn btn-ghost btn-sm" data-sketch-action="clear">${escape(t('Clear'))}</button>
            </div>
            <svg id="stamp-sketcher-grid" class="stamp-sketcher-grid" tabindex="0" role="application"
                 aria-label="${escape(t('Sketch grid: arrow keys move the cursor, Enter places a point, Escape starts a new path'))}"
                 aria-describedby="stamp-sketcher-cursor"></svg>
            <p id="stamp-sketcher-cursor" class="side-note" aria-live="polite"></p>
          </div>
          <div class="stamp-sketcher-side">
            <label class="stamp-sketcher-field"><span>${escape(t('Start from'))}</span>
              <select id="stamp-sketcher-start"></select></label>
            <fieldset class="stamp-sketcher-group"><legend>${escape(t('This path'))}</legend>
              <label><span>${escape(t('Fill'))}</span><select id="stamp-sketcher-path-fill">${options(PAINTS)}</select></label>
              <label><span>${escape(t('Line'))}</span><select id="stamp-sketcher-path-stroke">${options(PAINTS)}</select></label>
              <label><span>${escape(t('Line width'))}</span><input type="range" id="stamp-sketcher-path-width" min="0.25" max="6" step="0.25" value="1"></label>
            </fieldset>
            <fieldset class="stamp-sketcher-group"><legend>${escape(t('Stamp'))}</legend>
              <label><span>${escape(t('Name'))}</span><input type="text" id="stamp-sketcher-name" maxlength="60"></label>
              <label><span>${escape(t('Stands in for'))}</span><select id="stamp-sketcher-kind">${options(KINDS)}</select></label>
              <label><span>${escape(t('Grid'))}</span><select id="stamp-sketcher-grid-size">
                <option value="16">16</option><option value="24">24</option><option value="32">32</option><option value="48">48</option></select></label>
              <label class="is-check"><input type="checkbox" id="stamp-sketcher-mirror"> <span>${escape(t('Mirror left and right'))}</span></label>
              <label class="is-check"><input type="radio" name="stamp-sketcher-tint" value="look" checked> <span>${escape(t('Colours follow the map look'))}</span></label>
              <label class="is-check"><input type="radio" name="stamp-sketcher-tint" value="fixed"> <span>${escape(t('Keep these colours'))}</span></label>
              <label><span>${escape(t('Ink'))}</span><input type="color" id="stamp-sketcher-ink" value="#2b241c"></label>
              <label><span>${escape(t('Fill colour'))}</span><input type="color" id="stamp-sketcher-fill" value="#efe6d2"></label>
            </fieldset>
            <figure class="stamp-sketcher-preview">
              <img id="stamp-sketcher-preview" alt="${escape(t('The stamp on the map, at three sizes on its baseline'))}" hidden>
              <figcaption id="stamp-sketcher-preview-note" class="side-note">${escape(t('Draw a path to see the stamp on the map.'))}</figcaption>
            </figure>
          </div>
        </div>
        <div class="modal-foot">
          <label class="stamp-sketcher-field"><span>${escape(t('Keep in'))}</span><select id="stamp-sketcher-pack"></select></label>
          <label class="is-check"><input type="checkbox" id="stamp-sketcher-use"> <span>${escape(t('Draw this world’s map symbols with this pack'))}</span></label>
          <button type="button" class="btn btn-primary btn-sm" data-sketch-action="save" id="stamp-sketcher-save">${escape(t('Save stamp'))}</button>
          <button type="button" class="btn btn-ghost btn-sm" data-sketch-action="save-new" id="stamp-sketcher-save-new" hidden>${escape(t('Save as a new stamp'))}</button>
          <p id="stamp-sketcher-status" role="status"></p>
        </div>`;
      (doc.getElementById('app') || doc.body).append(host);
      host.querySelector('[data-panel-close]').addEventListener('click', () => close());
      host.addEventListener('cancel', event => { event.preventDefault(); close(); });
      host.addEventListener('click', onClick);
      host.addEventListener('change', onChange);
      host.addEventListener('input', onInput);
      const grid = host.querySelector('#stamp-sketcher-grid');
      grid.addEventListener('pointerdown', onPointerDown);
      grid.addEventListener('pointermove', onPointerMove);
      grid.addEventListener('pointerup', onPointerUp);
      grid.addEventListener('dblclick', () => finishPath());
      grid.addEventListener('keydown', onKey);
      return host;
    }

    /* Grid coordinates of a pointer event. */
    function at(event) {
      const svg = host.querySelector('#stamp-sketcher-grid');
      const box = svg.getBoundingClientRect();
      const grid = session.sketch.grid;
      return [snap((event.clientX - box.left) / box.width * grid, grid), snap((event.clientY - box.top) / box.height * grid, grid)];
    }

    function nearestPoint([x, y]) {
      let best = null;
      session.sketch.paths.forEach((path, p) => path.points.forEach(([px, py], i) => {
        const distance = Math.hypot(px - x, py - y);
        if (distance <= 1.5 && (!best || distance < best.distance)) best = { path: p, index: i, distance };
      }));
      return best;
    }

    function currentPath() {
      return session.sketch.paths[session.current] || null;
    }

    function addPoint(point) {
      remember();
      let path = currentPath();
      if (!path || path.closed) {
        const fill = host.querySelector('#stamp-sketcher-path-fill').value;
        const stroke = host.querySelector('#stamp-sketcher-path-stroke').value;
        path = { points: [], closed: false, fill: fill === 'none' && stroke === 'none' ? 'none' : fill,
          stroke: fill === 'none' && stroke === 'none' ? 'ink' : stroke,
          width: Number(host.querySelector('#stamp-sketcher-path-width').value) || 1 };
        session.sketch.paths.push(path);
        session.current = session.sketch.paths.length - 1;
      }
      path.points.push(point);
      changed();
    }

    function finishPath() {
      session.current = -1;
      changed(false);
    }

    function act(point) {
      if (session.tool === 'draw') addPoint(point);
      else if (session.tool === 'anchor') { remember(); session.sketch.anchor = point; changed(); }
      else if (session.tool === 'move') {
        if (session.dragging) { session.dragging = null; changed(); return; }
        const found = nearestPoint(point);
        if (found) { remember(); session.dragging = found; session.current = found.path; drawGrid(); }
      }
    }

    function onPointerDown(event) {
      if (event.button !== 0) return;
      const point = at(event);
      session.cursor = point;
      if (session.tool === 'move') {
        const found = nearestPoint(point);
        if (!found) return;
        remember();
        session.dragging = found;
        session.current = found.path;
        event.currentTarget.setPointerCapture?.(event.pointerId);
        drawGrid();
        return;
      }
      act(point);
    }

    function onPointerMove(event) {
      if (!session.dragging) return;
      const point = at(event);
      session.sketch.paths[session.dragging.path].points[session.dragging.index] = point;
      drawGrid();
    }

    function onPointerUp() {
      if (!session.dragging) return;
      session.dragging = null;
      changed();
    }

    function onKey(event) {
      const grid = session.sketch.grid;
      const step = event.shiftKey ? 0.5 : 1;
      const moves = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] };
      if (event.key in moves) {
        event.preventDefault();
        const [dx, dy] = moves[event.key];
        session.cursor = [snap(session.cursor[0] + dx, grid), snap(session.cursor[1] + dy, grid)];
        if (session.dragging) session.sketch.paths[session.dragging.path].points[session.dragging.index] = session.cursor.slice();
        drawGrid();
      } else if (event.key === 'Enter' || event.key === ' ') {
        event.preventDefault();
        act(session.cursor.slice());
      } else if (event.key === 'Escape') {
        // With a path or a drag in hand, Escape puts it down; with nothing
        // in hand it closes the sketcher, as Escape does every dialog. It
        // never did: focus opens on the grid, so the dialog could only be
        // left with the mouse.
        if (session.current < 0 && !session.dragging) return;
        event.preventDefault();
        event.stopPropagation();
        session.dragging = null;
        finishPath();
      }
    }

    function drawGrid() {
      const svg = host.querySelector('#stamp-sketcher-grid');
      const sketch = session.sketch;
      const grid = sketch.grid;
      svg.setAttribute('viewBox', `0 0 ${grid} ${grid}`);
      svg.replaceChildren();
      const element = (name, attributes) => {
        const node = doc.createElementNS(SVG, name);
        for (const [key, value] of Object.entries(attributes)) node.setAttribute(key, String(value));
        svg.append(node);
        return node;
      };
      for (let line = 0; line <= grid; line += 1) {
        const major = line % 4 === 0;
        element('line', { x1: line, y1: 0, x2: line, y2: grid, class: major ? 'is-major' : 'is-minor' });
        element('line', { x1: 0, y1: line, x2: grid, y2: line, class: major ? 'is-major' : 'is-minor' });
      }
      if (sketch.mirror === 'vertical') element('line', { x1: grid / 2, y1: 0, x2: grid / 2, y2: grid, class: 'is-mirror' });
      const inks = sketch.tint === 'look' ? LOOK : { ink: sketch.ink, fill: sketch.fill };
      const paths = allPaths(sketch);
      for (const path of paths) {
        if (path.points.length < 2) continue;
        const d = path.points.map(([x, y], i) => `${i ? 'L' : 'M'}${x} ${y}`).join(' ') + (path.closed ? ' Z' : '');
        element('path', { d, class: 'stamp-path', fill: path.closed && path.fill !== 'none' ? inks[path.fill] : 'none',
          stroke: path.stroke === 'none' ? 'none' : inks[path.stroke], 'stroke-width': path.width / 4,
          'stroke-linecap': 'round', 'stroke-linejoin': 'round' });
      }
      sketch.paths.forEach((path, p) => path.points.forEach(([x, y]) => {
        element('circle', { cx: x, cy: y, r: grid / 80, class: p === session.current ? 'stamp-point is-current' : 'stamp-point' });
      }));
      const [ax, ay] = sketch.anchor;
      element('path', { d: `M${ax - 1} ${ay} H${ax + 1} M${ax} ${ay - 1} V${ay + 1}`, class: 'stamp-anchor' });
      const [cx, cy] = session.cursor;
      element('rect', { x: cx - 0.4, y: cy - 0.4, width: 0.8, height: 0.8, class: 'stamp-cursor' });
      const note = host.querySelector('#stamp-sketcher-cursor');
      if (note) note.textContent = t('Cursor at {x}, {y}. {count} paths.', { x: cx, y: cy, count: sketch.paths.length });
    }

    function syncFields() {
      const sketch = session.sketch;
      const path = currentPath() || sketch.paths[sketch.paths.length - 1];
      host.querySelector('#stamp-sketcher-name').value = sketch.name;
      host.querySelector('#stamp-sketcher-kind').value = sketch.kind;
      host.querySelector('#stamp-sketcher-grid-size').value = String(sketch.grid);
      host.querySelector('#stamp-sketcher-mirror').checked = sketch.mirror === 'vertical';
      for (const radio of host.querySelectorAll('[name="stamp-sketcher-tint"]')) radio.checked = radio.value === sketch.tint;
      host.querySelector('#stamp-sketcher-ink').value = sketch.ink;
      host.querySelector('#stamp-sketcher-fill').value = sketch.fill;
      if (path) {
        host.querySelector('#stamp-sketcher-path-fill').value = path.fill;
        host.querySelector('#stamp-sketcher-path-stroke').value = path.stroke;
        host.querySelector('#stamp-sketcher-path-width').value = String(path.width);
      }
      for (const button of host.querySelectorAll('[data-sketch-tool]')) {
        button.setAttribute('aria-pressed', String(button.dataset.sketchTool === session.tool));
      }
      host.querySelector('#stamp-sketcher-save-new').hidden = !session.editing;
      host.querySelector('#stamp-sketcher-save').textContent = session.editing ? t('Save changes') : t('Save stamp');
    }

    function changed(preview = true) {
      drawGrid();
      syncFields();
      if (preview) schedulePreview();
    }

    function schedulePreview() {
      win.clearTimeout(session.previewTimer);
      session.previewTimer = win.setTimeout(drawPreview, 350);
    }

    async function drawPreview() {
      const sketch = finished(session.sketch);
      const image = host?.querySelector('#stamp-sketcher-preview');
      const note = host?.querySelector('#stamp-sketcher-preview-note');
      if (!image || !note) return;
      if (!sketch.paths.length) {
        image.hidden = true;
        note.textContent = t('Draw a path to see the stamp on the map.');
        return;
      }
      try {
        const response = await fetcher('/api/stamp-sketches/preview', { method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ sketch, map_style: state().mapPresentation?.map_style || 'natural' }) });
        const answer = await response.json().catch(() => ({}));
        if (!response.ok || !String(answer.preview || '').startsWith('data:image/png;base64,')) {
          throw new Error(answer.error || t('The preview could not be drawn.'));
        }
        image.src = answer.preview;
        image.hidden = false;
        note.textContent = t('On this world’s map look, standing on its anchor (the red line).');
      } catch (error) {
        image.hidden = true;
        note.textContent = error.message;
      }
    }

    function fillStart() {
      const select = host.querySelector('#stamp-sketcher-start');
      const catalog = session.catalog || {};
      const templates = (catalog.templates || []).map(row =>
        `<option value="template:${escape(row.id)}">${escape(t(row.name))}</option>`).join('');
      const mine = (catalog.sketches || []).map(row =>
        `<option value="sketch:${escape(row.pack)}:${escape(row.id)}" data-i18n-ignore>${escape(row.name)} · ${escape(row.pack_name)}</option>`).join('');
      select.innerHTML = `<option value="">${escape(t('A blank grid'))}</option>`
        + (templates ? `<optgroup label="${escape(t('Shapes to edit'))}">${templates}</optgroup>` : '')
        + (mine ? `<optgroup label="${escape(t('Your stamps'))}">${mine}</optgroup>` : '');
      const packs = host.querySelector('#stamp-sketcher-pack');
      const worldName = state().activeWorldData?.name || '';
      packs.innerHTML = `<option value="">${escape(t('A new pack: {name}', { name: newPackName(worldName) }))}</option>`
        + (catalog.packs || []).map(pack => `<option value="${escape(pack.id)}" data-i18n-ignore>${escape(pack.name)}</option>`).join('');
      if (session.editing) packs.value = session.editing.pack;
    }

    function newPackName(worldName) {
      return worldName ? t('{world} sketches', { world: worldName }) : t('My sketches');
    }

    async function load() {
      const response = await fetcher('/api/stamp-sketches');
      const body = await response.json();
      if (!response.ok) throw new Error(body.error || t('Your stamps could not be read.'));
      session.catalog = body;
      return body;
    }

    function start(value) {
      remember();
      session.editing = null;
      if (value.startsWith('template:')) {
        const found = session.catalog?.templates?.find(row => row.id === value.slice(9));
        if (found) session.sketch = { ...blank(found.grid), ...JSON.parse(JSON.stringify(found)), name: t(found.name) };
      } else if (value.startsWith('sketch:')) {
        const [, pack, id] = value.split(':');
        const found = session.catalog?.sketches?.find(row => row.pack === pack && row.id === id);
        if (found) {
          session.sketch = { ...blank(found.sketch.grid), ...JSON.parse(JSON.stringify(found.sketch)) };
          session.editing = { pack, symbol: id };
        }
      } else {
        session.sketch = blank(session.sketch.grid);
      }
      delete session.sketch.id;
      session.current = -1;
      session.cursor = [session.sketch.grid / 2, session.sketch.grid / 2];
      fillStart();
      host.querySelector('#stamp-sketcher-start').value = value;
      changed();
    }

    /* The World map's symbols drawn with a pack (map-symbols.js listens). */
    function useOnMap(pack) {
      const select = doc.getElementById('map-symbols-drawing');
      if (!select) return;
      const value = `pack:${pack.id}`;
      if (![...select.options].some(option => option.value === value)) {
        const option = doc.createElement('option');
        option.value = value;
        option.textContent = pack.name;
        option.dataset.i18nIgnore = '';
        select.append(option);
      }
      select.value = value;
      select.dispatchEvent(new win.Event('change', { bubbles: true }));
    }

    async function save(asNew) {
      const sketch = finished(session.sketch);
      if (!sketch.paths.length) { say(t('Draw a path first.')); return; }
      if (!sketch.name) sketch.name = t('Sketch');
      const pack = host.querySelector('#stamp-sketcher-pack').value;
      const body = { action: 'save', sketch, pack: pack || null,
        pack_name: newPackName(state().activeWorldData?.name || ''),
        symbol: !asNew && session.editing && session.editing.pack === pack ? session.editing.symbol : null };
      session.busy = true;
      try {
        const response = await fetcher('/api/stamp-sketches', { method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(body) });
        const answer = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(answer.error || t('The stamp could not be saved.'));
        session.editing = { pack: answer.pack.id, symbol: answer.symbol };
        await load();
        fillStart();
        host.querySelector('#stamp-sketcher-pack').value = answer.pack.id;
        host.querySelector('#stamp-sketcher-start').value = `sketch:${answer.pack.id}:${answer.symbol}`;
        if (host.querySelector('#stamp-sketcher-use').checked) useOnMap(answer.pack);
        doc.dispatchEvent(new win.CustomEvent('cartovox:symbol-packs-changed', { detail: { pack: answer.pack.id } }));
        syncFields();
        say(t('Saved {name} in {pack}. It draws wherever that pack is used: the World map’s symbols and Render Studio.',
          { name: sketch.name, pack: answer.pack.name }));
      } catch (error) {
        say(error.message);
      }
      session.busy = false;
    }

    function onClick(event) {
      const tool = event.target.closest?.('[data-sketch-tool]')?.dataset.sketchTool;
      if (tool) {
        session.tool = tool;
        session.dragging = null;
        syncFields();
        host.querySelector('#stamp-sketcher-grid').focus();
        return;
      }
      const action = event.target.closest?.('[data-sketch-action]')?.dataset.sketchAction;
      if (!action || session.busy) return;
      if (action === 'close-shape') {
        const path = currentPath();
        if (path && path.points.length >= 3) {
          remember();
          path.closed = true;
          if (path.fill === 'none') path.fill = 'fill';
          session.current = -1;
          changed();
        } else say(t('A shape needs three points or more.'));
      } else if (action === 'finish') finishPath();
      else if (action === 'undo') {
        const last = session.history.pop();
        if (last) { session.sketch = JSON.parse(last); session.current = -1; changed(); }
      } else if (action === 'clear') { remember(); session.sketch.paths = []; session.current = -1; changed(); }
      else if (action === 'save') save(false);
      else if (action === 'save-new') save(true);
    }

    function onChange(event) {
      const target = event.target;
      const sketch = session.sketch;
      if (target.id === 'stamp-sketcher-start') { start(target.value); return; }
      if (target.id === 'stamp-sketcher-grid-size') {
        remember();
        const grid = Number(target.value);
        const factor = grid / sketch.grid;
        for (const path of sketch.paths) path.points = path.points.map(([x, y]) => [snap(x * factor, grid), snap(y * factor, grid)]);
        sketch.anchor = [snap(sketch.anchor[0] * factor, grid), snap(sketch.anchor[1] * factor, grid)];
        sketch.grid = grid;
        session.cursor = [grid / 2, grid / 2];
      } else if (target.id === 'stamp-sketcher-mirror') { remember(); sketch.mirror = target.checked ? 'vertical' : 'none'; }
      else if (target.name === 'stamp-sketcher-tint') { remember(); sketch.tint = target.value; }
      else if (target.id === 'stamp-sketcher-kind') sketch.kind = target.value;
      else if (target.id === 'stamp-sketcher-ink') sketch.ink = target.value;
      else if (target.id === 'stamp-sketcher-fill') sketch.fill = target.value;
      else if (target.id === 'stamp-sketcher-path-fill' || target.id === 'stamp-sketcher-path-stroke') {
        const path = currentPath() || sketch.paths[sketch.paths.length - 1];
        if (path) {
          remember();
          path[target.id.endsWith('fill') ? 'fill' : 'stroke'] = target.value;
          if (path.fill === 'none' && path.stroke === 'none') path.stroke = 'ink';
        }
      } else return;
      changed();
    }

    function onInput(event) {
      const target = event.target;
      if (target.id === 'stamp-sketcher-name') { session.sketch.name = target.value.trim(); return; }
      if (target.id === 'stamp-sketcher-path-width') {
        const path = currentPath() || session.sketch.paths[session.sketch.paths.length - 1];
        if (path) { path.width = Number(target.value); changed(); }
      }
    }

    async function open({ trigger = null } = {}) {
      returnFocus = trigger || doc.activeElement;
      build();
      try { await load(); } catch (error) { session.status = error.message; }
      fillStart();
      changed();
      say(session.status);
      if (!host.open) host.showModal?.();
      host.querySelector('#stamp-sketcher-grid').focus();
    }

    function close() {
      host?.close?.();
      returnFocus?.focus?.();
    }

    function init() {
      doc.addEventListener('click', event => {
        const opener = event.target?.closest?.('[data-stamp-sketcher-open]');
        if (!opener) return;
        event.preventDefault();
        open({ trigger: opener });
      });
    }

    return Object.freeze({ init, open, close, isOpen: () => Boolean(host?.open) });
  }

  const api = { create, blank, allPaths, finished, snap };
  if (typeof document !== 'undefined' && typeof window !== 'undefined') {
    api.instance = create({ doc: document, win: window });
    api.instance.init();
  }
  return Object.freeze(api);
}));
