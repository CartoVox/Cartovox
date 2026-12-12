/* CartoVox town plans on the World map, at their true size.

   Zoomed out, a settlement is its marker, as it always was. Zoomed in until
   the town itself is about eighty screen pixels across, its generated plan
   fades in over the marker -- streets, blocks, walls and buildings -- at its
   real size and place on the ground. Zoomed back out, it fades away again.

   "Real size" is the map's own metres at the town: two points a few hundred
   metres east and north of it are read through the same projection the
   pointer, the markers and the scale bar use, so a plan 7 km across covers
   the pixels the scale bar says 7 km covers, at that latitude, on that
   projection.

   Nothing is fetched while the map moves (Delta V11): the list of plans and
   a town's drawing are read once the map has settled. A plan is drawn once
   into a canvas at a power-of-two resolution for the zoom it is seen at, and
   the canvas sits inside the zoomed stage, so a pan or a zoom only moves it;
   each frame of a gesture does arithmetic on the towns in view and nothing
   else.

   The plans that already exist are drawn (world/town_plans.py): the city
   plans the world drew for its capitals and seats, any plan the author
   made in Settlement Studio from one of its places, and the author's own
   city documents (Delta V15), drawn from the document's districts through
   the city's paint layer in a worker (city-map-tiles.js, loaded the first
   time one is near). Every other town is sketched (CartoVox 1.0): the
   server plans it on its saved site as a city plan is planned, at a size
   its people set, and saves nothing, so the zoom runs on from the planet to
   any town's streets. A town without a plan of its own is still offered to
   the city builder. */
