/* Places on the World map, and on regional maps, that open a scene, an
   article or a chapter.

   Hotspots are author data (world/world_hotspots.py). On the World map they
   show as a category of the lore overlay, so clicking one opens the lore
   card; on a working map (regional-projects.js) they are drawn with that
   map's pins. This module places new ones, edits them and follows them to
   their destination. A hotspot is a pin, or an area outlined click by click
   on the map; the outline being drawn is kept in state.hotspotAreaDraft so
   whichever map shows it can draw it. */
(function(root, factory) {
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasWorldHotspots = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function() {
  'use strict';
  // A figure from toFixed in the reader's decimal mark (web/formatting.js).
  const decimalText = figure => globalThis.AtlasFormatting?.localDecimal?.(figure) ?? figure;
  const Helpers = typeof module !== 'undefined' && module.exports
    ? require('./shared-helpers.js') : globalThis.AtlasHelpers;

  const KINDS = [['scene', 'Scene'], ['view', 'Scene viewpoint'], ['article', 'Compendium article'],
    ['attachment', 'File kept with the Compendium'], ['chapter', 'Manuscript chapter']];
  const OPENS = { scene: 'Open scene', view: 'Open viewpoint', article: 'Open article', attachment: 'Download file',
    chapter: 'Open chapter' };
  const SHAPES = [['pin', 'A pin'], ['area', 'An area']];
  const MAX_AREA_POINTS = 120;

  /* A page by the name a reader knows: a natural region's file also carries
     its number ("Aearil (phys_0208)"), and a file name's spaces can be
     underscores ("Author_Notes"). */
  function describeTarget(target) {
    if (!target) return '';
    if (target.kind === 'view') return `${target.scene?.name || 'a scene'}: ${target.name}`;
    return target.kind === 'article'
      ? target.title.replace(/ \(phys_\d+\)$/, '').replaceAll('_', ' ').trim() : target.name;
  }

  /* Where an area's label sits: the middle of its points, or its first point
     when the middle falls outside a bent outline. */
  function anchor(area) {
    const lon = area.reduce((sum, point) => sum + point[0], 0) / area.length;
    const lat = area.reduce((sum, point) => sum + point[1], 0) / area.length;
    return contains(area, lon, lat) ? { lon, lat } : { lon: area[0][0], lat: area[0][1] };
  }

  function contains(area, lon, lat) {
    let inside = false;
    for (let i = 0, j = area.length - 1; i < area.length; j = i++) {
      const [x1, y1] = area[i]; const [x2, y2] = area[j];
      if ((y1 > lat) !== (y2 > lat) && lon < x1 + (lat - y1) * (x2 - x1) / (y2 - y1)) inside = !inside;
    }
    return inside;
  }

  /* The server refuses an outline with an edge across the date line; say so
     while the author draws rather than after they save. */
  function crossesDateLine(area) {
    return area.some((point, index) => Math.abs(area[(index + 1) % area.length][0] - point[0]) >= 180);
  }

  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  function create(context) {
    const { document: doc, state } = context;
    let data = null;
    let armed = false;
    let armedMap = null;
    let drawing = false;
    let draft = null;
    let busy = false;

    const node = id => doc.getElementById(id);
    const url = world => `/api/worlds/${encodeURIComponent(world)}/hotspots`;
    // Node tests build this module without a window; there the work simply
    // runs without the busy state.
    const trackWork = (task, options) => Helpers.trackWork(task, options);

    function publish(value) {
      data = value;
      state.worldHotspots = value;
    }

    async function load() {
      const world = state.activeWorldId;
      if (!world) return null;
      const response = await fetch(`/api/worlds/${encodeURIComponent(world)}/hotspots`);
      const value = await response.json();
      if (!response.ok) throw Error(value.error || t('Hotspots could not be read.'));
      if (state.activeWorldId === world) publish(value);
      return value;
    }

    async function persist(pins) {
      const world = state.activeWorldId;
      const response = await fetch(`/api/worlds/${encodeURIComponent(world)}/hotspots`, {
        method: 'PATCH', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ revision: data.revision, pins }),
      });
      const value = await response.json();
      if (!response.ok) throw Error(value.error || t('Hotspots could not be saved.'));
      publish(value);
      await context.refreshOverlay?.();
      return value;
    }

    const closer = () => (doc.defaultView || globalThis).AtlasContinentMaps?.instance;
    let placingOnCloser = false;

    function syncCloserPlacement() {
      const maps = closer();
      const placing = maps?.isOpen() && ((armed && !armedMap) || (drawing && !draft?.map));
      if (placing || placingOnCloser) {
        maps?.setToolLayer('hotspot', placing ? { onPlace: (lat, lon) => placeAt(lat, lon) } : null);
        placingOnCloser = Boolean(placing);
      }
    }

    let note = '';
    function status(text) {
      note = text;
      const target = node('hotspot-editor-status');
      if (target) target.textContent = text ? t(text) : text;
    }

    function setArmed(on, options = {}) {
      armed = Boolean(on && state.activeWorldId);
      armedMap = armed ? (options.map || null) : null;
      const button = node('btn-add-hotspot');
      const world = armed && !armedMap;
      button?.setAttribute('aria-pressed', String(world));
      if (button) button.textContent = world ? t('Choose its place') : t('Hotspot');
      if (!armedMap) context.hint?.(world ? t('Click the map to place a pin. Esc cancels.') : null);
      syncCloserPlacement();
      context.placingChanged?.();
    }

    /* The outline being drawn, for whichever map shows it. */
    function syncDraft() {
      state.hotspotAreaDraft = draft?.shape === 'area'
        ? { points: draft.area.map(point => [...point]), map: draft.map || null } : null;
      context.placingChanged?.();
      context.redraw?.(draft?.map || null);
    }

    function setDrawing(on) {
      drawing = Boolean(on && draft?.shape === 'area');
      if (!draft?.map) {
        context.hint?.(drawing ? t('Click the map to add points to the outline · Escape stops') : null);
      }
      syncCloserPlacement();
      context.placingChanged?.();
    }

    function close() {
      const host = draft?.host;
      draft = null;
      setDrawing(false);
      syncDraft();
      if (host) host.replaceChildren();
      else if (node('hotspot-editor')) context.closeCard?.();
    }

    function choicesFor(kind) {
      return (data?.choices?.[kind] || []);
    }

    function sameTarget(a, b) {
      return JSON.stringify(a) === JSON.stringify(b);
    }

    /* The editor is drawn in the World map's place card, which already
       shares the right edge with the other map panels, or in the host a
       working map gives it. */
    function field(tag, attrs, parent) {
      const el = doc.createElement(tag);
      for (const [key, value] of Object.entries(attrs)) {
        if (key === 'text') el.textContent = value; else el.setAttribute(key, value);
      }
      parent.append(el);
      return el;
    }

    // The empty first option is no choice: Number('') would name the first.
    const chosenOf = (options, select) => (select?.value ? options[Number(select.value)] : undefined);

    function place(lat, lon) {
      return `${decimalText(Math.abs(lat).toFixed(2))}°${lat >= 0 ? 'N' : 'S'} · ${decimalText(Math.abs(lon).toFixed(2))}°${lon >= 0 ? 'E' : 'W'}`;
    }

    /* What the form says now, kept in the draft before the form is redrawn. */
    function capture() {
      if (!draft || !node('hotspot-editor')) return;
      draft.label = node('hotspot-label')?.value ?? draft.label;
      draft.note = node('hotspot-note')?.value ?? draft.note;
      const chosen = chosenOf(choicesFor(draft.kind), node('hotspot-target'));
      if (chosen) draft.target = chosen;
    }

    function render() {
      const body = draft?.host || node('lore-feature-body');
      if (!body || !draft) return;
      if (!draft.host) {
        node('lore-feature-kind').textContent = t('Hotspot');
        node('lore-feature-name').textContent = draft.id ? t('Edit hotspot') : t('New hotspot');
      }
      body.replaceChildren();
      // While an outline is drawn the form folds to its drawing tools, so on
      // a narrow screen the card stops covering the map being clicked.
      const outlining = drawing && draft.shape === 'area';
      const form = field('form', { id: 'hotspot-editor', class: `hotspot-editor${outlining ? ' is-outlining' : ''}` }, body);
      form.addEventListener('submit', event => { event.preventDefault(); save(); });
      if (draft.host) field('h4', { text: t(draft.id ? 'Edit hotspot' : 'New hotspot') }, form);
      field('p', { class: 'lore-feature-meta', text: draft.shape === 'area'
        ? t(draft.area.length === 1 ? 'An area of {count} point' : 'An area of {count} points', { count: draft.area.length })
        : place(draft.lat, draft.lon) }, form);
      const labelRow = field('label', { text: `${t('Label')} ` }, form);
      const label = field('input', { id: 'hotspot-label', type: 'text', maxlength: '80', autocomplete: 'off' }, labelRow);
      label.value = draft.label || '';
      const shapeRow = field('label', { text: `${t('Shape')} ` }, form);
      const shape = field('select', { id: 'hotspot-shape' }, shapeRow);
      for (const [value, text] of SHAPES) shape.append(new Option(t(text), value));
      shape.value = draft.shape;
      shape.addEventListener('change', () => {
        capture();
        draft.shape = shape.value;
        if (draft.shape === 'area' && !draft.area.length) draft.area = [[draft.lon, draft.lat]];
        setDrawing(draft.shape === 'area');
        syncDraft();
        render();
        status(draft.shape === 'area'
          ? 'Click the map to outline the area. Each click adds a point.' : '');
        node('hotspot-shape')?.focus();
      });
      if (draft.shape === 'area') {
        const tools = field('div', { class: 'hotspot-area-tools' }, form);
        field('span', { id: 'hotspot-area-count', text: t(draft.area.length === 1 ? '{count} point' : '{count} points', {count:draft.area.length}) }, tools);
        const drawButton = field('button', { type: 'button', id: 'hotspot-area-draw', class: 'btn btn-ghost btn-sm',
          'aria-pressed': String(drawing), text: t(drawing ? 'Done' : 'Add points') }, tools);
        drawButton.addEventListener('click', () => { capture(); setDrawing(!drawing); render(); });
        const undo = field('button', { type: 'button', id: 'hotspot-area-undo', class: 'btn btn-ghost btn-sm',
          text: t('Undo last point') }, tools);
        undo.disabled = !draft.area.length;
        undo.addEventListener('click', () => {
          capture(); draft.area.pop(); syncDraft(); render();
        });
      }
      const kindRow = field('label', { text: `${t('Opens')} ` }, form);
      const kind = field('select', { id: 'hotspot-kind' }, kindRow);
      for (const [value, text] of KINDS) kind.append(new Option(t(text), value));
      kind.value = draft.kind;
      kind.addEventListener('change', () => {
        capture(); draft.kind = kind.value; draft.target = null;
        render(); node('hotspot-kind')?.focus();
      });
      const targetRow = field('label', { text: `${t('Destination')} ` }, form);
      const target = field('select', { id: 'hotspot-target' }, targetRow);
      const options = choicesFor(draft.kind);
      if (!options.length) target.append(new Option(t('Nothing of this kind yet'), ''));
      // Several destinations: the author chooses. The first of a thousand
      // pages in the alphabet is never the one a new pin is about.
      else if (options.length > 1) target.append(new Option(t('Choose a destination'), ''));
      options.forEach((choice, index) => target.append(new Option(describeTarget(choice), String(index))));
      const current = options.findIndex(choice => sameTarget(choice, draft.target));
      target.value = current >= 0 ? String(current) : (options.length === 1 ? '0' : '');
      const preview = field('output', { id:'hotspot-link-preview', class:'lore-feature-meta' }, form);
      const update = () => {
        const destination = chosenOf(options, target);
        preview.textContent = destination
          ? (label.value.trim() || place(draft.lat,draft.lon)) + ' → ' + t(kind.selectedOptions[0].textContent)
            + ' · ' + describeTarget(destination)
          : t(options.length ? 'Choose what it opens.' : 'Nothing of this kind yet');
      };
      target.addEventListener('change', update);
      label.addEventListener('input', update);
      update();
      const noteRow = field('label', { text: `${t('Note (optional)')} ` }, form);
      const noteBox = field('textarea', { id: 'hotspot-note', rows: '2', maxlength: '500' }, noteRow);
      noteBox.value = draft.note || '';
      field('p', { id: 'hotspot-editor-status', role: 'status', text: note }, form);
      const actions = field('div', { class: 'lore-feature-actions' }, form);
      const saveButton = field('button', { type: 'submit', class: 'btn btn-primary btn-sm', text: t('Save hotspot') }, actions);
      saveButton.disabled = busy || !options.length;
      field('button', { type: 'button', class: 'btn btn-ghost btn-sm', text: t('Cancel') }, actions)
        .addEventListener('click', close);
      if (draft.id) {
        field('button', { type: 'button', class: 'btn btn-ghost btn-sm', text: t('Remove hotspot') }, actions)
          .addEventListener('click', remove);
      }
      if (!draft.host) context.showCard?.();
    }

    function addPoint(lat, lon) {
      if (draft.area.length >= MAX_AREA_POINTS) {
        status(t('An area has at most {count} points.', { count: MAX_AREA_POINTS }));
        return;
      }
      capture();
      draft.area.push([Number(lon.toFixed(5)), Number(lat.toFixed(5))]);
      syncDraft();
      render();
      status(crossesDateLine(draft.area)
        ? 'An area cannot cross the date line (180°). Undo that point and keep to one side.'
        : draft.area.length === 1 ? t('1 point · keep clicking, then save.') : t('{count} points · keep clicking, then save.', { count: draft.area.length }));
    }

    /* A click on a map while this module is placing: a new hotspot there,
       or the next point of the outline being drawn. */
    async function placeAt(lat, lon, options = {}) {
      if (drawing && draft) {
        if ((options.map || null) === (draft.map || null)) addPoint(lat, lon);
        return;
      }
      const map = options.map || armedMap || null;
      setArmed(false);
      try { await load(); } catch (error) { context.announce?.('failed', error.message); return; }
      draft = { id: null, label: '', lat, lon, kind: 'scene', target: null, note: '',
        shape: 'pin', area: [], map, host: options.host || null };
      if (!choicesFor('scene').length) {
        draft.kind = KINDS.map(([kind]) => kind).find(kind => choicesFor(kind).length) || 'scene';
      }
      syncDraft();
      render();
      status('Name it and choose what it opens. Choose An area to outline it instead.');
      node('hotspot-label')?.focus();
    }

    async function edit(pinId, options = {}) {
      try { await load(); } catch (error) { context.announce?.('failed', error.message); return; }
      const pin = data.pins.find(row => row.id === pinId);
      if (!pin) return;
      draft = { ...pin, kind: pin.target.kind, shape: pin.area ? 'area' : 'pin',
        area: (pin.area || []).map(point => [...point]), map: pin.map || null, host: options.host || null };
      setDrawing(false);
      syncDraft();
      render();
      status(pin.available ? '' : 'Its destination has gone; choose another to keep it working.');
      node('hotspot-label')?.focus();
    }

    /* A regional map's hotspot, read in the map's own side panel. */
    async function show(pinId, host) {
      if (!host) return;
      try { await load(); } catch (error) { context.announce?.('failed', error.message); return; }
      const pin = data.pins.find(row => row.id === pinId);
      if (!pin) return;
      if (draft) close();
      host.replaceChildren();
      const card = field('div', { class: 'hotspot-card', 'data-hotspot': pin.id }, host);
      field('h4', { text: pin.label }, card);
      field('p', { class: 'lore-feature-meta', text: t(pin.area
        ? (pin.map ? 'Area on this working map' : 'Area on the World map')
        : (pin.map ? 'Pin on this working map' : 'Pin on the World map')) }, card);
      field('p', { text: pin.note || t('Opens {view}.', { view: describeTarget(pin.target) }) }, card);
      if (!pin.available) field('p', { class: 'hotspot-gone', text: t('Its destination has gone. Edit the hotspot to choose another.') }, card);
      const actions = field('div', { class: 'lore-feature-actions' }, card);
      const opens = OPENS[pin.target.kind] || 'Open';
      const open_ = field('button', { type: 'button', class: 'btn btn-primary btn-sm', 'data-hotspot-open': pin.id, text: t(opens) }, actions);
      open_.disabled = !pin.available;
      open_.addEventListener('click', () => open(pin.target, pin.available));
      field('button', { type: 'button', class: 'btn btn-ghost btn-sm', 'data-hotspot-edit': pin.id, text: t('Edit hotspot') }, actions)
        .addEventListener('click', () => edit(pin.id, { host }));
      field('button', { type: 'button', class: 'btn btn-ghost btn-sm', text: t('Close') }, actions)
        .addEventListener('click', () => host.replaceChildren());
    }

    async function save() {
      if (!draft || busy) return;
      capture();
      const label = (draft.label || '').trim();
      const chosen = chosenOf(choicesFor(node('hotspot-kind').value), node('hotspot-target'));
      if (!label) { status('Give the hotspot a label.'); node('hotspot-label').focus(); return; }
      if (!chosen) { status('Choose what it opens.'); node('hotspot-target').focus(); return; }
      const area = draft.shape === 'area' ? draft.area : null;
      if (area && area.length < 3) { status('An area needs at least three points. Click the map to add them.'); return; }
      if (area && crossesDateLine(area)) { status('An area cannot cross the date line (180°). Undo points until it keeps to one side.'); return; }
      const at = area ? anchor(area) : { lat: draft.lat, lon: draft.lon };
      const pin = { id: draft.id || `hotspot_${Date.now().toString(36)}`, label,
        lat: Number(at.lat.toFixed(6)), lon: Number(at.lon.toFixed(6)), target: chosen };
      const note = (draft.note || '').trim();
      if (note) pin.note = note;
      if (area) pin.area = area;
      if (draft.map) pin.map = draft.map;
      const pins = draft.id ? data.pins.map(row => (row.id === draft.id ? pin : strip(row)))
        : [...data.pins.map(strip), pin];
      // The form is not redrawn until the save settles: the button the
      // author pressed stays where it is and carries the spinner.
      busy = true;
      setDrawing(false);
      try {
        await trackWork(() => persist(pins), {
          control: node('hotspot-editor')?.querySelector('button[type="submit"]'),
          working: 'Saving…', region: node('hotspot-editor'),
          notice: { title: 'Still saving the hotspot',
            detail: 'The map is redrawn once the hotspot is written.' } });
        busy = false;
        close();
        context.announce?.('completed', t('Hotspot “{label}” saved.', { label }));
      } catch (error) {
        status(error.message);
      } finally { busy = false; if (draft) render(); }
    }

    function strip(row) {
      const { available, ...pin } = row;
      return pin;
    }

    async function remove(event) {
      if (!draft?.id || busy) return;
      busy = true;
      try {
        await trackWork(() => persist(data.pins.filter(row => row.id !== draft.id).map(strip)), {
          control: event?.currentTarget, working: 'Removing…', region: node('hotspot-editor'),
          notice: { title: 'Still removing the hotspot',
            detail: 'The map is redrawn once the hotspot is gone.' } });
        close();
        context.announce?.('completed', t('Hotspot removed.'));
      } catch (error) { status(error.message); } finally { busy = false; }
    }

    function open(target, available = true) {
      if (!target) return;
      if (!available) {
        context.announce?.('unavailable', t('Its destination has gone. Edit the hotspot to choose another.'));
        return;
      }
      if (target.kind === 'scene') {
        context.navigate?.(`/scene-studio.html?scene=${encodeURIComponent(target.id)}`);
      } else if (target.kind === 'view') {
        // Scene Studio opens the scene and then looks the way the viewpoint says.
        context.navigate?.(`/scene-studio.html?${new URLSearchParams({ scene: target.scene.id, view: target.view })}`);
      } else if (target.kind === 'attachment') {
        // A kept file is downloaded, never shown inside the app.
        const link = doc.createElement('a');
        link.href = `/api/worlds/${encodeURIComponent(state.activeWorldId)}/file/${target.path.split('/').map(encodeURIComponent).join('/')}`;
        link.download = target.name;
        doc.body.append(link); link.click(); link.remove();
      } else if (target.kind === 'article') {
        context.openArticle?.(target);
      } else if (target.kind === 'chapter') {
        context.openChapter?.(target.book, target.chapter);
      }
    }

    /* The hotspots a map shows: the World map's own, and on a regional map
       its own with the World map's. */
    function pinsFor(map = null) {
      return (data?.pins || []).filter(pin => !pin.map || pin.map === map)
        .filter(pin => map || !pin.map);
    }

    function init() {
      node('btn-add-hotspot')?.addEventListener('click', () => setArmed(!armed));
      doc.addEventListener('cartovox:own-map', () => {
        if (placingOnCloser) {
          setArmed(false);
          setDrawing(false);
        } else {
          syncCloserPlacement();
        }
      });
      // Closing the place card mid-edit leaves nothing drawing behind it.
      node('btn-close-lore-feature')?.addEventListener('click', () => {
        if (draft && !draft.host) { draft = null; setDrawing(false); syncDraft(); }
      });
      doc.addEventListener('keydown', event => {
        if (event.key !== 'Escape') return;
        if (event.defaultPrevented || event.target?.closest?.('.map-panel-menu, dialog[open]')) return;
        if (placingOnCloser || drawing || armed) event.preventDefault();
        if (drawing) { setDrawing(false); if (draft) render(); status('Outline paused. Add points to carry on, or save.'); }
        else if (armed) setArmed(false);
      }, true);
    }

    return { init, load, placeAt, edit, show, open, close, setArmed, pinsFor,
      isArmed: () => armed || drawing,
      armedFor: () => (drawing ? (draft?.map || null) : armedMap),
      isDrawing: () => drawing,
      editing: () => Boolean(draft), url };
  }

  return { create, describeTarget, anchor, contains, crossesDateLine, OPENS };
}));
