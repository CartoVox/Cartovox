/* CartoVox: sculpting on a continent or region map (docs/continent-maps.md,
   C9; a region world's home map is sculpted the same way).

   Sculpt in the continent viewer's bar opens this panel. Its edits go to
   the world's own edit list, so the world and the continent (or region)
   share one list whichever map an edit is made on:

   * Paint the ground (raise, lower, smooth, flatten, mountains): a stroke
     is painted on the continent's fine cells. POST …/continent-sculpt
     (world/continent_sculpt.py) measures it on the continent's own ground
     and answers the world's edit, a "fold": the stroke's mean over every
     world cell, with the stroke itself kept in latitude and longitude and
     the detail it was made at. The pending change is drawn at the
     continent's own resolution, outlined by the rule the World map's
     Sculptor outlines with (sculpt-changes.js changeContours). On a region
     map, POST …/region-sculpt (world/region_sculpt.py) measures it on the
     region's finest simulated step, or the finer step the view is at.
   * Draw at the world's detail (range, island, built island, wall, river,
     story pin): the world's own records, placed in latitude and longitude
     from the continent. They reach the continent as the world's change.
   * Move island: click an island to pick it up (POST …/continent-sculpt
     or …/region-sculpt with `pick`), drag it and turn it by its round
     handle. The world's own landmass is moved as on the World map (its
     island_move record, made on this map); an island only the continent or
     region holds is measured on its own ground (an `island_move` edit) and
     folds back as a stroke does. The held island is drawn with the map's
     own pictures, moved and turned, so it is as sharp as the map.

   Apply reviews the batch as the World map's Sculptor does
   (POST …/sculpt-review: the review says which maps it updates), rebuilds
   the world (locally where it can), then brings the continent's tiles up
   to date: only the tiles an edit reaches are built again, with each fold's
   fine shape laid on before the erosion. Undo takes the last edit made on
   this continent out of the list and rebuilds both maps the same way.

   Loads with the World workspace, after continent-maps.js. */
