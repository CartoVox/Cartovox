/*
 * Atlas plate key and label editor.
 *
 * The plate itself is drawn by the server (world/atlas.py); this reads what
 * a named plate set (GET …/atlas-labels?plate=<stem>, from the plate's saved
 * label audit) and lays a layer over the picture:
 *
 *  - the key: every place of power the plate's key names, with how many
 *    patches of it the plate shows; hovering, focusing or pressing an entry
 *    outlines where they are;
 *  - the label editor: each name the plate set is a focusable box; a
 *    selected name can be dragged, nudged with the arrow keys, turned,
 *    resized, hidden or marked "always show", and each category (capitals,
 *    realms, continents, …) can be resized, hidden or moved along the order
 *    names claim room in. Edits are saved at once (PATCH …/atlas-labels,
 *    world/atlas_label_edits.py) and reach the plate, its exports and the
 *    bound atlas when the labels are redrawn.
 *
 * It owns no part of the plate viewer: it finds the picture by id, watches
 * which plate it shows, and leaves the zoom to atlas-browser.js. Its layer
 * is sized in shares of the picture, so it follows any zoom.
 *
 * Zoomed in, the names on screen are a closer look's (atlas-plate-zoom.js),
 * set afresh for that scale: the editor then works on the names that look
 * set (GET …/plate-zoom/labels, in the plate's pixels, announced on the
 * picture as 'atlas-closer-look'), and each saved edit asks the look to be
 * drawn again with it ('atlas-lettering-saved').
 */
