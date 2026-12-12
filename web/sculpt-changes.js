/* CartoVox — what the pending Sculpt edits change, drawn so it can be seen.

   A tester (29 October 2026): "even the sculpt is so low res now i cant
   tell when theres something new painted". The live terrain is the world's
   cells (sculpt-live.js); a new stroke blurred into the old ground. Over it
   this draws, for every pending edit and the stroke being painted:

   * Crisp vectors (#sculpt-change-outline): each stroke's path, and where
     the ground changes -- a line round the raised ground and one round the
     lowered -- traced between the cells, so its edge is a line of the same
     width at any zoom and in any projection.
   * The changed ground again at the screen's resolution
     (#sculpt-fine-layer), in tiles refined off the page's thread
     (sculpt-fine-patch.js, sculpt-fine-worker.js): the relief in the live
     terrain's colours, or, over a map in another view, the light and shadow
     the edit adds; with a "changed here" hatch, or a heat colour by metres.
     Only the tiles a stroke changes are drawn again while it is painted.
   * A bar on the map: how many edits are pending, Show on map, Before (or
     hold B) to see the map without them, and Heat.

   When the edits are applied, all of it fades out. It adds layers and never
   moves the map's own: the base map, its sharper tiles and the live terrain
   are drawn as before underneath. */