(function attachAtlasContinentSculpt(root, factory) {
  'use strict';
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasContinentSculpt = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function continentSculptModule() {
  'use strict';
  // A figure as the reader's language writes it (web/formatting.js): an
  // English interface keeps en-US's own "2,000".
  const localeNumber = (value, options) => (globalThis.AtlasFormatting?.localeString
    ?? ((number, given) => number.toLocaleString('en-US', given)))(value, options);
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  /* The painted tools that move the ground, and what each asks for. */
  const PAINT_TOOLS = Object.freeze([
    { id: 'raise', label: 'Raise', height: true },
    { id: 'lower', label: 'Lower', height: true },
    { id: 'smooth', label: 'Smooth' },
    { id: 'deterrace', label: 'Deterrace', terracePass: true },
    { id: 'reterrace', label: 'Re-terrace', terracePass: true },
    { id: 'weather', label: 'Wear' },
    { id: 'shore', label: 'Smooth coast' },
    { id: 'coast_lasso', label: 'Coast lasso', lasso: true },
    { id: 'flatten', label: 'Flatten', target: true },
    { id: 'mountains', label: 'Mountains', height: true },
    // One centre, measured on the map's own cells like a stroke
    // (world/craters.py); Size is its rim's radius.
    { id: 'crater', label: 'Crater', crater: true },
    // A heightmap stamp (world/sculpt_stamp.py): one centre, a whole
    // landform or the author's image on a square round it; Size is from its
    // middle to each side.
    { id: 'stamp', label: 'Stamp', stamp: true, height: true },
    // Words for an area, read by the World map's described regions'
    // vocabulary (POST /api/region-brief/reading): its ground words make
    // one dab of the brush they stand for (region_briefs.brush_for), at
    // the map's own detail; Size is the area's radius.
    { id: 'describe', label: 'Describe', describe: true },
  ]);
  /* The World map's painted tools a continent or region map does not run,
     and why. Erode routes the whole planet's water under the brush
     (world/sculpt_stroke.eroded_ground); a finer map's water is the
     world's, brought in at its edges when its tiles are built
     (world/downscale.py _world_inflow), and there is no planet of it here
     to run again under a brush. */
  const UNAVAILABLE_TOOLS = Object.freeze([
    { id: 'erode', label: 'Erode',
      why: 'Erode is painted on the World map: it wears the ground with the whole planet’s rivers. This map’s water comes in from the world’s at its edges and is measured once, when its tiles are built, so it cannot run again under a brush here. Erode the World map, and the change reaches this map as every world edit does.' },
  ]);
  /* The drawn tools Mirror makes again reflected: a range and an island
     are shapes of the ground; a wall, a river and a built island are one
     named thing each. */
  const MIRRORED_DRAWINGS = Object.freeze(['range', 'island']);
  /* The stamp's blends (world/sculpt_stamp.py), as the World map's
     Sculptor names them; its landforms are the World map's list
     (web/sculpt-preview.js STAMP_GROUPS). */
  const STAMP_BLENDS = Object.freeze([
    ['add', 'Add'], ['raise', 'Raise to'], ['lower', 'Lower to'], ['replace', 'Replace'],
    ['max', 'Max (raise only)'], ['min', 'Min (cut only)'],
  ]);
  /* The tools placed with one click that the live ground shows at once,
     before the server measures them (sculpt-ground-live.js place). */
  const PLACED_LIVE = Object.freeze(['crater', 'describe']);
  /* The ground is held for Move island too: the land pressed is shown
     lifted at once, while the server finds the island. */
  const GROUND_TOOLS = Object.freeze([...PLACED_LIVE, 'move_island']);
  /* The brushes that texture the ground with seeded noise
     (world/sculpt_stroke.py PortableNoise). */
  const TEXTURED_TOOLS = Object.freeze(['noise', 'mountains']);
  /* A stamp's edge to begin with: nearly hard, so its own shape is not
     faded away. Hardness softens or sharpens it, as on the World map. */
  const STAMP_HARDNESS = 0.8;
  /* How far past its rim a crater reaches (world/craters.py REACH). */
  const CRATER_REACH = 1.6;
  /* The world's own records, placed from the continent: points to click
     (`min` of them, finished with Finish or Enter) or one click. */
  const DRAW_TOOLS = Object.freeze([
    { id: 'range', label: 'Range', min: 2, max: 24, height: true },
    { id: 'island', label: 'Island', min: 1, max: 1, height: true },
    { id: 'built_island', label: 'Built island', min: 3, max: 200, height: true },
    { id: 'wall', label: 'Wall', min: 2, max: 400 },
    { id: 'river', label: 'River', min: 2, max: 400 },
    { id: 'pin', label: 'Story pin', min: 1, max: 1 },
  ]);
  /* The island's shapes (world/crisp_coasts.py) and how many points each
     takes: a round island or a ring is one click, a rectangle two opposite
     corners, a polygon its corners. */
  const ISLAND_SHAPES = Object.freeze({
    round: { label: 'Round', min: 1, max: 1 },
    ring: { label: 'Ring', min: 1, max: 1 },
    rectangle: { label: 'Rectangle', min: 2, max: 2 },
    polygon: { label: 'Freeform polygon', min: 3, max: 64 },
  });
  /* A built island's shapes (world/built_islands.py): a rectangle from two
     opposite corners, or the corners clicked one by one. */
  const BUILT_SHAPES = Object.freeze({
    rectangle: { label: 'Rectangle', min: 2, max: 2 },
    polygon: { label: 'Freeform polygon', min: 3, max: 200 },
  });
  /* Move island (world/continent_island_moves.py, region_island_moves.py):
     click an island to pick it up, drag it, turn it by its handle. */
  const MOVE_TOOL = Object.freeze({ id: 'move_island', label: 'Move island' });
  const HANDLE_PX = 14;
  /* Steps a staged island's edge is drawn in, where it is straight in
     latitude and longitude rather than on the map's plane. */
  const OUTLINE_STEPS = 16;
  const SEA_INK = '#41708f';
  const MAX_NODES = 1500;
  const MIN_RADIUS_KM = 5;
  /* A region's brush can be as fine as its simulated cells
     (world/continent_sculpt.py REGION_MIN_RADIUS_KM). */
  const MIN_REGION_RADIUS_KM = 0.1;
  const MAX_RADIUS_KM = 1500;

  function minRadius(open) {
    return open?.region ? MIN_REGION_RADIUS_KM : MIN_RADIUS_KM;
  }

  /* The step a region stroke is painted at: the finest simulated step,
     unless the brush is too small for its cells (fewer than BRUSH_CELLS
     across its radius); then the coarsest finer step that resolves it, but
     never finer than the step the view is at (region_views.step_for's rule:
     the coarsest step whose cells are no larger than a screen pixel). */
  const BRUSH_CELLS = 4;

  function regionStep(info, pixelsPerCell, radiusKm) {
    const steps = info?.steps || [];
    if (!steps.length) return null;
    const finest = steps[steps.length - 1].cell_km;
    const pixel = Math.max(1 / Math.max(pixelsPerCell, 1e-9), 1);
    const viewed = steps.find(step => step.cell_km / finest <= pixel * 1.0001) || steps[steps.length - 1];
    const simulated = steps.filter(step => step.kind === 'simulated').pop() || steps[0];
    const needed = Number(radiusKm) / BRUSH_CELLS;
    const resolving = steps.find(step => step.step >= simulated.step && step.cell_km <= needed * 1.0001)
      || steps[steps.length - 1];
    return Math.max(simulated.step, Math.min(resolving.step, viewed.step));
  }

  /* A disc world's own map: the disc is the world, so its panel never
     speaks of a region or of the world's edit (docs/design/one-map-shell.md). */
  function isDisc(open) {
    return Boolean(open?.info?.disc);
  }

  /* A region's finest simulated cell, km: where its brush starts. */
  function simulatedCellKm(info) {
    const simulated = (info?.steps || []).filter(step => step.kind === 'simulated').pop();
    return simulated ? simulated.cell_km : info?.frame?.cell_km || 1;
  }

  function escapeHtml(value) {
    return String(value ?? '').replace(/[&<>"']/g, ch => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
    })[ch]);
  }

  function grouped(value, digits = 0) {
    return localeNumber(Number(value), {
      minimumFractionDigits: digits, maximumFractionDigits: digits, signDisplay: 'negative',
    });
  }

  function clamp(value, low, high) {
    return Math.min(high, Math.max(low, value));
  }

  function hexRgb(hex) {
    const value = String(hex).replace('#', '');
    return [0, 2, 4].map(at => parseInt(value.slice(at, at + 2), 16));
  }

  /* A pending fold's change as a picture, one pixel a fine cell: warm where
     the ground rises, cool where it sinks, as the World map's heat draws. */
  function changePicture(doc, preview, inks) {
    const canvas = doc.createElement('canvas');
    canvas.width = preview.cols;
    canvas.height = preview.rows;
    const context = canvas.getContext('2d');
    if (!context) return canvas;
    const pixels = context.createImageData(preview.cols, preview.rows);
    const rise = hexRgb(inks.raised);
    const sink = hexRgb(inks.lowered);
    let largest = 1;
    for (const value of preview.delta) largest = Math.max(largest, Math.abs(value));
    preview.delta.forEach((value, i) => {
      if (Math.abs(value) < 0.5) return;
      const ink = value > 0 ? rise : sink;
      pixels.data.set([ink[0], ink[1], ink[2], Math.round(60 + 150 * Math.min(1, Math.abs(value) / largest))], i * 4);
    });
    context.putImageData(pixels, 0, 0);
    return canvas;
  }

  function decodeDelta(text, count) {
    const binary = globalThis.atob(String(text || ''));
    const bytes = new Uint8Array(binary.length);
    for (let i = 0; i < binary.length; i += 1) bytes[i] = binary.charCodeAt(i);
    const values = new Float32Array(bytes.buffer);
    return values.length === count ? values : new Float32Array(count);
  }

  /* A place on a disc's map as km on its plane (the frame's own: right of
     its hub and toward the top), and back. */
  function discPlane(frame, place) {
    return globalThis.AtlasLaea?.forward(place.lat, place.lon, frame.lat0, frame.lon0, frame.radius_km) || null;
  }

  function discPlace(frame, x, y) {
    return globalThis.AtlasLaea?.inverse(x, y, frame.lat0, frame.lon0, frame.radius_km) || null;
  }

  /* A disc's island drawn on the disc itself (world/crisp_coasts.py
     `plane: "disc"`): a rectangle's corners are the dragged box's on the
     disc, a polygon's edges straight there, and the record's middle and
     reach are measured there too. Null when the frame cannot place them. */
  /* Degrees to a millionth (a tenth of a metre on any disc): a corner by
     the hub stays where it was drawn. */
  function rounded(value) {
    return Math.round(value * 1e6) / 1e6;
  }

  /* A shape drawn on a disc: its corners (a rectangle's from the dragged
     box on the disc's plane), and its middle and reach measured there.
     Null when the frame cannot place them. */
  function discOutline(shape, points, frame) {
    const plane = points.map(p => discPlane(frame, p));
    if (plane.some(p => !p)) return null;
    let corners = plane;
    if (shape === 'rectangle') {
      const [a, b] = plane;
      corners = [{ x: a.x, y: a.y }, { x: b.x, y: a.y }, { x: b.x, y: b.y }, { x: a.x, y: b.y }];
    }
    const places = corners.map(p => discPlace(frame, p.x, p.y));
    if (places.some(p => !p)) return null;
    const xs = corners.map(p => p.x);
    const ys = corners.map(p => p.y);
    const mx = (Math.min(...xs) + Math.max(...xs)) / 2;
    const my = (Math.min(...ys) + Math.max(...ys)) / 2;
    const middle = discPlace(frame, mx, my);
    if (!middle) return null;
    return { polygon: places.map(p => ({ lat: rounded(p.lat), lon: rounded(p.lon) })),
      middle, reachKm: Math.max(...corners.map(p => Math.hypot(p.x - mx, p.y - my))) };
  }

  function discIslandRecord(shape, points, settings, frame, summit) {
    const outline = discOutline(shape, points, frame);
    if (!outline) return null;
    const { middle } = outline;
    const reach = Math.max(10, outline.reachKm);
    // The fields of the World map's drawn island (sculpt-preview.js
    // drawnIslandRecord), measured on the disc.
    return {
      mode: 'island', shape: 'polygon',
      polygon: outline.polygon,
      lat: rounded(middle.lat), lon: rounded(middle.lon), radius_km: Math.round(reach * 10) / 10,
      delta_m: summit,
      ...(settings.crisp ? { crisp: true } : {}),
      ...(settings.overwrite ? { overwrite: true } : {}),
      label: 'island', plane: 'disc',
    };
  }

  /* The record a drawn tool's points make, in the world's own shape. On a
     disc (`disc`, its map's frame) an island is drawn on the disc's plane. */
  function drawnRecord(tool, points, settings, disc = null) {
    const middle = points[Math.floor((points.length - 1) / 2)];
    const size = clamp(settings.size, MIN_RADIUS_KM, MAX_RADIUS_KM);
    if (tool === 'range') {
      return { bucket: 'elevation_nudges', record: {
        mode: 'range', path: points.map(p => ({ lat: p.lat, lon: p.lon })),
        radius_km: clamp(size, 10, 800), delta_m: settings.height,
        lat: middle.lat, lon: middle.lon,
      } };
    }
    if (tool === 'island') {
      const shape = ISLAND_SHAPES[settings.islandShape] ? settings.islandShape : 'round';
      const summit = Math.max(50, Math.abs(settings.height));
      if ((shape === 'rectangle' || shape === 'polygon') && disc?.frame) {
        const record = discIslandRecord(shape, points, settings, disc.frame, summit);
        if (record) return { bucket: 'elevation_nudges', record };
      } else if (shape === 'rectangle' || shape === 'polygon') {
        // Its corners: two opposite ones make a rectangle straight in
        // latitude and longitude, as the World map draws it.
        const [a, b] = points;
        const corners = shape === 'rectangle'
          ? [{ lat: a.lat, lon: a.lon }, { lat: a.lat, lon: b.lon }, { lat: b.lat, lon: b.lon },
            { lat: b.lat, lon: a.lon }]
          : points.map(p => ({ lat: p.lat, lon: p.lon }));
        const record = globalThis.AtlasSculptPreview?.drawnIslandRecord?.(corners, {
          summitM: summit, crisp: settings.crisp, overwrite: settings.overwrite,
          planetRadiusKm: settings.planetRadiusKm });
        if (record) return { bucket: 'elevation_nudges', record };
      }
      return { bucket: 'elevation_nudges', record: {
        mode: 'island', lat: points[0].lat, lon: points[0].lon,
        radius_km: Math.max(10, size), delta_m: summit, strength: 1,
        ...(shape === 'ring' ? { shape: 'ring', inner_share: 0.5 } : {}),
        ...(settings.crisp ? { crisp: true } : {}),
        // Overwrite (world/crisp_coasts.overwrites), as on the World map.
        ...(settings.overwrite ? { overwrite: true } : {}),
        // Round on the disc, not on its hidden globe.
        ...(disc?.frame ? { plane: 'disc' } : {}),
      } };
    }
    if (tool === 'built_island') {
      const shape = BUILT_SHAPES[settings.builtShape] ? settings.builtShape : 'polygon';
      const record = {
        mode: 'built_island', polygon: points.map(p => ({ lat: p.lat, lon: p.lon })),
        height_m: clamp(Math.round(Math.abs(settings.builtHeight) * 10) / 10, 1, 120),
        lat: middle.lat, lon: middle.lon,
        // Straight edges (world/built_islands.py): the drawn wall on every
        // finer map, not the steps of the world's cells.
        ...(settings.builtStraight !== false ? { crisp: true } : {}),
      };
      const outline = disc?.frame ? discOutline(shape, points, disc.frame) : null;
      if (outline) {
        // Straight on the disc's plane, not on its hidden globe.
        Object.assign(record, { polygon: outline.polygon, lat: rounded(outline.middle.lat),
          lon: rounded(outline.middle.lon), plane: 'disc' });
      } else if (shape === 'rectangle') {
        // Straight in latitude and longitude, as the world builds it.
        const [a, b] = points;
        record.polygon = [{ lat: a.lat, lon: a.lon }, { lat: a.lat, lon: b.lon },
          { lat: b.lat, lon: b.lon }, { lat: b.lat, lon: a.lon }];
        record.lat = (a.lat + b.lat) / 2;
        record.lon = a.lon + (((b.lon - a.lon + 540) % 360) - 180) / 2;
      }
      return { bucket: 'elevation_nudges', record };
    }
    const line = points.map(p => [p.lon, p.lat]);
    if (tool === 'wall') {
      const label = t('Great wall');
      return { bucket: 'feature_removals', record: {
        domain: 'settlement', action: 'draw', feature_type: 'wall',
        feature_name: label, feature_action_label: `Draw ${label}`, road_class: 'great_wall',
        points: line, lat: middle.lat, lon: middle.lon,
      } };
    }
    const label = t('River line');
    return { bucket: 'feature_removals', record: {
      domain: 'hydrology', action: 'draw', feature_type: 'river',
      feature_name: label, feature_action_label: `Draw ${label}`,
      points: line, lat: middle.lat, lon: middle.lon,
      geometry: { type: 'Point', coordinates: [middle.lon, middle.lat] },
      ...(settings.riverWidth > 0
        ? { valley_width_km: settings.riverWidth, cut_depth_m: settings.riverDepth } : {}),
    } };
  }

  function create({ doc, win, viewer }) {
    const el = id => doc.getElementById(id);
    const appState = () => globalThis.AtlasHelpers?.appState?.() || win.state || {};
    const bridge = () => win.AtlasEditorBridge || {};
    const changes = () => win.AtlasSculptChanges;
    const prepare = (bucket, value) => win.AtlasSculptPreview?.prepareOperation?.(bucket, value)
      || { ...value, id: `edit_continent_${Date.now().toString(36)}${Math.random().toString(36).slice(2, 10)}` };
    let panel = null;
    let tool = 'raise';
    const settings = { size: 50, height: 300, target: 200, strength: 0.8,
      heightMode: 'relative', riverWidth: 0, riverDepth: 50,
      stepM: 300, softness: 0.2,
      craterKind: 'caldera', depthShare: 0.3, keepLake: true,
      stampShape: 'volcano', stampBlend: 'add', stampTurn: 0, stampDig: false, stampImage: null,
      stampHardness: STAMP_HARDNESS,
      // What Move island takes of an authored chain; offered once one of a chain is picked up.
      chain: 'one', chains: false,
      // Exact shape follows the shape until the author ticks it either way:
      // a drawn polygon is built to its outline, a round island is natural.
      islandShape: 'round', crisp: false, crispChosen: false, overwrite: false, planetRadiusKm: 6371,
      // A built island is a wall: drawn straight unless the author unticks it.
      builtShape: 'polygon', builtStraight: true,
      // A built island's own height (world/built_islands.py, 1 to 120 m),
      // starting low as on the World map, not the shared 300 m it was capped from.
      builtHeight: 4,
      // Mirror (the World map's Sculptor's): off, the equator, or the
      // meridian through the middle of the map when it was chosen.
      mirror: 'off', mirrorLon: 0 };
    // Pending edits, in the order made: { bucket, record, preview?, picture?, contours?, summary? }.
    let pending = [];
    let gesture = null;
    // The island Move island holds: what the pick answered, where it is set
    // down and turned, and its row of `pending` once released (-1 before).
    let held = null;
    let busy = false;
    // Rebuilds and map updates under way (wantGround waits for them).
    let refreshing = 0;
    let opened = null;
    // How many times the continent was brought up to date (a journey waits on it).
    let updates = 0;
    // The ground under the brush, repainted as a stroke is painted and
    // holding the measured pending changes (sculpt-ground-live.js), the
    // pending rows it draws, and the chip that says it is a preview.
    const ground = win.AtlasSculptGround?.createLayer({ doc, request: askGround }) || null;
    let groundRows = new Set();
    let chip = null;
    let levelPalette = null;

    function current() {
      return viewer.current() || null;
    }

    async function askGround({ step, ...cells }) {
      const open = current();
      if (!open) return null;
      const { ok, body } = await (open.region
        ? post(route(open, 'region-sculpt'), { region: open.region, level: open.level,
          ground: cells, step })
        : post(route(open, 'continent-sculpt'), { number: open.number, ground: cells }));
      if (!ok) throw new Error(body.error || t('The ground under the brush could not be read.'));
      return body;
    }

    /* Whether the brush in hand moves ground the browser paints itself. */
    function paintsLive(id = tool) {
      return Boolean(ground && ((win.AtlasSculptGround.LIVE_TOOLS || []).includes(id)
        || PLACED_LIVE.includes(id)));
    }

    /* Whether the ground under the view is fetched for this tool. */
    function holdsGround(id = tool) {
      return paintsLive(id) || Boolean(ground && GROUND_TOOLS.includes(id));
    }

    /* The ground under the part of the map on screen, fetched when the
       view moves off what is held; a region's at the step it paints at. */
    function wantGround(open) {
      if (!open || !holdsGround() || open.projection !== 'laea') return;
      // While the world rebuilds under an edit, and until the map is brought
      // up to date with it, its ground is not there to read (the server
      // answers 409, out of date): the draw after the update asks again.
      if (refreshing || ['out_of_date', 'partial'].includes(open.info?.status)) return;
      const rect = viewer.canvas()?.getBoundingClientRect?.();
      if (!rect?.width) return;
      const { cx, cy, scale } = open.camera;
      const step = open.region ? regionStep(open.info, scale, settings.size) : null;
      const key = [open.worldId, open.region ? `${open.region}:${open.level}:${step}` : open.number,
        open.info?.revision || ''].join(':');
      const asked = ground.want(key, {
        top: cy - rect.height / 2 / scale, bottom: cy + rect.height / 2 / scale,
        left: cx - rect.width / 2 / scale, right: cx + rect.width / 2 / scale,
      }, open.region ? { step } : {});
      asked?.then(answer => {
        if (!answer || current() !== open) return;
        syncGround();
        viewer.draw();
      });
    }

    /* The measured pending changes laid on the held ground. */
    function syncGround() {
      groundRows = ground ? ground.setPending(pending) : new Set();
    }

    function showChip(shown) {
      if (!chip && shown) {
        chip = doc.createElement('p');
        chip.className = 'continent-sculpt-provisional';
        chip.id = 'continent-sculpt-provisional';
        chip.setAttribute('role', 'status');
        chip.textContent = t('Preview of your edits: Apply simulates the climate, rivers and map colours');
        viewer.stage()?.appendChild(chip);
      }
      if (chip && chip.hidden === shown) chip.hidden = !shown;
    }

    /* What this map is called in the panel's words. A disc is the world:
       its hidden globe and the region it is are never named. */
    function words(open = current()) {
      if (isDisc(open)) {
        return { title: t('Sculpt the disc'), close: t('Close Sculpt the disc'),
          pending: t('Pending edits to the disc'),
          measuring: t('Measuring the stroke on the disc…'),
          staged: t('Staged; Apply rebuilds the disc.'),
          drawn: t('Drawn here and simulated again with the whole disc.'),
          updating: t('Updating the disc’s tiles the edit reaches…'),
          done: t('The disc is up to date.'),
          move: t('Pick up an island and move it on the disc; Apply simulates the disc again with it.'),
          moveStaged: t('Staged; Apply moves the land and brings the disc up to date.'),
          moveMeasuring: t('Measuring the move on the disc…'),
          drawGroup: t('Draw on the disc') };
      }
      return open?.region
        ? { title: t('Sculpt the region'), close: t('Close Sculpt the region'),
          pending: t('Pending region edits'),
          measuring: t('Measuring the stroke on the region…'),
          staged: t('Staged; Apply rebuilds the world and this region.'),
          drawn: t('Drawn here and applied at the world’s detail; the region follows the world.'),
          updating: t('Updating the region’s tiles the edit reaches…'),
          done: t('Both maps are up to date.'),
          move: t('An island the world holds moves as on the World map; one only the region holds moves on the region’s own ground, and its average over each world cell becomes the world’s edit.'),
          moveStaged: t('Staged; Apply moves the land on the world and brings this region up to date.'),
          moveMeasuring: t('Measuring the move on the region…'), drawGroup: t('Draw at the world’s detail') }
        : { title: t('Sculpt the continent'), close: t('Close Sculpt the continent'),
          pending: t('Pending continent edits'),
          measuring: t('Measuring the stroke on the continent…'),
          staged: t('Staged; Apply rebuilds the world and this continent.'),
          drawn: t('Drawn here and applied at the world’s detail; the continent follows the world.'),
          updating: t('Updating the continent’s tiles the edit reaches…'),
          done: t('Both maps are up to date.'),
          move: t('An island the world holds moves as on the World map; one only the continent holds moves on the continent’s own ground, and its average over each world cell becomes the world’s edit.'),
          moveStaged: t('Staged; Apply moves the land on the world and brings this continent up to date.'),
          moveMeasuring: t('Measuring the move on the continent…'), drawGroup: t('Draw at the world’s detail') };
    }

    /* Whether an edit of the world's list was made on the open map. A
       landmass moved from a continent or region map is the world's own
       record, saying where it was made. */
    function madeHere(row, open) {
      const where = row?.made_on || {};
      if (row?.mode !== 'fold' && row?.mode !== 'island_move') return false;
      return open.region
        ? where.map === 'region' && where.region === open.region && where.level === open.level
        : where.map !== 'region' && Number(where.number) === Number(open.number);
    }

    function cellText(km) {
      return win.AtlasUnits.format('distance-km', km, { digits: 3 });
    }

    function say(text) {
      const line = el('continent-sculpt-status');
      if (line) line.textContent = text || '';
    }

    function route(open, name) {
      return `/api/worlds/${encodeURIComponent(open.worldId)}/${name}`;
    }

    async function json(url, options) {
      const response = await win.fetch(url, options);
      let body = {};
      try { body = await response.json(); } catch (_) { body = {}; }
      return { ok: response.ok, status: response.status, body };
    }

    function post(url, body) {
      return json(url, { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body) });
    }

    // -- the panel ---------------------------------------------------------

    function toolTip(row, group) {
      if (group === 'move') return 'Click an island to pick it up, then drag it; drag its round handle to turn it (hold Shift for 15° steps).';
      if (row.id === 'describe') return 'Click where it goes; Size is from its middle to each side. It shows on the map at once.';
      if (group === 'draw') return row.max === 1 ? 'Click the map to place it.' : 'Click the points, then Finish (or press Enter).';
      const profile = { shore: 'smooth-coast', coast_lasso: 'coast-lasso' }[row.id] || row.id;
      return win.AtlasSculptPreview.toolProfile(profile).description;
    }

    function toolButtons(list, group) {
      return list.map(row => `<button type="button" class="btn btn-ghost btn-sm continent-sculpt-tool"
          data-sculpt-tool="${row.id}" data-sculpt-group="${group}" aria-pressed="false"
          data-i18n="${escapeHtml(row.label)}" data-i18n-attrs="data-tip" data-tip="${escapeHtml(toolTip(row, group))}">${escapeHtml(t(row.label))}</button>`).join('');
    }

    /* The World map's tools this map cannot run, each saying why when clicked. */
    function unavailableButtons() {
      return UNAVAILABLE_TOOLS.map(row => `<button type="button" class="btn btn-ghost btn-sm continent-sculpt-tool"
          data-sculpt-unavailable="${row.id}" aria-disabled="true" title="${escapeHtml(t(row.why))}">${escapeHtml(t(row.label))}</button>`).join('');
    }

    function build(stage) {
      if (panel) return panel;
      panel = doc.createElement('aside');
      panel.className = 'continent-panel continent-sculpt';
      panel.id = 'continent-sculpt';
      panel.hidden = true;
      panel.setAttribute('aria-labelledby', 'continent-sculpt-title');
      // The bar's Sculpt button names the panel once there is one to name.
      panel.innerHTML = `
        <div class="continent-sculpt-head">
          <h3 id="continent-sculpt-title">${escapeHtml(t('Sculpt the continent'))}</h3>
          <button type="button" class="btn btn-ghost btn-sm continent-sculpt-close" data-panel-close
                  aria-label="${escapeHtml(t('Close Sculpt the continent'))}">×</button>
        </div>
        <p class="continent-sculpt-note" id="continent-sculpt-note"></p>
        <fieldset class="continent-sculpt-group">
          <legend>${escapeHtml(t('Paint the ground'))}</legend>
          <div class="continent-sculpt-tools">${toolButtons(PAINT_TOOLS, 'paint')}${unavailableButtons()}</div>
        </fieldset>
        <fieldset class="continent-sculpt-group">
          <legend id="continent-sculpt-draw-legend">${escapeHtml(t('Draw at the world’s detail'))}</legend>
          <div class="continent-sculpt-tools">${toolButtons(DRAW_TOOLS, 'draw')}</div>
          <p class="continent-sculpt-hint" id="continent-sculpt-draw-note" hidden></p>
        </fieldset>
        <fieldset class="continent-sculpt-group" id="continent-sculpt-move-group">
          <legend>${escapeHtml(t('Move the land'))}</legend>
          <div class="continent-sculpt-tools">${toolButtons([MOVE_TOOL], 'move')}</div>
          <label class="continent-field" id="continent-sculpt-chain-field" hidden><span>${escapeHtml(t('Move together'))}</span>
            <select id="continent-sculpt-chain">
              <option value="one">${escapeHtml(t('This island'))}</option>
              <option value="group">${escapeHtml(t('Whole chain'))}</option>
              <option value="detach">${escapeHtml(t('Detach on move'))}</option>
            </select></label>
        </fieldset>
        <div class="continent-sculpt-describe" id="continent-sculpt-describe" hidden>
          <label class="continent-field"><span>${escapeHtml(t('What is here?'))}</span>
            <input type="text" id="continent-sculpt-words" maxlength="400" autocomplete="off"
                   placeholder="${escapeHtml(t('volcanic hills, a crater lake, a drowned valley'))}"></label>
          <p class="continent-sculpt-hint" id="continent-sculpt-reading" aria-live="polite"></p>
        </div>
        <div class="continent-sculpt-settings" data-field-tip="Set {field} for the next terrain stroke.">
          ${(win.AtlasSculptPreview?.COAST_LASSO_CONTROLS || []).map(([key, label, unit]) => `
            <label class="continent-field" data-lasso-field hidden>
              <span id="continent-sculpt-${key}-label">${escapeHtml(t(label))}</span>
              <input type="range" id="continent-sculpt-${key}" data-coast-lasso="${key}"
                     aria-labelledby="continent-sculpt-${key}-label"
                     min="0" max="${unit === 'length-m' ? 1000 : 1500}" step="5" value="120">
              <output for="continent-sculpt-${key}"></output></label>`).join('')}
          <label class="continent-field" id="continent-sculpt-size-field"><span><span data-i18n="Size">${escapeHtml(t('Size'))}</span> (<span data-sculpt-unit>km</span>)</span>
            <input type="number" id="continent-sculpt-size"></label>
          <label class="continent-field" id="continent-sculpt-river-width-field" hidden><span><span data-i18n="Valley width">${escapeHtml(t('Valley width'))}</span> (<span data-sculpt-unit>km</span>)</span>
            <input type="number" id="continent-sculpt-river-width"></label>
          <label class="continent-field" id="continent-sculpt-river-depth-field" hidden><span><span data-i18n="Cut depth">${escapeHtml(t('Cut depth'))}</span> (<span data-sculpt-unit>m</span>)</span>
            <input type="number" id="continent-sculpt-river-depth"></label>
          <label class="continent-field" id="continent-sculpt-height-mode-field" hidden><span data-i18n="Height mode">${escapeHtml(t('Height mode'))}</span>
            <select id="continent-sculpt-height-mode">${win.AtlasSculptPreview.heightModeOptions(t)}</select></label>
          <label class="continent-field" id="continent-sculpt-height-field"><span><span data-i18n="Height">${escapeHtml(t('Height'))}</span> (<span data-sculpt-unit>m</span>)</span>
            <input type="number" id="continent-sculpt-height" min="1" max="6000" step="0.001"></label>
          <label class="continent-field" id="continent-sculpt-target-field" hidden><span><span data-i18n="Target">${escapeHtml(t('Target'))}</span> (<span data-sculpt-unit>m</span>)</span>
            <input type="number" id="continent-sculpt-target"></label>
          <div id="continent-sculpt-levels" class="sculpt-height-levels" hidden></div>
          <label class="continent-field" id="continent-sculpt-strength-field"><span>${escapeHtml(t('Strength'))}</span>
            <input type="range" id="continent-sculpt-strength" min="0.05" max="1" step="0.05"></label>
          <label class="continent-field" id="continent-sculpt-step-field" hidden><span></span>
            <input type="number" id="continent-sculpt-step" step="any"></label>
          <label class="continent-field" id="continent-sculpt-softness-field" hidden><span>${escapeHtml(t('Softness'))}</span>
            <input type="range" id="continent-sculpt-softness" min="0" max="100" step="1">
            <output id="continent-sculpt-softness-value"></output></label>
          <button type="button" class="btn btn-ghost btn-sm" id="continent-sculpt-terrace-pass"
                  data-sculpt-action="terrace-pass" data-i18n-attrs="data-tip"
                  data-tip="Queue this terrace tool for the entire map." hidden></button>
          <label class="continent-field" id="continent-sculpt-crater-field" hidden><span>${escapeHtml(t('Kind'))}</span>
            <select id="continent-sculpt-crater-kind">
              <option value="caldera">${escapeHtml(t('Caldera'))}</option>
              <option value="impact">${escapeHtml(t('Impact crater'))}</option>
              <option value="maar">${escapeHtml(t('Maar'))}</option>
            </select></label>
          <label class="continent-field" id="continent-sculpt-depth-field" hidden
                 title="${escapeHtml(t("How far the caldera's floor sinks below the summit, as a share of the summit's height"))}"><span>${escapeHtml(t('Depth'))}</span>
            <input type="range" id="continent-sculpt-depth" min="5" max="90" step="5">
            <output id="continent-sculpt-depth-value"></output></label>
          <label class="sculpt-inline-check" id="continent-sculpt-lake-field" hidden>
            <input type="checkbox" id="continent-sculpt-keep-lake" checked> <span>${escapeHtml(t('Keep a lake'))}</span></label>
          <label class="continent-field" id="continent-sculpt-stamp-field" hidden><span>${escapeHtml(t('Shape'))}</span>
            <select id="continent-sculpt-stamp-shape">${
              globalThis.AtlasSculptPreview?.stampOptionsMarkup?.(t, escapeHtml) || ''}<option value="image">${
              escapeHtml(t('Your image'))}</option></select></label>
          <output class="continent-sculpt-note" id="continent-sculpt-stamp-note"
                  for="continent-sculpt-stamp-shape" aria-live="polite" hidden></output>
          <div class="continent-field" id="continent-sculpt-stamp-image-field" hidden>
            <button type="button" class="btn btn-ghost btn-sm" data-sculpt-action="stamp-image"
                    title="${escapeHtml(t('A greyscale PNG or other image: white is the full height, black none. A large image is reduced to 128 pixels a side.'))}">${escapeHtml(t('Choose an image'))}</button>
            <input type="file" id="continent-sculpt-stamp-file" accept="image/png,image/*" hidden>
            <output id="continent-sculpt-stamp-image-name" aria-live="polite"></output></div>
          <label class="continent-field" id="continent-sculpt-stamp-blend-field" hidden><span>${escapeHtml(t('Blend'))}</span>
            <select id="continent-sculpt-stamp-blend">${STAMP_BLENDS.map(([id, label]) =>
              `<option value="${id}">${escapeHtml(t(label))}</option>`).join('')}</select></label>
          <label class="continent-field" id="continent-sculpt-stamp-turn-field" hidden><span>${escapeHtml(t('Turn (°)'))}</span>
            <input type="number" id="continent-sculpt-stamp-turn" min="0" max="359" step="5"></label>
          <label class="continent-field" id="continent-sculpt-stamp-hardness-field" hidden
                 title="${escapeHtml(t('How sharply the stamp’s edge meets the ground: low fades it in, high sets it down with a crisp rim'))}"><span>${escapeHtml(t('Hardness'))}</span>
            <input type="range" id="continent-sculpt-stamp-hardness" min="0" max="1" step="0.05">
            <output id="continent-sculpt-stamp-hardness-value"></output></label>
          <label class="sculpt-inline-check" id="continent-sculpt-stamp-dig-field" hidden>
            <input type="checkbox" id="continent-sculpt-stamp-dig"> <span>${escapeHtml(t('Dig instead'))}</span></label>
          <label class="continent-field" id="continent-sculpt-island-field" hidden><span>${escapeHtml(t('Shape'))}</span>
            <select id="continent-sculpt-island-shape">${Object.entries(ISLAND_SHAPES).map(([id, shape]) =>
              `<option value="${id}">${escapeHtml(t(shape.label))}</option>`).join('')}</select></label>
          <label class="sculpt-inline-check" id="continent-sculpt-crisp-field" hidden
                 title="${escapeHtml(t("The coast follows the shape exactly, straight sides and sharp corners at every zoom, with none of the natural coast's bays and headlands"))}">
            <input type="checkbox" id="continent-sculpt-crisp"> <span>${escapeHtml(t('Exact shape'))}</span></label>
          <label class="continent-field" id="continent-sculpt-built-shape-field" hidden><span>${escapeHtml(t('Shape'))}</span>
            <select id="continent-sculpt-built-shape">${Object.entries(BUILT_SHAPES).map(([id, shape]) =>
              `<option value="${id}">${escapeHtml(t(shape.label))}</option>`).join('')}</select></label>
          <label class="sculpt-inline-check" id="continent-sculpt-straight-field" hidden
                 title="${escapeHtml(t("The sea wall follows the lines you draw exactly, straight from corner to corner on every map and at every zoom, not the steps of the world's cells"))}">
            <input type="checkbox" id="continent-sculpt-straight"> <span>${escapeHtml(t('Straight edges'))}</span></label>
          <label class="sculpt-inline-check" id="continent-sculpt-overwrite-field" hidden
                 title="${escapeHtml(t('Replace the ground instead of building on it: inside the outline the island stands alone, and old coast round it goes under the sea. One step, one Undo.'))}">
            <input type="checkbox" id="continent-sculpt-overwrite"> <span>${escapeHtml(t('Overwrite'))}</span></label>
          <label class="continent-field" id="continent-sculpt-mirror-field"
                 title="${escapeHtml(t('Paint every stroke a second time, reflected across a line on the globe, as one edit'))}"><span>${escapeHtml(t('Mirror'))}</span>
            <select id="continent-sculpt-mirror">
              <option value="off">${escapeHtml(t('No mirror'))}</option>
              <option value="equator">${escapeHtml(t('Across the equator'))}</option>
              <option value="meridian">${escapeHtml(t("Across the map's middle meridian"))}</option>
            </select></label>
        </div>
        <p class="continent-sculpt-hint" id="continent-sculpt-hint"></p>
        <div class="continent-sculpt-shape" id="continent-sculpt-shape" hidden>
          <button type="button" class="btn btn-primary btn-sm" data-sculpt-action="finish">${escapeHtml(t('Finish'))}</button>
          <button type="button" class="btn btn-ghost btn-sm" data-sculpt-action="cancel">${escapeHtml(t('Cancel'))}</button>
        </div>
        <ol class="continent-sculpt-pending" id="continent-sculpt-pending"></ol>
        <p class="continent-sculpt-key" id="continent-sculpt-key" hidden
           title="${escapeHtml(t('What the lines on the map are, until you apply: orange rings ground your edits raise, blue ground they lower, and the dashed line with dots is a shape or line you drew, with its corners'))}">${keyItems()}</p>
        <p class="continent-sculpt-status" id="continent-sculpt-status" role="status" aria-live="polite"></p>
        <div class="continent-sculpt-actions">
          <button type="button" class="btn btn-primary btn-sm" data-sculpt-action="apply" id="continent-sculpt-apply">${escapeHtml(t('Apply'))}</button>
          <button type="button" class="btn btn-ghost btn-sm" data-sculpt-action="undo" id="continent-sculpt-undo" data-i18n-attrs="data-tip" data-tip="Undo the most recent edit on this map.">${escapeHtml(t('Undo'))}</button>
          <button type="button" class="btn btn-ghost btn-sm" data-sculpt-action="discard" id="continent-sculpt-discard">${escapeHtml(t('Discard'))}</button>
        </div>`;
      stage.appendChild(panel);
      levelPalette = win.AtlasSculptPreview.createLevelPalette(el('continent-sculpt-levels'), {
        t, worldId: () => current()?.worldId, target: () => settings.target, say,
        choose: height => {
          settings.target = height;
          sync();
          viewer.draw();
        },
      });
      panel.addEventListener('click', onClick);
      panel.addEventListener('input', onInput);
      win.addEventListener('atlas:preferences-changed', () => {
        if (active()) sync();
      });
      win.addEventListener('atlas:interface-language-changed', () => {
        el('continent-sculpt-height-mode').innerHTML = win.AtlasSculptPreview.heightModeOptions(t);
        el('continent-sculpt-height-mode').value = settings.heightMode;
        if (active()) sync();
      });
      panel.addEventListener('keydown', event => {
        if (event.key === 'Enter' && gesture?.draw) { event.preventDefault(); finishDrawing(); }
      });
      return panel;
    }

    /* The pending edits' key: a tester asked what the yellow and blue lines
       round a drawn island were. The inks are the map's own
       (sculpt-changes.js INKS). */
    function keyItems() {
      const inks = changes()?.INKS || { raised: '#f3a24f', lowered: '#54b7df', path: '#fff4dc' };
      return [['Raised', inks.raised, 'solid'], ['Lowered', inks.lowered, 'solid'],
        ['Drawn outline', inks.path, 'dashed']].map(([label, ink, style]) =>
        `<span class="continent-sculpt-key-item"><i class="continent-sculpt-swatch" aria-hidden="true"
           style="border-top-color:${ink};border-top-style:${style}"></i>${escapeHtml(t(label))}</span>`).join('');
    }

    function toolSpec(id = tool) {
      return PAINT_TOOLS.find(row => row.id === id) || DRAW_TOOLS.find(row => row.id === id)
        || (id === MOVE_TOOL.id ? MOVE_TOOL : null);
    }

    function isDraw(id = tool) {
      return DRAW_TOOLS.some(row => row.id === id);
    }

    /* How many points a drawn tool takes: an island's by its shape. */
    function drawLimits(id = tool) {
      return id === 'island' ? ISLAND_SHAPES[settings.islandShape] || ISLAND_SHAPES.round
        : id === 'built_island' ? BUILT_SHAPES[settings.builtShape] || BUILT_SHAPES.polygon
          : toolSpec(id);
    }

    function isMove(id = tool) {
      return id === MOVE_TOOL.id;
    }

    // -- Describe: words for an area, painted as their brush --------------

    // The words typed and the server's reading of them.
    let described = { text: '', reading: null };
    let readTimer = 0;
    let readVersion = 0;

    function scheduleReading() {
      if (readTimer) win.clearTimeout(readTimer);
      readTimer = win.setTimeout(readWords, 280);
    }

    async function readWords() {
      readTimer = 0;
      const text = String(el('continent-sculpt-words')?.value || '').trim();
      const version = ++readVersion;
      if (!text) {
        described = { text: '', reading: null };
        sync();
        return;
      }
      const { ok, body } = await post('/api/region-brief/reading', { text })
        .catch(() => ({ ok: false, body: {} }));
      if (version !== readVersion) return;
      described = { text, reading: ok ? body : null };
      sync();
    }

    /* What the words do here: every ground word painted, in the order
       written, the place they make in the Compendium (a place of power when
       they name a kind of magic), and the words this map does not act on
       (its climate and life words); the whole sentence is the place's lore. */
    function readingText() {
      const reading = described.reading;
      if (!described.text) return t('Type what is here, then click its middle on the map; Size is its radius.');
      if (!reading) return t('Reading the words…');
      const understood = reading.understood || [];
      const acted = (reading.brushes || [])
        .map(brush => understood.find(row => row.terrain === brush.terrain)).filter(Boolean);
      const magic = understood.find(row => reading.fantasy && row.fantasy === reading.fantasy);
      const rest = [...understood.filter(row => !acted.includes(row) && row !== magic).map(row => row.word),
        ...(reading.unread || [])];
      const lines = [acted.length === 1
        ? t('Paints {kind}: {says}. Click its middle on the map.', { kind: acted[0].kind, says: acted[0].says })
        : acted.length
          ? t('Paints {kinds}, one after another. Click its middle on the map.', {
            kinds: acted.map(row => row.kind || row.word).join(', ') })
          : t('No ground to paint in these words. Try volcanic, hills, lowland, lake, strait, crater or caves.')];
      lines.push(reading.fantasy
        ? t('It is kept as a place of power, the words its lore.')
        : t('It is kept as a place in the Compendium, the words its lore.'));
      if (rest.length) lines.push(t('Not acted on here: {words}.', { words: rest.join(', ') }));
      return lines.join(' ');
    }

    /* A region the world's cells are too coarse to draw in: a world cell
       more than half its shorter side. The world's own records (a range,
       an island, a wall, a river) would come out a cell or two of the
       world across it; a story pin still marks a place. */
    function worldTooCoarse(open) {
      if (!open?.region) return false;
      const cell = Number(open.info?.world_cell_km) || 0;
      const side = Math.min(...(open.info?.size_km || [Infinity]));
      return cell > 0 && cell > side / 2;
    }

    function sync() {
      if (!panel) return;
      const open = current();
      const coarse = worldTooCoarse(open);
      if (coarse && isDraw() && tool !== 'pin') {
        tool = 'raise';
        gesture = null;
      }
      for (const control of panel.querySelectorAll('[data-sculpt-group="draw"]')) {
        control.disabled = coarse && control.dataset.sculptTool !== 'pin';
      }
      const drawNote = el('continent-sculpt-draw-note');
      drawNote.hidden = !coarse;
      if (coarse) {
        drawNote.textContent = t('The world’s cells are {cell} across, larger than this region: shape it with the brushes above. A story pin still marks a place.', {
          cell: cellText(Number(open.info.world_cell_km)) });
      }
      el('continent-sculpt-pending').setAttribute('aria-label', words(open).pending);
      const spec = toolSpec();
      for (const control of panel.querySelectorAll('[data-sculpt-tool]')) {
        control.setAttribute('aria-pressed', String(control.dataset.sculptTool === tool));
      }
      const preview = win.AtlasSculptPreview;
      preview.measureInput(el('continent-sculpt-size'), 'distance-km', settings.size, minRadius(open), MAX_RADIUS_KM);
      preview.measureInput(el('continent-sculpt-river-width'), 'distance-km', settings.riverWidth, 0, 1000);
      preview.measureInput(el('continent-sculpt-river-depth'), 'length-m', settings.riverDepth, 0, 500);
      el('continent-sculpt-river-width-field').hidden = tool !== 'river';
      el('continent-sculpt-river-depth-field').hidden = tool !== 'river';
      const heightMode = ['raise', 'lower'].includes(tool);
      const hasTarget = spec?.target || (heightMode && settings.heightMode !== 'relative');
      el('continent-sculpt-height-mode-field').hidden = !heightMode;
      el('continent-sculpt-height-mode').value = settings.heightMode;
      const heightInput = el('continent-sculpt-height');
      const builtHeight = tool === 'built_island';
      preview.measureInput(heightInput, 'length-m', builtHeight ? settings.builtHeight : settings.height,
        1, builtHeight ? 120 : 6000);
      preview.measureInput(el('continent-sculpt-target'), 'length-m', settings.target, -12000, 12000);
      el('continent-sculpt-strength').value = String(settings.strength);
      el('continent-sculpt-describe').hidden = !spec?.describe;
      if (spec?.describe) el('continent-sculpt-reading').textContent = readingText();
      el('continent-sculpt-height-field').hidden = !spec?.height || (heightMode && hasTarget);
      el('continent-sculpt-target-field').hidden = !hasTarget;
      el('continent-sculpt-levels').hidden = !hasTarget;
      levelPalette.sync();
      el('continent-sculpt-strength-field').hidden = isDraw() || isMove() || Boolean(spec?.crater)
        || Boolean(spec?.describe) || Boolean(spec?.terracePass) || Boolean(spec?.lasso);
      el('continent-sculpt-step-field').hidden = tool !== 'reterrace';
      el('continent-sculpt-softness-field').hidden = tool !== 'reterrace';
      const pass = el('continent-sculpt-terrace-pass');
      pass.textContent = isDisc(open) ? t('Stage whole-map pass') : t('Stage whole-region pass');
      pass.hidden = !spec?.terracePass || !open?.region;
      pass.disabled = busy;
      if (tool === 'reterrace') {
        win.AtlasSculptPreview?.terraceStepInput(el('continent-sculpt-step'), settings.stepM, t);
        el('continent-sculpt-softness').value = String(Math.round(settings.softness * 100));
        el('continent-sculpt-softness-value').textContent = `${Math.round(settings.softness * 100)}%`;
      }
      panel.querySelectorAll('[data-lasso-field]').forEach(field => { field.hidden = !spec?.lasso; });
      if (spec?.lasso) win.AtlasSculptPreview?.coastLassoSettings(panel);
      el('continent-sculpt-crater-field').hidden = !spec?.crater;
      el('continent-sculpt-lake-field').hidden = !spec?.crater;
      el('continent-sculpt-crater-kind').value = settings.craterKind;
      // A caldera's depth is a share of its summit; the other craters'
      // depths follow from their size.
      el('continent-sculpt-depth-field').hidden = !spec?.crater || settings.craterKind !== 'caldera';
      el('continent-sculpt-depth').value = String(Math.round(settings.depthShare * 100));
      el('continent-sculpt-depth-value').textContent = `${Math.round(settings.depthShare * 100)}%`;
      el('continent-sculpt-keep-lake').checked = settings.keepLake;
      for (const id of ['stamp', 'stamp-image', 'stamp-blend', 'stamp-turn', 'stamp-hardness', 'stamp-dig']) {
        el(`continent-sculpt-${id}-field`).hidden = !spec?.stamp;
      }
      // The chosen landform's note and the size it usually has.
      const stampInfo = globalThis.AtlasSculptPreview?.STAMP_SHAPE_INFO?.[settings.stampShape];
      const stampNote = el('continent-sculpt-stamp-note');
      stampNote.hidden = !spec?.stamp || !stampInfo;
      stampNote.textContent = stampInfo ? `${t(stampInfo.note)} ${t('Usually {low} to {high} across.', {
        low: cellText(2 * stampInfo.sizeKm[0]), high: cellText(2 * stampInfo.sizeKm[1]) })}` : '';
      el('continent-sculpt-stamp-shape').querySelector('option[value="image"]').disabled = !settings.stampImage;
      el('continent-sculpt-stamp-shape').value = settings.stampShape;
      el('continent-sculpt-stamp-blend').value = settings.stampBlend;
      el('continent-sculpt-stamp-turn').value = String(settings.stampTurn);
      el('continent-sculpt-stamp-hardness').value = String(settings.stampHardness);
      el('continent-sculpt-stamp-hardness-value').textContent = `${Math.round(settings.stampHardness * 100)}%`;
      el('continent-sculpt-stamp-dig').checked = settings.stampDig;
      el('continent-sculpt-island-field').hidden = tool !== 'island';
      el('continent-sculpt-crisp-field').hidden = tool !== 'island';
      el('continent-sculpt-overwrite-field').hidden = tool !== 'island';
      el('continent-sculpt-island-shape').value = settings.islandShape;
      el('continent-sculpt-crisp').checked = settings.crisp;
      el('continent-sculpt-overwrite').checked = settings.overwrite;
      el('continent-sculpt-chain-field').hidden = !isMove() || !settings.chains;
      el('continent-sculpt-chain').value = settings.chain;
      el('continent-sculpt-built-shape-field').hidden = tool !== 'built_island';
      el('continent-sculpt-straight-field').hidden = tool !== 'built_island';
      el('continent-sculpt-built-shape').value = settings.builtShape;
      el('continent-sculpt-straight').checked = settings.builtStraight;
      el('continent-sculpt-size-field').hidden = ['wall', 'river', 'pin', 'built_island', MOVE_TOOL.id].includes(tool)
        || Boolean(spec?.lasso)
        || (tool === 'island' && ['rectangle', 'polygon'].includes(settings.islandShape));
      if (open) {
        const named = words(open);
        // A disc has no equator; its middle meridian is a line through the hub.
        const mirror = el('continent-sculpt-mirror');
        if (isDisc(open) && settings.mirror === 'equator') settings.mirror = 'off';
        const kind = isDisc(open) ? 'disc' : 'globe';
        if (mirror.dataset.kind !== kind) {
          const rows = [['off', t('No mirror')]];
          if (kind === 'globe') rows.push(['equator', t('Across the equator')]);
          rows.push(['meridian', kind === 'disc' ? t('Across a line through the hub') : t("Across the map's middle meridian")]);
          mirror.innerHTML = rows.map(([value, label]) => `<option value="${value}">${escapeHtml(label)}</option>`).join('');
          mirror.dataset.kind = kind;
        }
        mirror.value = settings.mirror;
        el('continent-sculpt-title').textContent = named.title;
        el('continent-sculpt-draw-legend').textContent = named.drawGroup;
        panel.querySelector('[data-panel-close]')?.setAttribute('aria-label', named.close);
        el('continent-sculpt-note').textContent = isMove()
          ? named.move
          : isDraw()
          ? named.drawn
          : isDisc(open)
          ? t('Painted on the disc’s {cell} cells; Apply simulates the disc again with it.', {
            cell: cellText(simulatedCellKm(open.info)) })
          : (open.region
            ? t('Painted on the region’s {cell} cells. Its average over each cell above it, and over each world cell, becomes the world’s edit; its full shape stays on the region.', {
              cell: cellText(simulatedCellKm(open.info)) })
            : t('Painted on the continent’s {cell} cells. Its average over each world cell becomes the world’s edit; its full shape stays on the continent.', {
              cell: cellText(open.info.frame.cell_km) }));
      }
      el('continent-sculpt-hint').textContent = isMove()
        ? t('Click an island to pick it up, then drag it; drag its round handle to turn it (hold Shift for 15° steps).')
        : isDraw()
        ? (drawLimits().max === 1 ? t('Click the map to place it.')
          : drawLimits().max === 2 ? t('Click two opposite corners.')
            : t('Click the points, then Finish (or press Enter).'))
        : spec?.crater
        ? t('Click the centre; Size is the rim’s radius. A caldera moves onto the highest ground within its rim.')
        : spec?.stamp
        ? t('Click where it goes; Size is from its middle to each side. It shows on the map at once.')
        : spec?.lasso
        ? t('Drag around the coast to draw a loop. Release to stage it.')
        : spec?.describe
        ? ''
        : heightMode || spec?.target
        ? t('Drag to paint. Alt-click picks a height.')
        : t('Drag to paint; a click is one dab. Shift-drag moves the map.');
      el('continent-sculpt-shape').hidden = !gesture?.draw;
      const list = el('continent-sculpt-pending');
      list.innerHTML = pending.map((row, index) => `<li data-pending="${index}">${escapeHtml(describe(row))}</li>`).join('');
      el('continent-sculpt-key').hidden = !pending.length;
      el('continent-sculpt-apply').disabled = busy || !pending.length;
      el('continent-sculpt-discard').disabled = busy || !pending.length;
      el('continent-sculpt-undo').disabled = busy;
      panel.dataset.pending = String(pending.length);
      panel.setAttribute('aria-busy', busy ? 'true' : 'false');
    }

    function describe(row) {
      const record = row.record;
      if (row.island) {
        const area = grouped(row.island.pick.area_km2 || 0, row.island.pick.area_km2 < 100 ? 1 : 0);
        if (isDisc(current())) return t('Move island: {area} km² on the disc', { area });
        if (row.island.pick.chain?.scope === 'group') return `${t('Moved island chain')} · ${win.AtlasUnits.format('area-km2', row.island.pick.area_km2, { digits: 0 })}`;
        if (row.island.kind === 'world') return t('Move island: {area} km² of the world’s land', { area });
        return row.island.kind === 'continent'
          ? t('Move island: {area} km² on the continent', { area })
          : t('Move island: {area} km² on the region', { area });
      }
      if (row.bucket === 'custom_pois') {
        return record.fantasy_key
          ? t('Place of power: {name}', { name: record.name })
          : t('Place in the Compendium: {name}', { name: record.name });
      }
      if (record.mode === 'fold') {
        const summary = row.summary || {};
        const modeName = win.AtlasSculptPreview.heightModeLabel(record.height_mode, t);
        const label = modeName ? `${modeName} · ${win.AtlasUnits.format('length-m', record.target_m, { digits: 2 })}`
          : t(toolSpec(record.tool)?.label || record.tool);
        const values = {
          tool: row.words ? `“${row.words}”`
            : record.fill === 'whole' ? `${label} · ${t('Whole region')}` : label,
          fine: grouped(Math.max(summary.fine_raised_m || 0, summary.fine_lowered_m || 0)),
          world: grouped(Math.max(summary.world_raised_m || 0, summary.world_lowered_m || 0), 1),
          cells: grouped(summary.world_cells || 0) };
        const one = summary.world_cells === 1;
        if (isDisc(current())) return t('{tool}: {fine} m on the disc', values);
        if (record.made_on?.map === 'region') {
          return one ? t('{tool}: {fine} m on the region, {world} m on 1 world cell', values)
            : t('{tool}: {fine} m on the region, {world} m on {cells} world cells', values);
        }
        return one ? t('{tool}: {fine} m on the continent, {world} m on 1 world cell', values)
          : t('{tool}: {fine} m on the continent, {world} m on {cells} world cells', values);
      }
      const spec = DRAW_TOOLS.find(item => item.id === (record.mode || record.feature_type));
      return isDisc(current()) ? t('{tool}, on the disc', { tool: t(spec?.label || 'Edit') })
        : t('{tool}, at the world’s detail', { tool: t(spec?.label || 'Edit') });
    }

    function onInput(event) {
      const id = event.target?.id;
      if (event.target?.dataset?.coastLasso) {
        win.AtlasSculptPreview?.coastLassoSettings(panel);
        return;
      }
      if (id === 'continent-sculpt-words') {
        scheduleReading();
        return;
      }
      if (id === 'continent-sculpt-crater-kind') {
        settings.craterKind = event.target.value;
        sync();
        return;
      }
      if (id === 'continent-sculpt-keep-lake') { settings.keepLake = event.target.checked; return; }
      if (id === 'continent-sculpt-stamp-shape') {
        // A landform chosen brings the Height and Size into its usual
        // range; this map's cells are fine enough to show it true.
        settings.stampShape = event.target.value;
        const usual = globalThis.AtlasSculptPreview?.stampUsualSettings?.(
          settings.stampShape, settings.height, settings.size);
        if (usual) {
          settings.height = clamp(usual.heightM, 1, 6000);
          settings.size = clamp(usual.sizeKm, minRadius(current()), MAX_RADIUS_KM);
        }
        sync();
        return;
      }
      if (id === 'continent-sculpt-stamp-blend') { settings.stampBlend = event.target.value; return; }
      if (id === 'continent-sculpt-chain') {
        settings.chain = event.target.value;
        // An island picked up and not moved yet is picked up again at the new choice.
        const again = held && held.row < 0 && held.kind === 'world' ? held.at : null;
        held = null;
        sync();
        viewer.draw();
        if (again) pickAt(again);
        return;
      }
      if (id === 'continent-sculpt-stamp-dig') { settings.stampDig = event.target.checked; return; }
      if (id === 'continent-sculpt-stamp-file') {
        const file = event.target.files?.[0];
        event.target.value = '';
        if (file) readStampImage(file);
        return;
      }
      if (id === 'continent-sculpt-island-shape') {
        settings.islandShape = ISLAND_SHAPES[event.target.value] ? event.target.value : 'round';
        if (!settings.crispChosen) settings.crisp = ['rectangle', 'polygon'].includes(settings.islandShape);
        gesture = null;
        sync();
        viewer.draw();
        return;
      }
      if (id === 'continent-sculpt-crisp') {
        settings.crisp = event.target.checked;
        settings.crispChosen = true;
        return;
      }
      if (id === 'continent-sculpt-overwrite') { settings.overwrite = event.target.checked; return; }
      if (id === 'continent-sculpt-built-shape') {
        settings.builtShape = BUILT_SHAPES[event.target.value] ? event.target.value : 'polygon';
        gesture = null;
        sync();
        viewer.draw();
        return;
      }
      if (id === 'continent-sculpt-straight') { settings.builtStraight = event.target.checked; return; }
      if (id === 'continent-sculpt-mirror') { setMirror(event.target.value); return; }
      if (id === 'continent-sculpt-height-mode') {
        settings.heightMode = event.target.value;
        sync();
        viewer.draw();
        return;
      }
      if (id === 'continent-sculpt-step') {
        if (event.target.value) settings.stepM = win.AtlasSculptPreview.terraceStepMetres(event.target.value);
        return;
      }
      const value = Number(event.target?.value);
      if (!Number.isFinite(value)) return;
      if (id === 'continent-sculpt-softness') {
        settings.softness = clamp(value / 100, 0, 1);
        el('continent-sculpt-softness-value').textContent = `${Math.round(value)}%`;
        return;
      }
      if (id === 'continent-sculpt-depth') {
        settings.depthShare = clamp(value, 5, 90) / 100;
        el('continent-sculpt-depth-value').textContent = `${Math.round(value)}%`;
        return;
      }
      if (id === 'continent-sculpt-stamp-turn') {
        settings.stampTurn = ((Math.round(value) % 360) + 360) % 360;
        return;
      }
      if (id === 'continent-sculpt-stamp-hardness') {
        settings.stampHardness = clamp(value, 0, 1);
        el('continent-sculpt-stamp-hardness-value').textContent = `${Math.round(settings.stampHardness * 100)}%`;
        return;
      }
      const physical = win.AtlasSculptPreview.readMeasure(event.target, NaN);
      if (!Number.isFinite(physical)) return;
      if (id === 'continent-sculpt-size') settings.size = clamp(physical, minRadius(current()), MAX_RADIUS_KM);
      else if (id === 'continent-sculpt-river-width') settings.riverWidth = clamp(physical, 0, 1000);
      else if (id === 'continent-sculpt-river-depth') settings.riverDepth = clamp(physical, 0, 500);
      else if (id === 'continent-sculpt-height' && tool === 'built_island') settings.builtHeight = clamp(physical, 1, 120);
      else if (id === 'continent-sculpt-height') settings.height = clamp(physical, 1, 6000);
      else if (id === 'continent-sculpt-target') settings.target = clamp(physical, -12000, 12000);
      else if (id === 'continent-sculpt-strength') settings.strength = clamp(value, 0.05, 1);
      viewer.draw();
    }

    /* The meridian is the one through the middle of the map as it is
       framed when Mirror is chosen: the line the author is looking at. */
    function setMirror(mode) {
      settings.mirror = ['equator', 'meridian'].includes(mode) ? mode : 'off';
      if (settings.mirror === 'meridian') {
        const rect = viewer.canvas()?.getBoundingClientRect?.();
        const middle = rect && viewer.screenToPlace(rect.width / 2, rect.height / 2);
        settings.mirrorLon = Math.round(Number(middle?.lon || 0) * 2) / 2;
      }
      viewer.draw();
    }

    /* A point reflected across the mirror's line. */
    function mirrored(place) {
      if (settings.mirror === 'equator') return { lat: -place.lat, lon: place.lon };
      const lon = 2 * settings.mirrorLon - place.lon;
      return { lat: place.lat, lon: ((lon + 180) % 360 + 360) % 360 - 180 };
    }

    /* A bearing (clockwise from north) reflected across the mirror's line:
       across the equator north and south swap, across a meridian east and
       west, as the World map's Mirror turns its edits. */
    function mirroredBearing(bearing) {
      const turned = settings.mirror === 'equator' ? 180 - bearing : -bearing;
      return ((Math.round(turned) % 360) + 360) % 360;
    }

    /* The points reflected, or null with no mirror or when the reflection
       lies on the line (a stroke along the equator mirrors onto itself). */
    function mirrorPoints(points) {
      if (settings.mirror === 'off' || !points?.length) return null;
      const reflected = points.map(mirrored);
      const far = reflected.some((place, index) => Math.abs(place.lat - points[index].lat)
        + Math.abs(place.lon - points[index].lon) > 0.25);
      return far ? reflected : null;
    }

    function onClick(event) {
      const missing = UNAVAILABLE_TOOLS.find(row => row.id === event.target.closest?.('[data-sculpt-unavailable]')
        ?.dataset.sculptUnavailable);
      if (missing) {
        el('continent-sculpt-status').textContent = t(missing.why);
        return;
      }
      const choice = event.target.closest?.('[data-sculpt-tool]');
      if (choice) {
        tool = choice.dataset.sculptTool;
        gesture = null;
        if (!isMove()) held = null;
        sync();
        viewer.draw();
        return;
      }
      if (event.target.closest?.('[data-panel-close]')) { hide(); return; }
      const action = event.target.closest?.('[data-sculpt-action]')?.dataset.sculptAction;
      if (action === 'apply') apply();
      else if (action === 'undo') undo();
      else if (action === 'discard') discard();
      else if (action === 'finish') finishDrawing();
      else if (action === 'cancel') { gesture = null; sync(); viewer.draw(); }
      else if (action === 'stamp-image') el('continent-sculpt-stamp-file')?.click();
      else if (action === 'terrace-pass' && !busy && current()?.region && toolSpec()?.terracePass) {
        gesture = null;
        measure({ ...strokeEdit(tool, []), fill: 'whole' });
      }
    }

    /* The author's own image for a stamp, read as the World map's Sculptor
       reads it (AtlasSculptPreview readStampImageFile). */
    async function readStampImage(file) {
      const said = el('continent-sculpt-stamp-image-name');
      try {
        settings.stampImage = await win.AtlasSculptPreview.readStampImageFile(file, doc);
        settings.stampShape = 'image';
        if (said) {
          said.textContent = t('{name} · {width} × {height} pixels', { name: file.name,
            width: settings.stampImage.width, height: settings.stampImage.height });
        }
      } catch (error) {
        if (said) said.textContent = error.message;
      }
      sync();
    }

    function show() {
      const open = current();
      if (!open) return;
      build(viewer.stage());
      if (opened !== open) {
        opened = open;
        // A brush about four of the map's cells across to start with (a
        // region's simulated cells, where its strokes are measured).
        settings.size = open.region
          ? clamp(Math.ceil(simulatedCellKm(open.info) * 40) / 10, MIN_REGION_RADIUS_KM, MAX_RADIUS_KM)
          : clamp(Math.round(open.info.frame.cell_km * 4), MIN_RADIUS_KM, MAX_RADIUS_KM);
        const cellKm = open.region ? simulatedCellKm(open.info) : open.info.frame.cell_km;
        const kilometreInputs = [...panel.querySelectorAll('[data-coast-lasso$="_km"]')];
        kilometreInputs.forEach((input, index) => {
          input.max = String(Math.min(1500, Math.max(1, 32 * cellKm)));
          input.step = String(Math.max(0.01, Math.round(5 * cellKm) / 100));
          input.value = String(Math.min(Number(input.max), cellKm * [4, 8, 4][index]));
        });
      }
      // A drawn island's reach is measured on this planet.
      settings.planetRadiusKm = Number(open.info?.frame?.radius_km) || 6371;
      panel.hidden = false;
      doc.querySelector('[data-world-edit-map]')?.setAttribute('aria-expanded', 'true');
      viewer.stage()?.setAttribute('data-sculpt', 'on');
      sync();
      levelPalette.sync(true);
      viewer.draw();
    }

    function hide() {
      if (panel) panel.hidden = true;
      dropGesture();
      doc.querySelector('[data-world-edit-map]')?.setAttribute('aria-expanded', 'false');
      viewer.stage()?.removeAttribute('data-sculpt');
      viewer.draw();
    }

    function toggle() {
      if (panel && !panel.hidden) hide(); else show();
    }

    function active() {
      return Boolean(panel && !panel.hidden && current());
    }

    /* Closed with the continent: what is pending goes with it. */
    function reset() {
      pending = [];
      dropGesture();
      ground?.drop();
      groundRows = new Set();
      held = null;
      settings.chain = 'one';
      settings.chains = false;
      busy = false;
      opened = null;
      hide();
    }

    // -- painting and drawing ---------------------------------------------

    function point(event) {
      const rect = viewer.canvas().getBoundingClientRect();
      const px = event.clientX - rect.left;
      const py = event.clientY - rect.top;
      const place = viewer.screenToPlace(px, py);
      return place ? { ...place, px, py } : null;
    }

    function pointerDown(event) {
      if (!active() || busy || event.button !== 0 || event.shiftKey) return false;
      const at = point(event);
      if (!at) return true;
      if (event.altKey && win.AtlasSculptPreview.hasHeightMode(tool)) {
        const height = ground?.heightAt(at.x, at.y)?.now;
        if (Number.isFinite(height)) {
          settings.target = Math.round(height * 100) / 100;
          if (settings.heightMode === 'relative' && tool !== 'flatten') settings.heightMode = 'set';
          sync();
          say(t('Target height {height}', { height: win.AtlasUnits.format('length-m', height) }));
        } else {
          say(t('The terrain under the pointer is still loading'));
        }
        return true;
      }
      if (isMove()) {
        beginMove(at);
        return true;
      }
      if (toolSpec()?.lasso) {
        gesture = { lasso: true, points: [at] };
        viewer.draw();
        return true;
      }
      if (isDraw()) {
        if (!gesture?.draw) gesture = { draw: true, tool, points: [] };
        gesture.points.push(at);
        if (gesture.points.length >= drawLimits().max) finishDrawing();
        else { sync(); viewer.draw(); }
        return true;
      }
      if (toolSpec()?.describe && !described.reading) {
        say(readingText());
        return true;
      }
      // A textured brush's seed counts the stroke's points
      // (sculpt_stroke.detail_seed), so the texture under the pointer was
      // the one-point stroke's and changed when it was measured. It is
      // pinned where the stroke begins, as the World map's live stroke pins
      // it, and the record carries it.
      const seed = TEXTURED_TOOLS.includes(tool) ? Math.floor(Math.random() * 2147483647) : undefined;
      gesture = { paint: true, tool, points: [at], seed };
      // The stroke repaints the ground under it from here on, before it
      // is measured, where the brush moves ground and the ground is held;
      // a crater or a described area is shown where it lands at once.
      const spec = toolSpec(tool);
      gesture.live = paintsLive(tool) && (spec?.crater ? ground.place([craterEdit([at])], at, minRadius(current()))
        : spec?.describe ? ground.place(describedEdits(at), at, minRadius(current()))
          : ground.begin(strokeEdit(tool, [at], false, seed), at, minRadius(current())));
      viewer.draw();
      return true;
    }

    function pointerMove(event) {
      if (gesture?.move) {
        const at = point(event);
        if (!at) return true;
        gesture.last = at;
        if (Math.hypot(at.px - gesture.anchor.px, at.py - gesture.anchor.py) > 3) gesture.moved = true;
        if (gesture.moved && gesture.phase === 'drag') dragTo(at);
        else if (gesture.moved && gesture.phase === 'turn') turnTo(at, event.shiftKey);
        viewer.draw();
        return true;
      }
      if (gesture?.lasso) {
        const at = point(event), last = gesture.points.at(-1);
        if (at && Math.hypot(at.px - last.px, at.py - last.py) >= 5) {
          gesture.points.push(at);
          viewer.draw();
        }
        return true;
      }
      if (!gesture?.paint) return false;
      // A crater, a stamp or a described area is placed at the one point pressed.
      const placed = toolSpec(gesture.tool);
      if (placed?.crater || placed?.stamp || placed?.describe) return true;
      const at = point(event);
      if (!at) return true;
      const last = gesture.points[gesture.points.length - 1];
      const radiusPx = viewer.kmToScreen(settings.size);
      if (Math.hypot(at.px - last.px, at.py - last.py) >= Math.max(3, radiusPx * 0.25)
          && gesture.points.length < MAX_NODES) {
        gesture.points.push(at);
        if (gesture.live) ground.extend(at, event.timeStamp || win.performance?.now?.() || 0);
        viewer.draw();
      }
      return true;
    }

    function pointerUp(event) {
      if (gesture?.move) {
        const done = gesture;
        gesture = null;
        // Still being picked up: the answer holds it, without a move.
        if (done.phase !== 'pick' && done.moved && held) commitMove(held);
        viewer.draw();
        return true;
      }
      if (gesture?.lasso) {
        const { points } = gesture;
        gesture = null;
        viewer.draw();
        if (event?.type === 'pointercancel') return true;
        const preview = win.AtlasSculptPreview;
        const edit = preview.coastLassoRecord(points, preview.coastLassoSettings(panel));
        if (points.length < 3) {
          say(t('Drag around the coast to draw a loop. Release to stage it.'));
        } else if (!win.AtlasSculptEngine?.polygonCorners(edit.path)) {
          say(t('A filled polygon cannot go all the way round a pole'));
        } else {
          measure(edit, { outline: points });
        }
        return true;
      }
      if (!gesture?.paint) return Boolean(gesture?.draw && active());
      const stroke = gesture;
      gesture = null;
      paintStroke(stroke.tool, stroke.points, false, stroke.seed);
      return true;
    }

    /* A described area: each of its brushes, one dab of Size's radius at
       its middle (a crater's rim on the area's edge), in the order its words
       name them; and the place they describe, kept as a story pin with the
       words as its lore, as the World map keeps a described region: a place
       of power of the kind of magic the words name, if any. */
    /* The dabs a described area's words stand for, at `at`. */
    function brushSurface() {
      const open = current();
      return isDisc(open) ? { disc_face: open.info.frame.lat0 < 0 ? 'back' : 'front' } : {};
    }

    function describedEdits(at) {
      const path = [{ lat: at.lat, lon: at.lon }];
      return (described.reading?.brushes || []).map(brush => (brush.tool === 'crater' ? {
        ...brushSurface(), tool: 'crater', path, radius_km: settings.size * CRATER_REACH, crater_kind: brush.crater_kind,
        ...(brush.crater_kind === 'caldera' ? { depth_share: settings.depthShare } : {}),
        keep_lake: Boolean(brush.keep_lake),
      } : {
        ...brushSurface(), tool: brush.tool, path, radius_km: settings.size, hardness: 0.35,
        strength: brush.strength ?? 0.75, delta_m: brush.delta_m ?? settings.height,
        target_m: brush.target_m ?? settings.target,
      }));
    }

    async function paintDescribed(at) {
      const reading = described.reading;
      if (!reading) return;
      const text = described.text;
      const edits = describedEdits(at);
      for (const [index, edit] of edits.entries()) {
        // The dabs still to be measured stay shown while this one is.
        if (index) ground?.place(edits.slice(index), at, minRadius(current()));
        // A dab off the map stops the rest: the author moves and clicks again.
        if (!await measure(edit, { label: text })) return;
      }
      const kind = reading.kind || t('Described place');
      const record = prepare('custom_pois', {
        name: kind.slice(0, 120), lat: at.lat, lon: at.lon, kind, description: text.slice(0, 2000),
        magical: Boolean(reading.fantasy), described: true,
        area_km2: Math.round(Math.PI * settings.size * settings.size * 10) / 10,
        ...(reading.fantasy ? { fantasy_key: reading.fantasy } : {}),
      });
      pending.push({ bucket: 'custom_pois', record, points: [at] });
      sync();
      viewer.draw();
    }

    /* A painted stroke's edit, as it is measured and as it is painted;
       ``twin``: the mirror image of the one just painted; ``seed``: a
       textured brush's pinned seed. */
    function strokeEdit(strokeTool, points, twin = false, seed = undefined) {
      if (toolSpec(strokeTool)?.stamp) return stampEdit(points[0], twin);
      return {
        ...brushSurface(), tool: strokeTool, path: points.map(p => ({ lat: p.lat, lon: p.lon })),
        radius_km: settings.size, hardness: 0.35,
        strength: toolSpec(strokeTool)?.terracePass ? 1 : settings.strength,
        delta_m: settings.height, target_m: settings.target,
        ...(['raise', 'lower'].includes(strokeTool)
          ? win.AtlasSculptPreview.heightTargetFields(settings.heightMode, settings.target) : {}),
        ...(strokeTool === 'reterrace' ? { step_m: settings.stepM, softness: settings.softness } : {}),
        ...(seed !== undefined ? { detail_seed: seed } : {}),
      };
    }

    /* A stamp set down at `at`: the record the World map's Stamp tool
       makes (world/sculpt_stamp.py), its image travelling in it. The
       mirror image (``twin``) is turned as it is moved. */
    function stampEdit(at, twin = false) {
      const image = settings.stampShape === 'image' ? settings.stampImage : null;
      return {
        ...brushSurface(), tool: 'stamp', path: [{ lat: at.lat, lon: at.lon }], radius_km: settings.size,
        hardness: settings.stampHardness, strength: settings.strength,
        delta_m: (settings.stampDig ? -1 : 1) * settings.height,
        stamp_shape: image ? 'image' : (settings.stampShape === 'image' ? 'volcano' : settings.stampShape),
        stamp_blend: settings.stampBlend,
        bearing_deg: twin ? mirroredBearing(settings.stampTurn) : settings.stampTurn,
        ...(image ? { stamp_image: { ...image } } : {}),
      };
    }

    /* The Crater tool's edit at the first of `points`. */
    function craterEdit(points) {
      return {
        ...brushSurface(), tool: 'crater', path: [{ lat: points[0].lat, lon: points[0].lon }],
        radius_km: settings.size * CRATER_REACH, crater_kind: settings.craterKind,
        // A caldera's depth, as the World map's Crater tool records it.
        ...(settings.craterKind === 'caldera' ? { depth_share: settings.depthShare } : {}),
        keep_lake: settings.keepLake,
      };
    }

    /* ``twin``: this is the mirror image of the stroke just measured; it
       joins that stroke's undo step, and falling off the map only says so. */
    async function paintStroke(strokeTool, points, twin = false, seed = undefined) {
      const open = current();
      if (!open) return;
      if (toolSpec(strokeTool)?.describe) {
        paintDescribed(points[0]);
        return;
      }
      const edit = toolSpec(strokeTool)?.crater ? craterEdit(points)
        : strokeEdit(strokeTool, points, twin, seed);
      const measured = await measure(edit, { twin });
      // The reflection runs backwards, as on the World map, so a stroke's
      // left and right are the mirror image's own.
      const reflected = measured && !twin && mirrorPoints(points);
      if (reflected) await paintStroke(strokeTool, reflected.reverse(), true, seed);
    }

    /* A stroke measured on the map's own ground and staged, labelled with
       the words it was described by, if any; whether it was. */
    async function measure(edit, { label = '', twin = false, outline = null } = {}) {
      const open = current();
      if (!open) return false;
      busy = true;
      let measured = false;
      sync();
      say(words(open).measuring);
      const folds = pending.filter(row => row.record.mode === 'fold').map(row => row.record);
      try {
        const { ok, body } = await (open.region
          ? post(route(open, 'region-sculpt'), {
            region: open.region, level: open.level, edit, pending: folds,
            step: edit.fill === 'whole' ? undefined : regionStep(open.info, open.camera.scale, edit.radius_km) })
          : post(route(open, 'continent-sculpt'), { number: open.number, edit, pending: folds }));
        if (current() !== open) return;
        if (!ok && twin) {
          say(t('The mirror image falls off this map; only the stroke you painted is kept.'));
          return;
        }
        if (!ok) {
          say(win.AtlasInterfaceLanguage?.say?.(body.i18n?.error, body.error)
            || body.error || t('The stroke could not be measured.'));
          return;
        }
        /* Each stroke its own edit: the server names a stroke by what it
           does, so the same dab made again (after an Apply, or twice in one
           batch) came back with the saved one's id and Apply refused with
           "Review requires unique edit identities" (fresh-eyes walk,
           Delta V16). An id the stroke already carried is kept. */
        const record = prepare('elevation_nudges', edit.id ? body.record : { ...body.record, id: '' });
        const preview = { ...body.preview, delta: decodeDelta(body.preview.delta_f32, body.preview.rows * body.preview.cols) };
        const inks = changes()?.INKS || { raised: '#f3a24f', lowered: '#54b7df', casing: 'rgba(10,12,16,0.78)' };
        const contours = changes()?.changeContours && win.AtlasSculptFinePatch
          ? changes().changeContours(win.AtlasSculptFinePatch, preview.cols, preview.rows,
            new Float32Array(preview.delta.length), preview.delta)
          : [];
        pending.push({ bucket: 'elevation_nudges', record, preview, contours, summary: body.summary,
          picture: changePicture(doc, preview, inks), words: label, outline, ...(twin ? { twin: true } : {}) });
        measured = true;
        // The stroke's metres are its row in the pending list; said here
        // too, the panel read the same line twice.
        say(words(open).staged);
      } catch (error) {
        say(String(error?.message || error));
      } finally {
        busy = false;
        // The stroke painted under the pointer gives way to the change the
        // server measured, which is the one Apply sends.
        ground?.end();
        syncGround();
        sync();
        viewer.draw();
      }
      return measured;
    }

    // -- moving an island --------------------------------------------------

    /* A place as the viewer's cells (its frame's), or null. */
    function cellsOf(place) {
      const frame = current()?.info.frame;
      const fraction = frame && win.AtlasLaea?.toFraction(frame, place.lat, place.lon);
      return fraction ? [fraction.fx * frame.width, fraction.fy * frame.height] : null;
    }

    function screenOf([x, y]) {
      const open = current();
      const rect = viewer.canvas().getBoundingClientRect();
      return [(x - open.camera.cx) * open.camera.scale + rect.width / 2,
        (y - open.camera.cy) * open.camera.scale + rect.height / 2];
    }

    /* Where the held island's picture goes: the rotation the edit makes
       (sculpt-engine.js moveRotation), read on the viewer's plane at the
       point it was picked up by. The region is small enough that the plane
       turns and shifts it as the sphere does. */
    function placement(island) {
      const sheet = sheetMove(island);
      if (sheet) {
        // A flat sheet's move is rigid in its km (world/region_island_moves.py
        // _sheet_carry), and its map's cells are square km: the picture is
        // carried from the source to the target and turned about it.
        const from = cellsOf(island.ref);
        const source = cellsOf(island.source);
        const target = cellsOf(island.target);
        if (!from || !source || !target) return null;
        const angle = island.turn * Math.PI / 180;
        const dx = from[0] - source[0];
        const dy = from[1] - source[1];
        const to = [target[0] + dx * Math.cos(angle) - dy * Math.sin(angle),
          target[1] + dx * Math.sin(angle) + dy * Math.cos(angle)];
        return { from, to, angle };
      }
      const engine = win.AtlasSculptEngine;
      // A world landmass round the world moves by a shift (moveOf).
      const matrix = wraps(island)
        ? engine.moveOf({ ...island.pick.record, source: island.source, target: island.target })
        : engine.moveRotation(island.source, island.target, island.turn);
      const ref = island.ref;
      const north = { lat: ref.lat + (ref.lat > 89 ? -0.01 : 0.01), lon: ref.lon };
      const from = cellsOf(ref);
      const to = cellsOf(engine.movePoint(matrix, ref.lat, ref.lon));
      const fromNorth = cellsOf(north);
      const toNorth = cellsOf(engine.movePoint(matrix, north.lat, north.lon));
      if (!from || !to || !fromNorth || !toNorth) return null;
      const angle = Math.atan2(toNorth[1] - to[1], toNorth[0] - to[0])
        - Math.atan2(fromNorth[1] - from[1], fromNorth[0] - from[0]);
      return { from, to, angle };
    }

    /* The held island's round handle: above where it now stands, turned
       with it, beyond its outline (never further than 160 pixels). */
    /* Whether the held island is a world landmass round the whole world,
       which moves north, south, east or west and is not turned. */
    function wraps(island) {
      return Boolean(island?.kind === 'world' && island.pick?.record?.wraps);
    }

    /* The flat sheet a held continent or region island moves on
       (map-geometry.js groundSheet), or null on a globe or a disc, and for
       a World map landmass, which the World map moves. */
    function sheetMove(island) {
      if (!island || island.kind === 'world') return null;
      return win.AtlasMapGeometry?.groundSheet?.() || null;
    }

    function turnHandle(island) {
      if (wraps(island)) return null;
      const place = placement(island);
      if (!place) return null;
      const scale = current().camera.scale;
      let reach = 0;
      for (const [x, y] of loopsOf(island).flat()) {
        reach = Math.max(reach, Math.hypot(x - place.from[0], y - place.from[1]) * scale);
      }
      const out = Math.min(160, reach + 24);
      const [cx, cy] = screenOf(place.to);
      const turn = island.turn * Math.PI / 180;
      return { px: cx + out * Math.sin(turn), py: cy - out * Math.cos(turn), cx, cy };
    }

    /* The outlines the held land is drawn by: its own, or each island's of
       the chain it takes along. */
    function loopsOf(island) {
      return island.pick.chain_cells?.length ? island.pick.chain_cells : [island.pick.outline_cells];
    }

    /* Whether a point (viewer cells) lies on the island where it now stands. */
    function insideHeld(island, at) {
      const place = placement(island);
      if (!place) return false;
      const dx = at.x - place.to[0];
      const dy = at.y - place.to[1];
      const cos = Math.cos(-place.angle);
      const sin = Math.sin(-place.angle);
      const x = place.from[0] + dx * cos - dy * sin;
      const y = place.from[1] + dx * sin + dy * cos;
      return loopsOf(island).some(outline => {
        let hit = false;
        for (let i = 0, j = outline.length - 1; i < outline.length; j = i, i += 1) {
          const [xi, yi] = outline[i];
          const [xj, yj] = outline[j];
          if ((yi > y) !== (yj > y) && x < (xj - xi) * (y - yi) / (yj - yi) + xi) hit = !hit;
        }
        return hit;
      });
    }

    function beginMove(at) {
      const handle = held ? turnHandle(held) : null;
      if (handle && Math.hypot(at.px - handle.px, at.py - handle.py) <= HANDLE_PX) {
        gesture = { move: true, phase: 'turn', anchor: at, last: at, startTurn: held.turn, moved: false };
        return;
      }
      if (!(held && insideHeld(held, at))) {
        const index = pending.findIndex(row => row.island && insideHeld(row.island, at));
        if (index >= 0) {
          held = { ...pending[index].island, row: index };
        } else {
          // Picked up from the map's ground: the server finds the island.
          // Until it answers, the land pressed is shown lifted under the
          // pointer, from the ground held (sculpt-ground-live landmass).
          gesture = { move: true, phase: 'pick', anchor: at, last: at, moved: false,
            lifted: ground?.landmass?.(at.x, at.y) || null };
          pickAt(at);
          return;
        }
      }
      gesture = { move: true, phase: 'drag', anchor: at, last: at, startTarget: { ...held.target },
        moved: false };
      viewer.draw();
    }

    async function pickAt(at) {
      const open = current();
      busy = true;
      sync();
      say(t('Picking up the island…'));
      let answer;
      try {
        const pick = { lat: at.lat, lon: at.lon, together: settings.chain };
        answer = await (open.region
          ? post(route(open, 'region-sculpt'), { region: open.region, level: open.level, pick })
          : post(route(open, 'continent-sculpt'), { number: open.number, pick }));
      } catch (error) {
        answer = { ok: false, body: { error: String(error?.message || error) } };
      } finally {
        busy = false;
      }
      if (current() !== open) return;
      const { ok, body } = answer;
      if (!ok) {
        held = null;
        if (gesture?.phase === 'pick') gesture = null;
        say(body.error || t('The island could not be picked up.'));
        sync();
        viewer.draw();
        return;
      }
      const source = body.kind === 'world' ? body.record.source : body.source;
      held = { kind: body.kind, pick: body, source, target: { ...source }, turn: 0, row: -1,
        at: { lat: at.lat, lon: at.lon },
        ref: body.kind === 'world' ? { lat: at.lat, lon: at.lon } : source,
        sea: seaInk(body.outline_cells) };
      // The first island of a chain picked up here offers to take the others.
      const chain = body.chain;
      if (chain && !chain.unknown && chain.count > 1) settings.chains = true;
      const lifted = win.AtlasUnits.format('area-km2', body.area_km2, { digits: 0 });
      say(chain?.unknown
        ? t('Picked up one island of {area}, by itself. This chain was drawn before CartoVox kept chains together and one of its islands has moved since. Rebuild the world and the whole chain can move.', { area: lifted })
        : chain?.scope === 'group'
        ? t('Picked up a chain of {count} islands, {area} · drag it to move them together', { count: chain.count, area: lifted })
        : chain?.scope === 'one' && chain.count > 1
        ? t('Picked up one island of a chain of {count} · set Move together to Whole chain to move them all', { count: chain.count })
        : isDisc(open)
        ? t('Picked up an island of {area} km²; drag it to move it', {
          area: grouped(body.area_km2, body.area_km2 < 100 ? 1 : 0) })
        : wraps(held)
        ? t('Picked up {area} km² of land that reaches all the way round the world; drag it north, south, east or west, it cannot be turned', { area: grouped(body.area_km2) })
        : body.kind === 'world'
        ? t('Picked up {area} km² of the world’s land; drag it to move it', { area: grouped(body.area_km2) })
        : t('Picked up an island of {area} km²; drag it to move it', {
          area: grouped(body.area_km2, body.area_km2 < 100 ? 1 : 0) }));
      if (gesture?.phase === 'pick') {
        // Still pressed: the drag carries on from where it was pressed.
        gesture.phase = 'drag';
        gesture.startTarget = { ...held.target };
        if (gesture.moved) dragTo(gesture.last);
      }
      sync();
      viewer.draw();
    }

    function dragTo(at) {
      // The grip carries the island: the rotation taking the point pressed
      // to the point under the pointer takes its middle too.
      const sheet = sheetMove(held);
      if (sheet) {
        // On a flat sheet the grip's step in frame degrees is its step in km.
        let east = at.lon - gesture.anchor.lon;
        if (sheet.wraps) east -= 360 * Math.round(east / 360);
        let lat = gesture.startTarget.lat + at.lat - gesture.anchor.lat;
        let lon = gesture.startTarget.lon + east;
        lon = sheet.wraps ? ((lon + 180) % 360 + 360) % 360 - 180 : Math.max(-180, Math.min(180, lon));
        lat = sheet.wraps_y ? ((lat + 90) % 180 + 180) % 180 - 90 : Math.max(-90, Math.min(90, lat));
        const round = value => Math.round(value * 100000) / 100000;
        held.target = { lat: round(lat), lon: round(lon) };
        return;
      }
      const engine = win.AtlasSculptEngine;
      const drag = wraps(held)
        ? { shiftDeg: [at.lat - gesture.anchor.lat, at.lon - gesture.anchor.lon] }
        : engine.moveRotation(gesture.anchor, at, 0);
      const next = engine.movePoint(drag, gesture.startTarget.lat, gesture.startTarget.lon);
      const round = value => Math.round(value * 100000) / 100000;
      held.target = { lat: round(next.lat), lon: round(next.lon) };
    }

    function turnTo(at, snap) {
      const handle = turnHandle(held);
      if (!handle) return;
      const from = Math.atan2(gesture.anchor.px - handle.cx, -(gesture.anchor.py - handle.cy));
      const to = Math.atan2(at.px - handle.cx, -(at.py - handle.cy));
      let turn = gesture.startTurn + (to - from) * 180 / Math.PI;
      if (snap) turn = Math.round(turn / 15) * 15;
      turn = ((turn + 180) % 360 + 360) % 360 - 180;
      held.turn = Math.round(turn * 10) / 10;
    }

    /* The colour of the sea round the island on the map as drawn: its old
       site is painted with it while the island is held away. */
    function seaInk(outline) {
      const canvas = viewer.canvas();
      const context = canvas?.getContext?.('2d');
      if (!context?.getImageData) return SEA_INK;
      const ratio = win.devicePixelRatio || 1;
      let best = null;
      let bluest = -Infinity;
      const stride = Math.max(1, Math.floor(outline.length / 48));
      for (let k = 0; k < outline.length; k += stride) {
        const [px, py] = screenOf(outline[k]);
        if (px < 0 || py < 0 || px * ratio >= canvas.width || py * ratio >= canvas.height) continue;
        let pixel;
        try {
          pixel = context.getImageData(Math.floor(px * ratio), Math.floor(py * ratio), 1, 1).data;
        } catch (_) {
          return SEA_INK;
        }
        if (pixel[3] > 200 && pixel[2] - pixel[0] > bluest) {
          bluest = pixel[2] - pixel[0];
          best = pixel;
        }
      }
      return best ? `rgb(${best[0]}, ${best[1]}, ${best[2]})` : SEA_INK;
    }

    function keepRow(island, row) {
      const kept = { ...row, island: { ...island, row: -1 } };
      if (island.row >= 0 && island.row < pending.length) pending[island.row] = kept;
      else {
        pending.push(kept);
        island.row = pending.length - 1;
      }
    }

    /* Released after a drag or a turn: one pending edit, or the held one's
       replaced. The world's landmass is its own record; an island only the
       continent or region holds is measured on its ground. */
    async function commitMove(island) {
      const open = current();
      const id = island.row >= 0 ? pending[island.row]?.record.id : undefined;
      if (island.kind === 'world') {
        const template = island.pick.record;
        const record = prepare('elevation_nudges', { ...template, target: { ...island.target },
          rotation_deg: island.turn, lat: island.target.lat, lon: island.target.lon,
          ...(id ? { id } : {}) });
        keepRow(island, { bucket: 'elevation_nudges', record });
        say(words(open).moveStaged);
        sync();
        return;
      }
      busy = true;
      sync();
      say(words(open).moveMeasuring);
      const folds = pending.filter((row, index) => index !== island.row && row.record.mode === 'fold')
        .map(row => row.record);
      const edit = { mode: 'island_move', pick: island.pick.pick, target: island.target,
        rotation_deg: island.turn, ...(id ? { id } : {}) };
      try {
        const { ok, body } = await (open.region
          ? post(route(open, 'region-sculpt'), { region: open.region, level: open.level, pending: folds, edit })
          : post(route(open, 'continent-sculpt'), { number: open.number, pending: folds, edit }));
        if (current() !== open) return;
        if (!ok) { say(body.error || t('The move could not be measured.')); return; }
        keepRow(island, { bucket: 'elevation_nudges', record: prepare('elevation_nudges', body.record),
          summary: body.summary });
        say(words(open).staged);
      } catch (error) {
        say(String(error?.message || error));
      } finally {
        busy = false;
        sync();
        viewer.draw();
      }
    }

    /* An island drawn where it is set down: its old site in the sea's
       colour, then the map's own pictures under its outline, moved and
       turned, so it is as sharp as the map round it. */
    function paintIsland(ctx, island, toScreen, inks, live) {
      const place = placement(island);
      const loops = loopsOf(island).filter(loop => loop?.length);
      if (!place || !loops.length) return;
      const scale = current().camera.scale;
      const [ox, oy] = toScreen(0, 0);
      ctx.save();
      const site = new win.Path2D();
      for (const loop of loops) {
        loop.forEach(([x, y], k) => {
          const [sx, sy] = toScreen(x, y);
          if (k) site.lineTo(sx, sy); else site.moveTo(sx, sy);
        });
        site.closePath();
      }
      ctx.fillStyle = island.sea || SEA_INK;
      ctx.fill(site);
      ctx.translate(ox, oy);
      ctx.scale(scale, scale);
      ctx.translate(place.to[0], place.to[1]);
      ctx.rotate(place.angle);
      ctx.translate(-place.from[0], -place.from[1]);
      const shape = new win.Path2D();
      let left = Infinity;
      let top = Infinity;
      let right = -Infinity;
      let bottom = -Infinity;
      for (const loop of loops) {
        loop.forEach(([x, y], k) => {
          if (k) shape.lineTo(x, y); else shape.moveTo(x, y);
          left = Math.min(left, x); right = Math.max(right, x);
          top = Math.min(top, y); bottom = Math.max(bottom, y);
        });
        shape.closePath();
      }
      ctx.save();
      ctx.clip(shape);
      viewer.groundPictures(ctx, { left, top, right, bottom });
      ctx.restore();
      ctx.strokeStyle = inks.path;
      ctx.lineWidth = 1.6 / scale;
      ctx.setLineDash(live ? [6 / scale, 4 / scale] : []);
      ctx.stroke(shape);
      ctx.restore();
      if (live) {
        const handle = turnHandle(island);
        if (!handle) return;
        ctx.beginPath();
        ctx.moveTo(handle.cx, handle.cy);
        ctx.lineTo(handle.px, handle.py);
        ctx.strokeStyle = inks.path;
        ctx.lineWidth = 1.2;
        ctx.stroke();
        ctx.beginPath();
        ctx.arc(handle.px, handle.py, HANDLE_PX * 0.6, 0, Math.PI * 2);
        ctx.fillStyle = inks.path;
        ctx.fill();
        ctx.strokeStyle = inks.casing;
        ctx.stroke();
      }
    }

    async function finishDrawing() {
      if (!gesture?.draw) return;
      const spec = drawLimits(gesture.tool);
      const points = gesture.points;
      if (points.length < spec.min) {
        say(t('Click at least {count} points first.', { count: spec.min }));
        return;
      }
      const drawn = gesture.tool;
      gesture = null;
      if (drawn === 'pin') {
        await savePin(points[0]);
      } else {
        // A disc's island is drawn on the disc's own plane.
        const disc = isDisc(current()) ? { frame: current().info.frame } : null;
        const { bucket, record } = drawnRecord(drawn, points, settings, disc);
        pending.push({ bucket, record: prepare(bucket, record), points });
        const reflected = MIRRORED_DRAWINGS.includes(drawn) && mirrorPoints(points);
        if (reflected) {
          const twin = drawnRecord(drawn, reflected, settings, disc);
          pending.push({ bucket: twin.bucket, record: prepare(twin.bucket, twin.record),
            points: reflected, twin: true });
        }
        say(words().staged);
      }
      sync();
      viewer.draw();
    }

    /* A story pin is saved at once, as on the World map; it joins the maps
       at the next rebuild. */
    async function savePin(at) {
      const open = current();
      if (!open) return;
      const name = await bridge().requestTextInput?.({
        title: t('Name the story pin'), description: t('It is saved now and joins the maps at the next rebuild.'),
        initial: t('Story pin'), confirmLabel: t('Save'),
      });
      if (name === null || name === undefined) return;
      const pin = prepare('custom_pois', { name: String(name).trim().slice(0, 120) || t('Story pin'),
        lat: at.lat, lon: at.lon, kind: 'Landmark', magical: false, description: '' });
      const revision = await activeRevision(open);
      const { ok, body } = await json(route(open, 'story-pins'), {
        method: 'PATCH', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ active_revision: revision, pin: { id: pin.id, name: pin.name, lat: pin.lat,
          lon: pin.lon, kind: pin.kind, magical: pin.magical, description: pin.description } }),
      });
      say(ok ? t('Saved {name}; it joins the maps at the next rebuild', { name: pin.name })
        : (body.error || t('The story pin was not saved')));
    }

    // -- applying and undoing ----------------------------------------------

    async function activeRevision(open) {
      const { ok, body } = await json(route(open, 'edits'));
      return ok ? String(body.active_revision || 'legacy') : String(appState().activeWorldData?.active_revision || 'legacy');
    }

    function overridesOf(rows) {
      const out = { elevation_nudges: [], feature_removals: [], custom_pois: [], region_briefs: [] };
      for (const row of rows) out[row.bucket].push(row.record);
      return out;
    }

    function reviewContent(review) {
      const list = doc.createElement('dl');
      list.className = 'rebuild-review-facts';
      const rows = [];
      const counts = review.changes || {};
      rows.push([t('Edits'), ['added', 'changed', 'removed'].filter(kind => counts[kind])
        .map(kind => t(`{count} ${kind}`, { count: counts[kind] })).join(' · ') || '—']);
      const made = (review.made_on || []).filter(row => row.map === 'continent' || row.map === 'region');
      if (made.length) {
        // A disc's edits are all made on the disc.
        rows.push([t('Made on'), isDisc(current()) ? t('the disc')
          : [...new Set(made.map(row => row.name || (row.map === 'region'
            ? t('Region') : t('Continent {number}', { number: row.number }))))]
            .map(name => t('the {name} map', { name })).join(' · ')]);
      }
      rows.push([t('Maps updated'), isDisc(current()) ? t('the disc')
        : (review.maps || [{ map: 'world' }]).map(row => (row.map === 'world'
          ? t('The world') : t('the {name} map', { name: row.name }))).join(' · ')]);
      for (const [label, value] of rows) {
        const line = doc.createElement('div');
        const term = doc.createElement('dt'); term.textContent = label;
        const detail = doc.createElement('dd'); detail.textContent = value;
        line.append(term, detail); list.appendChild(line);
      }
      return list;
    }

    /* Review a batch, rebuild the world with it and bring the continent up
       to date. `strategy` "append" adds `overrides`; "replace" makes them
       the world's whole list (an undo). */
    async function rebuild(open, overrides, strategy, title) {
      const revision = await activeRevision(open);
      const review = await post(route(open, 'sculpt-review'), {
        overrides, override_strategy: strategy, active_revision: revision });
      if (current() !== open) return false;
      if (!review.ok) { say(review.body.error || t('Rebuild review failed')); return false; }
      const local = review.body.local_rebuild?.decision === 'local';
      const answer = await bridge().requestConfirmation?.({
        eyebrow: t('Rebuild review'), title, description: review.body.scope || '',
        content: reviewContent(review.body), confirmLabel: t('Apply and re-simulate'),
        alternativeLabel: local ? t('Rebuild the whole world instead') : '',
      });
      if (!answer || current() !== open) return false;
      const started = await post(route(open, 'resimulate'), {
        preset: appState().activePreset, active_revision: revision, override_strategy: strategy,
        overrides, rebuild_scope: local && answer !== 'alternative' ? 'local' : 'whole' });
      if (!started.ok) { say(started.body.error || t('The rebuild could not start.')); return false; }
      // The map's tiles are written again under it: none is asked for until
      // it is brought up to date, or the rebuild ends without it.
      viewer.holdTiles?.(true);
      refreshing += 1;
      try {
        return await rebuilt(open);
      } finally {
        refreshing -= 1;
        viewer.holdTiles?.(false);
      }
    }

    /* The rebuild started: followed to its end, then the map brought up to
       date with it. */
    async function rebuilt(open) {
      const previousUpdates = updates;
      say(isDisc(open) ? t('Rebuilding the disc with the edit…') : t('Rebuilding the world with the edit…'));
      const finished = await new Promise(resolve => {
        if (!bridge().pollGenerationLogs) { resolve(false); return; }
        bridge().pollGenerationLogs(open.worldId, {
          onComplete: () => resolve(true), onFailure: () => resolve(false), onCancel: () => resolve(false),
        });
      });
      if (!finished) { say(t('The world was not rebuilt; nothing changed.')); return false; }
      await worldSettled();
      const homeOpening = viewer.waitForHome?.(open);
      if (homeOpening && !await homeOpening) return true;
      const shown = current();
      if (shown === open) await bringUpToDate(open);
      else if (open.home && shown?.home && shown.worldId === open.worldId
          && shown.region === open.region && shown.level === open.level
          && shown.info?.status === 'generated' && updates === previousUpdates) {
        // The world's normal reopen has already built these tiles. Finish
        // the sculpt on that replacement without asking it to build again.
        markUpdated(shown);
      }
      return true;
    }

    /* The rebuilt world is opened again by the job's own follow-up; the
       continent is updated once that is done. */
    function worldSettled() {
      return new Promise(resolve => {
        let waited = 0;
        const check = () => {
          waited += 1;
          if (!appState().isGenerating || waited > 600) resolve();
          else win.setTimeout(check, 100);
        };
        win.setTimeout(check, 0);
      });
    }

    /* The continent's (or region's) tiles the world's change reaches,
       built again: on open when it is out of date, and at once after an
       edit applied here. A region world's region settles its peoples again
       where the ground changed (world/region_peoples.py). */
    async function bringUpToDate(open) {
      refreshing += 1;
      try {
        await updateTiles(open);
      } finally {
        refreshing -= 1;
      }
      // The ground under the view is read again, now it is there.
      if (viewer.current()) viewer.draw();
    }

    async function updateTiles(open) {
      say(words(open).updating);
      const world = `/api/worlds/${encodeURIComponent(open.worldId)}`;
      const { ok, body } = await (open.region
        ? post(`${world}/region-maps/${encodeURIComponent(open.region)}/generate`, { level: open.level })
        : post(`${world}/continents/${open.number}/generate`, {}));
      if (!ok) {
        say(body.error || (isDisc(open) ? t('The disc could not be updated.') : open.region ? t('The region map could not be updated.')
          : t('The continent map could not be updated.')));
        return;
      }
      const kind = open.region ? 'region_map' : 'continent_map';
      let built = false;
      if (body.status !== 'ready') {
        // The map is drawn as it was built while the update runs, each of
        // its tiles taken in as it lands (followUpdate), not all at the end.
        viewer.holdTiles?.(false);
        viewer.followUpdate?.(true);
        await new Promise(resolve => {
          if (!bridge().pollGenerationLogs) { resolve(); return; }
          bridge().pollGenerationLogs(open.worldId, {
            kind,
            ...(open.region ? { regionView: { region: open.region, level: open.level } } : {}),
            onComplete: () => { built = true; resolve(); }, onFailure: resolve, onCancel: resolve,
          });
        });
        viewer.followUpdate?.(false);
        if (!built) return;
      }
      // Its tiles are written: the map may ask for them again.
      viewer.holdTiles?.(false);
      if (viewer.current() === open) {
        if (!await viewer.reload({ standing: body.status !== 'ready' })) return;
        // The build dock's "ready · Open the map" would offer the map that
        // is already on screen, updated; a failure stays to be read.
        if (built && el('generation-dock')?.dataset.jobKind === kind) el('btn-dock-dismiss')?.click();
      }
      if (viewer.current() === open) markUpdated(open);
    }

    function markUpdated(open) {
      updates += 1;
      if (panel) panel.dataset.updated = String(updates);
      viewer.stage()?.setAttribute('data-updated', String(updates));
      // The region's own readers (its Atlas plates) read it again.
      if (open.region) doc.dispatchEvent(new win.CustomEvent('cartovox:region-updated', { detail: { worldId: open.worldId } }));
      say(words(open).done);
    }

    async function apply() {
      const open = current();
      if (!open || busy || !pending.length) return;
      busy = true;
      sync();
      try {
        const many = { count: pending.length };
        const question = isDisc(open)
          ? (pending.length === 1 ? t('Apply 1 edit to the disc?') : t('Apply {count} edits to the disc?', many))
          : open.region
          ? (pending.length === 1 ? t('Apply 1 region edit?') : t('Apply {count} region edits?', many))
          : (pending.length === 1 ? t('Apply 1 continent edit?') : t('Apply {count} continent edits?', many));
        const done = await rebuild(open, overridesOf(pending), 'append', question);
        if (done) {
          pending = [];
          held = null;
          // The map's tiles hold the edits now; its ground is read again.
          ground?.drop();
          syncGround();
        }
      } finally {
        busy = false;
        sync();
        viewer.draw();
      }
    }

    function discard() {
      pending = [];
      dropGesture();
      syncGround();
      held = null;
      say(t('The pending edits were discarded.'));
      sync();
      viewer.draw();
    }

    async function undo() {
      if (gesture) { dropGesture(); sync(); viewer.draw(); return; }
      if (held && held.row < 0) { held = null; sync(); viewer.draw(); return; }
      if (pending.length) {
        // A mirrored pair is one step.
        if (pending.pop().twin && pending.length) pending.pop();
        if (held && held.row >= pending.length) held = null;
        // The edited ground loses it at once.
        syncGround();
        say(t('The last pending edit was taken back.'));
        sync();
        viewer.draw();
        return;
      }
      const open = current();
      if (!open || busy) return;
      busy = true;
      sync();
      try {
        const { ok, body } = await json(route(open, 'edits'));
        if (!ok) {
          say(body.error || (isDisc(open) ? t('The disc’s edits could not be read.') : t('The world’s edits could not be read.')));
          return;
        }
        const overrides = body.overrides || {};
        const nudges = overrides.elevation_nudges || [];
        let last = -1;
        nudges.forEach((row, index) => {
          if (madeHere(row, open)) last = index;
        });
        if (last < 0) {
          say(isDisc(open) ? t('No edit made on this disc is left to undo.')
            : open.region ? t('No edit made on this region is left to undo.')
            : t('No edit made on this continent is left to undo.'));
          return;
        }
        const kept = { ...overrides, elevation_nudges: nudges.filter((_row, index) => index !== last) };
        await rebuild(open, kept, 'replace', isDisc(open) ? t('Undo the last edit made on this disc?')
          : open.region ? t('Undo the last edit made on this region?')
          : t('Undo the last edit made on this continent?'));
      } finally {
        busy = false;
        sync();
        viewer.draw();
      }
    }

    // -- drawing on the continent -------------------------------------------

    function paint(ctx, toScreen) {
      const open = current();
      if (!open || !panel || panel.hidden) { showChip(false); return; }
      const inks = changes()?.INKS || { raised: '#f3a24f', lowered: '#54b7df', casing: 'rgba(10,12,16,0.78)', path: '#fff4dc' };
      const scale = open.camera.scale;
      wantGround(open);
      // The edited ground first, under the outlines, pins and the brush.
      const provisional = Boolean(ground?.paint(ctx, toScreen, scale, win.devicePixelRatio || 1,
        win.performance?.now?.() || 0));
      showChip(provisional);
      panel.dataset.live = provisional ? 'drawn' : ground?.state().ready ? 'ready' : 'off';
      ctx.save();
      ctx.imageSmoothingEnabled = true;
      pending.forEach((row, index) => {
        // The island being held is drawn as it is being moved, below.
        if (row.island && !(held && held.row === index)) paintIsland(ctx, row.island, toScreen, inks, false);
      });
      if (held && isMove()) paintIsland(ctx, held, toScreen, inks, true);
      else if (gesture?.phase === 'pick' && gesture.lifted) paintLifted(ctx, gesture, toScreen, inks);
      for (const row of pending) {
        if (row.island) continue;
        if (row.picture) {
          // A region's preview is in the cells of the step it was painted
          // at, each `cells` of the finest step the viewer draws. One
          // colour a cell, drawn as cells: smoothed, deep in the zoom it
          // was a soft blur under its crisp outline.
          const span = Number(row.preview.cells) || 1;
          const [x, y] = toScreen(row.preview.col0, row.preview.row0);
          // A change the edited ground holds is drawn there, as relief.
          if (!groundRows.has(row)) {
            ctx.globalAlpha = 0.85;
            ctx.imageSmoothingEnabled = false;
            ctx.drawImage(row.picture, x, y, row.preview.cols * span * scale, row.preview.rows * span * scale);
            ctx.imageSmoothingEnabled = true;
            ctx.globalAlpha = 1;
          }
          for (const contour of row.contours || []) {
            const path = new win.Path2D();
            const segments = contour.segments;
            for (let k = 0; k < segments.length; k += 4) {
              const [ax, ay] = toScreen(row.preview.col0 + (segments[k] + 0.5) * span, row.preview.row0 + (segments[k + 1] + 0.5) * span);
              const [bx, by] = toScreen(row.preview.col0 + (segments[k + 2] + 0.5) * span, row.preview.row0 + (segments[k + 3] + 0.5) * span);
              path.moveTo(ax, ay);
              path.lineTo(bx, by);
            }
            ctx.strokeStyle = inks.casing;
            ctx.lineWidth = 3.2;
            ctx.stroke(path);
            ctx.strokeStyle = contour.ink;
            ctx.lineWidth = 1.6;
            ctx.stroke(path);
          }
        } else if (row.points) {
          // A drawn island's whole outline, closed, as its record holds it.
          const outline = islandOutline(row.record);
          if (outline) line(ctx, outline.points, toScreen, inks.path, true, outline.corners);
          else line(ctx, row.points, toScreen, inks.path, row.record.mode === 'built_island');
        }
        if (row.outline) line(ctx, row.outline, toScreen, inks.path, true, []);
      }
      if (gesture?.points?.length) {
        line(ctx, gesture.points, toScreen, inks.path, Boolean(gesture.lasso),
          gesture.lasso ? [] : gesture.points);
        if (gesture.paint) {
          const last = gesture.points[gesture.points.length - 1];
          const [x, y] = toScreen(last.x, last.y);
          ctx.beginPath();
          ctx.arc(x, y, viewer.kmToScreen(settings.size), 0, Math.PI * 2);
          ctx.strokeStyle = inks.path;
          ctx.setLineDash([5, 4]);
          ctx.lineWidth = 1.2;
          ctx.stroke();
          ctx.setLineDash([]);
        }
      }
      ctx.restore();
    }

    /* The land pressed while the server finds the island: its cells
       outlined and lightly filled, carried with the pointer. */
    function paintLifted(ctx, picking, toScreen, inks) {
      const lifted = picking.lifted;
      const dx = picking.last.px - picking.anchor.px;
      const dy = picking.last.py - picking.anchor.py;
      const shape = new win.Path2D();
      for (let r = 0; r < lifted.rows; r += 1) {
        let run = -1;
        for (let c = 0; c <= lifted.cols; c += 1) {
          const inside = c < lifted.cols && lifted.mask[r * lifted.cols + c];
          if (inside && run < 0) run = c;
          if (!inside && run >= 0) {
            const [x0, y0] = toScreen(lifted.col0 + run * lifted.cells, lifted.row0 + r * lifted.cells);
            const [x1, y1] = toScreen(lifted.col0 + c * lifted.cells, lifted.row0 + (r + 1) * lifted.cells);
            shape.rect(x0 + dx, y0 + dy, x1 - x0, y1 - y0);
            run = -1;
          }
        }
      }
      ctx.save();
      ctx.globalAlpha = 0.35;
      ctx.fillStyle = inks.path;
      ctx.fill(shape);
      ctx.restore();
    }

    /* A staged rectangle or polygon island's outline in the map's cells:
       its corners (`corners`) and the line through them (`points`). Its
       edges are straight on a disc's plane, or in latitude and longitude
       elsewhere (world/crisp_coasts.py), so there each edge is followed
       in steps. Null for an island without corners. */
    function islandOutline(record) {
      if (!['island', 'built_island'].includes(record?.mode) || !Array.isArray(record.polygon)
        || record.polygon.length < 3) return null;
      const cell = place => {
        const at = cellsOf(place);
        return at ? { x: at[0], y: at[1] } : null;
      };
      const corners = record.polygon.map(cell);
      if (corners.some(p => !p)) return null;
      if (record.plane === 'disc') return { points: corners, corners };
      const points = [];
      record.polygon.forEach((a, index) => {
        const b = record.polygon[(index + 1) % record.polygon.length];
        // The shorter way round in longitude, as the record's edges run.
        const dlon = ((b.lon - a.lon + 540) % 360) - 180;
        for (let k = 0; k < OUTLINE_STEPS; k += 1) {
          const share = k / OUTLINE_STEPS;
          const at = cell({ lat: a.lat + (b.lat - a.lat) * share, lon: a.lon + dlon * share });
          if (at) points.push(at);
        }
      });
      return { points, corners };
    }

    function line(ctx, points, toScreen, ink, closed, dots = points) {
      ctx.beginPath();
      points.forEach((p, index) => {
        const [x, y] = toScreen(p.x, p.y);
        if (index) ctx.lineTo(x, y); else ctx.moveTo(x, y);
      });
      if (closed) ctx.closePath();
      ctx.strokeStyle = ink;
      ctx.lineWidth = 1.6;
      ctx.setLineDash([6, 4]);
      ctx.stroke();
      ctx.setLineDash([]);
      for (const p of dots) {
        const [x, y] = toScreen(p.x, p.y);
        ctx.beginPath();
        ctx.arc(x, y, 3.5, 0, Math.PI * 2);
        ctx.fillStyle = ink;
        ctx.fill();
      }
    }

    function key(event) {
      if (!active() || event.key !== 'Escape') return false;
      if (gesture?.move && held && gesture.startTarget) {
        // A drag let go of with Escape puts the island back where it was.
        held.target = { ...gesture.startTarget };
        if (gesture.phase === 'turn') held.turn = gesture.startTurn;
      }
      if (gesture) { dropGesture(); sync(); viewer.draw(); return true; }
      if (held) { held = null; sync(); viewer.draw(); return true; }
      return false;
    }

    /* A stroke let go of before it was measured: its repaint goes too. */
    function dropGesture() {
      if (gesture?.live) ground?.end();
      gesture = null;
    }

    return Object.freeze({
      show, hide, toggle, active, reset, sync, paint, key, bringUpToDate,
      pointerDown, pointerMove, pointerUp,
      cancelLasso: event => { if (gesture?.lasso) pointerUp(event); },
      pending: () => pending.map(row => row.record),
      held: () => (held ? { kind: held.kind, target: { ...held.target }, turn: held.turn, row: held.row,
        area_km2: held.pick.area_km2 } : null),
      busy: () => busy,
      updates: () => updates,
      // The edited ground drawn before Apply, and the height under a
      // viewer cell, saved and now (sculpt-ground-live.js), for the journeys.
      live: () => ground?.state() || null,
      liveHeight: (x, y) => ground?.heightAt(x, y) || null,
      setTool: id => { if (toolSpec(id)) { tool = id; dropGesture(); sync(); } },
      settings: () => ({ ...settings }),
      configure: values => { Object.assign(settings, values || {}); sync(); },
      /* Stage a Cataclysm Lab crater or caldera through this closer map's
         own sculpt path (continent-sculpt / region-sculpt). Returns false
         when this map is not generated or cannot sculpt yet. */
      addCrater: async terrain => {
        const open = current();
        if (!open || !terrain || !Number.isFinite(Number(terrain.lat)) || !Number.isFinite(Number(terrain.lon))) return false;
        const edit = {
          tool: 'crater',
          path: [{ lat: Number(terrain.lat), lon: Number(terrain.lon) }],
          radius_km: Number(terrain.radius_km) || 30,
          crater_kind: terrain.crater_kind === 'caldera' ? 'caldera' : 'impact',
          ...(terrain.depth_share != null ? { depth_share: Number(terrain.depth_share) } : {}),
          keep_lake: Boolean(terrain.keep_lake),
        };
        show();
        try {
          const ok = await measure(edit, {});
          return Boolean(ok);
        } catch (_err) {
          return false;
        }
      },
    });
  }

  return Object.freeze({ create, PAINT_TOOLS, DRAW_TOOLS, drawnRecord, regionStep });
}));