(function (root, factory) {
  'use strict';
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasTownPlans = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';
  const Helpers = typeof module !== 'undefined' && module.exports
    ? null : globalThis.AtlasHelpers;

  // A plan fades in once the town is this many screen pixels across, and
  // out again below the second: a gap, so a zoom resting near the line does
  // not flicker. Measured in the sandbox: under about 60 px the streets of a
  // capital are one smudge; at 80 the blocks and the wall read.
  const SHOW_PX = 80;
  const HIDE_PX = 64;
  // A settled view this close to showing a plan reads its drawing, so it is
  // ready by the time the author zooms the rest of the way.
  const PREFETCH_PX = 24;
  // How far in the map may zoom while it has towns to show: one screen pixel
  // two metres on the ground, where a house is a few pixels wide.
  const STREET_METRES_PER_PIXEL = 2;
  // A town with no plan is offered once a kilometre is this many pixels:
  // where a planned town of a kilometre or two would already be drawn.
  const OFFER_PIXELS_PER_KM = 40;
  // The largest side of one plan's canvas, and the canvases kept in all.
  const MAX_RASTER_SIDE = 4096;
  const CACHE_BYTES = 96 * 1024 * 1024;
  const SETTLE_MS = 200;
  const INDEX_STALE_MS = 30 * 1000;
  // The map's own deep zoom (map-workspace.js), below which nothing changes.
  const DEEP_ZOOM = 16;
  // An author's city is drawn in the city builder's style that suits the
  // World map's look (web/cartovox-city-art-styles.js FEATURED_STYLES).
  const CITY_STYLE_BY_LOOK = Object.freeze({
    parchment: 'engraved', vintage: 'engraved', classic: 'engraved', fantasy: 'adventure',
    illustrated: 'adventure', paper: 'ink-and-wash', ink_wash: 'ink-and-wash',
    tints: 'atlas-colour', tints_fine: 'atlas-colour', graphical: 'atlas-colour', minimal: 'atlas-colour',
    night: 'night', dusk: 'night', ember: 'night', aurora: 'night', blueprint: 'survey',
    woodcut: 'ink-and-wash', watercolour: 'adventure', portolan: 'engraved', admiralty: 'atlas-colour',
  });

  // The city plan sheets' palette (world/city_plans.py), so a town on the
  // map is the town on its sheet.
  const PALETTE = {
    ground: '#d6c7a6', street: '#e2d6b8', ink: '#3a2e22', inkSoft: '#60503c',
    wall: '#5c4e3c', plaza: '#ded0ac', keep: '#766856', temple: '#9c846e',
    water: '#92b2be', waterDeep: '#7094a6', field: '#cec496', fieldLine: '#b0a070',
    wood: '#768e5c',
    wards: {
      market: '#e1d4b4', townhouse: '#dbcdac', craft: '#d6c8a6', docks: '#d4c9b1',
      temple: '#e0d5ba', gentry: '#ddd2b4', toft: '#d7cea6', slum: '#d0c09f',
      open: '#dbcdac', green: '#96a870',
    },
    roofs: { tile: [170, 118, 92], slate: [150, 128, 110], thatch: [186, 156, 106],
      house: [170, 118, 92], temple: [156, 132, 110], keep: [118, 104, 86] },
  };

  /* Stage pixels (at zoom 1) per metre east and per metre south of a point,
     read through the active projection: the map's own metres there. `plate`
     is the world's rectangle in the stage's layout, and the point comes back
     in the stage's layout pixels too; null off the map. */
  function localFrame(geometry, plate, lat, lon, radiusKm) {
    if (!geometry?.latLonToFraction || !plate || !(plate.width > 0) || !(radiusKm > 0)) return null;
    const latitude = Math.max(-89, Math.min(89, Number(lat)));
    const longitude = Number(lon);
    if (!Number.isFinite(latitude) || !Number.isFinite(longitude)) return null;
    const step = 0.01;
    const centre = geometry.latLonToFraction(latitude, longitude);
    const east = geometry.latLonToFraction(latitude, longitude + step);
    const north = geometry.latLonToFraction(latitude + step, longitude);
    if (![centre, east, north].every(point => point && Number.isFinite(point.x) && Number.isFinite(point.y))) return null;
    // A step across the sheet's seam comes back on the other edge.
    const unwrap = value => (value > 0.5 ? value - 1 : value < -0.5 ? value + 1 : value);
    const metresPerDegree = Math.PI * radiusKm * 1000 / 180;
    let eastMetres = step * metresPerDegree * Math.cos(latitude * Math.PI / 180);
    let northMetres = step * metresPerDegree;
    // A flat world's frame degrees are its sheet's km, the same at every row.
    const sheet = typeof geometry.flatSheet === 'function' ? geometry.flatSheet() : null;
    if (sheet) {
      eastMetres = step / 360 * sheet.width_km * 1000;
      northMetres = step / 180 * sheet.height_km * 1000;
    }
    const eastVector = { x: unwrap(east.x - centre.x) * plate.width / eastMetres,
      y: (east.y - centre.y) * plate.height / eastMetres };
    const southVector = { x: -unwrap(north.x - centre.x) * plate.width / northMetres,
      y: -(north.y - centre.y) * plate.height / northMetres };
    return { x: plate.left + centre.x * plate.width, y: plate.top + centre.y * plate.height,
      east: eastVector, south: southVector,
      // Along the parallel, as the scale bar measures.
      scale: Math.hypot(eastVector.x, eastVector.y) };
  }

  /* Screen pixels a span of `metres` covers at a zoom. */
  function footprintPixels(frame, metres, zoom) {
    if (!frame || !(metres > 0)) return 0;
    return metres * frame.scale * Math.max(0, Number(zoom) || 0);
  }

  /* Whether a plan shows, given whether it showed. */
  function nextShown(previous, pixels) {
    return previous ? pixels >= HIDE_PX : pixels >= SHOW_PX;
  }

  /* The deepest zoom while there are towns to read: one screen pixel
     STREET_METRES_PER_PIXEL on the ground at the equator, never less than
     the map's own deep zoom. */
  function streetZoom(plateWidth, radiusKm, sheet = null) {
    if (!(plateWidth > 0) || !(radiusKm > 0)) return null;
    const metresPerPixel = (sheet ? sheet.width_km : 2 * Math.PI * radiusKm) * 1000 / plateWidth;
    return Math.max(DEEP_ZOOM, metresPerPixel / STREET_METRES_PER_PIXEL);
  }

  /* Canvas pixels per metre for a plan seen at `pixelsPerMetre` on screen:
     the next power of two, so a zoom within one bucket redraws nothing, and
     no more than fits MAX_RASTER_SIDE. */
  function rasterScale(extent, pixelsPerMetre) {
    const side = Math.max(Number(extent?.width) || 0, Number(extent?.height) || 0);
    if (!(side > 0) || !(pixelsPerMetre > 0)) return null;
    const bucket = 2 ** Math.ceil(Math.log2(pixelsPerMetre));
    return Math.max(64 / side, Math.min(bucket, MAX_RASTER_SIDE / side));
  }

  /* The CSS matrix that lays a box of extent.width x extent.height CSS
     pixels -- one per metre of the plan -- on the plate at its town.

     The whole offset is in the transform, from the stage's corner, never in
     a left or top: a composited layer's layout offset is snapped to a whole
     pixel, and a third of a pixel under a zoom of 1,500 put a town 450
     pixels from its place. */
  function placement(frame, extent) {
    const { east, south } = frame;
    const tx = frame.x + extent.x * east.x + extent.y * south.x;
    const ty = frame.y + extent.x * east.y + extent.y * south.y;
    return `matrix(${east.x}, ${east.y}, ${south.x}, ${south.y}, ${tx}, ${ty})`;
  }

  /* Where a point in the stage's layout pixels is on screen, relative to the
     viewport's corner: the stage is translate(pan) scale(zoom) about its
     centre, and fills the viewport. */
  function toScreen(point, stage, pan, zoom) {
    return {
      x: stage.width / 2 + pan.x + zoom * (point.x - stage.width / 2),
      y: stage.height / 2 + pan.y + zoom * (point.y - stage.height / 2),
    };
  }

  function shade(rgb, by) {
    return `rgb(${rgb.map(channel => Math.max(0, Math.min(255, Math.round(channel + by)))).join(',')})`;
  }

  // A building's roof varies by a few shades, from its index, so a street is
  // not one flat tone and the same plan always draws the same street.
  function jitter(index) {
    let value = (index + 1) * 2654435761 % 4294967296;
    value ^= value >>> 15;
    return ((value % 23) - 11);
  }

  function ringPath(ctx, flat) {
    ctx.moveTo(flat[0], flat[1]);
    for (let i = 2; i < flat.length; i += 2) ctx.lineTo(flat[i], flat[i + 1]);
    ctx.closePath();
  }

  function linePath(ctx, flat) {
    ctx.moveTo(flat[0], flat[1]);
    for (let i = 2; i < flat.length; i += 2) ctx.lineTo(flat[i], flat[i + 1]);
  }

  /* Draw a plan's layers into a 2D context already scaled to metres. */
  function drawPlan(ctx, drawing, pixelsPerMetre) {
    const layers = drawing.layers || {};
    const pixel = 1 / pixelsPerMetre;
    ctx.lineJoin = 'round';
    ctx.lineCap = 'round';
    const fill = (rings, colour, alpha = 1) => {
      if (!rings?.length) return;
      ctx.globalAlpha = alpha;
      ctx.fillStyle = colour;
      ctx.beginPath();
      rings.forEach(ring => ringPath(ctx, ring));
      ctx.fill('evenodd');
      ctx.globalAlpha = 1;
    };
    // An automatic street sketch has no separately authored terrain.
    // The World map beneath it already draws water, woodland and fields
    // at the selected resolution and in the selected style.
    if (!drawing.sketch) {
      fill(layers.fields, PALETTE.field, 0.85);
      fill(layers.woods, PALETTE.wood, 0.8);
      fill(layers.water, PALETTE.water);
      fill(layers.outline, PALETTE.ground);
    }
    for (const block of layers.ground || []) {
      ctx.fillStyle = PALETTE.wards[block.ward] || PALETTE.wards.townhouse;
      ctx.beginPath();
      ringPath(ctx, block.ring);
      ctx.fill();
    }
    for (const street of layers.streets || []) {
      ctx.strokeStyle = street.kind === 'road' ? PALETTE.inkSoft : PALETTE.street;
      ctx.globalAlpha = street.kind === 'road' ? 0.55 : 1;
      ctx.lineWidth = Math.max(pixel, Number(street.width_m) || 4);
      ctx.beginPath();
      linePath(ctx, street.line);
      ctx.stroke();
      ctx.globalAlpha = 1;
    }
    for (const river of drawing.sketch ? [] : layers.river || []) {
      const width = Math.max(pixel, Number(river.width_m) || 20);
      ctx.strokeStyle = PALETTE.waterDeep;
      ctx.lineWidth = width + 3 * pixel;
      ctx.beginPath(); linePath(ctx, river.line); ctx.stroke();
      ctx.strokeStyle = PALETTE.water;
      ctx.lineWidth = width;
      ctx.beginPath(); linePath(ctx, river.line); ctx.stroke();
    }
    // An outline on a roof a pixel or two wide is most of the roof, so the
    // ink goes only where a roof is big enough to carry it (as on the sheet).
    const outlined = [];
    (layers.buildings || []).forEach((building, index) => {
      const base = PALETTE.roofs[building.kind] || PALETTE.roofs.tile;
      ctx.fillStyle = shade(base, jitter(index) - (building.storeys > 1 ? 22 : 0));
      ctx.beginPath();
      ringPath(ctx, building.ring);
      ctx.fill();
      outlined.push(building.ring);
    });
    if (outlined.length && pixelsPerMetre >= 0.25) {
      ctx.strokeStyle = PALETTE.inkSoft;
      ctx.globalAlpha = 0.7;
      ctx.lineWidth = 0.6 * pixel;
      ctx.beginPath();
      outlined.forEach(ring => ringPath(ctx, ring));
      ctx.stroke();
      ctx.globalAlpha = 1;
    }
    for (const mark of layers.landmarks || []) {
      const colour = mark.kind === 'keep' ? PALETTE.keep : mark.kind === 'temple' ? PALETTE.temple : PALETTE.plaza;
      ctx.fillStyle = colour;
      ctx.strokeStyle = PALETTE.ink;
      ctx.lineWidth = pixel;
      ctx.beginPath();
      if (mark.kind === 'plaza') ctx.arc(mark.x, mark.y, mark.r, 0, Math.PI * 2);
      else ctx.rect(mark.x - mark.r * 0.6, mark.y - mark.r * 0.6, mark.r * 1.2, mark.r * 1.2);
      ctx.fill();
      ctx.stroke();
    }
    if (layers.walls?.length) {
      ctx.strokeStyle = PALETTE.wall;
      ctx.lineWidth = Math.max(1.5 * pixel, Number(drawing.wall_width_m) || 3);
      ctx.beginPath();
      layers.walls.forEach(line => linePath(ctx, line));
      ctx.stroke();
    }
    const gate = Math.max(2 * pixel, Number(drawing.gate_size_m) || 6) / 2;
    for (const [x, y] of layers.gates || []) {
      ctx.fillStyle = PALETTE.wall;
      ctx.strokeStyle = PALETTE.ink;
      ctx.lineWidth = pixel;
      ctx.beginPath();
      ctx.rect(x - gate, y - gate, gate * 2, gate * 2);
      ctx.fill();
      ctx.stroke();
    }
  }

  function createApi(doc, win) {
    const appState = () => Helpers?.appState?.() || {};
    const t = (key, values = {}) => win.AtlasInterfaceLanguage?.t?.(key, values)
      ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
    const el = id => doc.getElementById(id);
    let active = false;
    let observer = null;
    let resizer = null;
    let settleTimer = null;
    let layer = null;
    let offer = null;
    let picker = null;
    let pickedPlan = null;
    let coveredName = null;
    let worldId = null;
    let index = null;
    let indexAt = 0;
    let indexRequest = null;
    let drawingRequest = null;
    let abort = null;
    let plate = null;
    let stage = { width: 0, height: 0 };
    let captionZoom = 0;
    let shownCount = 0;
    let rasterBytes = 0;
    let offered = null;
    let pendingShow = null;
    // The zoom the last settle read and drew for (debug; the journeys wait on it).
    let settledZoom = null;
    const plans = new Map();

    function geometry() {
      return win.AtlasMapGeometry || null;
    }

    function planetRadiusKm() {
      const world = appState().activeWorldData || {};
      const candidates = [world.planet_radius_km, world.manifest?.resolved_config?.radius_km,
        world.summary?.planet?.radius_km];
      return candidates.map(Number).find(value => Number.isFinite(value) && value > 0) || null;
    }

    function currentView() {
      const st = appState();
      return Array.isArray(st.mapCatalog) ? st.mapCatalog.find(row => row.id === st.activeLayer) : null;
    }

    /* Plans belong to the geographic maps the tiles redraw (the relief and
       the biomes), which are the ones that zoom past a picture's limit. */
    function eligible(view = currentView()) {
      const st = appState();
      return Boolean(st.activeWorldId && view?.resolution?.tiles && view.layout === 'world-map'
        && !win.AtlasMapKeyView?.enabled?.(st, view));
    }

    function ensureLayer() {
      const host = el('map-container');
      if (!host) return null;
      if (layer && layer.isConnected) return layer;
      layer = doc.createElement('div');
      layer.className = 'map-town-plans';
      // Under every marker, route and measurement on the map; over the
      // terrain, its sharp tiles and an HD region.
      host.insertBefore(layer, el('nations-map-overlay') || el('lore-map-overlay') || null);
      return layer;
    }

    function reset() {
      abort?.abort();
      abort = null;
      indexRequest = null;
      drawingRequest = null;
      index = null;
      indexAt = 0;
      plate = null;
      offered = null;
      pendingShow = null;
      for (const plan of plans.values()) plan.node?.remove();
      plans.clear();
      rasterBytes = 0;
      offer?.remove();
      offer = null;
      showPicker(null);
      setShown(0);
      const st = appState();
      st.mapStreetZoom = null;
    }

    function setShown(count) {
      if (count === shownCount) return;
      shownCount = count;
      appState().mapTownPlansShown = count;
      doc.dispatchEvent(new win.CustomEvent('cartovox:town-plans', { detail: { shown: count } }));
    }

    /* The plate's rectangle in the stage and each plan's frame on it. Read
       when the map is laid out again, never during a gesture. */
    function layout() {
      const image = el('active-map-img');
      const view = currentView();
      const host = el('map-container');
      if (!image?.naturalWidth || !host || !geometry()) return false;
      plate = geometry().geoRectInLayout(image, view?.geo_frame || null);
      if (!plate || !(plate.width > 0)) return false;
      stage = { width: host.clientWidth, height: host.clientHeight };
      const radius = planetRadiusKm();
      const st = appState();
      // Every tiled map zooms to street scale, towns or none: the tiles are
      // drawn for the screen at any zoom (world/map_tiles.py MAX_LEVEL).
      st.mapStreetZoom = index ? streetZoom(plate.width, radius, geometry()?.flatSheet?.() || null) : null;
      // The layer stays at the stage's corner (see placement).
      if (!ensureLayer()) return false;
      for (const plan of plans.values()) {
        plan.frame = localFrame(geometry(), plate, plan.row.lat, plan.row.lon, radius);
        place(plan);
      }
      if (offered) placeOffer();
      captionZoom = 0;
      return true;
    }

    function place(plan) {
      if (!plan.frame || !plan.drawing) return;
      const extent = plan.drawing.extent;
      if (plan.canvas) {
        Object.assign(plan.canvas.style, { width: `${extent.width}px`, height: `${extent.height}px`,
          transform: placement(plan.frame, extent) });
      }
      if (plan.caption) {
        // Under the town, at the foot of its built width.
        const reach = plan.drawing.footprint_m / 2;
        plan.caption.dataset.x = String(plan.frame.x + plan.frame.south.x * reach);
        plan.caption.dataset.y = String(plan.frame.y + plan.frame.south.y * reach);
      }
    }

    function footprint(plan) {
      return plan.drawing?.footprint_m || 2 * (Number(plan.row.radius_m) || 0);
    }

    function inView(point, reach) {
      const st = appState();
      const screen = toScreen(point, stage, st.mapPan || { x: 0, y: 0 }, st.mapZoom || 1);
      return screen.x + reach >= 0 && screen.x - reach <= stage.width
        && screen.y + reach >= 0 && screen.y - reach <= stage.height;
    }

    // The town is named in the picker. Its map-scale lettering underneath
    // would otherwise peek out in fragments between the streets. Map names
    // can be redrawn independently while the town stays on screen.
    function syncTownName() {
      coveredName?.classList.remove('is-under-town-plan');
      coveredName = pickedPlan ? el('map-name-layer')?.querySelector(
        `g.map-name[data-name="place:${CSS.escape(pickedPlan.row.id)}"]`) : null;
      coveredName?.classList.add('is-under-town-plan');
    }

    // One control for the grown town nearest the centre of the view. The
    // drawing carries the whole stage list so scrubbing needs no new reads.
    function showPicker(plan) {
      if (plan === pickedPlan) return;
      picker?.remove();
      picker = null;
      pickedPlan = plan;
      syncTownName();
      if (!plan) return;
      const { growth } = plan.drawing;
      picker = doc.createElement('label');
      picker.className = 'map-town-era';
      const name = doc.createElement('span');
      name.textContent = plan.drawing.name;
      const select = doc.createElement('select');
      select.setAttribute('aria-label', t('How the city grew'));
      select.title = t('Show the city then');
      growth.stages.forEach((step, i) => {
        const option = doc.createElement('option');
        option.value = step.id;
        const today = i === growth.stages.length - 1 ? t('Today') : null;
        option.textContent = [step.year, t(step.name), today].filter(v => v != null).join(' · ');
        option.selected = i === growth.stage;
        select.appendChild(option);
      });
      select.addEventListener('change', () => {
        growth.stage = select.selectedIndex;
        renderCity(plan, plan.cityScale);
      });
      picker.append(name, select);
      for (const type of ['pointerdown', 'mousedown', 'wheel', 'keydown']) {
        picker.addEventListener(type, event => event.stopPropagation());
      }
      el('map-viewport')?.appendChild(picker);
    }

    /* Each frame the map moves: which plans show, by arithmetic alone. */
    function sync() {
      if (!active || !plate || !plans.size) return;
      const st = appState();
      if (st.activeWorldId !== worldId || !eligible()) { hideAll(); return; }
      const zoom = st.mapZoom || 1;
      const rescale = captionZoom !== zoom;
      captionZoom = zoom;
      let count = 0, nearest = null, distance = Infinity;
      for (const plan of plans.values()) {
        if (!plan.frame) continue;
        const pixels = footprintPixels(plan.frame, footprint(plan), zoom);
        plan.close = nextShown(plan.close, pixels);
        const visible = plan.close && Boolean(plan.canvas) && inView(plan.frame, pixels);
        if (visible) count += 1;
        if (visible && plan.drawing.growth) {
          const p = toScreen(plan.frame, stage, st.mapPan || { x: 0, y: 0 }, zoom);
          const d = (p.x - stage.width / 2) ** 2 + (p.y - stage.height / 2) ** 2;
          if (d < distance) { nearest = plan; distance = d; }
        }
        if (plan.visible !== visible) {
          plan.visible = visible;
          plan.node?.classList.toggle('is-shown', visible);
          if (visible) letter(plan.caption, zoom);
        } else if (visible && rescale) {
          letter(plan.caption, zoom);
        }
      }
      if (rescale && offer && !offer.hidden) letter(offer, zoom);
      showPicker(nearest);
      setShown(count);
    }

    /* A name keeps its size on screen whatever the zoom, as the markers'
       names do (world-exploration.js scaleLettering). */
    function letter(node, zoom) {
      if (!node?.dataset.x) return;
      const transform = `translate(${node.dataset.x}px, ${node.dataset.y}px) scale(${1 / zoom})`;
      if (node.style.transform !== transform) node.style.transform = transform;
    }

    function hideAll() {
      for (const plan of plans.values()) {
        if (plan.visible) { plan.visible = false; plan.node?.classList.remove('is-shown'); }
      }
      if (offer) offer.hidden = true;
      offered = null;
      showPicker(null);
      setShown(0);
    }

    function wantedScale(plan, zoom) {
      const dpr = Math.min(2, win.devicePixelRatio || 1);
      return rasterScale(plan.drawing?.extent, plan.frame.scale * zoom * dpr);
    }

    function scheduleSettle() {
      if (!active) return;
      if (settleTimer) win.clearTimeout(settleTimer);
      settleTimer = win.setTimeout(settle, SETTLE_MS);
    }

    async function readIndex(id) {
      const request = { id };
      indexRequest = request;
      try {
        // After the opening world's map picture (app-library.js
        // worldMapShown): asked beside its catalogue, the list held the
        // server's one interpreter for 0.2 s while the picture waited.
        await appState().worldMapShown;
        if (indexRequest !== request || worldId !== id) return;
        const response = await win.fetch(`/api/worlds/${encodeURIComponent(id)}/town-plans`, { signal: abort.signal });
        const data = await response.json();
        if (indexRequest !== request || worldId !== id) return;
        if (!response.ok) throw new Error(data.error || t('Town plans unavailable'));
        index = { plans: data.plans || [], unplanned: data.unplanned || [], note: data.note || '' };
        indexAt = Date.now();
        const seen = new Set();
        for (const row of [...index.plans, ...sketchRows(data.sketches, index.unplanned)]) {
          seen.add(row.id);
          const known = plans.get(row.id);
          if (known && known.row.revision === row.revision && known.row.plan === row.plan) {
            // A sketch read already keeps its drawing's site, not the rounded one.
            known.row = row.source === 'town_sketch' && known.drawing
              ? { ...row, lat: known.row.lat, lon: known.row.lon } : row;
            continue;
          }
          known?.node?.remove();
          plans.set(row.id, { row, frame: null, drawing: null, canvas: null, caption: null,
            node: null, scale: null, close: false, visible: false, used: 0 });
        }
        for (const [id_, plan] of plans) {
          if (!seen.has(id_)) { plan.node?.remove(); plans.delete(id_); }
        }
      } catch (_error) {
        // No list, no plans: the map is the map it was.
        if (indexRequest === request) index = index || { plans: [], unplanned: [], note: '' };
        indexAt = Date.now();
      } finally {
        if (indexRequest === request) indexRequest = null;
      }
      layout();
      sync();
      scheduleSettle();
    }

    /* Index rows for the towns the server sketches on their sites: one per
       unplanned place, about its tier's reach until its drawing is read. */
    function sketchRows(sketches, unplanned) {
      if (!sketches?.prefix) return [];
      const reach = sketches.radius_m || {};
      return unplanned.map(([id, name, lat, lon, tier, area]) => ({
        id, name, lat, lon, source: sketches.source || 'town_sketch',
        plan: `${sketches.prefix}${id}`, radius_m: area ? Math.min(20000, Math.max(5, 1000 * Math.sqrt(area / Math.PI))) : Number(reach[tier]) || Number(reach.Town) || 150,
        revision: (sketches.revision || '') + (area ? `:area=${area}` : ''),
      }));
    }

    async function readDrawing(plan) {
      const id = worldId;
      drawingRequest = plan;
      try {
        const query = new URLSearchParams({ plan: plan.row.plan, rev: String(plan.row.revision || '') });
        if (plan.row.source === 'city_document') query.set('era', 'present');
        const response = await win.fetch(`/api/worlds/${encodeURIComponent(id)}/town-plans/drawing?${query}`,
          { signal: abort.signal });
        const data = await response.json();
        if (worldId !== id || plans.get(plan.row.id) !== plan) return;
        if (!response.ok) throw new Error(data.error || t('Town plan unavailable'));
        plan.drawing = data;
        // The index rounds a sketched town's place; its drawing has the site.
        const anchor = data.anchor;
        if (plan.row.source === 'town_sketch' && Number.isFinite(anchor?.lat) && Number.isFinite(anchor?.lon)) {
          plan.row = { ...plan.row, lat: anchor.lat, lon: anchor.lon };
          if (plate) plan.frame = localFrame(geometry(), plate, anchor.lat, anchor.lon, planetRadiusKm());
        }
      } catch (_error) {
        // A plan that cannot be read stays its marker.
        plan.failed = true;
      } finally {
        if (drawingRequest === plan) drawingRequest = null;
      }
      if (worldId === id) scheduleSettle();
    }

    function nameShownByMarker(id) {
      const overlay = el('lore-map-overlay');
      if (!overlay || overlay.classList.contains('hidden')) return false;
      return Boolean(overlay.querySelector(`[data-lore-feature="${CSS.escape(id)}"] .lore-place-name`));
    }

    /* The city builder's style that suits the World map's look
       (world/map_appearance.py MAP_STYLES): engraved ink on the paper looks,
       the city by lamplight on the dark ones, the atlas's flat colours on
       the tinted ones, the plan elsewhere (the Satellite look too). */
    function cityStyle() {
      return CITY_STYLE_BY_LOOK[appState().mapPresentation?.map_style] || 'plan';
    }

    /* An author's city: its districts drawn by its own paint layer, off the
       page's thread, then laid on the map like any plan. */
    async function renderCity(plan, scale) {
      const style = cityStyle(), stage = plan.drawing.growth?.stage;
      if (plan.cityScale === scale && plan.cityStyle === style && plan.cityStage === stage) return;
      plan.cityStage = stage;
      plan.cityScale = scale;
      plan.cityStyle = style;
      const id = worldId;
      try {
        const cities = await import('./city-map-tiles.js');
        const side = Math.ceil(Math.max(plan.drawing.extent.width, plan.drawing.extent.height) * scale);
        const { bitmap, extent } = await cities.drawCity({ worldId: id, placeId: plan.row.id,
          revision: plan.row.revision, side, style, stage });
        if (worldId !== id || plans.get(plan.row.id) !== plan || plan.cityScale !== scale || plan.cityStyle !== style || plan.cityStage !== stage) {
          bitmap.close?.();
          return;
        }
        plan.drawing.extent = extent;
        render(plan, bitmap.width / extent.width, bitmap);
        // Drawn after the map settled: show it now, as settle() shows a plan it draws.
        sync();
      } catch (_error) {
        if (plan.cityStage !== stage || plan.cityScale !== scale || plan.cityStyle !== style) return;
        // Keep the control in step with the last successful painting.
        if (plan.canvas && plan.drawing.growth) {
          plan.drawing.growth.stage = Number(plan.canvas.dataset.growthStage);
          if (pickedPlan === plan) picker.querySelector('select').selectedIndex = plan.drawing.growth.stage;
          plan.cityStage = plan.drawing.growth.stage;
          return;
        }
        // A city that cannot be drawn stays its marker.
        plan.failed = true;
        plan.cityScale = null;
      }
    }

    function render(plan, scale, bitmap = null) {
      if (plan.row.source === 'city_document' && !bitmap) {
        renderCity(plan, scale);
        return;
      }
      const extent = plan.drawing.extent;
      const canvas = doc.createElement('canvas');
      canvas.className = 'map-town-plan-canvas';
      if (plan.drawing.growth) canvas.dataset.growthStage = plan.cityStage;
      canvas.width = Math.max(1, Math.ceil(extent.width * scale));
      canvas.height = Math.max(1, Math.ceil(extent.height * scale));
      canvas.setAttribute('aria-hidden', 'true');
      const ctx = canvas.getContext('2d');
      if (!ctx) return;
      if (bitmap) {
        ctx.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
        bitmap.close?.();
      } else {
        ctx.setTransform(scale, 0, 0, scale, -extent.x * scale, -extent.y * scale);
        drawPlan(ctx, plan.drawing, scale);
      }
      if (!plan.node) {
        plan.node = doc.createElement('div');
        plan.node.className = 'map-town-plan';
        plan.node.dataset.townPlan = plan.row.id;
        plan.node.dataset.source = plan.row.source;
        layer.appendChild(plan.node);
      }
      rasterBytes -= plan.bytes || 0;
      plan.canvas?.remove();
      plan.canvas = canvas;
      plan.scale = scale;
      plan.bytes = canvas.width * canvas.height * 4;
      rasterBytes += plan.bytes;
      plan.node.prepend(canvas);
      if (!plan.caption) {
        // The marker's name, kept: a relief or biome map's markers carry no
        // name of their own, so the plan says whose town it is.
        plan.caption = doc.createElement('div');
        plan.caption.className = 'map-town-plan-name';
        plan.caption.setAttribute('aria-hidden', 'true');
        const text = doc.createElement('span');
        text.textContent = plan.drawing.name || plan.row.name;
        plan.caption.appendChild(text);
        plan.node.appendChild(plan.caption);
      }
      plan.caption.hidden = nameShownByMarker(plan.row.id);
      place(plan);
      letter(plan.caption, appState().mapZoom || 1);
    }

    function trim(keep) {
      const order = [...plans.values()].filter(plan => plan.canvas && !keep.has(plan))
        .sort((a, b) => a.used - b.used);
      for (const plan of order) {
        if (rasterBytes <= CACHE_BYTES) break;
        rasterBytes -= plan.bytes || 0;
        plan.canvas.remove();
        plan.canvas = null;
        plan.scale = null;
        plan.cityScale = null;
        plan.bytes = 0;
        plan.visible = false;
        plan.node?.classList.remove('is-shown');
      }
    }

    /* Once the map has come to rest: read what is missing, draw what shows
       at the resolution it is seen at, and offer the nearest unplanned town. */
    function settle() {
      settleTimer = null;
      if (!active) return;
      const st = appState();
      if (st.activeWorldId !== worldId) {
        reset();
        worldId = st.activeWorldId || null;
        if (worldId) abort = new win.AbortController();
      }
      if (!worldId) return;
      // A hand still on the map is not a map at rest.
      if (st.isPanning || st.zoomDrag) { scheduleSettle(); return; }
      if (!index || Date.now() - indexAt > INDEX_STALE_MS) {
        if (!indexRequest) readIndex(worldId);
        if (!index) return;
      }
      if (!layout()) return;
      if (!eligible()) { hideAll(); return; }
      const zoom = st.mapZoom || 1;
      const keep = new Set();
      const fetchable = [];
      for (const plan of plans.values()) {
        if (!plan.frame) continue;
        const pixels = footprintPixels(plan.frame, footprint(plan), zoom);
        if (pixels < PREFETCH_PX || !inView(plan.frame, pixels)) continue;
        if (!plan.drawing) {
          if (!plan.failed) fetchable.push({ plan, pixels });
          continue;
        }
        if (!nextShown(plan.close, pixels)) continue;
        keep.add(plan);
        plan.used = Date.now();
        const scale = wantedScale(plan, zoom);
        if (scale && plan.scale !== scale) render(plan, scale);
      }
      if (!drawingRequest && fetchable.length) {
        fetchable.sort((a, b) => b.pixels - a.pixels);
        readDrawing(fetchable[0].plan);
      }
      trim(keep);
      syncOffer();
      settledZoom = st.mapZoom || 1;
      captionZoom = 0;
      sync();
    }

    /* A town still without a plan of its own, near the middle of a view
       close enough for one to read, is offered to the city builder. */
    function syncOffer() {
      const st = appState();
      const zoom = st.mapZoom || 1;
      const radius = planetRadiusKm();
      let best = null;
      if (index?.unplanned?.length && plate && radius) {
        const centre = { x: stage.width / 2, y: stage.height / 2 };
        const reach = Math.min(stage.width, stage.height) * 0.3;
        for (const [id, name, lat, lon, tier] of index.unplanned) {
          const fraction = geometry().latLonToFraction(lat, lon);
          if (!fraction) continue;
          const point = { x: plate.left + fraction.x * plate.width, y: plate.top + fraction.y * plate.height };
          const screen = toScreen(point, stage, st.mapPan || { x: 0, y: 0 }, zoom);
          const away = Math.hypot(screen.x - centre.x, screen.y - centre.y);
          if (away > reach || (best && away >= best.away)) continue;
          best = { id, name, lat, lon, tier, point, away };
        }
        if (best) {
          const frame = localFrame(geometry(), plate, best.lat, best.lon, radius);
          if (!frame || frame.scale * zoom * 1000 < OFFER_PIXELS_PER_KM) best = null;
        }
      }
      if (!best) {
        if (offer) offer.hidden = true;
        offered = null;
        return;
      }
      ensureOffer();
      if (offered?.id !== best.id) {
        offered = best;
        offer.querySelector('.map-town-offer-name').textContent = best.name;
        offer.querySelector('.map-town-offer-city').href = win.AtlasPlaceActions?.cityHref?.({ id: best.id, name: best.name }, worldId)
          || `/city-builder.html?${new URLSearchParams({ world_id: worldId, place: best.id })}`;
        offer.dataset.townPlace = best.id;
      }
      // A town sketched here has streets on the map, but no plan of its own.
      const sketched = plans.get(best.id)?.row.source === 'town_sketch' && !plans.get(best.id).failed;
      offer.querySelector('.map-town-offer-note').textContent = sketched
        ? t('Sketched from its site, not saved') : t('No town plan yet');
      placeOffer();
      offer.hidden = false;
    }

    function placeOffer() {
      if (!offer || !offered || !plate) return;
      const fraction = geometry().latLonToFraction(offered.lat, offered.lon);
      offer.dataset.x = String(plate.left + fraction.x * plate.width);
      offer.dataset.y = String(plate.top + fraction.y * plate.height);
      letter(offer, appState().mapZoom || 1);
    }

    function ensureOffer() {
      if (offer && offer.isConnected) return offer;
      offer = doc.createElement('div');
      offer.className = 'map-town-offer';
      offer.setAttribute('role', 'group');
      offer.setAttribute('aria-label', t('Town plan'));
      offer.hidden = true;
      const pin = doc.createElement('span');
      pin.className = 'map-town-offer-pin';
      pin.setAttribute('aria-hidden', 'true');
      const card = doc.createElement('span');
      card.className = 'map-town-offer-card';
      const name = doc.createElement('strong');
      name.className = 'map-town-offer-name';
      const note = doc.createElement('span');
      note.className = 'map-town-offer-note';
      note.textContent = t('No town plan yet');
      const city = doc.createElement('a');
      city.className = 'map-town-offer-city';
      city.textContent = t('Open city');
      city.dataset.tip = t('Open this place as a city at its true site in the city builder. Saved with the world, it is drawn here at its true size.');
      city.addEventListener('click', () => { indexAt = 0; });
      card.append(name, note, city);
      offer.append(pin, card);
      ['pointerdown', 'mousedown', 'wheel', 'dblclick'].forEach(type => {
        offer.addEventListener(type, event => { if (type !== 'wheel') event.stopPropagation(); });
      });
      ensureLayer()?.appendChild(offer);
      return offer;
    }

    /* Fly to a town's plan: centred, its town half the view across. A
       picture does not zoom that far, so the relief map is opened first. */
    function showPlan(id) {
      const plan = plans.get(id);
      const st = appState();
      if (!plan) return false;
      if (!eligible()) {
        pendingShow = id;
        win.selectMapView?.('relief', { preserveCamera: false });
        return true;
      }
      pendingShow = null;
      if (!layout() || !plan.frame) return false;
      const metres = footprint(plan);
      if (!(metres > 0)) return false;
      const target = Math.min(stage.width, stage.height) * 0.55;
      const limit = st.mapStreetZoom || DEEP_ZOOM;
      const zoom = Math.max(1, Math.min(limit, target / (metres * plan.frame.scale)));
      st.mapZoom = zoom;
      st.mapPan = { x: -(plan.frame.x - stage.width / 2) * zoom,
        y: -(plan.frame.y - stage.height / 2) * zoom };
      win.updateMapTransform?.();
      scheduleSettle();
      return true;
    }

    function hasPlan(id) {
      return plans.has(id);
    }

    function debug() {
      const st = appState();
      return {
        worldId, indexed: Boolean(index), plans: [...plans.values()].map(plan => ({
          id: plan.row.id, source: plan.row.source, drawn: Boolean(plan.canvas), visible: plan.visible,
          pixels: plan.frame ? Math.round(footprintPixels(plan.frame, footprint(plan), st.mapZoom || 1)) : null,
          scale: plan.scale, footprint_m: footprint(plan),
        })),
        offer: offered && offer && !offer.hidden ? offered.id : null,
        streetZoom: st.mapStreetZoom || null, shown: shownCount, rasterBytes, settledZoom,
      };
    }

    function onStage() {
      markStreetZoom();
      sync();
      scheduleSettle();
    }

    /* Past the map's own deep zoom the plate's drop shadow is a blur
       thousands of pixels wide that the browser redraws on every frame (a
       pan at 1,500x took three seconds a frame); the stylesheet drops it
       there, where the plate's edge is far off screen anyway. */
    let streetZoomMarked = false;
    function markStreetZoom() {
      const deep = (appState().mapZoom || 1) > DEEP_ZOOM;
      if (deep === streetZoomMarked) return;
      streetZoomMarked = deep;
      el('map-viewport')?.classList.toggle('is-street-zoom', deep);
    }

    function onLayout() {
      if (!index) { scheduleSettle(); return; }
      layout();
      if (pendingShow && eligible()) { showPlan(pendingShow); return; }
      sync();
      scheduleSettle();
    }

    function init() {
      if (active) return;
      const host = el('map-container');
      if (!host) return;
      active = true;
      if (typeof win.MutationObserver === 'function') {
        observer = new win.MutationObserver(onStage);
        observer.observe(host, { attributes: true, attributeFilter: ['style'] });
      }
      if (typeof win.ResizeObserver === 'function') {
        resizer = new win.ResizeObserver(onLayout);
        resizer.observe(host);
      }
      el('active-map-img')?.addEventListener('load', onLayout);
      win.addEventListener('mouseup', scheduleSettle);
      doc.addEventListener('cartovox:map-turned', onLayout);
      doc.addEventListener('cartovox:projection-changed', onLayout);
      doc.addEventListener('cartovox:city-saved', refresh);
      doc.addEventListener('cartovox:map-names-drawn', syncTownName);
    }

    /* A city saved in the city builder: the world's plans are read again, so
       the author's city replaces the world's plan of the town at once. */
    function refresh() {
      if (!active) return;
      reset();
      worldId = null;
      scheduleSettle();
    }

    function dispose() {
      if (!active) return;
      active = false;
      observer?.disconnect();
      resizer?.disconnect();
      el('active-map-img')?.removeEventListener('load', onLayout);
      win.removeEventListener('mouseup', scheduleSettle);
      doc.removeEventListener('cartovox:map-turned', onLayout);
      doc.removeEventListener('cartovox:projection-changed', onLayout);
      doc.removeEventListener('cartovox:city-saved', refresh);
      doc.removeEventListener('cartovox:map-names-drawn', syncTownName);
      if (settleTimer) win.clearTimeout(settleTimer);
      reset();
      layer?.remove();
      layer = null;
    }

    return Object.freeze({ init, dispose, sync, settle, layout, showPlan, hasPlan, refresh, debug });
  }

  const api = {
    create: createApi, localFrame, footprintPixels, nextShown, streetZoom, rasterScale,
    placement, toScreen, drawPlan,
    SHOW_PX, HIDE_PX, PREFETCH_PX, STREET_METRES_PER_PIXEL, OFFER_PIXELS_PER_KM, MAX_RASTER_SIDE,
  };
  if (typeof document !== 'undefined' && typeof window !== 'undefined') {
    const instance = createApi(document, window);
    api.instance = instance;
    if (document.readyState === 'loading') {
      document.addEventListener('DOMContentLoaded', () => instance.init(), { once: true });
    } else {
      instance.init();
    }
  }
  return Object.freeze(api);
}));