(function attachAtlasSculptChanges(root, factory) {
  'use strict';
  const api = Object.freeze(factory(root));
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasSculptChanges = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function sculptChanges(root) {
  'use strict';
  // A figure as the reader's language writes it (web/formatting.js): an
  // English interface keeps the device's own, as toLocaleString() wrote it.
  const deviceNumber = (value, options) => (globalThis.AtlasFormatting?.localeString
    ?? ((number, given) => number.toLocaleString(undefined, given)))(value, options, null);

  const SVG = 'http://www.w3.org/2000/svg';
  /* While a stroke is painted, the layers follow it at most this often. */
  const REFRESH_MS = 90;
  /* A zoom or pan must rest this long before the fine tiles are drawn for
     it (the live terrain's own settle, editor.js LIVE_DETAIL_SETTLE_MS). */
  const SETTLE_MS = 180;
  const FADE_MS = 900;
  /* The outline is traced where the change passes this share of the
     largest change, and never under a metre. */
  const OUTLINE_SHARE = 0.03;
  const OUTLINE_FLOOR_M = 1;
  const HEAT_KEY = 'cartovox.sculptChangeHeat';
  /* Content colours, as the live terrain's Change view and the brush draw
     them: warm where ground rises, cool where it sinks. */
  const RAISED_INK = '#f3a24f';
  const LOWERED_INK = '#54b7df';
  const CASING_INK = 'rgba(10, 12, 16, 0.78)';
  const PATH_INK = '#fff4dc';
  /* Line widths and dashes in screen pixels, whatever the zoom: the map is
     zoomed by scaling its layers, so they are divided by the zoom. */
  const LINES = Object.freeze({
    'sculpt-change-casing': { width: 3.2 },
    'sculpt-change-edge': { width: 1.6, before: [4, 3] },
    'sculpt-change-path': { width: 1.4, dash: [6, 4] },
  });

  function t(key, values = {}) {
    const said = root.AtlasInterfaceLanguage?.t?.(key, values);
    return said ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  }

  class SculptChanges {
    constructor(options = {}) {
      this.editor = options.editor;
      this.doc = options.document || root.document;
      this.patch = options.patch || root.AtlasSculptFinePatch;
      this.tiles = new Map();
      this.worker = null;
      this.job = null;
      this.jobId = 0;
      this.queued = false;
      this.before = false;
      this.held = false;
      this.mark = this.readHeat() ? 'heat' : 'hatch';
      this.timer = 0;
      this.settleTimer = 0;
      this.fadeTimer = 0;
      this.lastRefresh = 0;
      this.shown = false;
      this.bounds = null;
      this.disposed = false;
      this.listeners = [];
      this.build();
    }

    /* ----- the layers and the bar ------------------------------------- */

    build() {
      const doc = this.doc;
      const container = doc?.getElementById('map-container');
      const viewport = doc?.getElementById('map-viewport');
      if (!container || !viewport) return;
      this.layer = doc.getElementById('sculpt-fine-layer') || doc.createElement('div');
      this.layer.id = 'sculpt-fine-layer';
      this.layer.className = 'sculpt-fine-layer hidden';
      this.layer.setAttribute('aria-hidden', 'true');
      const detail = doc.getElementById('sculpt-live-detail');
      if (detail) detail.after(this.layer); else container.append(this.layer);
      this.outline = doc.getElementById('sculpt-change-outline') || doc.createElementNS(SVG, 'svg');
      this.outline.id = 'sculpt-change-outline';
      this.outline.setAttribute('class', 'sculpt-change-outline hidden');
      this.outline.setAttribute('preserveAspectRatio', 'none');
      this.outline.setAttribute('role', 'img');
      this.outline.dataset.i18nAttrs = 'aria-label';
      this.outline.setAttribute('aria-label', t('Where the pending edits change the ground'));
      container.append(this.outline);

      this.bar = doc.getElementById('sculpt-change-bar') || doc.createElement('div');
      this.bar.id = 'sculpt-change-bar';
      this.bar.className = 'sculpt-change-bar';
      this.bar.hidden = true;
      this.bar.setAttribute('role', 'group');
      this.bar.dataset.i18nAttrs = 'aria-label';
      this.bar.setAttribute('aria-label', t('Pending edits on the map'));
      this.count = doc.createElement('span');
      this.count.className = 'sculpt-change-count';
      this.count.setAttribute('role', 'status');
      this.showButton = this.button('sculpt-change-show', 'Show on map',
        'Frame every pending edit on the map');
      this.beforeButton = this.button('sculpt-change-before', 'Before',
        'The map without your pending edits. Hold B to look for a moment.');
      this.beforeButton.setAttribute('aria-pressed', 'false');
      const heat = doc.createElement('label');
      heat.className = 'sculpt-change-heat';
      this.heatInput = doc.createElement('input');
      this.heatInput.type = 'checkbox';
      this.heatInput.id = 'sculpt-change-heat';
      this.heatInput.checked = this.mark === 'heat';
      const heatText = doc.createElement('span');
      heatText.dataset.i18n = 'Heat by metres';
      heatText.textContent = t('Heat by metres');
      heat.dataset.i18nAttrs = 'title';
      heat.title = t('Colour the changed ground by how many metres it moved');
      heat.append(this.heatInput, heatText);
      // What the lines on the map are: a tester asked what "the yellow and
      // blue" round a drawn island were.
      const key = doc.createElement('span');
      key.className = 'sculpt-change-key';
      key.dataset.i18nAttrs = 'title';
      key.title = t('The pending edits measured against the saved map: orange rings ground they raise, blue ground they lower, and dashed lines are the paths of painted strokes');
      for (const [label, ink, dashed] of [['Raised', RAISED_INK, false], ['Lowered', LOWERED_INK, false],
        ['Stroke path', PATH_INK, true]]) {
        const item = doc.createElement('span');
        item.className = 'sculpt-change-key-item';
        const swatch = doc.createElement('i');
        swatch.className = 'sculpt-change-swatch';
        swatch.setAttribute('aria-hidden', 'true');
        swatch.style.borderTopColor = ink;
        swatch.style.borderTopStyle = dashed ? 'dashed' : 'solid';
        const text = doc.createElement('span');
        text.dataset.i18n = label;
        text.textContent = t(label);
        item.append(swatch, text);
        key.append(item);
      }
      this.bar.replaceChildren(this.count, key, this.showButton, this.beforeButton, heat);
      viewport.append(this.bar);

      this.listen(this.showButton, 'click', () => this.showOnMap());
      this.listen(this.beforeButton, 'click', () => {
        this.held = false;
        this.setBefore(!this.before);
      });
      this.listen(this.heatInput, 'change', () => {
        this.mark = this.heatInput.checked ? 'heat' : 'hatch';
        this.writeHeat(this.mark === 'heat');
        this.refresh();
      });
      // Caught on the way down: on the map B alone opens the map library
      // (atlas-command.js), but with the Sculptor's edits pending it is
      // the comparison.
      this.listen(root, 'keydown', event => this.handleKey(event, true), true);
      this.listen(root, 'keyup', event => this.handleKey(event, false), true);
      this.listen(root, 'blur', () => { if (this.held) { this.held = false; this.setBefore(false); } });
      // A press on the map paints the ground with its edits: never on the
      // ground without them.
      this.listen(container, 'pointerdown', () => { if (this.before) { this.held = false; this.setBefore(false); } }, true);
      this.listen(doc, 'cartovox:map-moved', () => {
        if (this.shown) this.fitOutline();
        this.scaleLines();
        this.settleLater();
      });
      this.listen(doc, 'cartovox:map-turned', () => this.refresh());
    }

    button(id, label, tip) {
      const button = this.doc.createElement('button');
      button.type = 'button';
      button.id = id;
      button.className = 'btn btn-ghost btn-sm';
      button.dataset.i18n = label;
      button.textContent = t(label);
      button.dataset.i18nAttrs = 'title';
      button.title = t(tip);
      return button;
    }

    listen(target, type, callback, capture = false) {
      if (!target?.addEventListener) return;
      target.addEventListener(type, callback, capture);
      this.listeners.push([target, type, callback, capture]);
    }

    readHeat() {
      try { return root.localStorage?.getItem(HEAT_KEY) === '1'; } catch (_) { return false; }
    }

    writeHeat(on) {
      try { root.localStorage?.setItem(HEAT_KEY, on ? '1' : '0'); } catch (_) { /* private mode */ }
    }

    dispose() {
      this.disposed = true;
      for (const [target, type, callback, capture] of this.listeners) {
        target.removeEventListener(type, callback, capture);
      }
      this.listeners = [];
      for (const timer of [this.timer, this.settleTimer, this.fadeTimer]) if (timer) root.clearTimeout(timer);
      this.worker?.terminate?.();
      this.worker = null;
      this.clearTiles();
      this.layer?.remove();
      this.outline?.remove();
      this.bar?.remove();
    }

    /* ----- what is pending -------------------------------------------- */

    get live() { return this.editor?.live || null; }

    /** The pending edits the bar counts: ground, regions, pins, removals. */
    pendingCount() {
      const pending = this.editor?.pendingEdits || {};
      return ['elevation_nudges', 'region_briefs', 'custom_pois', 'feature_removals']
        .reduce((sum, bucket) => sum + (pending[bucket] || []).filter(row => row?.enabled !== false).length, 0);
    }

    /** Whether the edits are drawn at all: the Sculptor is open on the
        World map with its preview on, and something is pending. */
    active() {
      const editor = this.editor;
      if (!editor || this.disposed || !editor.previewVisible) return false;
      if (!editor.sculptorOpen?.()) return false;
      return this.pendingCount() > 0 || Boolean(this.live?.stroke);
    }

    /** The layers follow the edits: now, or at most every REFRESH_MS while
        a stroke is painted. */
    sync() {
      if (this.disposed) return;
      if (this.timer) return;
      const wait = Math.max(0, REFRESH_MS - (Date.now() - this.lastRefresh));
      this.timer = root.setTimeout(() => {
        this.timer = 0;
        this.refresh();
      }, this.live?.stroke ? wait : 0);
    }

    settleLater() {
      if (this.settleTimer) root.clearTimeout(this.settleTimer);
      this.settleTimer = root.setTimeout(() => {
        this.settleTimer = 0;
        this.refresh();
      }, SETTLE_MS);
    }

    refresh() {
      if (this.disposed || !this.layer) return;
      this.lastRefresh = Date.now();
      const active = this.active();
      const count = this.pendingCount();
      this.syncBar(active ? count : 0);
      const live = this.live;
      if (!active || !live?.ready) {
        // Applied (or discarded): what was drawn fades rather than blinks.
        if (this.shown && !active && this.editor?.sculptorOpen?.() && this.editor.previewVisible) this.fadeOut();
        else this.hide();
        if (this.before) this.setBefore(false);
        return;
      }
      if (this.fadeTimer) { root.clearTimeout(this.fadeTimer); this.fadeTimer = 0; }
      const plate = this.editor.plateRect?.();
      if (!plate) return;
      this.layer.style.left = `${plate.left}px`;
      this.layer.style.top = `${plate.top}px`;
      this.layer.style.width = `${plate.width}px`;
      this.layer.style.height = `${plate.height}px`;
      this.fitOutline(plate);
      for (const element of [this.layer, this.outline]) element.classList.remove('is-fading');
      const { w, h } = live.grid;
      const field = live.current();
      const changed = this.patch.changedTiles(w, h, live.saved, field);
      this.drawOutline(plate, changed, field);
      this.drawFine(plate, changed, field);
      this.shown = true;
      this.outline.classList.remove('hidden');
    }

    syncBar(count) {
      if (!this.bar) return;
      this.bar.hidden = !count;
      if (!count) return;
      this.count.textContent = count === 1 ? t('1 pending edit, outlined on the map')
        : t('{count} pending edits, outlined on the map', { count: deviceNumber(count) });
      this.count.dataset.count = String(count);
    }

    hide() {
      this.shown = false;
      this.bounds = null;
      this.outline?.classList.add('hidden');
      this.layer?.classList.add('hidden');
      if (this.outline) this.outline.replaceChildren();
      this.clearTiles();
    }

    fadeOut() {
      if (this.fadeTimer) return;
      this.outline.classList.add('is-fading');
      this.layer.classList.add('is-fading');
      this.fadeTimer = root.setTimeout(() => {
        this.fadeTimer = 0;
        this.outline.classList.remove('is-fading');
        this.layer.classList.remove('is-fading');
        this.hide();
      }, FADE_MS);
    }

    /* ----- the vectors -------------------------------------------------- */

    drawOutline(plate, changed, field) {
      const live = this.live;
      const { w, h } = live.grid;
      const geometry = root.AtlasMapGeometry;
      const local = { left: 0, top: 0, width: plate.width, height: plate.height };
      this.outline.setAttribute('viewBox', `0 0 ${plate.width.toFixed(3)} ${plate.height.toFixed(3)}`);
      // The changed cells' box, a cell wider, and the largest change.
      let raised = 0;
      let lowered = 0;
      let box = null;
      const T = this.patch.TILE;
      for (const tile of changed.values()) {
        raised = Math.max(raised, tile.raised);
        lowered = Math.max(lowered, tile.lowered);
        const r0 = tile.tr * T - 1;
        const r1 = Math.min(h - 1, (tile.tr + 1) * T);
        const c0 = tile.tc * T - 1;
        const c1 = Math.min(w - 1, (tile.tc + 1) * T);
        box = box ? { r0: Math.min(box.r0, r0), r1: Math.max(box.r1, r1),
          c0: Math.min(box.c0, c0), c1: Math.max(box.c1, c1) } : { r0, r1, c0, c1 };
      }
      const toPoint = (u, v) => geometry.latLonToPoint(local,
        90 - (v + 0.5) * 180 / h, -180 + (u + 0.5) * 360 / w);
      const lens = live.grid.sheet ? null : globalThis.AtlasMapProjection;
      const torn = (u0, v0, u1, v1) => Boolean(lens?.isActive?.() && lens.activeTears?.(
        -180 + (u0 + 0.5) * 360 / w, 90 - (v0 + 0.5) * 180 / h,
        -180 + (u1 + 0.5) * 360 / w, 90 - (v1 + 0.5) * 180 / h));
      const parts = [];
      const bounds = [];
      for (const [sign, largest, ink, kind] of [[1, raised, RAISED_INK, 'raised'], [-1, lowered, LOWERED_INK, 'lowered']]) {
        if (!box || largest <= OUTLINE_FLOOR_M) continue;
        const level = Math.max(OUTLINE_FLOOR_M, largest * OUTLINE_SHARE);
        const segments = this.patch.contourSegments(w, h, live.saved, field, level, sign, box);
        let d = '';
        for (let k = 0; k < segments.length; k += 4) {
          const a = toPoint(segments[k], segments[k + 1]);
          const b = toPoint(segments[k + 2], segments[k + 3]);
          // A piece across a turned sheet's seam is not on the ground, nor
          // one over a butterfly's or the icosahedron's cut.
          if (Math.abs(a.x - b.x) > plate.width / 2) continue;
          if (torn(segments[k], segments[k + 1], segments[k + 2], segments[k + 3])) continue;
          d += `M${a.x.toFixed(2)} ${a.y.toFixed(2)}L${b.x.toFixed(2)} ${b.y.toFixed(2)}`;
          bounds.push(a, b);
        }
        if (!d) continue;
        parts.push(`<path class="sculpt-change-casing" d="${d}" stroke="${CASING_INK}"></path>`
          + `<path class="sculpt-change-edge is-${kind}" d="${d}" stroke="${ink}"></path>`);
      }
      // Each stroke's path, the one being painted included.
      const strokes = (this.editor.pendingEdits?.elevation_nudges || [])
        .filter(op => op?.enabled !== false && op.mode === 'stroke' && Array.isArray(op.path))
        .map(op => op.path);
      if (live.stroke?.nodes?.length) strokes.push(live.stroke.nodes);
      for (const path of strokes) {
        const nodes = path.map(node => ({ lat: Number(node.lat), lon: Number(node.lon) }))
          .filter(node => Number.isFinite(node.lat) && Number.isFinite(node.lon));
        if (nodes.length < 2) continue;
        for (const segment of geometry.greatCircleSegments(nodes, 0.75)) {
          const points = segment.map(node => geometry.latLonToPoint(local, node.lat, node.lon));
          const d = points.map((point, index) => `${index ? 'L' : 'M'}${point.x.toFixed(2)} ${point.y.toFixed(2)}`).join('');
          parts.push(`<path class="sculpt-change-path" d="${d}" stroke="${PATH_INK}"></path>`);
          bounds.push(...points);
        }
      }
      // Pins, removals and regions have places of their own.
      const pending = this.editor.pendingEdits || {};
      for (const row of [...(pending.elevation_nudges || []), ...(pending.region_briefs || []),
        ...(pending.custom_pois || []), ...(pending.feature_removals || [])]) {
        const lat = Number(row?.lat ?? row?.latitude);
        const lon = Number(row?.lon ?? row?.longitude);
        if (Number.isFinite(lat) && Number.isFinite(lon)) bounds.push(geometry.latLonToPoint(local, lat, lon));
      }
      this.outline.innerHTML = parts.join('');
      this.scaleLines();
      this.bounds = bounds.length ? bounds.reduce((box2, point) => ({
        left: Math.min(box2.left, point.x), right: Math.max(box2.right, point.x),
        top: Math.min(box2.top, point.y), bottom: Math.max(box2.bottom, point.y),
      }), { left: Infinity, right: -Infinity, top: Infinity, bottom: -Infinity }) : null;
    }

    /** The outline laid out at its size on screen, so its lines are drawn
        at the screen's pixels at any zoom (map-geometry.js fitPlateOverlay). */
    fitOutline(plate = this.editor?.plateRect?.()) {
      if (!this.outline || !plate) return;
      const zoom = Number(root.AtlasEditorBridge?.state?.mapZoom) || 1;
      root.AtlasMapGeometry?.fitPlateOverlay?.(this.outline, plate, zoom);
    }

    /** Keep every line its width on screen at the map's zoom. */
    scaleLines() {
      if (!this.outline) return;
      const zoom = Number(root.AtlasEditorBridge?.state?.mapZoom) || 1;
      for (const path of this.outline.querySelectorAll('path')) {
        const line = LINES[path.getAttribute('class')?.split(' ')[0]];
        if (!line) continue;
        path.setAttribute('stroke-width', (line.width / zoom).toFixed(4));
        const dash = this.before && line.before ? line.before : line.dash;
        if (dash) path.setAttribute('stroke-dasharray', dash.map(value => (value / zoom).toFixed(3)).join(' '));
        else path.removeAttribute('stroke-dasharray');
      }
    }

    /** Frame every pending edit, in the view the author is reading. */
    showOnMap() {
      if (!this.bounds) this.refresh();
      const box = this.bounds;
      const plate = this.editor?.plateRect?.();
      const stage = this.doc.getElementById('map-container');
      const frame = root.AtlasEditorBridge?.frameMapPoint;
      if (!box || !plate || !stage || !frame) return false;
      const width = Math.max(box.right - box.left, 8);
      const height = Math.max(box.bottom - box.top, 8);
      const zoom = Math.max(1, Math.min(8, stage.clientWidth * 0.55 / width, stage.clientHeight * 0.55 / height));
      frame({ x: plate.left + (box.left + box.right) / 2, y: plate.top + (box.top + box.bottom) / 2 }, zoom);
      this.outline.classList.remove('is-pulse');
      // Restart the pulse that says "here".
      void this.outline.getBoundingClientRect();
      this.outline.classList.add('is-pulse');
      return true;
    }

    /* ----- before and after --------------------------------------------- */

    handleKey(event, down) {
      if (event.key !== 'b' && event.key !== 'B') return;
      if (down) {
        if (event.metaKey || event.ctrlKey || event.altKey || event.defaultPrevented) return;
        if (event.target?.closest?.('input, textarea, select, [contenteditable="true"]')) return;
        if (this.doc.querySelector('.modal:not(.hidden), .cmdk:not([hidden])')) return;
        if (!this.active() || this.editor?.gesture) return;
        event.preventDefault();
        event.stopPropagation();
        if (event.repeat || this.before) return;
        this.held = true;
        this.setBefore(true);
      } else if (this.held) {
        this.held = false;
        this.setBefore(false);
      }
    }

    setBefore(before) {
      const next = Boolean(before) && this.active();
      if (next === this.before) return;
      this.before = next;
      this.live?.setBefore?.(next);
      this.doc.getElementById('map-container')?.classList.toggle('is-sculpt-before', next);
      this.beforeButton?.setAttribute('aria-pressed', String(next));
      if (this.beforeButton) {
        const label = next ? 'After' : 'Before';
        this.beforeButton.dataset.i18n = label;
        this.beforeButton.textContent = t(label);
      }
      this.outline?.classList.toggle('is-before', next);
      this.scaleLines();
    }

    /* ----- the fine tiles ----------------------------------------------- */

    /** The sheet the map is drawn on: flat in longitude and latitude
        (turned or not), where a tile of cells is a rectangle; or a shaped
        projection, where its picture is warped onto the sheet. */
    sheet() {
      const projection = root.AtlasMapProjection;
      const centre = Number(projection?.centreLongitude?.() || 0);
      const id = this.live?.grid?.sheet ? 'equirectangular' : projection?.activeId?.() || 'equirectangular';
      return id === 'equirectangular' ? { flat: true, centre } : { flat: false, id, centre };
    }

    /** Where a tile lies on the sheet, as fractions of it: on a flat sheet
        its rectangle (and the copy a turned sheet's seam makes); on a shaped
        one the box round its outline. */
    tilePlace(tile, sheet) {
      const { w, h } = this.live.grid;
      const T = this.patch.TILE;
      const cols = Math.min(T, w - tile.tc * T);
      const rows = Math.min(T, h - tile.tr * T);
      if (sheet.flat) {
        let left = (tile.tc * T / w - sheet.centre / 360) % 1;
        if (left < 0) left += 1;
        const width = cols / w;
        return { x0: left, x1: left + width, y0: tile.tr * T / h, y1: (tile.tr * T + rows) / h,
          lefts: left + width > 1 ? [left, left - 1] : [left] };
      }
      const projection = root.AtlasMapProjection;
      const box = { x0: Infinity, x1: -Infinity, y0: Infinity, y1: -Infinity };
      const steps = 8;
      for (let k = 0; k <= steps; k += 1) {
        for (const [c, r] of [[cols * k / steps, 0], [cols * k / steps, rows], [0, rows * k / steps], [cols, rows * k / steps]]) {
          const lon = -180 + (tile.tc * T + c) * 360 / w;
          const lat = 90 - (tile.tr * T + r) * 180 / h;
          const point = projection?.activeToFraction?.(Math.min(179.999, Math.max(-179.999, lon)), lat);
          if (!point || !Number.isFinite(point.x)) continue;
          box.x0 = Math.min(box.x0, point.x); box.x1 = Math.max(box.x1, point.x);
          box.y0 = Math.min(box.y0, point.y); box.y1 = Math.max(box.y1, point.y);
        }
      }
      if (!(box.x1 > box.x0 && box.y1 > box.y0)) return null;
      return { ...box, lefts: [box.x0] };
    }

    /** Which changed tiles are on screen, where, and how many samples a
        cell: the resolution follows the zoom. Each is drawn at the
        screen's pixels over the part of it on screen (a tile a turned
        sheet's seam cuts is two of these). */
    plan(changed) {
      const sheet = this.sheet();
      const live = this.live;
      const image = this.doc.getElementById('active-map-img');
      const viewport = this.doc.getElementById('map-viewport');
      const geometry = root.AtlasMapGeometry;
      const screen = image && geometry?.geoRectForImage?.(image, root.AtlasEditorBridge?.currentGeoFrame?.() || null);
      if (!viewport || !screen || !(screen.width > 0 && screen.height > 0)) return null;
      const seen = viewport.getBoundingClientRect();
      const x0 = Math.max(0, (seen.left - screen.left) / screen.width);
      const x1 = Math.min(1, (seen.right - screen.left) / screen.width);
      const y0 = Math.max(0, (seen.top - screen.top) / screen.height);
      const y1 = Math.min(1, (seen.bottom - screen.top) / screen.height);
      const ratio = root.devicePixelRatio || 1;
      const items = [];
      for (const tile of changed.values()) {
        const place = this.tilePlace(tile, sheet);
        if (!place) continue;
        place.lefts.forEach((left, copy) => {
          const box = {
            x0: Math.max(left, x0), x1: Math.min(left + place.x1 - place.x0, x1),
            y0: Math.max(place.y0, y0), y1: Math.min(place.y1, y1),
          };
          if (!(box.x1 > box.x0 && box.y1 > box.y0)) return;
          const width = Math.max(1, Math.min(4096, Math.round((box.x1 - box.x0) * screen.width * ratio)));
          const height = Math.max(1, Math.min(4096, Math.round((box.y1 - box.y0) * screen.height * ratio)));
          items.push({ key: `${tile.key}:${copy}`, tile, box, warp: {
            flat: sheet.flat, id: sheet.id, centre: sheet.centre, ...box, width, height,
          } });
        });
      }
      const cellPx = screen.width / live.grid.w * ratio;
      const tiles = new Set(items.map(item => item.tile.key)).size;
      const s = this.patch.subsampleFor(cellPx, tiles);
      return { items, s, cellPx, hatchPx: Math.round(8 * ratio) };
    }

    drawFine(plate, changed) {
      const plan = this.plan(changed);
      // What was chosen, for a reader checking that it follows the zoom.
      this.lastPlan = plan ? { s: plan.s, cellPx: plan.cellPx, tiles: plan.items.length } : null;
      const view = this.editor.liveView === 'terrain' && this.editor.liveVisible?.() ? 'terrain' : 'overlay';
      if (!plan || plan.s < 2 || !plan.items.length) {
        this.clearTiles();
        this.layer.classList.add('hidden');
        return;
      }
      this.layer.classList.remove('hidden');
      const wanted = new Map();
      // An island's Exact shape turned on or off redraws its tiles.
      let edgeKey = 0;
      for (const char of JSON.stringify(this.exactEdges())) edgeKey = (edgeKey * 31 + char.charCodeAt(0)) >>> 0;
      for (const item of plan.items) {
        const { warp } = item;
        item.version = [item.tile.signature, plan.s, view, this.mark, plan.hatchPx, warp.width, warp.height,
          warp.x0.toFixed(6), warp.y0.toFixed(6), edgeKey].join('|');
        wanted.set(item.key, item);
      }
      // Tiles no longer changed, or off screen, go.
      for (const [key, drawn] of this.tiles) {
        if (!wanted.has(key)) { drawn.canvas.remove(); this.tiles.delete(key); }
      }
      for (const [key, item] of wanted) this.placeTile(key, item.box);
      const stale = [...wanted].filter(([key, item]) => this.tiles.get(key)?.version !== item.version
        && this.tiles.get(key)?.asked !== item.version).map(([, item]) => item);
      if (stale.length) this.request(stale, plan, view);
    }

    /** Make (or move) a tile's canvas over its box on the sheet. */
    placeTile(key, box) {
      let drawn = this.tiles.get(key);
      if (!drawn) {
        const canvas = this.doc.createElement('canvas');
        canvas.className = 'sculpt-fine-tile';
        canvas.dataset.tile = key;
        this.layer.append(canvas);
        drawn = { canvas, version: null, asked: null };
        this.tiles.set(key, drawn);
      }
      // A canvas whose picture is for another box would show the ground
      // in the wrong place until its new picture comes: it waits hidden.
      const next = [box.x0, box.y0, box.x1 - box.x0, box.y1 - box.y0].map(value => `${(value * 100).toFixed(5)}%`);
      if (drawn.box !== next.join()) {
        drawn.box = next.join();
        const style = drawn.canvas.style;
        [style.left, style.top, style.width, style.height] = next;
        drawn.canvas.hidden = true;
      }
    }

    request(items, plan, view) {
      const live = this.live;
      const source = {
        w: live.grid.w, h: live.grid.h, saved: live.saved, current: live.current(),
        lowWet: live.cells?.lowWet || null, dlonKm: live.grid.dlonKm, dlatKm: live.grid.dlatKm,
      };
      const worker = this.ensureWorker();
      // One job at a time: a stroke's next change waits for the last
      // picture rather than piling up behind it.
      if (worker && this.job) {
        this.queued = true;
        return;
      }
      const slices = items.map(({ key, tile, version, warp }) => {
        const slice = this.patch.sliceTile(source, tile.tr, tile.tc);
        slice.key = key;
        slice.signature = version;
        slice.warp = warp;
        this.tiles.get(key).asked = version;
        return slice;
      });
      const options = { view, mark: this.mark, hatchPx: plan.hatchPx, seed: 7, edges: this.exactEdges() };
      if (!worker) {
        for (const slice of slices) {
          const picture = this.patch.renderTile(slice, plan.s, options);
          this.adopt({ key: slice.key, signature: slice.signature, ...picture });
        }
        return;
      }
      const id = this.jobId += 1;
      this.job = id;
      worker.postMessage({ id, slices, s: plan.s, options },
        slices.flatMap(slice => [slice.before.buffer, slice.after.buffer, slice.wet.buffer, slice.kmEast.buffer]));
    }

    /** The outlines of the pending islands drawn with Exact shape
        (world/crisp_coasts.py): [{corners: [[lat, lon], ...], land}], their
        coasts drawn sample by sample on the fine patch. */
    exactEdges() {
      const engine = root.AtlasSculptEngine;
      const radiusKm = this.live?.grid?.radiusKm;
      if (!engine?.islandOutlines || !radiusKm) return [];
      const edges = [];
      for (const op of this.editor?.pendingEdits?.elevation_nudges || []) {
        if (op?.enabled === false || op?.crisp !== true || !engine.isOutlinedIsland(op)) continue;
        for (const loop of engine.islandOutlines(op, radiusKm)) {
          const corners = engine.polygonCorners(loop.points);
          if (corners) edges.push({ corners, land: loop.land });
        }
      }
      return edges;
    }

    ensureWorker() {
      if (this.worker === false || typeof root.Worker !== 'function') return null;
      if (this.worker) return this.worker;
      try {
        this.worker = new root.Worker('sculpt-fine-worker.js');
      } catch (_) {
        this.worker = false;
        return null;
      }
      this.worker.onmessage = event => {
        const { id, tiles } = event.data || {};
        if (id === this.job) this.job = null;
        for (const tile of tiles || []) this.adopt(tile);
        if (this.queued) { this.queued = false; this.refresh(); }
      };
      this.worker.onerror = () => {
        // Drawn on the page instead, as in a browser without workers.
        this.worker?.terminate?.();
        this.worker = false;
        this.job = null;
        for (const drawn of this.tiles.values()) drawn.asked = null;
        this.refresh();
      };
      return this.worker;
    }

    adopt(picture) {
      const drawn = this.tiles.get(picture.key);
      if (!drawn || drawn.asked !== picture.signature || this.disposed) return;
      const canvas = drawn.canvas;
      canvas.width = picture.width;
      canvas.height = picture.height;
      const context = canvas.getContext('2d');
      if (!context) return;
      const pixels = picture.pixels instanceof Uint8ClampedArray ? picture.pixels : new Uint8ClampedArray(picture.pixels);
      context.putImageData(new root.ImageData(pixels, picture.width, picture.height), 0, 0);
      canvas.hidden = false;
      drawn.version = picture.signature;
    }

    clearTiles() {
      for (const drawn of this.tiles.values()) drawn.canvas.remove();
      this.tiles.clear();
    }
  }

  /** Where a change raises and lowers the ground, by the rule the World
      map's outline follows (past OUTLINE_SHARE of the largest change and
      never under OUTLINE_FLOOR_M), as marching-squares segments in cells of
      a w x h grid, with the ink each is drawn in. Another map's preview (a
      continent's, continent-sculpt.js) outlines its pending edits so. */
  function changeContours(patch, w, h, saved, field) {
    let raised = 0;
    let lowered = 0;
    for (let i = 0; i < w * h; i += 1) {
      const change = field[i] - saved[i];
      if (change > raised) raised = change;
      else if (-change > lowered) lowered = -change;
    }
    const out = [];
    for (const [sign, largest, ink, kind] of [[1, raised, RAISED_INK, 'raised'], [-1, lowered, LOWERED_INK, 'lowered']]) {
      if (largest <= OUTLINE_FLOOR_M) continue;
      const level = Math.max(OUTLINE_FLOOR_M, largest * OUTLINE_SHARE);
      out.push({ kind, ink, segments: patch.contourSegments(w, h, saved, field, level, sign) });
    }
    return out;
  }

  return {
    SculptChanges, REFRESH_MS, FADE_MS, changeContours,
    INKS: Object.freeze({ raised: RAISED_INK, lowered: LOWERED_INK, casing: CASING_INK, path: PATH_INK }),
  };
}));
