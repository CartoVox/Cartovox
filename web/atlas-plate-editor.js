/*
 * Atlas plate editor: the rest of a plate after the lettering.
 *
 * The plate is drawn by the server (world/atlas.py); this reads what one
 * plate drew and what the author changed (GET …/atlas-plate-edits?plate=,
 * world/atlas_plate_edits.py) and lays a layer and a panel over it:
 *
 *  - Stamps: every mountain, forest, settlement and landmark stamp the plate
 *    drew is a box on the picture; a selected stamp can be dragged, nudged
 *    with the arrow keys, resized with + and −, hidden with Delete, or
 *    swapped for another stamp; new stamps are picked from the catalogue,
 *    optionally linked to a place, and put on the plate by a click or at its
 *    middle.
 *  - Frame: the frame's centre, extent and turn, dragged on the picture or
 *    typed, and the plate's title and subtitle.
 *  - Layers: realm washes, borders, roads, rivers, the grid, magic areas and
 *    the author's own regions, each on or off.
 *  - Plates: the atlas's plates in their order, moved up or down, copied or
 *    deleted, and new plates framed on a rectangle drawn on the World map or
 *    on a place.
 *
 * Every edit is saved at once (PATCH …/atlas-plate-edits) and reaches the
 * plate, its exports and the bound atlas when the plate is redrawn, which
 * the panel offers ("Redraw this plate").
 *
 * It owns no part of the plate viewer: it finds the picture by id and
 * watches which plate it shows, as the label editor does. Its layer is laid
 * out in shares of the picture, so it follows any zoom.
 */