(function attachAtlasLabelEditor(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasLabelEditor = api;
  if (root?.document && root.AtlasEditorBridge && typeof module === 'undefined') {
    api.mount(root.document, root.AtlasEditorBridge);
  }
}(typeof globalThis !== 'undefined' ? globalThis : this, function atlasLabelEditorModule() {
  'use strict';
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  const CATEGORY_LABELS = {
    capital: 'Capitals', realm: 'Realm names', region: 'Regional names',
    ocean: 'Oceans and seas', continent: 'Continents', city: 'Cities',
    town: 'Towns', river: 'Rivers and lakes', lane: 'Sea lanes',
  };
  /* What a category letters, where its name alone does not say. */
  const CATEGORY_HINTS = {
    region: 'Natural regions, your own regions, mountain ranges, forests, deserts and sand seas, marshes, places of power, walls and built islands, the largest first. Raise the size and priority to make them more prominent.',
  };
  const PRIORITY_LABELS = { higher: 'Higher|priority', normal: 'Normal|priority', lower: 'Lower|priority' };
  const PLATE_URL = /^\/api\/worlds\/([^/]+)\/file\/plates\/([^?]+)/;

  /* The plate a picture address shows: its world and its stem, shared by
     the named sheet and its no-label companion. */
  function plateOf(src) {
    let path = String(src || '');
    try { path = new URL(path, 'http://plate.invalid').pathname; } catch (error) { /* a bare path */ }
    const match = PLATE_URL.exec(path);
    if (!match) return null;
    const file = decodeURIComponent(match[2]);
    const stem = file.replace(/\.[a-z0-9]+$/i, '').replace(/-unlabelled$/, '');
    return { worldId: decodeURIComponent(match[1]), stem, unlabelled: /-unlabelled\./.test(file) };
  }

  /* Where a point of the picture lies: latitude and longitude on a
     plate-carree sheet, a share of the map on a projected one. */
  function editPoint(frame, x, y) {
    const width = Number(frame?.width) || 1;
    const height = Number(frame?.height) || 1;
    const fx = Math.min(1, Math.max(0, x / width));
    const fy = Math.min(1, Math.max(0, y / height));
    if (frame?.projection && frame.projection !== 'equirectangular') {
      return { xy: [Number(fx.toFixed(5)), Number(fy.toFixed(5))] };
    }
    const lat = frame.north - fy * (frame.north - frame.south);
    let lon = frame.west + fx * (frame.east - frame.west);
    lon = ((lon + 180) % 360 + 360) % 360 - 180;
    return { at: [Number(lat.toFixed(4)), Number(lon.toFixed(4))] };
  }

  /* And back: an edit's point on the picture, in its pixels. */
  function editPixel(frame, edit) {
    if (!frame || !edit) return null;
    if (Array.isArray(edit.xy)) return [edit.xy[0] * frame.width, edit.xy[1] * frame.height];
    if (!Array.isArray(edit.at)) return null;
    const [lat, lon] = edit.at;
    let east = lon;
    while (east < frame.west) east += 360;
    return [(east - frame.west) / (frame.east - frame.west) * frame.width,
      (frame.north - lat) / (frame.north - frame.south) * frame.height];
  }

  function create(doc, bridge = {}) {
    const request = (...args) => (bridge.fetch || globalThis.fetch)(...args);
    const view = {
      plate: null, data: null, editing: false, selected: null,
      highlight: null, pinned: null, saving: Promise.resolve(), drag: null,
      // Names edited since this plate was drawn: shown where they will go
      // until the labels are redrawn.
      pending: new Set(), drawn: {},
      // The closer look on screen (where to read its names) and the names
      // it set, with those edited since it was drawn.
      lookSource: null, look: null,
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

    function image() { return doc.getElementById('atlas-plate-img'); }

    function edits() { return view.data?.edits || { categories: {}, plates: {} }; }

    function labelEdit(ref) {
      return edits().plates?.[view.plate?.stem]?.labels?.[ref] || {};
    }

    function categoryEdit(name) { return edits().categories?.[name] || {}; }

    function share(value, whole) { return `${(value / (whole || 1)) * 100}%`; }

    function place(node, box) {
      const frame = view.data.frame;
      node.style.left = share(box[0], frame.width);
      node.style.top = share(box[1], frame.sheet_height || frame.height);
      node.style.width = share(box[2] - box[0], frame.width);
      node.style.height = share(box[3] - box[1], frame.sheet_height || frame.height);
    }

    function notify(kind, text) {
      const status = panel?.querySelector('.atlas-label-status');
      if (status) status.textContent = text;
      if (kind === 'failed') bridge.notify?.('failed', text);
    }

    async function save(change) {
      if (!view.plate) return;
      const worldId = view.plate.worldId;
      view.saving = view.saving.then(async () => {
        const response = await request(`/api/worlds/${encodeURIComponent(worldId)}/atlas-labels`, {
          method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(change),
        });
        const result = await response.json();
        if (!response.ok) throw new Error(result.error || t('Could not save the lettering edit'));
        if (view.plate?.worldId === worldId && view.data) {
          view.data.edits = result.edits;
          view.data.order = result.order || view.data.order;
        }
        // The closer look on screen is drawn again with the edit.
        const picture = image();
        const Event = doc.defaultView?.CustomEvent;
        if (picture?.dispatchEvent && typeof Event === 'function') {
          picture.dispatchEvent(new Event('atlas-lettering-saved'));
        }
        notify('saved', t('Your edits are saved. Redraw labels to put them on the plate, its exports and the bound atlas.'));
      }).catch(error => notify('failed', t('Could not save the lettering edit: {error}', { error: error.message })));
      return view.saving;
    }

    function setLabel(ref, changes) {
      const next = { ...labelEdit(ref), ...changes };
      Object.keys(next).forEach(key => {
        if (next[key] === null || next[key] === false || next[key] === undefined) delete next[key];
      });
      const plates = { ...(edits().plates || {}) };
      const labels = { ...(plates[view.plate.stem]?.labels || {}) };
      if (Object.keys(next).length) labels[ref] = next; else delete labels[ref];
      plates[view.plate.stem] = { labels };
      view.data.edits = { ...edits(), plates };
      view.pending.add(ref);
      view.look?.pending.add(ref);
      renderLayer();
      renderPanel();
      return save({ plate: view.plate.stem, ref, edit: next });
    }

    function setCategory(name, changes) {
      const next = { ...categoryEdit(name), ...changes };
      if (next.priority === 'normal') delete next.priority;
      if (Number(next.size) === 1) delete next.size;
      if (!next.hidden) delete next.hidden;
      view.data.edits = { ...edits(), categories: { ...(edits().categories || {}), [name]: next } };
      renderPanel();
      return save({ category: name, edit: next });
    }

    /* ---------------------------------------------------------- layer -- */

    function ensureLayer() {
      const picture = image();
      const host = picture?.parentElement;
      if (!host) return null;
      if (layer && layer.parentElement === host) return layer;
      host.classList.add('atlas-label-host');
      layer = el('div', 'atlas-label-layer');
      layer.setAttribute('role', 'group');
      layer.setAttribute('aria-label', t('Names on this plate'));
      host.appendChild(layer);
      return layer;
    }

    /* The names on screen: a closer look's while one is shown (none until
       its names are read), else the plate's. */
    function labelRows() {
      if (view.lookSource) return view.look?.labels || [];
      return view.data?.labels || [];
    }

    function offRows(name) { return (view.lookSource ? view.look : view.data)?.[name] || []; }

    function pendingNames() { return view.lookSource ? (view.look?.pending || new Set()) : view.pending; }

    /* The closer look's names, in the plate's pixels. */
    async function loadLook() {
      const source = view.lookSource;
      if (!source?.labels || !view.editing) return;
      try {
        const response = await request(source.labels);
        const data = await response.json();
        if (view.lookSource !== source) return;
        view.look = response.ok ? { ...data, pending: new Set() } : null;
      } catch (error) {
        if (view.lookSource !== source) return;
        view.look = null;
      }
      renderLayer();
      renderPanel();
    }

    function showLook(detail) {
      view.lookSource = detail?.labels ? detail : null;
      view.look = null;
      if (view.lookSource && view.editing) loadLook();
      else if (view.editing) {
        renderLayer();
        renderPanel();
      }
    }

    function ghost(row) {
      if (!pendingNames().has(row.ref)) return null;
      const edit = labelEdit(row.ref);
      const frame = view.data.frame;
      const moved = editPixel(frame, edit);
      const [cx, cy] = moved || [(row.box[0] + row.box[2]) / 2, (row.box[1] + row.box[3]) / 2];
      const node = el('span', 'atlas-label-ghost', row.text);
      node.setAttribute('aria-hidden', 'true');
      node.style.left = share(cx, frame.width);
      node.style.top = share(cy, frame.sheet_height || frame.height);
      // Sized as the plate set it, at the picture's present zoom; the
      // server's type is the truth once the labels are redrawn.
      const scale = (image()?.clientWidth || frame.width) / (frame.width || 1);
      const drawnSize = view.drawn[row.ref]?.size || 1;
      const tall = Math.max(6, (row.box[3] - row.box[1]) * (edit.size || 1) / drawnSize);
      node.style.fontSize = `${(tall * 0.72 * scale).toFixed(1)}px`;
      node.style.transform = `translate(-50%, -50%) rotate(${-(edit.angle || 0)}deg)`;
      node.classList.toggle('hidden-name', Boolean(edit.hidden));
      return node;
    }

    function renderLayer() {
      const host = ensureLayer();
      if (!host) return;
      const hadFocus = host.contains(doc.activeElement);
      host.replaceChildren();
      if (!view.data?.frame || !image()) return;
      const areas = view.highlight != null ? (view.data.key[view.highlight]?.areas || []) : [];
      areas.forEach(box => {
        const mark = el('span', 'atlas-key-mark');
        mark.setAttribute('aria-hidden', 'true');
        place(mark, box);
        host.appendChild(mark);
      });
      if (!view.editing) return;
      labelRows().forEach(row => {
        if (!row.ref || !Array.isArray(row.box)) return;
        const hit = el('button', 'atlas-label-hit');
        hit.type = 'button';
        hit.dataset.ref = row.ref;
        hit.setAttribute('aria-label', t('{name}, {category}', {
          name: row.text, category: t(CATEGORY_LABELS[row.category] || 'Regional names') }));
        hit.setAttribute('aria-pressed', String(view.selected === row.ref));
        if (Object.keys(labelEdit(row.ref)).length) hit.classList.add('edited');
        place(hit, currentBox(row));
        hit.addEventListener('click', () => select(row.ref));
        hit.addEventListener('keydown', event => nudge(event, row));
        hit.addEventListener('pointerdown', event => startDrag(event, row, hit));
        host.appendChild(hit);
        const shadow = ghost(row);
        if (shadow) host.appendChild(shadow);
      });
      if (hadFocus && view.selected) {
        host.querySelector(`[data-ref="${CSS.escape(view.selected)}"]`)?.focus({ preventScroll: true });
      }
    }

    function centreOf(row) {
      const moved = editPixel(view.data.frame, labelEdit(row.ref));
      return moved || [(row.box[0] + row.box[2]) / 2, (row.box[1] + row.box[3]) / 2];
    }

    /* Where a name's box stands now: where the plate set it, or where the
       author has since moved it. */
    function currentBox(row) {
      if (!pendingNames().has(row.ref)) return row.box;
      const [x, y] = centreOf(row);
      const dx = x - (row.box[0] + row.box[2]) / 2;
      const dy = y - (row.box[1] + row.box[3]) / 2;
      return [row.box[0] + dx, row.box[1] + dy, row.box[2] + dx, row.box[3] + dy];
    }

    function moveTo(row, x, y) {
      const point = editPoint(view.data.frame, x, Math.min(y, view.data.frame.height));
      return setLabel(row.ref, { at: point.at || null, xy: point.xy || null });
    }

    function nudge(event, row) {
      const frame = view.data.frame;
      // A closer look moves a name by as much of the screen as the plate does.
      const closer = 2 ** (view.look?.zoom || 0);
      const step = (event.shiftKey ? 0.05 : 0.01) * frame.width / closer;
      const [x, y] = centreOf(row);
      const edit = labelEdit(row.ref);
      const moves = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] };
      if (moves[event.key]) {
        event.preventDefault();
        view.selected = row.ref;
        moveTo(row, x + moves[event.key][0], y + moves[event.key][1]);
      } else if (event.key === '[' || event.key === ']') {
        event.preventDefault();
        view.selected = row.ref;
        const angle = Math.max(-180, Math.min(180, (edit.angle || 0) + (event.key === '[' ? 5 : -5)));
        setLabel(row.ref, { angle: angle || null });
      } else if (event.key === '+' || event.key === '=' || event.key === '-') {
        event.preventDefault();
        view.selected = row.ref;
        const size = Math.max(0.4, Math.min(3, (edit.size || 1) + (event.key === '-' ? -0.1 : 0.1)));
        setLabel(row.ref, { size: Math.abs(size - 1) < 0.001 ? null : Number(size.toFixed(2)) });
      } else if (event.key === 'Escape' && view.selected) {
        event.preventDefault();
        select(null);
      }
    }

    function startDrag(event, row, hit) {
      if (event.button !== 0) return;
      const picture = image();
      const scale = (picture?.clientWidth || 1) / (view.data.frame.width || 1);
      const [x, y] = centreOf(row);
      view.drag = { row, startX: event.clientX, startY: event.clientY, x, y, scale, moved: false };
      hit.setPointerCapture?.(event.pointerId);
      const move = moveEvent => {
        const drag = view.drag;
        if (!drag) return;
        const dx = (moveEvent.clientX - drag.startX) / drag.scale;
        const dy = (moveEvent.clientY - drag.startY) / drag.scale;
        if (Math.abs(dx) + Math.abs(dy) > 3) drag.moved = true;
        hit.style.transform = `translate(${dx * drag.scale}px, ${dy * drag.scale}px)`;
      };
      const end = endEvent => {
        hit.removeEventListener('pointermove', move);
        hit.removeEventListener('pointerup', end);
        hit.removeEventListener('pointercancel', end);
        const drag = view.drag;
        view.drag = null;
        hit.style.transform = '';
        if (!drag?.moved || endEvent.type === 'pointercancel') return;
        view.selected = row.ref;
        moveTo(row, drag.x + (endEvent.clientX - drag.startX) / drag.scale,
          drag.y + (endEvent.clientY - drag.startY) / drag.scale);
      };
      hit.addEventListener('pointermove', move);
      hit.addEventListener('pointerup', end);
      hit.addEventListener('pointercancel', end);
    }

    function select(ref) {
      view.selected = ref;
      renderLayer();
      renderPanel();
    }

    function setHighlight(index, pin = false) {
      if (pin) view.pinned = view.pinned === index ? null : index;
      view.highlight = index ?? view.pinned;
      renderLayer();
      panel?.querySelectorAll('[data-key-index]').forEach(button => {
        button.setAttribute('aria-pressed', String(Number(button.dataset.keyIndex) === view.pinned));
      });
    }

    /* ---------------------------------------------------------- panel -- */

    function ensurePanel() {
      const viewport = doc.getElementById('atlas-viewport');
      if (!viewport) return null;
      if (panel && panel.parentElement === viewport) return panel;
      panel = el('aside', 'atlas-label-panel');
      panel.setAttribute('aria-label', t('Key and labels'));
      viewport.appendChild(panel);
      return panel;
    }

    function ensureToggle() {
      const row = doc.querySelector('#tab-atlas .atlas-stage .panel-head .btn-row');
      if (!row) return null;
      if (toggle && toggle.parentElement === row) return toggle;
      toggle = el('button', 'btn btn-ghost btn-sm atlas-label-toggle', t('Edit labels'));
      toggle.type = 'button';
      toggle.setAttribute('aria-pressed', 'false');
      toggle.hidden = true;
      toggle.addEventListener('click', () => setEditing(!view.editing));
      row.prepend(toggle);
      return toggle;
    }

    function setEditing(on) {
      view.editing = Boolean(on);
      if (!view.editing) view.selected = null;
      toggle?.setAttribute('aria-pressed', String(view.editing));
      if (view.editing && view.lookSource && !view.look) loadLook();
      renderLayer();
      renderPanel();
    }

    function keySection() {
      const rows = view.data?.key || [];
      if (!rows.length) return null;
      // Marked, so a phone's sheet can show the key and the labels under
      // their own tabs (atlas-phone-sheet.js).
      const section = el('section', 'atlas-label-section atlas-key-section');
      // Said what it keys: a bare "Key" over two invented names, each "1
      // area shown", told the reader nothing (re-audit 2, #14).
      section.appendChild(el('h3', '', t('Places of Power')));
      section.appendChild(el('p', 'atlas-label-hint',
        t('Magic ground the plate paints in its own colour. Choose one to outline it.')));
      const list = el('ul', 'atlas-key-list');
      rows.forEach((row, index) => {
        const item = el('li');
        const button = el('button', 'atlas-key-entry');
        button.type = 'button';
        button.dataset.keyIndex = String(index);
        button.setAttribute('aria-pressed', String(view.pinned === index));
        const swatch = el('span', 'atlas-key-swatch');
        swatch.setAttribute('aria-hidden', 'true');
        swatch.style.background = `rgb(${(row.colour || [128, 128, 128]).join(',')})`;
        // Under the name, what kind of ground it is, and how many separate
        // patches only when there is more than one to find.
        const kind = row.kind && row.kind !== row.label ? t(row.kind) : '';
        const count = row.count > 1 ? t('{count} areas shown', { count: row.count }) : '';
        const detail = [kind, count].filter(Boolean).join(' · ');
        button.append(swatch, el('span', 'atlas-key-name', row.label));
        if (detail) button.appendChild(el('small', 'atlas-key-count', detail));
        button.addEventListener('mouseenter', () => setHighlight(index));
        button.addEventListener('mouseleave', () => setHighlight(null));
        button.addEventListener('focus', () => setHighlight(index));
        button.addEventListener('blur', () => setHighlight(null));
        button.addEventListener('click', () => setHighlight(index, true));
        item.appendChild(button);
        list.appendChild(item);
      });
      section.appendChild(list);
      return section;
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

    function emptyNote(title, text) {
      const box = el('div', 'panel-empty');
      box.append(el('strong', '', title), el('p', '', text));
      return box;
    }

    function selectedSection() {
      const section = el('section', 'atlas-label-section');
      section.appendChild(el('h3', '', t('Selected name')));
      const row = labelRows().find(item => item.ref === view.selected);
      if (!row) {
        section.appendChild(el('p', 'atlas-label-hint', t('Select a name on the plate to move, turn or resize it.')));
        return section;
      }
      const edit = labelEdit(row.ref);
      section.appendChild(el('p', 'atlas-label-name', row.text));
      section.appendChild(el('p', 'atlas-label-hint',
        t('Drag to move. Arrow keys nudge it, [ and ] turn it, + and − resize it.')));
      const grid = el('div', 'atlas-label-grid');
      grid.append(
        field(t('Angle (degrees)'), numberInput('label-angle', edit.angle || 0, -180, 180, 1,
          value => setLabel(row.ref, { angle: value || null }))),
        field(t('Size (%)'), numberInput('label-size', Math.round((edit.size || 1) * 100), 40, 300, 5,
          value => setLabel(row.ref, { size: value === 100 ? null : value / 100 }))));
      section.appendChild(grid);
      section.append(
        checkbox('label-hide', t('Hide'), edit.hidden, on => setLabel(row.ref, { hidden: on || null, always: on ? null : edit.always })),
        checkbox('label-always', t('Always show'), edit.always, on => setLabel(row.ref, { always: on || null, hidden: on ? null : edit.hidden })));
      const reset = el('button', 'btn btn-ghost btn-sm', t('Reset this name'));
      reset.type = 'button';
      reset.disabled = !Object.keys(edit).length;
      reset.addEventListener('click', () => setLabel(row.ref, { at: null, xy: null, angle: null, size: null, hidden: null, always: null }));
      section.appendChild(reset);
      return section;
    }

    function offList(title, rows, action, actionLabel) {
      if (!rows.length) return null;
      const section = el('section', 'atlas-label-section');
      section.appendChild(el('h3', '', title));
      const list = el('ul', 'atlas-label-off');
      rows.forEach(row => {
        const item = el('li');
        const button = el('button', 'btn btn-ghost btn-sm', actionLabel);
        button.type = 'button';
        button.setAttribute('aria-label', t('{action}: {name}', { action: actionLabel, name: row.text }));
        button.addEventListener('click', () => action(row));
        item.append(el('span', '', row.text), button);
        list.appendChild(item);
      });
      section.appendChild(list);
      return section;
    }

    function categorySection() {
      const section = el('section', 'atlas-label-section');
      section.appendChild(el('h3', '', t('Whole atlas')));
      const fontSelect = el('select');
      fontSelect.dataset.focus = 'atlas-plate-font';
      const defaultOpt = el('option', '', t('Default atlas lettering'));
      defaultOpt.value = '';
      fontSelect.appendChild(defaultOpt);
      globalThis.AtlasAuthorFonts?.populateSelect?.(fontSelect, { doc });
      fontSelect.value = edits().font || '';
      fontSelect.addEventListener('change', () => {
        view.data.edits = { ...edits(), font: fontSelect.value };
        renderPanel();
        save({ font: fontSelect.value });
      });
      section.appendChild(field(t('Plate typeface'), fontSelect));
      const table = el('div', 'atlas-label-categories');
      (view.data.order || view.data.categories || []).forEach(name => {
        const edit = categoryEdit(name);
        const row = el('fieldset', 'atlas-label-category');
        row.appendChild(el('legend', '', t(CATEGORY_LABELS[name] || name)));
        if (CATEGORY_HINTS[name]) row.appendChild(el('p', 'atlas-label-hint atlas-label-category-hint', t(CATEGORY_HINTS[name])));
        const priority = el('select');
        Object.entries(PRIORITY_LABELS).forEach(([value, text]) => {
          const option = el('option', '', t(text));
          option.value = value;
          option.selected = (edit.priority || 'normal') === value;
          priority.appendChild(option);
        });
        priority.dataset.focus = `${name}-priority`;
        priority.disabled = name === 'capital';
        priority.addEventListener('change', () => setCategory(name, { priority: priority.value }));
        row.append(
          field(t('Size (%)'), numberInput(`${name}-size`, Math.round((edit.size || 1) * 100), 50, 200, 10,
            value => setCategory(name, { size: value / 100 }))),
          field(t('Priority'), priority),
          checkbox(`${name}-hide`, t('Hide'), edit.hidden, on => setCategory(name, { hidden: on })));
        table.appendChild(row);
      });
      section.appendChild(table);
      const reset = el('button', 'btn btn-ghost btn-sm', t('Reset all categories'));
      reset.type = 'button';
      reset.disabled = !Object.keys(edits().categories || {}).length;
      reset.addEventListener('click', () => {
        view.data.edits = { ...edits(), categories: {} };
        renderPanel();
        save({ reset: 'categories' });
      });
      section.appendChild(reset);
      return section;
    }

    function renderPanel() {
      const target = ensurePanel();
      const button = ensureToggle();
      if (!target) return;
      const hasKey = Boolean(view.data?.key?.length);
      const hasLabels = Boolean(view.data?.frame && (view.data?.labels || []).length)
        && !view.plate?.unlabelled;
      if (button) {
        button.hidden = !hasLabels;
        button.setAttribute('aria-pressed', String(view.editing && hasLabels));
      }
      target.hidden = !(hasKey || (view.editing && hasLabels));
      target.parentElement?.classList.toggle('key-open', !target.hidden);
      // A control the author is using keeps the focus through the redraw.
      const focused = target.contains(doc.activeElement) ? doc.activeElement.dataset.focus : null;
      target.replaceChildren();
      if (target.hidden) return;
      const key = keySection();
      if (key) target.appendChild(key);
      if (!(view.editing && hasLabels)) return;
      const head = el('div', 'atlas-label-head');
      head.appendChild(el('h3', '', t('Labels')));
      const close = el('button', 'icon-btn atlas-label-close', '×');
      close.type = 'button';
      close.dataset.panelClose = '';
      close.setAttribute('aria-label', t('Close Labels'));
      close.addEventListener('click', () => setEditing(false));
      head.appendChild(close);
      target.appendChild(head);
      // Nothing changed yet on this plate or for the whole atlas: where to start.
      const plateLabels = edits().plates?.[view.plate.stem]?.labels || {};
      if (!Object.keys(plateLabels).length && !Object.keys(edits().categories || {}).length && !view.selected) {
        target.appendChild(emptyNote(t('No label edits yet'),
          t('Click a name on the plate to drag, turn, resize or hide it. Names with no room, below, can be brought back, and a category changes every name of its kind. Redraw labels puts your edits on the plate and its exports.')));
      }
      target.appendChild(selectedSection());
      const hidden = offList(t('Hidden names'), offRows('hidden_labels'),
        row => row.ref && setLabel(row.ref, { hidden: null }), t('Show'));
      if (hidden) target.appendChild(hidden);
      const unplaced = offList(t('Names with no room'), offRows('unplaced_labels').filter(row => row.ref),
        row => setLabel(row.ref, { always: true }), t('Always show'));
      if (unplaced) target.appendChild(unplaced);
      target.appendChild(categorySection());
      const actions = el('div', 'atlas-label-actions');
      const resetPlate = el('button', 'btn btn-ghost btn-sm', t('Reset this plate'));
      resetPlate.type = 'button';
      resetPlate.disabled = !Object.keys(edits().plates?.[view.plate.stem]?.labels || {}).length;
      resetPlate.addEventListener('click', () => {
        const plates = { ...(edits().plates || {}) };
        delete plates[view.plate.stem];
        view.data.edits = { ...edits(), plates };
        renderLayer();
        renderPanel();
        save({ plate: view.plate.stem, reset: true });
      });
      const redraw = el('button', 'btn btn-primary btn-sm', t('Redraw labels'));
      redraw.type = 'button';
      redraw.disabled = typeof bridge.refreshAtlasLabels !== 'function';
      redraw.addEventListener('click', async () => {
        await view.saving;
        bridge.refreshAtlasLabels?.();
      });
      actions.append(resetPlate, redraw);
      target.appendChild(actions);
      const status = el('p', 'atlas-label-status');
      status.setAttribute('role', 'status');
      target.appendChild(status);
      if (focused) target.querySelector(`[data-focus="${CSS.escape(focused)}"]`)?.focus();
    }

    /* ---------------------------------------------------------- load --- */

    async function load(src) {
      const plate = plateOf(src);
      const version = ++loadVersion;
      view.plate = plate;
      view.data = null;
      view.selected = null;
      view.highlight = null;
      view.pinned = null;
      view.lookSource = null;
      view.look = null;
      if (!plate) {
        renderLayer();
        renderPanel();
        return;
      }
      try {
        const response = await request(`/api/worlds/${encodeURIComponent(plate.worldId)}/atlas-labels?plate=${encodeURIComponent(plate.stem)}`);
        const data = await response.json();
        if (version !== loadVersion) return;
        view.data = response.ok ? data : null;
        view.pending = new Set();
        view.drawn = { ...(view.data?.edits?.plates?.[plate.stem]?.labels || {}) };
      } catch (error) {
        if (version !== loadVersion) return;
        view.data = null;
      }
      renderLayer();
      renderPanel();
    }

    function mount() {
      const picture = image();
      if (!picture || picture.dataset.labelEditor) return false;
      picture.dataset.labelEditor = 'on';
      const observer = new MutationObserver(() => load(picture.getAttribute('src')));
      observer.observe(picture, { attributes: true, attributeFilter: ['src'] });
      picture.addEventListener('atlas-closer-look', event => showLook(event.detail));
      // A zoom changes the picture's size; the ghosts' type follows it.
      if (typeof ResizeObserver === 'function') {
        new ResizeObserver(() => { if (view.editing) renderLayer(); }).observe(picture);
      }
      doc.defaultView?.addEventListener?.('atlas:fonts-changed', () => {
        if (view.editing) renderPanel();
      });
      globalThis.AtlasAuthorFonts?.ensureLoaded?.(request, doc);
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

  return { create, mount, plateOf, editPoint, editPixel };
}));