(function attachAtlasPlateEditor(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasPlateEditor = api;
  if (root?.document && root.AtlasEditorBridge && typeof module === 'undefined') {
    api.mount(root.document, root.AtlasEditorBridge);
  }
}(typeof globalThis !== 'undefined' ? globalThis : this, function atlasPlateEditorModule() {
  'use strict';
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\|[a-z][a-z0-9-]*$/, '')
      .replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  const STAMP_LABELS = {
    mountain: 'Mountain', snowy_mountain: 'Snowy mountain', hill: 'Hill', volcano: 'Volcano',
    conifer: 'Conifers', broad: 'Broadleaf trees', palm: 'Palms', marsh: 'Marsh',
    city: 'City|stamp', capital: 'Capital|stamp', town: 'Town|stamp', port: 'Port', fort: 'Fort',
    ruin: 'Ruin', dune: 'Dunes', ice_floe: 'Ice floes', mushroom: 'Giant mushrooms',
    deadtree: 'Dead trees', crystal: 'Crystals', ice_spire: 'Ice spire', lava: 'Lava field',
    floating: 'Floating isle', whirl: 'Whirlpool',
  };
  const GROUP_LABELS = {
    mountain: 'Mountains', forest: 'Forests', settlement: 'Settlements', landmark: 'Landmarks',
  };
  const LAYER_LABELS = {
    realms: 'Realm washes', borders: 'Borders', roads: 'Roads', rivers: 'Rivers',
    grid: 'Grid', magic: 'Magic areas', own_regions: 'Your regions',
  };
  const PLACE_LABELS = {
    continent: 'Continent|place', realm: 'Realm|place', own: 'Your region',
    natural: 'Natural region', city: 'City|place',
  };
  const MODES = [['stamps', 'Stamps'], ['frame', 'Frame'], ['layers', 'Layers'], ['plates', 'Plates']];
  /* A plate's own look (world/config.py palette choices); '' draws it in
     the atlas's. */
  const PLATE_LOOKS = [['', 'The atlas look'], ['atlas', 'CartoVox'], ['parchment', 'Parchment'],
    ['woodcut', 'Woodcut print'], ['watercolour', 'Watercolour wash'], ['portolan', 'Medieval portolan'],
    ['admiralty', 'Admiralty chart'], ['admiralty_navy', 'Admiralty chart, cyan on navy'], ['night', 'Night atlas']];
  const PLATE_URL = /^\/api\/worlds\/([^/]+)\/file\/plates\/([^?]+)/;

  function plateOf(src) {
    let path = String(src || '');
    try { path = new URL(path, 'http://plate.invalid').pathname; } catch (error) { /* a bare path */ }
    const match = PLATE_URL.exec(path);
    if (!match) return null;
    const file = decodeURIComponent(match[2]);
    const stem = file.replace(/\.[a-z0-9]+$/i, '').replace(/-unlabelled$/, '');
    return { worldId: decodeURIComponent(match[1]), stem };
  }

  /* A turned plate's pixel back to the picture it was cut from
     (world/atlas_plate_edits.py TurnedSheet.to_drawn). */
  function turnedToDrawn(frame, x, y) {
    const theta = (Number(frame.rotation) || 0) * Math.PI / 180;
    const cos = Math.cos(theta);
    const sin = Math.sin(theta);
    const tx = x + frame.crop_left - frame.drawn_width / 2;
    const ty = y + frame.crop_top - frame.drawn_height / 2;
    return [tx * cos - ty * sin + frame.drawn_width / 2, tx * sin + ty * cos + frame.drawn_height / 2];
  }

  function drawnToTurned(frame, x, y) {
    const theta = (Number(frame.rotation) || 0) * Math.PI / 180;
    const cos = Math.cos(theta);
    const sin = Math.sin(theta);
    const dx = x - frame.drawn_width / 2;
    const dy = y - frame.drawn_height / 2;
    return [dx * cos + dy * sin + frame.drawn_width / 2 - frame.crop_left,
      -dx * sin + dy * cos + frame.drawn_height / 2 - frame.crop_top];
  }

  /* Where a point of the plate lies on the ground, and back. A world sheet
     on a curved projection has no such mapping here (null). */
  function groundAt(frame, x, y) {
    if (!frame) return null;
    let px = x;
    let py = y;
    let width = Number(frame.width) || 1;
    let height = Number(frame.height) || 1;
    if (frame.projection === 'turned') {
      [px, py] = turnedToDrawn(frame, x, y);
      width = frame.drawn_width;
      height = frame.drawn_height;
    } else if (frame.projection && frame.projection !== 'equirectangular') {
      return null;
    }
    const lat = frame.north - (py / height) * (frame.north - frame.south);
    let lon = frame.west + (px / width) * (frame.east - frame.west);
    lon = ((lon + 180) % 360 + 360) % 360 - 180;
    return [Number(lat.toFixed(4)), Number(lon.toFixed(4))];
  }

  function pixelAt(frame, lat, lon) {
    if (!frame) return null;
    const turned = frame.projection === 'turned';
    if (!turned && frame.projection && frame.projection !== 'equirectangular') return null;
    const width = turned ? frame.drawn_width : frame.width;
    const height = turned ? frame.drawn_height : frame.height;
    let east = lon;
    while (east < frame.west) east += 360;
    const x = (east - frame.west) / (frame.east - frame.west) * width;
    const y = (frame.north - lat) / (frame.north - frame.south) * height;
    return turned ? drawnToTurned(frame, x, y) : [x, y];
  }

  function create(doc, bridge = {}) {
    const request = (...args) => (bridge.fetch || globalThis.fetch)(...args);
    const view = {
      plate: null, data: null, editing: false, mode: 'stamps', selected: null,
      group: 'all', addKind: 'mountain', addLink: '', placing: false,
      saving: Promise.resolve(), dirty: false, drag: null,
      // Moves made since the plate was drawn: shown where they will go.
      moved: {}, frameDraft: null,
      newTitle: '', newSource: 'realm', newPlace: '',
    };
    let layer = null;
    let panel = null;
    let toggle = null;
    let loadVersion = 0;

    function el(tag, className, text) {
      const node = doc.createElement(tag);
      if (className) node.className = className;
      if (text !== undefined) node.textContent = text;
      return node;
    }

    function button(label, onClick, className = 'btn btn-ghost btn-sm') {
      const node = el('button', className, label);
      node.type = 'button';
      node.addEventListener('click', onClick);
      return node;
    }

    function image() { return doc.getElementById('atlas-plate-img'); }
    function frame() { return view.data?.frame || null; }
    function edits() { return view.data?.edits || { plates: {}, added_plates: [], removed: [], order: [] }; }
    function plateRow() { return edits().plates?.[view.plate?.stem] || {}; }
    function stampEdit(key) { return plateRow().stamps?.[key] || {}; }
    function share(value, whole) { return `${(value / (whole || 1)) * 100}%`; }
    function isWorld() { return view.data?.record?.kind === 'world'; }

    function notify(text, failed = false) {
      const status = panel?.querySelector('.atlas-plate-status');
      if (status) status.textContent = text;
      if (failed) bridge.notify?.('failed', text);
    }

    async function save(change, { reload = false } = {}) {
      if (!view.plate) return null;
      const worldId = view.plate.worldId;
      let answer = null;
      view.saving = view.saving.then(async () => {
        const response = await request(`/api/worlds/${encodeURIComponent(worldId)}/atlas-plate-edits`, {
          method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(change),
        });
        const result = await response.json();
        if (!response.ok) throw new Error(result.error || t('Could not save the plate edit'));
        answer = result;
        if (view.plate?.worldId === worldId && view.data) view.data.edits = result.edits;
        view.dirty = true;
        notify(t('Your edits are saved. Redraw this plate to put them on it, its exports and the bound atlas.'));
      }).catch(error => notify(t('Could not save the plate edit: {error}', { error: error.message }), true));
      await view.saving;
      if (reload) {
        await bridge.reloadAtlasPlates?.();
        await load(image()?.getAttribute('src'), { keepMode: true });
      } else {
        render();
      }
      return answer;
    }

    /* ---------------------------------------------------------- stamps -- */

    function stampRows() {
      const rows = view.data?.stamps || [];
      return view.group === 'all' ? rows : rows.filter(row => row[2] === view.group);
    }

    function stampAt(row) {
      const moved = view.moved[row[0]];
      if (moved) {
        const point = pixelAt(frame(), moved[0], moved[1]);
        if (point) return point;
      }
      return [row[3], row[4]];
    }

    function stampBox(row) {
      const [x, y] = stampAt(row);
      const size = Number(stampEdit(row[0]).size || 1);
      const w = Math.max(6, row[5] * size);
      const h = Math.max(6, row[6] * size);
      return [x - w / 2, y - h * 0.86, x + w / 2, y + h * 0.14];
    }

    function selectedRow() {
      return (view.data?.stamps || []).find(row => row[0] === view.selected) || null;
    }

    function addedId(key) { return String(key || '').startsWith('added:') ? key.slice(6) : null; }

    function setStamp(key, changes) {
      const ident = addedId(key);
      if (ident) {
        if (changes.hidden) return save({ plate: view.plate.stem, added_stamp: ident, edit: null });
        return save({ plate: view.plate.stem, added_stamp: ident, edit: changes });
      }
      const next = { ...stampEdit(key), ...changes };
      Object.keys(next).forEach(name => {
        if (next[name] === null || next[name] === false || next[name] === undefined) delete next[name];
      });
      return save({ plate: view.plate.stem, stamp: key, edit: next });
    }

    function moveStamp(row, x, y) {
      const point = groundAt(frame(), x, y);
      if (!point) return null;
      view.moved[row[0]] = point;
      return setStamp(row[0], { at: point });
    }

    function nudgeStamp(event, row) {
      const plate = frame();
      const step = (event.shiftKey ? 0.05 : 0.01) * (plate?.width || 100);
      const moves = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] };
      const [x, y] = stampAt(row);
      const size = Number(stampEdit(row[0]).size || 1);
      if (moves[event.key]) {
        event.preventDefault();
        moveStamp(row, x + moves[event.key][0], y + moves[event.key][1]);
      } else if (event.key === '+' || event.key === '=' || event.key === '-') {
        event.preventDefault();
        const next = Math.max(0.25, Math.min(4, size + (event.key === '-' ? -0.1 : 0.1)));
        setStamp(row[0], { size: Math.abs(next - 1) < 0.001 ? null : Number(next.toFixed(2)) });
      } else if (event.key === 'Delete' || event.key === 'Backspace') {
        event.preventDefault();
        setStamp(row[0], { hidden: true });
      } else if (event.key === 'PageDown' || event.key === 'PageUp') {
        event.preventDefault();
        stepSelection(event.key === 'PageDown' ? 1 : -1);
      }
    }

    function stepSelection(delta) {
      const rows = stampRows();
      if (!rows.length) return;
      const index = rows.findIndex(row => row[0] === view.selected);
      const next = rows[(index + delta + rows.length) % rows.length];
      select(next[0], true);
    }

    function select(key, focus = false) {
      view.selected = key;
      render();
      if (focus && key) {
        layer?.querySelector(`[data-stamp="${CSS.escape(key)}"]`)?.focus({ preventScroll: false });
      }
    }

    function startDrag(event, row, hit) {
      if (event.button !== 0) return;
      const picture = image();
      const scale = (picture?.clientWidth || 1) / (frame()?.width || 1);
      const [x, y] = stampAt(row);
      view.drag = { startX: event.clientX, startY: event.clientY, x, y, scale, moved: false };
      hit.setPointerCapture?.(event.pointerId);
      const move = moveEvent => {
        const drag = view.drag;
        if (!drag) return;
        const dx = moveEvent.clientX - drag.startX;
        const dy = moveEvent.clientY - drag.startY;
        if (Math.abs(dx) + Math.abs(dy) > 3) drag.moved = true;
        hit.style.transform = `translate(${dx}px, ${dy}px)`;
      };
      const end = endEvent => {
        hit.removeEventListener('pointermove', move);
        hit.removeEventListener('pointerup', end);
        hit.removeEventListener('pointercancel', end);
        const drag = view.drag;
        view.drag = null;
        hit.style.transform = '';
        if (!drag?.moved || endEvent.type === 'pointercancel') return;
        view.selected = row[0];
        moveStamp(row, drag.x + (endEvent.clientX - drag.startX) / drag.scale,
          drag.y + (endEvent.clientY - drag.startY) / drag.scale);
      };
      hit.addEventListener('pointermove', move);
      hit.addEventListener('pointerup', end);
      hit.addEventListener('pointercancel', end);
    }

    function addStampAt(x, y) {
      const point = groundAt(frame(), x, y);
      if (!point) return null;
      const stamp = { kind: view.addKind, at: point };
      if (view.addLink) {
        const place = (view.data?.places || []).find(row => row.ref === view.addLink);
        if (place) stamp.ref = place.ref;
        // Where the place stands now, so the stamp keeps beside it.
        const site = view.data?.stamps?.find(row => row[0] === view.addLink
          || (view.addLink.startsWith('realms:') && row[0] === `cities:${view.addLink.split(':')[1]}`));
        const there = site && groundAt(frame(), site[3], site[4]);
        if (there) stamp.ref_at = there;
      }
      view.placing = false;
      return save({ plate: view.plate.stem, add_stamp: stamp });
    }

    function pictureClick(event) {
      if (!view.editing || view.mode !== 'stamps' || !view.placing) return;
      const picture = image();
      const rect = picture?.getBoundingClientRect?.();
      if (!rect || !rect.width) return;
      const scale = (frame()?.width || 1) / rect.width;
      event.preventDefault();
      event.stopPropagation();
      addStampAt((event.clientX - rect.left) * scale, (event.clientY - rect.top) * scale);
    }

    /* ---------------------------------------------------------- frame --- */

    /* The frame edit being shown: the draft while it is dragged, else the
       saved edit, else the plate's own window. */
    function currentFrame() {
      if (view.frameDraft) return view.frameDraft;
      if (plateRow().frame) return plateRow().frame;
      const region = view.data?.record?.planned_region || view.data?.record?.region;
      if (!Array.isArray(region)) return null;
      let [south, north, west, east] = region.map(Number);
      if (east < west) east += 360;
      const lon = ((west + east) / 2 + 180) % 360 - 180;
      return { centre: [(south + north) / 2, lon], extent: [north - south, east - west],
        rotation: Number(view.data?.record?.rotation || 0) };
    }

    function frameCorners(edit) {
      const plate = frame();
      if (!edit || !plate || (plate.projection && plate.projection !== 'equirectangular')) return null;
      const [lat, lon] = edit.centre;
      const [height, width] = edit.extent;
      const a = pixelAt(plate, lat + height / 2, lon - width / 2);
      const b = pixelAt(plate, lat - height / 2, lon + width / 2);
      if (!a || !b) return null;
      return [a[0], a[1], b[0], b[1]];
    }

    function saveFrame(edit) {
      view.frameDraft = null;
      const clean = {
        centre: edit.centre.map(value => Number(Number(value).toFixed(4))),
        extent: edit.extent.map(value => Number(Math.max(0.2, Number(value)).toFixed(4))),
      };
      if (Number(edit.rotation)) clean.rotation = Number(edit.rotation);
      return save({ plate: view.plate.stem, frame: clean });
    }

    function frameKey(event) {
      const edit = currentFrame();
      if (!edit) return;
      const [height, width] = edit.extent;
      const step = event.shiftKey ? 0.1 : 0.02;
      const next = { centre: [...edit.centre], extent: [...edit.extent], rotation: edit.rotation || 0 };
      const moves = { ArrowLeft: [0, -width], ArrowRight: [0, width], ArrowUp: [height, 0], ArrowDown: [-height, 0] };
      if (moves[event.key] && !event.altKey) {
        next.centre = [edit.centre[0] + moves[event.key][0] * step, edit.centre[1] + moves[event.key][1] * step];
      } else if (moves[event.key] && event.altKey) {
        const grow = { ArrowLeft: [1, 0.95], ArrowRight: [1, 1.05], ArrowUp: [1.05, 1], ArrowDown: [0.95, 1] }[event.key];
        next.extent = [height * grow[0], width * grow[1]];
      } else if ((event.key === '[' || event.key === ']') && !isWorld()) {
        next.rotation = Math.max(-180, Math.min(180, (edit.rotation || 0) + (event.key === '[' ? 5 : -5)));
      } else {
        return;
      }
      event.preventDefault();
      saveFrame(next);
    }

    function startFrameDrag(event, handle) {
      if (event.button !== 0) return;
      const edit = currentFrame();
      const plate = frame();
      const picture = image();
      if (!edit || !plate || !picture) return;
      const scale = (picture.clientWidth || 1) / (plate.width || 1);
      const degX = (plate.east - plate.west) / plate.width;
      const degY = (plate.north - plate.south) / plate.height;
      const start = { x: event.clientX, y: event.clientY, edit: JSON.parse(JSON.stringify(edit)) };
      const target = event.currentTarget;
      target.setPointerCapture?.(event.pointerId);
      event.preventDefault();
      event.stopPropagation();
      const move = moveEvent => {
        const dx = (moveEvent.clientX - start.x) / scale * degX;
        const dy = (moveEvent.clientY - start.y) / scale * degY;
        const draft = JSON.parse(JSON.stringify(start.edit));
        if (handle === 'move') {
          draft.centre = [start.edit.centre[0] - dy, start.edit.centre[1] + dx];
        } else {
          const sx = handle.includes('e') ? 1 : -1;
          const sy = handle.includes('s') ? 1 : -1;
          draft.extent = [Math.max(0.2, start.edit.extent[0] + 2 * dy * sy),
            Math.max(0.2, start.edit.extent[1] + 2 * dx * sx)];
        }
        view.frameDraft = draft;
        renderLayer();
      };
      const end = endEvent => {
        target.removeEventListener('pointermove', move);
        target.removeEventListener('pointerup', end);
        target.removeEventListener('pointercancel', end);
        const draft = view.frameDraft;
        if (!draft || endEvent.type === 'pointercancel') {
          view.frameDraft = null;
          renderLayer();
          return;
        }
        saveFrame(draft);
      };
      target.addEventListener('pointermove', move);
      target.addEventListener('pointerup', end);
      target.addEventListener('pointercancel', end);
    }

    /* ---------------------------------------------------------- layer --- */

    function ensureLayer() {
      const picture = image();
      const host = picture?.parentElement;
      if (!host) return null;
      if (layer && layer.parentElement === host) return layer;
      host.classList.add('atlas-label-host');
      layer = el('div', 'atlas-plate-layer');
      layer.setAttribute('role', 'group');
      layer.setAttribute('aria-label', t('Stamps on this plate'));
      host.appendChild(layer);
      return layer;
    }

    function place(node, box) {
      const plate = frame();
      const tall = plate.sheet_height || plate.height;
      node.style.left = share(box[0], plate.width);
      node.style.top = share(box[1], tall);
      node.style.width = share(box[2] - box[0], plate.width);
      node.style.height = share(box[3] - box[1], tall);
    }

    function renderStampLayer(host) {
      const rows = stampRows();
      const focusKey = view.selected && rows.some(row => row[0] === view.selected)
        ? view.selected : rows[0]?.[0];
      rows.forEach(row => {
        const [key, kind] = row;
        const hit = el('button', 'atlas-stamp-hit');
        hit.type = 'button';
        hit.dataset.stamp = key;
        hit.tabIndex = key === focusKey ? 0 : -1;
        hit.setAttribute('aria-label', t('{stamp}, {group}', {
          stamp: t(STAMP_LABELS[kind] || 'Stamp'), group: t(GROUP_LABELS[row[2]] || 'Landmarks') }));
        hit.setAttribute('aria-pressed', String(view.selected === key));
        if (row[7] === 'e' || Object.keys(stampEdit(key)).length) hit.classList.add('edited');
        if (row[7] === 'a') hit.classList.add('added');
        if (stampEdit(key).hidden) hit.classList.add('hidden-stamp');
        place(hit, stampBox(row));
        hit.addEventListener('click', () => select(key));
        hit.addEventListener('keydown', event => nudgeStamp(event, row));
        hit.addEventListener('pointerdown', event => startDrag(event, row, hit));
        host.appendChild(hit);
      });
    }

    function renderFrameLayer(host) {
      const edit = currentFrame();
      const corners = frameCorners(edit);
      if (!corners) return;
      const box = el('div', 'atlas-frame-box');
      box.tabIndex = 0;
      box.setAttribute('role', 'button');
      box.setAttribute('aria-label', t('Plate frame. Arrow keys move it, Alt and the arrows resize it, [ and ] turn it.'));
      place(box, corners);
      if (edit.rotation) box.style.transform = `rotate(${-edit.rotation}deg)`;
      box.addEventListener('keydown', frameKey);
      box.addEventListener('pointerdown', event => startFrameDrag(event, 'move'));
      ['nw', 'ne', 'sw', 'se'].forEach(corner => {
        const grip = el('span', `atlas-frame-grip ${corner}`);
        grip.setAttribute('aria-hidden', 'true');
        grip.addEventListener('pointerdown', event => startFrameDrag(event, corner));
        box.appendChild(grip);
      });
      host.appendChild(box);
    }

    function renderLayer() {
      const host = ensureLayer();
      if (!host) return;
      const hadFocus = host.contains(doc.activeElement);
      host.replaceChildren();
      host.classList.toggle('placing', view.placing);
      if (!view.editing || !frame() || !image()) return;
      if (view.mode === 'stamps') renderStampLayer(host);
      if (view.mode === 'frame' && !isWorld()) renderFrameLayer(host);
      if (hadFocus) {
        const target = view.mode === 'stamps' && view.selected
          ? host.querySelector(`[data-stamp="${CSS.escape(view.selected)}"]`)
          : host.querySelector('.atlas-frame-box');
        target?.focus({ preventScroll: true });
      }
    }

    /* ---------------------------------------------------------- panel --- */

    function ensurePanel() {
      const viewport = doc.getElementById('atlas-viewport');
      if (!viewport) return null;
      if (panel && panel.parentElement === viewport) return panel;
      panel = el('aside', 'atlas-label-panel atlas-plate-panel');
      panel.setAttribute('aria-label', t('Edit plate'));
      panel.hidden = true;
      viewport.appendChild(panel);
      return panel;
    }

    function ensureToggle() {
      const row = doc.querySelector('#tab-atlas .atlas-stage .panel-head .btn-row');
      if (!row) return null;
      if (toggle && toggle.parentElement === row) return toggle;
      toggle = button(t('Edit plate'), () => setEditing(!view.editing), 'btn btn-ghost btn-sm atlas-plate-toggle');
      toggle.setAttribute('data-tip', 'Open or close the tools for editing the selected atlas plate.');
      toggle.setAttribute('aria-pressed', 'false');
      toggle.hidden = true;
      row.prepend(toggle);
      return toggle;
    }

    function setEditing(on) {
      view.editing = Boolean(on);
      if (!view.editing) {
        view.selected = null;
        view.placing = false;
        view.frameDraft = null;
      }
      render();
      if (view.editing) panel?.querySelector('[data-panel-close]')?.focus();
      else toggle?.focus();
    }

    function editorKey(event) {
      if (event.key !== 'Escape' || event.defaultPrevented || !view.editing
          || !(event.target === toggle || panel?.contains(event.target) || layer?.contains(event.target))) return;
      event.preventDefault();
      event.stopPropagation();
      if (view.selected) {
        select(null);
        panel?.querySelector('[data-panel-close]')?.focus();
      } else {
        setEditing(false);
      }
    }

    function field(labelText, input) {
      const label = el('label', 'atlas-label-field');
      label.append(el('span', '', labelText), input);
      return label;
    }

    function numberInput(focus, value, min, max, step, onChange) {
      const input = el('input');
      input.dataset.focus = focus;
      input.type = 'number';
      Object.assign(input, { min: String(min), max: String(max), step: globalThis.AtlasFormatting?.decimalStep(value, min) ?? String(step), value: String(value) });
      input.addEventListener('change', () => {
        const number = Number(input.value);
        if (Number.isFinite(number)) onChange(Math.min(max, Math.max(min, number)));
      });
      return input;
    }

    function textInput(focus, value, onChange, maxLength = 120) {
      const input = el('input');
      input.dataset.focus = focus;
      input.type = 'text';
      input.maxLength = maxLength;
      input.value = value || '';
      input.addEventListener('change', () => onChange(input.value.trim()));
      return input;
    }

    function selectInput(focus, options, value, onChange) {
      const select = el('select');
      select.dataset.focus = focus;
      options.forEach(([key, label]) => {
        const option = el('option', '', label);
        option.value = key;
        option.selected = key === value;
        select.appendChild(option);
      });
      select.addEventListener('change', () => onChange(select.value));
      return select;
    }

    function checkbox(focus, labelText, checked, onChange) {
      const label = el('label', 'atlas-label-check');
      const input = el('input');
      input.dataset.focus = focus;
      input.type = 'checkbox';
      input.checked = Boolean(checked);
      input.addEventListener('change', () => onChange(input.checked));
      label.append(input, el('span', '', labelText));
      return label;
    }

    /* The plate's compass, border or cartouche: the atlas's own, or a design
       from the world's shelf or designed now (compass-designer.js,
       world/furniture_designs.py). */
    function furnitureControls({ kind, key, focus, label, defaultLabel, ownLabel, buttonLabel }) {
      const box = el('div', 'atlas-label-actions');
      const designer = globalThis.AtlasCompassDesigner?.instance;
      const own = plateRow()[key] || null;
      const pick = selectInput(focus, [['', defaultLabel], ...(own ? [['own', ownLabel]] : [])],
        own ? 'own' : '', value => { if (!value) save({ plate: view.plate.stem, [key]: null }); });
      pick.setAttribute('aria-label', label);
      box.appendChild(field(label, pick));
      designer?.designs(kind).then(rows => {
        for (const row of rows) {
          const option = el('option', '', row.name);
          option.value = `shelf:${row.id}`;
          pick.appendChild(option);
        }
        pick.addEventListener('change', () => {
          const chosen = rows.find(row => `shelf:${row.id}` === pick.value);
          if (chosen) save({ plate: view.plate.stem, [key]: chosen.params });
        });
      });
      if (designer) {
        box.appendChild(button(buttonLabel, () => designer.open({ kind, params: own,
          use: params => save({ plate: view.plate.stem, [key]: params }) })));
      }
      return box;
    }

    function roseControls() {
      return furnitureControls({
        kind: 'compass', key: 'compass_rose', focus: 'compass-rose',
        label: t('Compass rose'), defaultLabel: t('The atlas’s compass'),
        ownLabel: t('This plate’s own rose'), buttonLabel: t('Design your own rose…'),
      });
    }

    function borderControls() {
      return furnitureControls({
        kind: 'border', key: 'plate_border', focus: 'plate-border',
        label: t('Plate border'), defaultLabel: t('The atlas’s border'),
        ownLabel: t('This plate’s own border'), buttonLabel: t('Design your own border…'),
      });
    }

    function cartoucheControls() {
      return furnitureControls({
        kind: 'cartouche', key: 'cartouche', focus: 'plate-cartouche',
        label: t('Title cartouche'), defaultLabel: t('Plain plate title'),
        ownLabel: t('This plate’s own cartouche'), buttonLabel: t('Design your own cartouche…'),
      });
    }

    function section(title) {
      const node = el('section', 'atlas-label-section');
      node.appendChild(el('h3', '', title));
      return node;
    }

    function catalogueOptions() {
      return (view.data?.catalogue || []).map(row => [row.kind,
        `${t(STAMP_LABELS[row.kind] || row.kind)} · ${t(GROUP_LABELS[row.group] || row.group)}`]);
    }

    function stampsPanel(target) {
      const plate = frame();
      if (!(view.data?.stamps || []).length && !(plateRow().added || []).length) {
        const empty = section(t('Stamps'));
        empty.appendChild(el('p', 'atlas-label-hint', isWorld()
          ? t('A world sheet marks its towns with dots and draws no stamps.')
          : t('This plate has no stamps to edit yet. Redraw it to list them.')));
        target.appendChild(empty);
        if (isWorld()) return;
      }
      const filter = section(t('Stamps'));
      filter.appendChild(field(t('Show'), selectInput('stamp-group',
        [['all', t('All stamps')], ...Object.entries(GROUP_LABELS).map(([key, label]) => [key, t(label)])],
        view.group, value => { view.group = value; render(); })));
      const steps = el('div', 'atlas-label-actions');
      steps.append(button(t('Previous stamp'), () => stepSelection(-1)),
        button(t('Next stamp'), () => stepSelection(1)));
      filter.appendChild(steps);
      target.appendChild(filter);

      const chosen = section(t('Selected stamp'));
      const row = selectedRow();
      if (!row) {
        chosen.appendChild(el('p', 'atlas-label-hint', t('Select a stamp on the plate to move, resize, swap or hide it.')));
      } else {
        const edit = stampEdit(row[0]);
        chosen.appendChild(el('p', 'atlas-label-name', t(STAMP_LABELS[edit.kind || row[1]] || row[1])));
        chosen.appendChild(el('p', 'atlas-label-hint',
          t('Drag to move. Arrow keys nudge it, + and − resize it, Delete hides it, Page Up and Page Down choose the next one.')));
        const grid = el('div', 'atlas-label-grid atlas-stamp-grid');
        grid.append(
          field(t('Stamp'), selectInput('stamp-kind', catalogueOptions(), edit.kind || row[1],
            value => setStamp(row[0], { kind: value === row[1] ? null : value }))),
          field(t('Size (%)'), numberInput('stamp-size', Math.round((edit.size || 1) * 100), 25, 400, 5,
            value => setStamp(row[0], { size: value === 100 ? null : value / 100 }))));
        chosen.appendChild(grid);
        const actions = el('div', 'atlas-label-actions');
        actions.append(button(addedId(row[0]) ? t('Remove this stamp') : t('Hide this stamp'),
          () => setStamp(row[0], { hidden: true })));
        if (!addedId(row[0])) {
          const reset = button(t('Reset this stamp'), () => {
            delete view.moved[row[0]];
            save({ plate: view.plate.stem, stamp: row[0], edit: {} });
          });
          reset.disabled = !Object.keys(edit).length;
          actions.append(reset);
        }
        chosen.appendChild(actions);
      }
      target.appendChild(chosen);

      const hidden = Object.entries(plateRow().stamps || {}).filter(([, edit]) => edit.hidden);
      if (hidden.length) {
        const list = section(t('Hidden stamps'));
        list.appendChild(el('p', 'atlas-label-hint', hidden.length === 1
          ? t('1 stamp hidden on this plate.') : t('{count} stamps hidden on this plate.', { count: hidden.length })));
        list.appendChild(button(t('Show them all again'), async () => {
          for (const [key] of hidden) await save({ plate: view.plate.stem, stamp: key, edit: {} });
        }));
        target.appendChild(list);
      }
      const missing = view.data?.missing_stamps || [];
      if (missing.length) {
        const list = section(t('Edits with no stamp'));
        list.appendChild(el('p', 'atlas-label-hint', t('{count} of your stamp edits found no stamp near where they were made: the ground changed in a rebuild.', { count: missing.length })));
        list.appendChild(button(t('Let them go'), async () => {
          for (const key of missing) await save({ plate: view.plate.stem, stamp: key, edit: {} });
        }));
        target.appendChild(list);
      }

      const add = section(t('Add a stamp'));
      const links = [['', t('Not linked to a place')], ...(view.data?.places || [])
        .filter(row => row.kind === 'city' || row.kind === 'realm')
        .map(row => [row.ref, `${row.name} · ${t(PLACE_LABELS[row.kind] || row.kind)}`])];
      add.append(
        field(t('Stamp'), selectInput('add-kind', catalogueOptions(), view.addKind, value => { view.addKind = value; })),
        field(t('Follows'), selectInput('add-link', links, view.addLink, value => { view.addLink = value; })));
      const actions = el('div', 'atlas-label-actions');
      const arm = button(view.placing ? t('Click the plate to place it…') : t('Place on the plate'), () => {
        view.placing = !view.placing;
        render();
      });
      arm.setAttribute('aria-pressed', String(view.placing));
      arm.disabled = !plate || !groundAt(plate, 0, 0);
      const centre = button(t('Add at the middle'), () => addStampAt(plate.width / 2, plate.height / 2));
      centre.disabled = arm.disabled;
      actions.append(arm, centre);
      add.appendChild(actions);
      if (arm.disabled && plate) {
        add.appendChild(el('p', 'atlas-label-hint', t('Stamps can be added to plates drawn flat, not to a curved world sheet.')));
      }
      target.appendChild(add);
      const reset = button(t('Reset all stamps on this plate'), () => {
        view.moved = {};
        save({ plate: view.plate.stem, reset: 'stamps' });
      });
      reset.disabled = !plateRow().stamps && !plateRow().added;
      target.appendChild(reset);
    }

    function framePanel(target) {
      const titles = section(t('Title'));
      const record = view.data?.record || {};
      titles.append(
        field(t('Title'), textInput('plate-title', plateRow().title || '', value =>
          save({ plate: view.plate.stem, title: value }, { reload: true }))),
        field(t('Subtitle'), textInput('plate-subtitle', plateRow().subtitle || '', value =>
          save({ plate: view.plate.stem, subtitle: value }))));
      if (record.title) titles.appendChild(el('p', 'atlas-label-hint', t('Left empty, the plate keeps its own: {title}', { title: record.title })));
      titles.appendChild(cartoucheControls());
      const resetTitles = button(t('Reset title and subtitle'), () => save({ plate: view.plate.stem, reset: 'titles' }, { reload: true }));
      resetTitles.disabled = !plateRow().title && !plateRow().subtitle;
      titles.appendChild(resetTitles);
      target.appendChild(titles);

      const framing = section(t('Frame'));
      framing.appendChild(borderControls());
      if (isWorld()) {
        framing.appendChild(el('p', 'atlas-label-hint', view.data?.sheet_km
          ? t('A flat world’s world sheet is the whole sheet; its title and layers can still change.')
          : t('A world sheet keeps its projection’s frame; its title and layers can still change.')));
        target.appendChild(framing);
        return;
      }
      framing.appendChild(checkbox('compass-scale', t('Compass and scale bar'), plateRow().compass_scale === true,
        on => save({ plate: view.plate.stem, compass_scale: on })));
      if (plateRow().compass_scale === true) framing.appendChild(roseControls());
      const edit = currentFrame();
      if (!edit) {
        framing.appendChild(el('p', 'atlas-label-hint', t('This plate has no recorded frame yet. Redraw it first.')));
        target.appendChild(framing);
        return;
      }
      framing.appendChild(el('p', 'atlas-label-hint',
        t('Drag the frame on the plate, or its corners to resize it. Arrow keys move it, Alt and the arrows resize it, [ and ] turn it.')));
      const grid = el('div', 'atlas-label-grid');
      const update = (index, part) => value => {
        const next = JSON.parse(JSON.stringify(edit));
        next[part][index] = value;
        saveFrame(next);
      };
      const sheet = view.data?.sheet_km;
      if (Array.isArray(sheet) && sheet.length === 2) {
        /* A flat world's frame in km on its sheet: a frame degree is a fixed
           number of km across (width / 360) and down (height / 180). */
        const [sheetW, sheetH] = sheet.map(Number);
        const across = sheetW / 360;
        const down = sheetH / 180;
        const km = (value, per) => Number((value * per).toFixed(3));
        const updateKm = (index, part, per) => value => update(index, part)(value / per);
        grid.append(
          field(t('Middle, km east of the sheet’s middle'), numberInput('frame-east-km', km(edit.centre[1], across),
            -sheetW / 2, sheetW / 2, 10, updateKm(1, 'centre', across))),
          field(t('Middle, km north of the sheet’s middle'), numberInput('frame-north-km', km(edit.centre[0], down),
            -sheetH / 2, sheetH / 2, 10, updateKm(0, 'centre', down))),
          field(t('Frame height (km)'), numberInput('frame-height-km', km(edit.extent[0], down), Math.ceil(0.2 * down),
            sheetH, 10, updateKm(0, 'extent', down))),
          field(t('Frame width (km)'), numberInput('frame-width-km', km(edit.extent[1], across), Math.ceil(0.2 * across),
            sheetW, 10, updateKm(1, 'extent', across))),
          field(t('Turn (degrees)'), numberInput('frame-turn', Number(edit.rotation || 0), -180, 180, 1,
            value => saveFrame({ ...edit, rotation: value }))));
      } else {
        grid.append(
          field(t('Centre latitude'), numberInput('frame-lat', Number(edit.centre[0].toFixed(3)), -89, 89, 0.1, update(0, 'centre'))),
          field(t('Centre longitude'), numberInput('frame-lon', Number(edit.centre[1].toFixed(3)), -180, 180, 0.1, update(1, 'centre'))),
          field(t('Height (degrees)'), numberInput('frame-height', Number(edit.extent[0].toFixed(3)), 0.2, 180, 0.5, update(0, 'extent'))),
          field(t('Width (degrees)'), numberInput('frame-width', Number(edit.extent[1].toFixed(3)), 0.2, 360, 0.5, update(1, 'extent'))),
          field(t('Turn (degrees)'), numberInput('frame-turn', Number(edit.rotation || 0), -180, 180, 1,
            value => saveFrame({ ...edit, rotation: value }))));
      }
      framing.appendChild(grid);
      if (edit.rotation) {
        framing.appendChild(el('p', 'atlas-label-hint', t('A turned plate has no closer looks.')));
      }
      const reset = button(t('Reset the frame'), () => save({ plate: view.plate.stem, reset: 'frame' }));
      reset.disabled = !plateRow().frame;
      framing.appendChild(reset);
      target.appendChild(framing);
    }

    function layersPanel(target) {
      const node = section(t('Layers'));
      const hidden = plateRow().layers || {};
      (view.data?.layers || Object.keys(LAYER_LABELS)).forEach(name => {
        node.appendChild(checkbox(`layer-${name}`, t(LAYER_LABELS[name] || name), hidden[name] !== false,
          on => save({ plate: view.plate.stem, layers: { [name]: on } })));
      });
      const reset = button(t('Show every layer'), () => save({ plate: view.plate.stem, reset: 'layers' }));
      reset.disabled = !Object.keys(hidden).length;
      node.appendChild(reset);
      target.appendChild(node);

      const looks = section(t('Look'));
      looks.appendChild(field(t('Plate look'), selectInput('plate-look',
        PLATE_LOOKS.map(([key, label]) => [key, t(label)]), plateRow().look || '',
        value => save({ plate: view.plate.stem, look: value }))));
      const realmPick = selectInput('plate-realm-palette',
        [['', t('World default')], ['default', t('Built-in palette')]],
        plateRow().realm_palette || '',
        value => save({ plate: view.plate.stem, realm_palette: value || null }));
      realmPick.setAttribute('aria-label', t('Realm palette'));
      looks.appendChild(field(t('Realm palette'), realmPick));
      globalThis.AtlasColourRampStudio?.instance?.load?.().then(ramps => {
        for (const row of (ramps || []).filter(r => r.kind === 'realms')) {
          const opt = el('option', '', row.name);
          opt.value = row.id;
          realmPick.appendChild(opt);
        }
        realmPick.value = plateRow().realm_palette || '';
      }).catch(() => {});
      looks.appendChild(el('p', 'atlas-label-hint',
        t('Woodcut, watercolour, portolan and chart looks repaint this plate’s ground, sea, coast and paper.')));
      target.appendChild(looks);
    }

    function platesPanel(target) {
      const list = section(t('Plates'));
      const rows = view.data?.plates || [];
      const live = rows.filter(row => !row.removed);
      const order = live.map(row => row.file);
      const ul = el('ul', 'atlas-label-off atlas-plate-list');
      live.forEach((row, index) => {
        const item = el('li');
        const name = el('span', '', row.title);
        if (row.file === view.plate?.stem) name.classList.add('current');
        if (row.not_drawn) name.appendChild(el('small', 'atlas-key-count', ` · ${t('not drawn yet')}`));
        const tools = el('span', 'atlas-plate-tools');
        const moveBy = delta => () => {
          const next = [...order];
          const [taken] = next.splice(index, 1);
          next.splice(index + delta, 0, taken);
          save({ order: next }, { reload: true });
        };
        const up = button('↑', moveBy(-1), 'icon-btn');
        up.setAttribute('aria-label', t('Move {plate} up', { plate: row.title }));
        up.disabled = index === 0;
        const down = button('↓', moveBy(1), 'icon-btn');
        down.setAttribute('aria-label', t('Move {plate} down', { plate: row.title }));
        down.disabled = index === live.length - 1;
        const copy = button(t('Copy'), () => save({ duplicate: row.file }, { reload: true }));
        copy.setAttribute('aria-label', t('Copy {plate}', { plate: row.title }));
        const remove = button(t('Delete'), async () => {
          const confirmed = await (bridge.requestConfirmation?.({
            title: t('Delete {plate}?', { plate: row.title }),
            description: row.added ? t('Its sheets are put aside; the plate is gone from the atlas.')
              : t('It is left out of the atlas and the bound book; it can be brought back below.'),
            confirmLabel: t('Delete'),
          }) ?? true);
          if (confirmed) save({ remove: row.file }, { reload: true });
        });
        remove.setAttribute('aria-label', t('Delete {plate}', { plate: row.title }));
        tools.append(up, down, copy, remove);
        item.append(name, tools);
        ul.appendChild(item);
      });
      list.appendChild(ul);
      target.appendChild(list);

      const removed = rows.filter(row => row.removed);
      if (removed.length) {
        const gone = section(t('Deleted plates'));
        const ul2 = el('ul', 'atlas-label-off');
        removed.forEach(row => {
          const item = el('li');
          const back = button(t('Bring back'), () => save({ restore: row.file }, { reload: true }));
          back.setAttribute('aria-label', t('Bring back {plate}', { plate: row.title }));
          item.append(el('span', '', row.title), back);
          ul2.appendChild(item);
        });
        gone.appendChild(ul2);
        target.appendChild(gone);
      }

      const add = section(t('Add a plate'));
      add.appendChild(field(t('Title'), textInput('new-title', view.newTitle, value => { view.newTitle = value; })));
      const kinds = ['continent', 'realm', 'own', 'natural', 'city']
        .filter(kind => (view.data?.places || []).some(row => row.kind === kind));
      if (kinds.length && !kinds.includes(view.newSource)) view.newSource = kinds[0];
      if (kinds.length) {
        add.appendChild(field(t('Framed on'), selectInput('new-source',
          kinds.map(kind => [kind, t(PLACE_LABELS[kind])]), view.newSource,
          value => { view.newSource = value; view.newPlace = ''; render(); })));
        const options = (view.data?.places || []).filter(row => row.kind === view.newSource)
          .map(row => [row.ref, row.name]);
        if (!options.some(([ref]) => ref === view.newPlace)) view.newPlace = options[0]?.[0] || '';
        add.appendChild(field(t('Place'), selectInput('new-place', options, view.newPlace,
          value => { view.newPlace = value; })));
      }
      const actions = el('div', 'atlas-label-actions');
      const fromPlace = button(t('Add framed on this place'), async () => {
        const place = (view.data?.places || []).find(row => row.ref === view.newPlace);
        if (!place) return;
        const answer = await save({ add_plate: {
          title: view.newTitle || place.name,
          // A first frame; the plate is framed on the place's own ground when drawn.
          region: currentFrameRegion(),
          source: { kind: view.newSource, ref: place.ref } } }, { reload: true });
        if (answer?.file) {
          notify(t('Plate added. Redraw it to draw it.'));
          bridge.redrawAtlasPlates?.([answer.file]);
        }
      });
      fromPlace.disabled = !kinds.length;
      const fromRectangle = button(t('Draw a rectangle on the World map'), () => {
        bridge.armAtlasPlateRectangle?.();
      });
      fromRectangle.disabled = typeof bridge.armAtlasPlateRectangle !== 'function';
      actions.append(fromPlace, fromRectangle);
      add.appendChild(actions);
      target.appendChild(add);
    }

    /* Some frame to start an added plate from: this plate's own. */
    function currentFrameRegion() {
      const region = view.data?.record?.planned_region || view.data?.record?.region;
      return Array.isArray(region) ? region : [-10, 10, -15, 15];
    }

    async function addFromRectangle(bounds) {
      if (!view.plate || !bounds) return;
      view.editing = true;
      view.mode = 'plates';
      const answer = await save({ add_plate: {
        title: view.newTitle || t('Atlas plate'),
        region: [bounds.south, bounds.north, bounds.west, bounds.east],
        source: { kind: 'rectangle' } } }, { reload: true });
      if (answer?.file) {
        notify(t('Plate added. Redraw it to draw it.'));
        bridge.redrawAtlasPlates?.([answer.file]);
      }
    }

    function render() {
      renderLayer();
      renderPanel();
    }

    function renderPanel() {
      const target = ensurePanel();
      const control = ensureToggle();
      if (!target) return;
      const available = Boolean(view.plate && view.data);
      if (control) {
        control.hidden = !available;
        control.setAttribute('aria-pressed', String(view.editing && available));
      }
      target.hidden = !(view.editing && available);
      const focused = target.contains(doc.activeElement) ? doc.activeElement.dataset.focus : null;
      target.replaceChildren();
      if (target.hidden) return;
      const head = el('div', 'atlas-label-head');
      head.appendChild(el('h3', '', t('Edit plate')));
      const close = button('×', () => setEditing(false), 'icon-btn atlas-label-close');
      close.dataset.panelClose = '';
      close.setAttribute('aria-label', t('Close Edit plate'));
      head.appendChild(close);
      target.appendChild(head);

      const tabs = el('div', 'atlas-plate-modes');
      tabs.setAttribute('role', 'group');
      tabs.setAttribute('aria-label', t('What to edit'));
      MODES.forEach(([mode, label]) => {
        const tab = button(t(label), () => {
          view.mode = mode;
          view.placing = false;
          render();
        }, 'btn btn-ghost btn-sm');
        tab.dataset.focus = `mode-${mode}`;
        tab.dataset.tip = t('Edit {name} for this atlas plate.', {name: t(label)});
        tab.setAttribute('aria-pressed', String(view.mode === mode));
        tabs.appendChild(tab);
      });
      target.appendChild(tabs);
      // Nothing changed on this plate yet: where to start.
      if (!Object.keys(plateRow()).length && !view.dirty) {
        const box = el('div', 'panel-empty');
        box.append(el('strong', '', t('No edits on this plate yet')),
          el('p', '', t('Select a mountain, forest, town or landmark on the plate to move, resize, hide or swap it, or add a stamp from the catalogue. Frame, Layers and Plates change the rest. Redraw this plate puts your edits on it.')));
        target.appendChild(box);
      }
      if (view.mode === 'stamps') stampsPanel(target);
      else if (view.mode === 'frame') framePanel(target);
      else if (view.mode === 'layers') layersPanel(target);
      else platesPanel(target);

      const actions = el('div', 'atlas-label-actions');
      const resetPlate = button(t('Reset this plate'), async () => {
        view.moved = {};
        await save({ plate: view.plate.stem, reset: true }, { reload: true });
      });
      resetPlate.dataset.tip = t('Remove the custom edits from this plate.');
      resetPlate.disabled = !Object.keys(plateRow()).length;
      const redraw = button(t('Redraw this plate'), async () => {
        await view.saving;
        bridge.redrawAtlasPlates?.([view.plate.stem]);
      }, 'btn btn-primary btn-sm');
      redraw.dataset.tip = t('Your edits are saved. Redraw this plate to put them on it, its exports and the bound atlas.');
      redraw.disabled = typeof bridge.redrawAtlasPlates !== 'function';
      actions.append(resetPlate, redraw);
      target.appendChild(actions);
      const status = el('p', 'atlas-label-status atlas-plate-status');
      status.setAttribute('role', 'status');
      if (view.dirty) status.textContent = t('Your edits are saved. Redraw this plate to put them on it, its exports and the bound atlas.');
      target.appendChild(status);
      if (focused) target.querySelector(`[data-focus="${CSS.escape(focused)}"]`)?.focus();
    }

    /* ---------------------------------------------------------- load --- */

    async function load(src, { keepMode = false } = {}) {
      const plate = plateOf(src);
      const version = ++loadVersion;
      const same = plate && view.plate && plate.stem === view.plate.stem && plate.worldId === view.plate.worldId;
      view.plate = plate;
      if (!same) {
        view.selected = null;
        view.moved = {};
        view.placing = false;
        view.dirty = false;
        if (!keepMode) view.mode = view.mode || 'stamps';
      }
      view.frameDraft = null;
      if (!plate) {
        view.data = null;
        render();
        return;
      }
      try {
        const response = await request(`/api/worlds/${encodeURIComponent(plate.worldId)}/atlas-plate-edits?plate=${encodeURIComponent(plate.stem)}`);
        const data = await response.json();
        if (version !== loadVersion) return;
        view.data = response.ok ? data : null;
        // A redrawn plate shows the moves itself.
        if (!same) view.moved = {};
      } catch (error) {
        if (version !== loadVersion) return;
        view.data = null;
      }
      render();
    }

    function mount() {
      const picture = image();
      if (!picture || picture.dataset.plateEditor) return false;
      picture.dataset.plateEditor = 'on';
      const observer = new MutationObserver(() => load(picture.getAttribute('src')));
      observer.observe(picture, { attributes: true, attributeFilter: ['src'] });
      picture.parentElement?.addEventListener('click', pictureClick, true);
      doc.getElementById('tab-atlas')?.addEventListener('keydown', editorKey);
      doc.addEventListener('atlas-plate-rectangle', event => addFromRectangle(event.detail));
      if (typeof ResizeObserver === 'function') {
        new ResizeObserver(() => { if (view.editing) renderLayer(); }).observe(picture);
      }
      if (picture.getAttribute('src')) load(picture.getAttribute('src'));
      return true;
    }

    return Object.freeze({ mount, load, setEditing, view });
  }

  function mount(doc, bridge) {
    const editor = create(doc, bridge);
    if (!editor.mount()) {
      doc.addEventListener('DOMContentLoaded', () => editor.mount(), { once: true });
    }
    return editor;
  }

  return { create, mount, plateOf, groundAt, pixelAt, turnedToDrawn, drawnToTurned };
}));
