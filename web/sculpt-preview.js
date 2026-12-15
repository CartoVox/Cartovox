/* Pure geometry and request identity for pending sculpt previews. */
(function (root, factory) {
  'use strict';
  let geometry = root && root.AtlasMapGeometry;
  if (typeof module !== 'undefined' && module.exports) {
    geometry = require('./map-geometry.js');
  }
  const api = factory(geometry);
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasSculptPreview = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function (geometry) {
  'use strict';

  function stableStringify(value) {
    if (Array.isArray(value)) {
      return `[${value.map(stableStringify).join(',')}]`;
    }
    if (value && typeof value === 'object') {
      return `{${Object.keys(value).sort().map(key =>
        `${JSON.stringify(key)}:${stableStringify(value[key])}`).join(',')}}`;
    }
    return JSON.stringify(value);
  }

  function pendingDigest(operations) {
    const bytes = new TextEncoder().encode(stableStringify(operations || []));
    let digest = 2166136261;
    bytes.forEach(byte => {
      digest ^= byte;
      digest = Math.imul(digest, 16777619) >>> 0;
    });
    return digest.toString(16).padStart(8, '0');
  }

  function previewKey(worldId, revision, operations, projection = 'equirectangular') {
    return `${worldId || ''}:${revision || 'legacy'}:${projection}:${pendingDigest(operations)}`;
  }

  function responseMatches(response, worldId, revision, operations,
                           projection = 'equirectangular') {
    return Boolean(response
      && response.world_id === worldId
      && String(response.active_revision || 'legacy') === String(revision || 'legacy')
      && (response.projection || 'equirectangular') === projection
      && response.pending_digest === pendingDigest(operations));
  }

  function newEditId() {
    const cryptoApi = typeof globalThis !== 'undefined' ? globalThis.crypto : null;
    if (cryptoApi?.randomUUID) {
      return `edit_${cryptoApi.randomUUID().replace(/-/g, '')}`;
    }
    const entropy = `${Date.now()}:${Math.random()}:${Math.random()}`;
    return `edit_${pendingDigest([entropy])}${pendingDigest([entropy, 'b'])}`;
  }

  function prepareOperation(bucket, value) {
    const operation = { ...(value || {}) };
    if (!/^edit_[a-z0-9_-]{8,80}$/.test(String(operation.id || ''))) {
      operation.id = newEditId();
    }
    if (operation.mode === 'archipelago') operation.group_id = operation.id;
    operation.schema_version = 2;
    operation.enabled = operation.enabled !== false;
    operation.domain = operation.domain
      || (bucket === 'custom_pois' ? 'story'
        : bucket === 'region_briefs' ? 'story'
        : bucket === 'feature_removals' ? 'world' : 'terrain');
    operation.action = operation.action
      || (bucket === 'custom_pois' ? 'add'
        : bucket === 'region_briefs' ? 'describe'
        : bucket === 'feature_removals' ? 'remove' : 'reshape');
    if (!operation.geometry && Number.isFinite(Number(operation.lat))
        && Number.isFinite(Number(operation.lon))) {
      operation.geometry = {
        type: 'Point',
        coordinates: [Number(operation.lon), Number(operation.lat)],
      };
    }
    return operation;
  }

  function appliedEditsChanged(baseline, draft) {
    return stableStringify(baseline || []) !== stableStringify(draft || []);
  }

  function replacementOverrides(template, appliedOperations, pendingEdits) {
    const result = { ...(template || {}) };
    const buckets = [
      'elevation_nudges', 'feature_removals', 'custom_pois', 'region_briefs',
    ];
    buckets.forEach(bucket => { result[bucket] = []; });
    (appliedOperations || []).forEach(operation => {
      const bucket = operation?.bucket;
      if (!buckets.includes(bucket)) return;
      const value = { ...operation };
      delete value.bucket;
      result[bucket].push(value);
    });
    buckets.forEach(bucket => {
      (pendingEdits?.[bucket] || []).forEach(operation => {
        result[bucket].push({ ...operation });
      });
    });
    return result;
  }

  /* Every tool the Sculptor offers, and what kind of gesture it takes.

     `paint` tools are brushes: press and drag to paint, click for one dab,
     and the terrain changes under the pointer as you go. `shape` tools place
     one landform (click, or hold and drag to size it). `path` tools are
     drawn point by point. The rest place story or pick features. */
  const PAINT_CONTROLS = ['radius', 'hardness', 'affect', 'pressure'];
  const TOOL_PROFILES = Object.freeze({
    view: {
      name: 'Explore map', kind: 'view', controls: [],
      description: 'Pan and inspect without adding terrain edits.',
      instruction: '',
    },
    select: {
      name: 'Select a feature', kind: 'select', controls: [],
      description: 'Reads terrain, water, ecology, settlements, routes, realms and magical regions under one map point.',
      instruction: 'Click a marker or the map; drag a settlement to move it.',
    },
    raise: {
      name: 'Raise', kind: 'paint', stroke: 'raise', invert: 'lower',
      controls: ['radius', 'intensity', ...PAINT_CONTROLS.slice(1)],
      description: 'Lifts the ground under the brush by up to the height below, in one pass.',
      instruction: 'Alt-click picks a height. Alt-drag reverses a relative stroke.',
      intensityLabel: 'Height',
      defaults: { intensity: 400 },
    },
    lower: {
      name: 'Lower', kind: 'paint', stroke: 'lower', invert: 'raise',
      controls: ['radius', 'intensity', ...PAINT_CONTROLS.slice(1)],
      description: 'Sinks the ground under the brush by up to the depth below, in one pass.',
      instruction: 'Alt-click picks a height. Alt-drag reverses a relative stroke.',
      intensityLabel: 'Depth',
      defaults: { intensity: 400 },
    },
    smooth: {
      name: 'Smooth', kind: 'paint', stroke: 'smooth',
      controls: ['radius', 'strength', ...PAINT_CONTROLS.slice(1)],
      description: 'Softens steps and spikes while keeping the larger landform.',
      instruction: 'Drag over rough ground; lower strength for a lighter touch.',
      defaults: { strength: 0.7 },
    },
    flatten: {
      name: 'Flatten', kind: 'paint', stroke: 'flatten',
      controls: ['radius', 'strength', 'target', ...PAINT_CONTROLS.slice(1)],
      description: 'Levels the ground under the brush to the Target height: low plains by default, or a height you type, pick from the map, or take from where each stroke starts.',
      instruction: 'Drag across the area. Alt-click or use Pick to take a height from the map.',
      defaults: { strength: 1, target: 200 },
    },
    mountains: {
      name: 'Mountains', kind: 'paint', stroke: 'mountains',
      controls: ['radius', 'intensity', 'scale', ...PAINT_CONTROLS.slice(1)],
      description: 'Paints rugged, ridged high ground — ranges, hills and badlands in one motion.',
      instruction: 'Drag along where the mountains should run; Grain sets how big the ridges are.',
      intensityLabel: 'Height',
      defaults: { intensity: 1600 },
    },
    roughen: {
      name: 'Roughen', kind: 'paint', stroke: 'noise',
      controls: ['radius', 'intensity', 'scale', ...PAINT_CONTROLS.slice(1)],
      description: 'Adds small-scale relief — broken ground, knolls and hollows — without moving the landform.',
      instruction: 'Drag over ground that looks too smooth.',
      intensityLabel: 'Relief',
      defaults: { intensity: 250 },
    },
    // The world's own hydraulic erosion, kept under the brush
    // (world/sculpt_stroke.eroded_ground). Measured by the server once the
    // stroke is down: the live layer shows exactly what it answers.
    erode: {
      name: 'Erode', kind: 'paint', stroke: 'erode', measured: true,
      controls: ['radius', 'strength', 'hardness', 'pressure'],
      description: 'Lets the world\'s rivers and rain wear the ground under the brush: the same erosion a build runs, with water gathered from the whole catchment above, so valleys deepen where rivers run and slopes soften into them. Only the ground you paint changes.',
      instruction: 'Drag over the ground to wear. The change appears a moment after you lift the brush, once the water has been run; lower strength for a lighter wear.',
      defaults: { strength: 1 },
    },
    // A painted line that carves a valley and holds a river to it: the
    // lowered ground and a river line (the River line tool's own record).
    'river-carve': {
      name: 'River carve', kind: 'paint', stroke: 'lower', riverCarve: true,
      controls: ['radius', 'intensity', 'hardness'],
      intensityLabel: 'Depth',
      description: 'Draw a line to carve a valley along it and send a river down it. The ground is lowered under the brush, the coast stays where it is, and the line becomes a river line, so every rebuild routes the water along it wherever it can run downhill and cuts its channel there.',
      instruction: 'Drag the river\'s course, from its source or toward the sea. Size sets the valley\'s width and Depth how deep it is cut. Apply re-runs the water and everything after it.',
      defaults: { intensity: 250 },
    },
    // Smooth only near sea level (world/sculpt_stroke.shore_share).
    'smooth-coast': {
      name: 'Smooth coast', kind: 'paint', stroke: 'shore',
      controls: ['radius', 'strength', 'hardness', 'pressure'],
      description: 'Smooths a ragged shoreline: the ground is smoothed only near sea level, fully on the shore and fading out a few hundred metres above and below it, so the coast is drawn smoother while the hills behind it and the sea floor keep their shape.',
      instruction: 'Drag along the coast you want smoother; a low strength tidies it, a high one rounds it off.',
      defaults: { strength: 0.8 },
    },
    'coast-lasso': {
      name: 'Coast lasso', kind: 'lasso', controls: ['coast-lasso'],
      description: 'Redraws the shore and seabed inside the loop.',
      instruction: 'Drag around the coast to draw a loop. Release to stage it.',
    },
    weather: {
      name: 'Wear', kind: 'paint', stroke: 'weather',
      controls: ['radius', 'strength', ...PAINT_CONTROLS.slice(1)],
      description: 'Wears crests and sharp ridges down and lets a little of them settle in the hollows below, as weathering does: older, softer ground without losing the valleys.',
      instruction: 'Drag over ground that looks too new or too sharp; lower strength for a lighter wear.',
      defaults: { strength: 0.7 },
    },
    terrace: {
      name: 'Terrace', kind: 'paint', stroke: 'terrace',
      controls: ['radius', 'step', 'strength', ...PAINT_CONTROLS.slice(1)],
      description: 'Steps slopes into flat treads and short risers: mesas, benches, raised shores.',
      instruction: 'Drag over a slope; Step sets the height of each tread.',
      defaults: { strength: 0.85 },
    },
    deterrace: {
      name: 'Deterrace', kind: 'paint', stroke: 'deterrace',
      controls: ['radius', 'strength', 'hardness', 'pressure', 'terrace-pass'],
      description: 'Turn stepped plateaus into ramps while keeping peaks and coastlines in place.',
      instruction: 'Paint a stroke or stage a pass for the whole map.',
      defaults: { strength: 1 },
    },
    reterrace: {
      name: 'Re-terrace', kind: 'paint', stroke: 'reterrace',
      controls: ['radius', 'terrace-step', 'terrace-softness', ...PAINT_CONTROLS.slice(1), 'terrace-pass'],
      description: 'Turn slopes into steps. Softness widens the ramps between steps.',
      instruction: 'Paint a stroke or stage a pass for the whole map.',
      defaults: { strength: 1 },
    },
    cliff: {
      name: 'Cliff', kind: 'paint', stroke: 'cliff',
      controls: ['radius', 'intensity', 'side', ...PAINT_CONTROLS.slice(1)],
      description: 'Raises the ground on one side of the line you draw into a tableland that ends in a sharp scarp at the line. The other side is untouched.',
      instruction: 'Drag along the edge; the left-hand side rises as you draw. Tick the box or hold Alt to raise the right instead.',
      intensityLabel: 'Height',
      defaults: { intensity: 300 },
    },
    canyon: {
      name: 'Canyon', kind: 'paint', stroke: 'canyon',
      controls: ['radius', 'intensity', 'strength', ...PAINT_CONTROLS.slice(1)],
      description: 'Cuts a narrow inner floor with steep sides through land. Sea cells and the coastline stay in place; rivers are recalculated after Apply.',
      instruction: 'Draw the canyon course. Depth sets the cut; Width sets the corridor. Quick look previews the new ground; Apply saves it and recalculates water.',
      intensityLabel: 'Depth', defaults: { intensity: 700, strength: 1 },
    },
    mesa: {
      name: 'Mesa', kind: 'paint', stroke: 'mesa',
      controls: ['radius', 'target', 'strength', ...PAINT_CONTROLS.slice(1)],
      description: 'Levels a flat inner tableland at the target height, with a short scarp around it. Sea cells and the coastline stay in place.',
      instruction: 'Click for a mesa or fill a polygon for its outline. Target height sets the flat top; Width and Hardness shape the scarp. Apply recalculates climate and water.',
      defaults: { target: 1200, strength: 1 },
    },
    forest: {
      name: 'Forest', kind: 'paint', stroke: 'forest', invert: 'clearing',
      controls: ['radius', 'strength', 'hardness', 'pressure'],
      description: 'Plants forest where the climate can carry trees: woodland closes in on drier ground and canopies thicken. Deserts stay deserts, and the ground does not move.',
      instruction: 'Drag where the forest should grow. The ground does not move: the map hatches the land you paint in green, Quick look shows the trees, and Apply grows them. Alt clears instead.',
      defaults: { strength: 1 },
    },
    clearing: {
      name: 'Clearing', kind: 'paint', stroke: 'clearing', invert: 'forest',
      controls: ['radius', 'strength', 'hardness', 'pressure'],
      description: 'Opens the land: forest thins to woodland and grassland, canopies open. The ground does not move.',
      instruction: 'Drag through the forest to clear it. The ground does not move: the map hatches the land you clear in brown, Quick look shows the open country, and Apply clears it. Alt plants forest instead.',
      defaults: { strength: 1 },
    },
    biome: {
      name: 'Biome', kind: 'paint', stroke: 'biome',
      controls: ['radius', 'strength', 'hardness', 'pressure', 'biome'],
      description: 'Paints one biome on the land. Climate stays simulated; the paint is yours and survives a rebuild.',
      instruction: 'Drag to paint this biome on land. The ground stays put.',
      defaults: { strength: 1 },
    },
    'paint-land': {
      name: 'Paint land', kind: 'paint', stroke: 'land', invert: 'paint-sea',
      controls: ['radius', 'strength', 'target', 'overwrite', 'hardness', 'pressure'],
      description: 'Raises sea floor and low ground up to the target height. Ground already higher is left alone.',
      instruction: 'Drag to paint coastline and new land. Alt paints sea.',
      defaults: { strength: 1, target: 150 },
    },
    'paint-sea': {
      name: 'Paint sea', kind: 'paint', stroke: 'sea', invert: 'paint-land',
      controls: ['radius', 'strength', 'target', 'overwrite', 'hardness', 'pressure'],
      description: 'Sinks ground down to the target depth: straits, bays, channels and inland seas. Deeper sea is left alone.',
      instruction: 'Drag across land to cut water through it. Alt paints land.',
      defaults: { strength: 1, target: -250 },
    },
    coast: {
      name: 'Coast', kind: 'paint', stroke: 'coast',
      controls: ['radius', 'strength', ...PAINT_CONTROLS.slice(1)],
      description: 'Pulls ground toward sea level to soften or redraw a shoreline.',
      instruction: 'Drag along the shore; a low strength nudges, a high one redraws.',
      defaults: { strength: 0.6 },
    },
    mountain: {
      name: 'Raise peak', kind: 'shape', controls: ['radius', 'intensity'],
      description: 'Raises one rounded summit with a soft outer falloff.',
      instruction: 'Click to place the summit, or hold and drag out its footprint and then move to set its height.',
      intensityLabel: 'Height',
      defaults: { intensity: 1800 },
    },
    ridge: {
      name: 'Draw a range', kind: 'path',
      controls: ['radius', 'intensity', 'bearing', 'roughness'],
      path: true,
      description: 'Draws a range through the peaks you click: summits on your points, saddles between them, one edit for the whole crest. Ranges that cross or join meet at the higher crest.',
      instruction: 'Click each peak. Start or end on another range\'s peak (it snaps) to join them. Hold a peak and drag up or down for its own height. Enter finishes.',
      intensityLabel: 'Height',
      defaults: { intensity: 1800 },
    },
    plateau: {
      name: 'Raise plateau', kind: 'shape', controls: ['radius', 'intensity', 'bearing', 'strength'],
      description: 'Lifts a broad highland and blends it into the saved terrain.',
      instruction: 'Set the blend, then click to place — or hold and drag to lay out the highland and its direction on the map.',
      intensityLabel: 'Height',
      defaults: { intensity: 1200, strength: 0.82 },
    },
    river: {
      name: 'Carve a valley course', kind: 'path',
      controls: ['radius', 'intensity', 'bearing', 'roughness'],
      path: true,
      description: 'Carves a valley along the course you click, corner by corner. Flowing rivers are recalculated after Apply.',
      instruction: 'Click the course downhill, bend by bend. Hold a point and drag to deepen it. Finish on the last point (or press Enter), then move to set the depth and click.',
      intensityLabel: 'Depth',
      defaults: { intensity: 1200 },
    },
    basin: {
      name: 'Carve basin', kind: 'shape', controls: ['radius', 'intensity', 'bearing', 'strength'],
      description: 'Lowers and blends a broad structural depression.',
      instruction: 'Set the blend, then click to place — or hold and drag to lay out the depression and its direction.',
      intensityLabel: 'Depth',
      defaults: { intensity: 1400, strength: 0.84 },
    },
    // A caldera, an impact crater or a maar (world/craters.py): one stroke
    // record of one centre, so continent and region maps lay it as theirs.
    crater: {
      name: 'Crater', kind: 'shape', controls: ['radius', 'crater'],
      description: 'Places a crater: a caldera collapses the summit of the mountain under it into a steep-walled bowl, an impact crater has a raised rim and, when it is large, a central peak, and a maar is a small shallow explosion crater. The bowl is closed, so the rain fills it: a wet place gets a crater lake, a dry one a dry bowl or a salt pan.',
      instruction: 'Click the centre, or hold and drag out to the rim. A caldera moves onto the highest ground within its rim. Keep a lake holds the bowl as it is placed, so the rain can fill it.',
      defaults: {},
    },
    // A heightmap stamp (world/sculpt_stamp.py): a whole landform, or the
    // author's own grayscale image, set down on a square round one centre.
    stamp: {
      name: 'Stamp', kind: 'shape', controls: ['radius', 'intensity', 'strength', 'hardness', 'stamp'],
      description: 'Sets down a whole landform at once, from volcanoes, tepuis and canyons to cenotes, sea stacks, drumlins and salt flats, or your own greyscale image, where white is the full height and black none. A cenote, a maar or a crater lake holds water when the rain allows. Blend says how it meets the ground: added to it, raised or lowered to its surface, replacing it, or only its raising or cutting part.',
      instruction: 'Click to set it down, or hold and drag out its size and turn, then move up or down for its height. It shows on the map at once.',
      intensityLabel: 'Height',
      defaults: { intensity: 1500, strength: 1, hardness: 0.8 },
    },
    // A measured landform (world/landform_stamps.py): true size, one centre.
    measured: {
      name: 'Landform', kind: 'shape', controls: ['measured', 'placed'],
      description: 'Places a measured landform from a real place, at its true size. Turn it, set its opacity, and choose how it meets the ground.',
      instruction: 'Click to set it down at its true size, or hold and drag to turn it. It shows on the map at once.',
      defaults: {},
    },
    'island-outline': {
      name: 'Island outline', kind: 'shape', controls: ['outline', 'placed'],
      description: "Drops a real island's outline and raises the sea inside it to a low coast. Scale 1 is the island's true size.",
      instruction: 'Click to set it down, or hold and drag to turn it. It shows on the map at once.',
      defaults: {},
    },
    land: {
      name: 'Add island', kind: 'shape',
      controls: ['island-shape', 'radius', 'intensity', 'aspect', 'bearing', 'irregularity', 'overwrite'],
      description: 'Builds a shaped landmass to the chosen summit, even over deep seabed.',
      instruction: 'Set the coast detail, then click to place — or hold and drag to lay out the island along the direction you drag.',
      intensityLabel: 'Summit',
      defaults: { intensity: 1200 },
    },
    // Manmade stone ground (world/built_islands.py). A paint-kind tool so it
    // draws with the brushes' shapes -- a polygon dragged from its centre
    // (a circle or a rectangle), clicked corners, or a freehand outline --
    // but what it records is one built-island edit, not a stroke.
    'built-island': {
      name: 'Built island', kind: 'paint', stroke: 'flatten', built: true,
      controls: ['built-island'],
      description: 'Builds manmade stone ground in the shape you draw: a flat paved platform at the height you set, walled straight down to the sea floor with no beach. No river rises on it, no tree or marsh grows, the waves never wear it, and it is named and listed in the Compendium. Draw it in open sea, against a coast as reclaimed land or a harbour mole, or over shallows.',
      instruction: 'Draw its outline: drag a polygon out from its centre (many sides make a circle; untick Equilateral for a rectangle), click its corners, or draw round it freehand.',
      defaults: {},
    },
    // A landmass picked up and set down elsewhere (world/island_moves.py):
    // one rotation of the sphere, so it keeps its shape and true size.
    archipelago: {
      name: 'Archipelago', kind: 'archipelago', controls: ['archipelago'],
      description: 'Grows a seeded family of islands along a line, arc or cluster: high volcanic islands, low rocky skerries, ringed atolls or blocky continental fragments, with shallow shelves between them.',
      instruction: 'Press and drag a line or arc over the sea; release to grow the family. Change the look or seed to redraw it before applying.',
      defaults: {},
    },
    'move-island': {
      name: 'Move island', kind: 'move', controls: ['move-island'],
      description: 'Picks up any island, or a whole continent, and sets it down somewhere else on the globe, turned if you like. It keeps its shape and its true size at any latitude. Its old place becomes sea, and the rebuild gives it the climate, rivers, plants and towns of its new place; its names, towns and story pins go with it.',
      instruction: 'Click an island to pick it up, drag it where it should go, and drag the round handle to turn it. Release to add the move; Apply rebuilds the world.',
      defaults: {},
    },
    // A tectonic plate turned (world/plate_motion.py): one record per plate
    // the rebuild's tectonics read before any boundary is classified.
    'plate-motion': {
      name: 'Plate motion', kind: 'plates', controls: ['plate-motion'],
      description: 'Shows the way every tectonic plate drifts. Drag the head of a plate\'s arrow to set its bearing and speed. On the next rebuild each boundary the plate shares is read again: mountains rise where plates now converge, rifts and ridges open where they part, transform faults run where they slide, and the old ranges wear away.',
      instruction: 'Drag the round head of a plate\'s arrow; the arrow\'s length is its speed. Pick Slow, Typical or Fast, or Reverse its motion, for the plate you chose. Apply rebuilds the whole world.',
      defaults: {},
    },
    // Where the author wants mountains (world/mountain_guide.py): one
    // record holds every stroke of the layer; the rebuild's tectonics build
    // their own ranges there.
    'mountain-guide': {
      name: 'Mountain guide', kind: 'guide', controls: ['mountain-guide'],
      description: 'Marks where mountains should go, without drawing them. On the next rebuild the plates build their own ranges there, with parallel ridges, foothills, valleys and rain shadows, and keep their other ranges low so they do not compete with yours.',
      instruction: 'Paint over the land where the mountains go. Pick Hills, Mountains or High peaks and a width first. Apply rebuilds the whole world.',
      defaults: {},
    },
    level: {
      name: 'Level all land', kind: 'world', controls: ['target', 'level'],
      description: 'Levels every piece of land to a low plain that rises from the shore to the Target height inland, so you can raise your own hills and ranges on it. The coastline and the sea stay, and a faint trace of the old relief keeps rivers draining.',
      instruction: 'Set the plain\'s height, then press Level all land. One edit; Undo works.',
      defaults: { target: 200 },
    },
    preserve: {
      name: 'Preserve saved terrain', kind: 'shape', controls: ['radius', 'blend'],
      description: 'Keeps the saved elevation inside this boundary through sculpting, glaciation and erosion. Rivers, climate and settlements still rebuild across the whole world. A soft edge blends the ground around it into it instead of leaving a step.',
      instruction: 'Click a boundary to preserve the last saved terrain, including against earlier pending brushes. Apply starts a full rebuild. Disable or remove it in Applied edits to release the area.',
    },
    protect: {
      name: 'Protect sculpt area', kind: 'shape', controls: ['radius'],
      description: 'Blocks later sculpt brushes inside this boundary. Earlier edits remain. Erosion, climate, rivers and settlements still regenerate.',
      instruction: 'Choose a radius and click the map before adding more brushes. Undo removes a pending protection; disable or remove it in Applied edits after saving.',
    },
    pin: {
      name: 'Add story pin', kind: 'place', controls: [],
      description: 'Authors a named landmark without changing elevation.',
      instruction: 'Click the map, then name the landmark.',
    },
    region: {
      name: 'Describe a region', kind: 'region', controls: ['region'],
      description: 'Drag out a circle or rectangle, or click the corners of any shape, and '
        + 'say what belongs there. Words CartoVox knows place a region on the map and can '
        + 'move the ground under it (you see that live); the rest is kept as your own words. '
        + '"Keep this ground as it is" over a drawn shape keeps exactly that shape. "A built '
        + 'island" makes the shape one and "a great wall" draws a wall round it or along it, each '
        + 'listed in Edits as if drawn with its own tool.',
      instruction: 'Press where it goes and drag to size it — "this island is volcanic", "there '
        + 'needs to be a cave system here". A plain click uses the Size slider. For a polygon, '
        + 'click each corner and close it on the first.',
    },
    realm: {
      name: 'Draw a realm', kind: 'realm', controls: ['realm'],
      description: 'Trace a realm\'s border, name it and place its capital. It is saved '
        + 'on the world\'s realm roster and founded inside the border you drew; the land '
        + 'inside is its own. Only the peoples are rebuilt, so the terrain stays exactly as it is.',
      instruction: 'Click the border\'s corners and close it; name it; click its capital '
        + '(Enter chooses).',
    },
    road: {
      name: 'Draw a road', kind: 'road', controls: ['road'],
      description: 'Draw a road where you want one. It is author canon: it runs where you '
        + 'drew it, every rebuild keeps it, and it is built even on a world whose '
        + 'generated roads are off. Applying it rebuilds only the peoples, so the terrain '
        + 'stays exactly as it is.',
      instruction: 'Click each point · an end by a town joins it · Enter finishes · '
        + 'Backspace takes one back',
    },
    wall: {
      name: 'Draw a wall', kind: 'wall', controls: ['wall'],
      description: 'Draw a built wall where you want one: across a frontier, out into the sea, '
        + 'or both. It runs exactly where you drew it, over land and water, and every map '
        + 'draws it with its teeth to the left of the way you drew. It is not terrain and '
        + 'changes no route: ships and travellers pass it. Applying it rebuilds only the '
        + 'peoples, so the terrain stays exactly as it is.',
      instruction: 'Click each point or drag to sketch · drag a point to move it · '
        + 'Enter finishes · Backspace takes one back',
    },
    'river-line': {
      name: 'Draw a river line', kind: 'river-line', controls: ['river-line'],
      description: 'Lay a river along a line: a new course, a tributary, or a river you want '
        + 'kept where it is. Every rebuild routes the water along it wherever the ground lets '
        + 'it run downhill, and says where it could not. Applying it re-runs the water and '
        + 'everything after it; the terrain stays as it is.',
      instruction: 'Click each point or drag to sketch · drag a point to move it · '
        + 'Enter finishes · Backspace takes one back',
    },
    'lake-suggestions': {
      name: 'Lake suggestions', kind: 'view', controls: ['lake-suggestions'],
      description: 'Find natural basins on the saved ground and set the level of a lake.',
      instruction: '',
    },
    settlement: {
      name: 'Place settlement', kind: 'place', controls: ['settlement'],
      description: 'Adds a deliberate settlement before roads, realms, names, lore and maps are rebuilt.',
      instruction: 'Click green land; dimmed land is under 20% suitable.',
    },
  });

  function toolProfile(tool) {
    return TOOL_PROFILES[tool] || TOOL_PROFILES.view;
  }

  function toolKind(tool) {
    return toolProfile(tool).kind || 'view';
  }

  const COAST_LASSO_CONTROLS = Object.freeze([
    ['roughness_km', 'Roughness', 'distance-km'],
    ['bays_km', 'Bay width', 'distance-km'],
    ['islands_km', 'Island size', 'distance-km'],
    ['shelf_depth_m', 'Shelf depth', 'length-m'],
  ]);

  function coastLassoSettings(container) {
    const settings = {};
    if (!container) return settings;
    for (const [key, , unit] of COAST_LASSO_CONTROLS) {
      const input = container.querySelector(`[data-coast-lasso="${key}"]`);
      const output = container.querySelector(`output[for="${input.id}"]`);
      const value = Number(input.value);
      settings[key] = value;
      const digits = unit === 'distance-km' && value < 10 ? 2 : 0;
      output.textContent = value === 0 ? t('Off')
        : globalThis.AtlasUnits?.format(unit, value, { digits }) || '—';
      input.setAttribute('aria-valuetext', output.textContent);
    }
    return settings;
  }

  function coastLassoRecord(points, settings) {
    const stride = Math.max(1, points.length / 200);
    const path = Array.from({ length: Math.min(200, points.length) }, (_, index) => {
      const { lat, lon } = points[Math.floor(index * stride)];
      return { lat, lon };
    });
    const scales = COAST_LASSO_CONTROLS.slice(0, 3)
      .map(([key]) => settings[key]).filter(value => value > 0);
    return {
      mode: 'stroke', tool: 'coast_lasso', fill: 'polygon', polygon_falloff: 'inward-v1',
      path, ...settings, radius_km: scales.length ? Math.min(...scales) : 0.1,
    };
  }

  function isPaintTool(tool) {
    return toolKind(tool) === 'paint';
  }

  const HEIGHT_MODES = Object.freeze(['relative', 'set', 'raise-to', 'lower-to']);
  const hasHeightMode = tool => ['raise', 'lower', 'flatten'].includes(tool);

  function heightModeLabel(mode, t) {
    if (mode === 'relative') return t('Relative');
    if (mode === 'set') return t('Set|height-mode');
    if (mode === 'raise-to') return t('Raise to');
    if (mode === 'lower-to') return t('Lower to');
    return '';
  }

  function heightModeOptions(t) {
    return HEIGHT_MODES
      .map(mode => `<option value="${mode}">${heightModeLabel(mode, t)}</option>`).join('');
  }

  function heightTargetFields(mode, target) {
    return HEIGHT_MODES.slice(1).includes(mode) ? { height_mode: mode, target_m: target } : {};
  }

  function measureInput(input, kind, value, min, max) {
    const units = globalThis.AtlasUnits;
    const display = number => String(Number(units.convert(kind, number).toFixed(6)));
    input.value = display(value);
    input.min = display(min);
    input.max = display(max);
    input.step = 'any';
    input.dataset.unitFactor = String(units.convert(kind, 1));
    const unit = input.parentElement.querySelector('[data-sculpt-unit]');
    if (unit) unit.textContent = units.unit(kind);
  }

  function readMeasure(input, fallback) {
    return input?.value !== '' && Number.isFinite(Number(input?.value))
      ? Number(input.value) / Number(input.dataset.unitFactor || 1) : fallback;
  }

  function createLevelPalette(host, { t, worldId, target, choose, say }) {
    const doc = host.ownerDocument;
    const label = doc.createElement('label');
    const select = doc.createElement('select');
    const add = doc.createElement('button');
    const remove = doc.createElement('button');
    label.append(doc.createElement('span'), select);
    for (const button of [add, remove]) {
      button.type = 'button';
      button.className = 'btn btn-ghost btn-sm';
    }
    add.dataset.tip = 'Add the current target height to this world’s saved levels.';
    remove.dataset.tip = 'Remove the selected height from this world’s saved levels.';
    host.append(label, add, remove);
    let world = null;
    let levels = [];
    let reading = null;
    let busy = false;
    let optionsKey = '';

    function render() {
      const options = [[t('Choose a level'), ''], ...levels.map(level => [
        globalThis.AtlasUnits.format('length-m', level, { digits: 2 }), level,
      ])];
      const key = JSON.stringify(options);
      if (key !== optionsKey) {
        optionsKey = key;
        const selected = select.value;
        label.firstElementChild.textContent = t('Saved levels');
        add.textContent = t('Save level');
        remove.textContent = t('Remove level');
        select.replaceChildren(...options.map(([text, value]) => new Option(text, value)));
        select.value = levels.some(level => String(level) === selected) ? selected : '';
      }
      select.disabled = busy || !levels.length;
      add.disabled = busy || !world || levels.length >= 6;
      remove.disabled = busy || select.value === '';
    }

    async function request(action, level_m) {
      const id = worldId();
      if (!id || busy) return;
      busy = true;
      render();
      try {
        const response = await fetch(`/api/worlds/${encodeURIComponent(id)}/sculpt-levels`, {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ action, level_m }),
        });
        const data = await response.json();
        if (id !== worldId()) return;
        if (!response.ok) throw new Error(globalThis.AtlasInterfaceLanguage?.say(data.i18n?.error, data.error));
        levels = data.levels_m;
        reading = id;
        render();
        if (action === 'add') select.value = String(Math.round(level_m * 100) / 100);
        if (action === 'remove') select.value = '';
      } catch (error) {
        if (id === worldId()) say(error.message || t('The saved levels could not be read.'));
      } finally {
        busy = false;
        render();
        if (worldId() !== id) sync();
      }
    }

    function sync(refresh = false) {
      const id = worldId();
      if (id !== world) {
        world = id;
        levels = [];
        reading = null;
      }
      render();
      if (!host.hidden && id && (refresh || reading !== id)) request('read');
    }

    select.addEventListener('change', () => {
      if (select.value !== '') choose(Number(select.value));
      render();
    });
    add.addEventListener('click', () => request('add', Math.round(target() * 100) / 100));
    remove.addEventListener('click', () => request('remove', Number(select.value)));
    return { sync };
  }

  /* The record a painted stroke starts from. The path is added as the
     pointer moves; everything else is fixed when the press begins. */
  function strokeTemplate(tool, brush = {}) {
    const profile = toolProfile(tool);
    if (profile.kind !== 'paint') return null;
    const number = (value, fallback) => (Number.isFinite(Number(value))
      ? Number(value) : fallback);
    const clamp = (value, low, high) => Math.max(low, Math.min(high, value));
    const template = {
      mode: 'stroke',
      tool: profile.stroke,
      radius_km: clamp(number(brush.radiusKm, 150), 5, 1500),
      hardness: clamp(number(brush.hardness, 0.35), 0, 1),
      strength: clamp(number(brush.strength, 1), 0.05, 1),
      affect: ['land', 'sea'].includes(brush.affect) ? brush.affect : 'all',
      label: profile.name.toLowerCase(),
    };
    if (profile.controls.includes('intensity')) {
      template.delta_m = clamp(Math.abs(number(brush.intensityM, 400)), 1, 12000);
    }
    if (profile.controls.includes('target')) {
      template.target_m = clamp(number(brush.targetM, 0), -11000, 9000);
    }
    if (hasHeightMode(tool) && brush.heightMode !== 'relative') {
      Object.assign(template, heightTargetFields(brush.heightMode, brush.targetM));
      if (template.height_mode) delete template.delta_m;
    }
    if (profile.controls.includes('step')) {
      template.step_m = clamp(number(brush.stepM, 300), 10, 5000);
    }
    if (tool === 'reterrace') {
      template.step_m = clamp(number(brush.terraceStepM, 300), 10, 5000);
      template.softness = clamp(number(brush.terraceSoftness, 0.2), 0, 1);
    }
    if (profile.controls.includes('side')) {
      template.side = brush.cliffFlip ? 'right' : 'left';
    }
    if (profile.controls.includes('scale') && number(brush.scaleKm, 0) > 0) {
      template.scale_km = clamp(number(brush.scaleKm, 0), 1, 5000);
    }
    if (profile.controls.includes('affect') && brush.keepCoast) {
      template.keep_coast = true;
    }
    // Overwrite (world/sculpt_stroke.OVERWRITE_TOOLS): set to the target
    // both ways. Written only when chosen, so a plain stroke is as it was.
    if (profile.controls.includes('overwrite') && brush.overwrite) {
      template.overwrite = true;
    }
    if (profile.controls.includes('biome')) {
      template.biome = brush.biome || 'temperate_forest';
      template.affect = 'land';
    }
    if (brush.pressure && brush.pressure !== 'none') {
      template.pressure = brush.pressure;
    }
    return template;
  }

  // Keep metre values in the edit. Authors can enter round feet exactly
  // when their interface uses imperial units.
  function terraceStepInput(input, metres, say) {
    const units = globalThis.AtlasUnits;
    const scale = units?.convert('length-m', 1) || 1;
    input.min = String(Number((10 * scale).toFixed(3)));
    input.max = String(Number((5000 * scale).toFixed(3)));
    input.value = String(Number((metres * scale).toFixed(3)));
    input.labels[0].querySelector('span').textContent = say('Step height ({unit})',
      { unit: units?.unit('length-m') || 'm' });
  }

  function terraceStepMetres(value) {
    return Math.max(10, Math.min(5000, Number(value)
      / (globalThis.AtlasUnits?.convert('length-m', 1) || 1)));
  }

  /* What the pointer does for this tool, in the order it does it. A brush is
     driven on the map -- press, drag out the footprint, move for the height --
     and the sliders are the same numbers seen from the panel. */
  function toolGesture(tool) {
    const profile = toolProfile(tool);
    const controls = profile.controls || [];
    if (profile.kind === 'paint') {
      return { size: false, height: false, direction: false, path: false,
        paint: true };
    }
    if (profile.kind === 'region') {
      return { size: true, height: false, direction: false, path: false,
        region: true };
    }
    return {
      size: controls.includes('radius'),
      height: controls.includes('intensity'),
      // A stamp's drag turns it, a whole turn round (its own Turn control).
      // A measured landform's drag turns it too, and does not resize it.
      direction: (controls.includes('bearing') || controls.includes('stamp')
        || controls.includes('placed')) && !profile.path,
      path: Boolean(profile.path),
    };
  }

  /* The hint in the reader's language (web/interface-language.js); each
     variant is a whole message, so English reads as it always did. */
  const t = key => globalThis.AtlasInterfaceLanguage?.t(key) ?? key;

  function gestureHint(tool) {
    if (toolProfile(tool).kind === 'move') {
      return t('Click an island to pick it up · drag it to move it · drag the round handle to turn it · Esc lets it go');
    }
    if (toolProfile(tool).kind === 'plates') {
      return t('Click a plate\'s arrow to choose it · drag its round head to set the way and speed · Undo takes it back');
    }
    if (toolProfile(tool).kind === 'guide') {
      return t('Drag over the land to mark mountains · each stroke joins the guide · Undo takes the last one back');
    }
    if (toolProfile(tool).kind === 'archipelago') {
      return t('Press and drag a line or arc over the sea · release to grow the islands · Esc cancels');
    }
    const gesture = toolGesture(tool);
    if (tool === 'measured' || tool === 'island-outline') {
      return t('Click to set it down at its true size · hold and drag to turn it · Esc cancels');
    }
    if (gesture.paint) {
      const profile = toolProfile(tool);
      return profile.invert
        ? t('Drag to paint · click for one dab · Shift-drag or [ ] resizes · Alt inverts · Space-drag pans')
        : profile.controls.includes('side')
          ? t('Drag to paint · click for one dab · Shift-drag or [ ] resizes · Alt raises the other side · Space-drag pans')
          : t('Drag to paint · click for one dab · Shift-drag or [ ] resizes · Space-drag pans');
    }
    if (gesture.region) {
      if (globalThis.document?.getElementById?.('editor-region-shape')?.value === 'polygon') {
        return t('Click each corner · click the first or press Enter to close · Backspace undoes a corner · Esc cancels');
      }
      return t('Press and drag to size the area · release to describe it · Esc cancels');
    }
    if (!gesture.size && !gesture.height && !gesture.path) return '';
    if (gesture.path) {
      return t('Click each point · hold a point to set its height · Enter finishes · Esc cancels');
    }
    if (gesture.direction) {
      return gesture.height
        ? t('Click to place · hold and drag for size and direction · then move for height and click · Esc cancels')
        : t('Click to place · hold and drag for size and direction · Esc cancels');
    }
    return gesture.height
      ? t('Click to place · hold and drag for size · then move for height and click · Esc cancels')
      : t('Click to place · hold and drag for size · Esc cancels');
  }

  /* A drag on the map states the footprint it wants. Two tools derive a
     narrower or shallower record from the shared brush, so the slider has to
     be set to whatever produces the footprint that was actually dragged. */
  const TOOL_FOOTPRINT_SCALE = Object.freeze({ river: 0.55 });
  const TOOL_CHANGE_SCALE = Object.freeze({ river: 0.45 });

  function brushRadiusForFootprint(tool, footprintKm) {
    const value = Number(footprintKm);
    if (!Number.isFinite(value)) return null;
    return value / (TOOL_FOOTPRINT_SCALE[tool] || 1);
  }

  function brushIntensityForChange(tool, changeM) {
    const value = Number(changeM);
    if (!Number.isFinite(value)) return null;
    return Math.abs(value) / (TOOL_CHANGE_SCALE[tool] || 1);
  }

  /* Craters (world/craters.py): the kinds, and how far past its rim a
     crater reaches. */
  const CRATER_KINDS = Object.freeze(['caldera', 'impact', 'maar']);
  const CRATER_REACH = 1.6;

  function isCrater(operation) {
    return operation?.mode === 'stroke' && operation?.tool === 'crater';
  }

  /** A crater's rim radius in km. */
  function craterRimKm(operation) {
    return Number(operation?.radius_km || 0) / CRATER_REACH;
  }

  /* Heightmap stamps (world/sculpt_stamp.py): the built-in shapes and the
     blends, in the order the Sculptor lists them. */
  const STAMP_SHAPES = Object.freeze(['volcano', 'caldera', 'crater', 'mesa', 'butte', 'fjord',
    'rift', 'atoll', 'meteor_scar', 'ridge_spur', 'dune_field', 'cirque',
    'cenote', 'sinkhole_field', 'blue_hole', 'karst_towers', 'tepui', 'inselberg', 'canyon',
    'badlands', 'sea_stacks', 'tombolo', 'maar', 'cinder_cone', 'drumlins', 'esker',
    'moraine', 'salt_flat', 'crater_lake']);
  const STAMP_BLENDS = Object.freeze(['add', 'raise', 'lower', 'replace', 'max', 'min']);

  /* Each shape's name and one-line note in the Sculptor's list, and the
     size (radius, km) and height (m) such a landform usually has: choosing
     a shape brings the Height into its range, and on a continent or region
     map, whose cells are fine enough to show it true, the Size too. */
  const STAMP_SHAPE_INFO = Object.freeze({
    volcano: { label: 'Volcano', note: 'A cone of lava and ash rising to a summit crater.',
      sizeKm: [3, 40], heightM: [500, 4500] },
    caldera: { label: 'Caldera', note: 'A broad volcano whose summit collapsed into a wide, flat-floored bowl.',
      sizeKm: [5, 50], heightM: [500, 3000] },
    crater_lake: { label: 'Crater lake', note: 'A volcano whose summit fell in; its deep bowl holds a lake.',
      sizeKm: [2, 15], heightM: [500, 2500] },
    cinder_cone: { label: 'Cinder cone', note: 'A small, steep cone of loose cinders with a crater on top.',
      sizeKm: [0.3, 2], heightM: [100, 400] },
    maar: { label: 'Maar', note: 'A broad, shallow explosion crater sunk below the plain, usually holding a lake.',
      sizeKm: [0.3, 2], heightM: [50, 300] },
    crater: { label: 'Crater', note: 'An impact bowl with a raised rim.',
      sizeKm: [1, 100], heightM: [200, 4000] },
    meteor_scar: { label: 'Meteor scar', note: 'A long, rimmed gouge left by a grazing strike.',
      sizeKm: [5, 200], heightM: [200, 3000] },
    mesa: { label: 'Mesa', note: 'A broad, flat-topped hill with steep sides.',
      sizeKm: [2, 30], heightM: [150, 800] },
    tepui: { label: 'Tepui', note: 'A sheer-walled table mountain, far taller and steeper than a mesa.',
      sizeKm: [3, 30], heightM: [800, 2500] },
    butte: { label: 'Butte', note: 'A narrow rock tower over an apron of fallen stone.',
      sizeKm: [0.3, 3], heightM: [100, 500] },
    inselberg: { label: 'Inselberg', note: 'A lone, smooth rock dome rising abruptly from a plain.',
      sizeKm: [0.5, 5], heightM: [100, 600] },
    ridge_spur: { label: 'Ridge spur', note: 'A ridge narrowing and falling away from its foot to its tip.',
      sizeKm: [5, 60], heightM: [300, 2500] },
    rift: { label: 'Rift valley', note: 'A sunken valley floor between raised shoulders.',
      sizeKm: [30, 400], heightM: [500, 3000] },
    canyon: { label: 'Canyon', note: 'A deep, narrow, steep-walled gorge along the stamp; turn it to aim it.',
      sizeKm: [10, 200], heightM: [300, 1800] },
    cenote: { label: 'Cenote', note: 'A round, sheer-walled sinkhole open to the water table: a natural well.',
      sizeKm: [0.03, 0.5], heightM: [20, 120] },
    sinkhole_field: { label: 'Sinkhole field', note: 'Small collapse pits scattered over a flat limestone plain.',
      sizeKm: [1, 20], heightM: [20, 150] },
    karst_towers: { label: 'Karst towers', note: 'A field of steep, lone limestone towers, as in Guilin or Ha Long Bay.',
      sizeKm: [2, 30], heightM: [100, 400] },
    fjord: { label: 'Fjord trough', note: 'A deep, U-shaped glacial trough along the stamp, for the sea to fill.',
      sizeKm: [10, 120], heightM: [300, 1500] },
    atoll: { label: 'Atoll ring', note: 'A ring of reef round a shallow lagoon.',
      sizeKm: [3, 40], heightM: [100, 2000] },
    blue_hole: { label: 'Blue hole', note: 'A deep, round shaft in a shallow sea bank, ringed by reef.',
      sizeKm: [0.1, 1], heightM: [80, 300] },
    sea_stacks: { label: 'Sea stacks', note: 'Steep rock pillars off the shore; turn the stamp so its top faces the sea.',
      sizeKm: [0.2, 3], heightM: [60, 300] },
    tombolo: { label: 'Tombolo', note: 'A small island (top) joined to the shore (bottom) by a narrow sand bar.',
      sizeKm: [0.5, 10], heightM: [30, 300] },
    cirque: { label: 'Glacial cirque', note: 'An armchair-shaped hollow a glacier carved, open downhill.',
      sizeKm: [0.5, 3], heightM: [200, 800] },
    drumlins: { label: 'Drumlins', note: 'Streamlined oval hills, all aligned the way the ice flowed.',
      sizeKm: [3, 40], heightM: [15, 60] },
    esker: { label: 'Esker', note: 'A long, low, winding ridge of gravel left by a river under the ice.',
      sizeKm: [5, 100], heightM: [10, 50] },
    moraine: { label: 'Moraine', note: 'A curved ridge of glacial debris round the hollow the ice left.',
      sizeKm: [2, 30], heightM: [30, 200] },
    dune_field: { label: 'Dune field', note: 'Rows of sand dunes, gentle upwind and steep in the lee.',
      sizeKm: [10, 300], heightM: [20, 300] },
    badlands: { label: 'Badlands', note: 'Soft ground cut into tight, sharp ridges and gullies.',
      sizeKm: [2, 40], heightM: [30, 200] },
    salt_flat: { label: 'Salt flat', note: 'A dead-flat, slightly lowered pan; Lower to keeps its floor perfectly level.',
      sizeKm: [10, 150], heightM: [10, 40] },
  });
  /* The Sculptor's list, grouped as a map-maker looks for a landform. */
  const STAMP_GROUPS = Object.freeze([
    { label: 'Volcanic', shapes: ['volcano', 'caldera', 'crater_lake', 'cinder_cone', 'maar'] },
    { label: 'Impacts', shapes: ['crater', 'meteor_scar'] },
    { label: 'Mountains and valleys',
      shapes: ['mesa', 'tepui', 'butte', 'inselberg', 'ridge_spur', 'rift', 'canyon'] },
    { label: 'Karst and caves', shapes: ['cenote', 'sinkhole_field', 'karst_towers'] },
    { label: 'Coast and sea', shapes: ['fjord', 'atoll', 'blue_hole', 'sea_stacks', 'tombolo'] },
    { label: 'Ice', shapes: ['cirque', 'drumlins', 'esker', 'moraine'] },
    { label: 'Desert and dry land', shapes: ['dune_field', 'badlands', 'salt_flat'] },
  ]);

  /** The Sculptor's stamp list as <optgroup>s of <option>s, in the reader's
      language (`say`), each option's note its hover text. */
  function stampOptionsMarkup(say, escape) {
    return STAMP_GROUPS.map(group => `<optgroup label="${escape(say(group.label))}">${
      group.shapes.map(id => `<option value="${id}" title="${escape(say(STAMP_SHAPE_INFO[id].note))}">${
        escape(say(STAMP_SHAPE_INFO[id].label))}</option>`).join('')}</optgroup>`).join('');
  }

  /** A height (m) and a size (radius, km) brought into the shape's usual
      range; `fitSize` false keeps the size (the World map's cells are too
      coarse to show most landforms at their true size). */
  function stampUsualSettings(shape, heightM, sizeKm, fitSize = true) {
    const info = STAMP_SHAPE_INFO[shape];
    if (!info) return { heightM, sizeKm };
    const within = (value, [low, high]) => Math.max(low, Math.min(high, Number(value)));
    return { heightM: within(Math.abs(Number(heightM)) || info.heightM[0], info.heightM),
      sizeKm: fitSize ? within(Number(sizeKm) || info.sizeKm[0], info.sizeKm) : sizeKm };
  }

  function isStamp(operation) {
    return operation?.mode === 'stroke' && operation?.tool === 'stamp';
  }

  function isMeasured(operation) {
    return operation?.mode === 'stroke'
      && (operation?.tool === 'landform' || operation?.tool === 'island_outline');
  }

  /* An image is kept in a stamp's record at most this many pixels a side
     (world/sculpt_stamp.MAX_IMAGE_SIDE allows twice it). */
  const STAMP_IMAGE_SIDE = 128;

  /* The author's own image is refused over these before it is decoded. */
  const STAMP_IMAGE_MAX_BYTES = 16 * 1024 * 1024;
  const STAMP_IMAGE_MAX_PX = 8192;

  /** A stamp's `stamp_image` from an image file the author chose: decoded
      by the browser, reduced to at most STAMP_IMAGE_SIDE pixels a side and
      read as gray (stampImageRecord). Throws an Error saying why not. */
  async function readStampImageFile(file, doc) {
    const say = key => globalThis.AtlasInterfaceLanguage?.t(key) ?? key;
    if (file.size > STAMP_IMAGE_MAX_BYTES) {
      throw new Error(say('This image is too large to stamp (over 16 MB).'));
    }
    let bitmap;
    try {
      bitmap = await globalThis.createImageBitmap(file);
    } catch (error) {
      throw new Error(say('This file is not an image CartoVox can read.'));
    }
    if (Math.max(bitmap.width, bitmap.height) > STAMP_IMAGE_MAX_PX) {
      bitmap.close?.();
      throw new Error(say('This image is too large to stamp (over 8,192 pixels a side).'));
    }
    const scale = Math.min(1, STAMP_IMAGE_SIDE / Math.max(bitmap.width, bitmap.height));
    const width = Math.max(2, Math.round(bitmap.width * scale));
    const height = Math.max(2, Math.round(bitmap.height * scale));
    const canvas = doc.createElement('canvas');
    canvas.width = width;
    canvas.height = height;
    const context = canvas.getContext('2d', { willReadFrequently: true });
    context.imageSmoothingQuality = 'high';
    context.drawImage(bitmap, 0, 0, width, height);
    bitmap.close?.();
    return stampImageRecord(context.getImageData(0, 0, width, height).data, width, height,
      file.name);
  }

  /** A stamp's `stamp_image` from canvas pixels (RGBA, `width` x `height`):
      each pixel's brightness, laid over black where it is transparent, as
      one byte, top row first. */
  function stampImageRecord(rgba, width, height, name = '') {
    const bytes = new Uint8Array(width * height);
    for (let i = 0; i < bytes.length; i += 1) {
      const o = i * 4;
      const light = 0.299 * rgba[o] + 0.587 * rgba[o + 1] + 0.114 * rgba[o + 2];
      bytes[i] = Math.round(light * rgba[o + 3] / 255);
    }
    let binary = '';
    for (let k = 0; k < bytes.length; k += 8192) {
      binary += String.fromCharCode(...bytes.subarray(k, k + 8192));
    }
    const record = { width, height, data: globalThis.btoa(binary) };
    if (name) record.name = String(name).slice(0, 80);
    return record;
  }

  function operationForTool(tool, radiusKm, intensityM, bearingDeg, strengthValue,
                            aspectValue, irregularityValue, extra = {}) {
    const radius = Number(radiusKm);
    const intensity = Number(intensityM);
    const bearing = Number(bearingDeg);
    const suppliedStrength = Number(strengthValue);
    const suppliedAspect = Number(aspectValue);
    const suppliedIrregularity = Number(irregularityValue);
    const strength = fallback => Number.isFinite(suppliedStrength)
      ? Math.max(0.05, Math.min(1, suppliedStrength)) : fallback;
    const common = { radius_km: radius };
    switch (tool) {
      case 'preserve': {
        const blend = Number(extra && extra.blend_km);
        return { ...common, mode: 'protect', protection_scope: 'terrain', label: 'preserved terrain',
          ...(blend > 0 ? { blend_km: Math.round(Math.min(500, blend)) } : {}) };
      }
      case 'protect':
        return { ...common, mode: 'protect', label: 'protected sculpt area' };
      case 'mountain':
        return { ...common, mode: 'delta', delta_m: intensity, label: 'peak' };
      case 'ridge':
        return { ...common, delta_m: intensity, aspect: 3.5,
          bearing_deg: bearing, mode: 'delta', label: 'ridge' };
      case 'plateau':
        return { ...common, delta_m: intensity, aspect: 1.8,
          bearing_deg: bearing, mode: 'plateau',
          label: 'plateau', strength: strength(0.82) };
      case 'river':
        return { radius_km: Math.max(50, Math.round(radius * 0.55)),
          delta_m: -Math.max(300, Math.round(intensity * 0.45)), aspect: 5,
          bearing_deg: bearing, mode: 'delta', label: 'river valley' };
      case 'basin':
        return { ...common, delta_m: -intensity, aspect: 2.4,
          bearing_deg: bearing, mode: 'basin',
          label: 'structural basin', strength: strength(0.84) };
      case 'crater': {
        // The record's radius is the crater's reach; its rim stands at
        // radius / CRATER_REACH (world/craters.py REACH).
        const crater = (extra && extra.crater) || {};
        const kind = CRATER_KINDS.includes(crater.kind) ? crater.kind : 'caldera';
        const share = Number(crater.depthShare);
        return { mode: 'stroke', tool: 'crater', crater_kind: kind,
          radius_km: Math.max(5, Math.min(1500, radius * CRATER_REACH)),
          ...(kind === 'caldera' ? { depth_share: Number.isFinite(share)
            ? Math.max(0.05, Math.min(0.9, share)) : 0.3 } : {}),
          keep_lake: Boolean(crater.keepLake), label: 'crater' };
      }
      case 'stamp': {
        // One centre (the path is added where it is set down); the image
        // travels in the record, so the edit stands on its own.
        const stamp = (extra && extra.stamp) || {};
        const shape = stamp.shape === 'image' && stamp.image ? 'image'
          : STAMP_SHAPES.includes(stamp.shape) ? stamp.shape : 'volcano';
        const turn = Number(stamp.turnDeg);
        const hardness = Number(stamp.hardness);
        return { mode: 'stroke', tool: 'stamp', stamp_shape: shape,
          stamp_blend: STAMP_BLENDS.includes(stamp.blend) ? stamp.blend : 'add',
          radius_km: Math.max(5, Math.min(1500, radius)),
          delta_m: (stamp.invert ? -1 : 1) * intensity,
          bearing_deg: Number.isFinite(turn) ? ((turn % 360) + 360) % 360 : 0,
          hardness: Number.isFinite(hardness) ? Math.max(0, Math.min(1, hardness)) : 0.8,
          strength: strength(1),
          ...(shape === 'image' ? { stamp_image: { ...stamp.image } } : {}),
          label: 'stamp' };
      }
      case 'measured':
      case 'island-outline': {
        const land = (extra && extra.landform) || {};
        const entry = land.entry;
        if (!entry) return null;
        const scale = tool === 'island-outline'
          ? Math.max(0.1, Math.min(8, Number(land.scale) || 1)) : 1;
        const width = Number(entry.width_km) * scale;
        const height = Number(entry.height_km) * scale;
        const longer = Math.max(width, height, 1);
        const turn = Number(land.turnDeg);
        const opacity = Number(land.opacity);
        const jitter = Number(land.jitter);
        const blends = ['raise', 'lower', 'replace', 'max', 'min'];
        return {
          mode: 'stroke',
          tool: tool === 'island-outline' ? 'island_outline' : 'landform',
          ...(tool === 'island-outline'
            ? { island: entry.id, scale } : { landform: entry.id }),
          radius_km: longer / 2,
          width_km: width,
          height_km: height,
          bearing_deg: Number.isFinite(turn) ? ((turn % 360) + 360) % 360 : 0,
          strength: Number.isFinite(opacity) ? Math.max(0, Math.min(1, opacity)) : 1,
          stamp_blend: blends.includes(land.blend) ? land.blend : 'replace',
          jitter: Number.isFinite(jitter) ? Math.max(0, Math.min(1, jitter)) : 0,
          jitter_seed: (Number(land.seed) >>> 0) & 0x7fffffff,
          affect: 'all', keep_coast: false, hardness: 1,
          label: entry.name,
        };
      }
      case 'land': {
        // A ring and a crisp edge (world/crisp_coasts.py) are written only
        // when chosen, so a plain island's record is as it always was.
        const island = (extra && extra.island) || {};
        return { ...common, mode: 'island', delta_m: intensity,
          aspect: Number.isFinite(suppliedAspect)
            ? Math.max(1, Math.min(4, suppliedAspect)) : 1,
          bearing_deg: bearing,
          irregularity: Number.isFinite(suppliedIrregularity)
            ? Math.max(0, Math.min(1, suppliedIrregularity)) : 0,
          ...(island.shape === 'ring' ? { shape: 'ring', inner_share: ISLAND_RING_INNER } : {}),
          ...(island.crisp ? { crisp: true } : {}),
          ...(island.overwrite ? { overwrite: true } : {}),
          label: 'island' };
      }
      default:
        return null;
    }
  }

  function operationKind(operation) {
    const mode = String(operation?.mode || 'delta');
    // A platform levelled to one height: drawn as a flatten is.
    if (mode === 'built_island') return 'flatten';
    if (mode === 'island_move') return 'move';
    if (mode === 'plate_motion') return 'plates';
    if (mode === 'mountain_guide') return 'guide';
    if (mode === 'archipelago') return 'archipelago';
    if (isCrater(operation)) return 'lower';
    if (isStamp(operation)) return Number(operation?.delta_m || 0) >= 0 ? 'raise' : 'lower';
    if (isMeasured(operation)) return ['lower', 'min'].includes(operation.stamp_blend) ? 'lower' : 'raise';
    // A stroke painted on a continent map: drawn as its tool is.
    if (mode === 'fold') {
      const tool = String(operation?.tool || 'raise');
      return ['lower', 'canyon', 'coast', 'sea'].includes(tool) ? 'lower'
        : ['flatten', 'smooth', 'terrace', 'weather', 'shore'].includes(tool)
          ? ({ terrace: 'flatten', weather: 'smooth', shore: 'smooth' })[tool] || tool : 'raise';
    }
    if (mode === 'footprint_target') return operation?.action === 'remove'
      ? 'lower' : 'flatten';
    if (mode === 'footprint_delta') return Number(operation?.delta_m || 0) >= 0
      ? 'raise' : 'lower';
    if (mode === 'footprint_smooth') return 'smooth';
    if (mode === 'protect') return 'protect';
    if (mode === 'level') return 'level';
    if (mode === 'plateau') return 'raise';
    if (mode === 'basin') return 'lower';
    if (mode === 'delta' || mode === 'range') {
      return Number(operation?.delta_m || 0) >= 0 ? 'raise' : 'lower';
    }
    return ['coast', 'flatten', 'smooth', 'roughen'].includes(mode)
      ? mode : 'raise';
  }

  function operationGlyph(operation) {
    if (operation?.mode === 'built_island') return 'B';
    if (operation?.mode === 'island_move') return 'M';
    if (operation?.mode === 'plate_motion') return 'T';
    if (operation?.mode === 'mountain_guide') return 'G';
    if (operation?.mode === 'archipelago') return 'A';
    return ({ raise: '+', lower: '−', coast: 'C', flatten: 'F',
      smooth: 'S', roughen: 'R', protect: 'P', level: 'L' })[operationKind(operation)];
  }

  /* ----- drawn islands (world/crisp_coasts.py) --------------------------- */

  const ISLAND_RING_INNER = 0.5;

  /** An Add island record from the corners the author drew: raised inside
      them to the summit, its reach the farthest corner from its middle. */
  function drawnIslandRecord(corners, options = {}) {
    const polygon = (corners || []).map(roundCorner);
    const centre = shapeCentre(polygon);
    if (!centre || polygon.length < 3) return null;
    const planet = Number(options.planetRadiusKm) > 0 ? Number(options.planetRadiusKm) : 6371;
    let reach = 10;
    for (const corner of polygon) {
      reach = Math.max(reach, Number(geometry?.greatCircleDistanceKm(centre, corner, planet)) || 0);
    }
    return {
      mode: 'island', shape: 'polygon', polygon,
      lat: Math.round(centre.lat * 10000) / 10000,
      lon: Math.round(centre.lon * 10000) / 10000,
      radius_km: Math.round(reach * 10) / 10,
      delta_m: Math.max(50, Math.abs(Number(options.summitM) || 1200)),
      ...(options.crisp ? { crisp: true } : {}),
      // Overwrite (world/crisp_coasts.overwrites): replaces the ground; the
      // islands of one drawing share a group and spare each other.
      ...(options.overwrite ? { overwrite: true } : {}),
      ...(options.overwrite && options.group ? { overwrite_group: String(options.group) } : {}),
      label: 'island',
    };
  }

  /* ----- built islands (world/built_islands.py) -------------------------- */

  const BUILT_ISLAND_DEFAULT_M = 4;
  const BUILT_ISLAND_MIN_M = 1;
  const BUILT_ISLAND_MAX_M = 120;

  function builtIslandHeight(value) {
    const number = Number(value);
    if (value === '' || value === null || value === undefined || !Number.isFinite(number)) {
      return BUILT_ISLAND_DEFAULT_M;
    }
    return Math.max(BUILT_ISLAND_MIN_M, Math.min(BUILT_ISLAND_MAX_M, Math.round(number * 10) / 10));
  }

  /** Corners with longitudes unwrapped from the first, as
      world/terrain_protection.protection_polygon reads them. */
  function unwrappedCorners(points) {
    if (!Array.isArray(points)) return [];
    const sheet = geometry?.flatSheet?.();
    const corners = [];
    for (const point of points) {
      const lat = Number(point?.lat);
      let lon = Number(point?.lon);
      if (!Number.isFinite(lat) || !Number.isFinite(lon)) return [];
      if (corners.length && (!sheet || sheet.wraps)) {
        const previous = corners[corners.length - 1].lon;
        while (lon - previous > 180) lon -= 360;
        while (lon - previous < -180) lon += 360;
      }
      corners.push({ lat, lon });
    }
    return corners;
  }

  /** The middle of a shape's bounding box (world/built_islands.centre). */
  function shapeCentre(points) {
    const ring = unwrappedCorners(points);
    if (!ring.length) return null;
    const lats = ring.map(point => point.lat);
    const lons = ring.map(point => point.lon);
    const lon = (Math.min(...lons) + Math.max(...lons)) / 2;
    return { lat: (Math.min(...lats) + Math.max(...lats)) / 2,
      lon: ((lon + 180) % 360 + 360) % 360 - 180, unwrapped: lon };
  }

  const roundCorner = point => ({
    lat: Math.max(-89.9, Math.min(89.9, Math.round(point.lat * 10000) / 10000)),
    lon: Math.round((((point.lon + 180) % 360 + 360) % 360 - 180) * 10000) / 10000,
  });

  /** One built-island record from the corners the author drew. */
  function builtIslandRecord(corners, options = {}) {
    const polygon = (corners || []).map(roundCorner);
    const centre = shapeCentre(polygon);
    if (!centre || polygon.length < 3) return null;
    const record = {
      mode: 'built_island', polygon,
      height_m: builtIslandHeight(options.heightM),
      lat: Math.round(centre.lat * 10000) / 10000,
      lon: Math.round(centre.lon * 10000) / 10000,
    };
    const name = String(options.name || '').trim().replace(/\s+/g, ' ').slice(0, 80);
    if (name) record.name = name;
    // Straight edges: the drawn outline is the wall on every finer map
    // (world/built_islands.py).
    if (options.crisp === true) record.crisp = true;
    return record;
  }

  /** A moved-island record from the landmass the author picked
      (AtlasSculptEngine.traceLandmass), set down where it stands for now. */
  function islandMoveRecord(trace) {
    if (!trace?.outline?.length || !trace.centre) return null;
    const round = value => Math.round(value * 10000) / 10000;
    const source = { lat: round(trace.centre.lat), lon: round(trace.centre.lon) };
    const record = { mode: 'island_move', label: 'move island', polygon: trace.outline,
      source, target: { ...source }, rotation_deg: 0,
      lat: source.lat, lon: source.lon, area_km2: Math.round(trace.areaKm2 || 0) };
    // All the way round the world: moved north, south, east or west.
    if (trace.wraps) record.wraps = true;
    return record;
  }

  function withPolygon(operation, polygon) {
    const centre = shapeCentre(polygon);
    return { ...operation, polygon,
      lat: Math.round(centre.lat * 10000) / 10000,
      lon: Math.round(centre.lon * 10000) / 10000 };
  }

  /** The same island with its middle at `target`: every corner keeps its
      offset in latitude and longitude from the middle, so its shape on the
      sheet is kept. Kept off the poles, round which a shape cannot go. */
  function moveBuiltIsland(operation, target) {
    const centre = shapeCentre(operation?.polygon);
    const lat = Number(target?.lat);
    const lon = Number(target?.lon);
    if (!centre || !Number.isFinite(lat) || !Number.isFinite(lon)) return null;
    const ring = unwrappedCorners(operation.polygon);
    let dLat = lat - centre.lat;
    const lats = ring.map(point => point.lat + dLat);
    const over = Math.max(...lats) - 89.5;
    const under = -89.5 - Math.min(...lats);
    if (over > 0) dLat -= over;
    if (under > 0) dLat += under;
    const dLon = lon - centre.lon;
    return withPolygon(operation, ring.map(point =>
      roundCorner({ lat: point.lat + dLat, lon: point.lon + dLon })));
  }

  /** The same island scaled about its middle by `factor`; null when that
      would take it over a pole or all the way round the world. */
  function scaleBuiltIsland(operation, factor) {
    const centre = shapeCentre(operation?.polygon);
    const scale = Number(factor);
    if (!centre || !(scale > 0)) return null;
    const ring = unwrappedCorners(operation.polygon).map(point => ({
      lat: centre.lat + (point.lat - centre.lat) * scale,
      lon: centre.unwrapped + (point.lon - centre.unwrapped) * scale,
    }));
    if (ring.some(point => Math.abs(point.lat) > 89.5)) return null;
    const lons = ring.map(point => point.lon);
    if (Math.max(...lons) - Math.min(...lons) >= 359) return null;
    return withPolygon(operation, ring.map(roundCorner));
  }

  function derivedDetailSeed(operation) {
    if (Number.isFinite(Number(operation?.detail_seed))) {
      return Math.trunc(Number(operation.detail_seed)) & 0x7fffffff;
    }
    const lat = Math.round((Number(operation?.lat || 0) + 90) * 1000);
    const lon = Math.round((Number(operation?.lon || 0) + 180) * 1000);
    return Math.trunc((lat * 1000003 + lon * 97) % 2147483648);
  }

  function irregularBoundaryFactor(angle, amount, detailSeed) {
    const phase1 = (detailSeed % 360) * Math.PI / 180;
    const phase2 = (Math.floor(detailSeed / 7) % 360) * Math.PI / 180;
    const phase3 = (Math.floor(detailSeed / 31) % 360) * Math.PI / 180;
    const warp = 0.56 * Math.sin(3 * angle + phase1)
      + 0.29 * Math.sin(5 * angle + phase2)
      + 0.15 * Math.sin(8 * angle + phase3);
    return Math.max(0.66, Math.min(1.34,
      1 + Math.max(0, Math.min(1, Number(amount) || 0)) * 0.34 * warp));
  }

  function ellipsePoints(operation, planetRadiusKm, multiplier) {
    const radius = Number(operation?.radius_km);
    const planet = Number(planetRadiusKm);
    const lat = Number(operation?.lat);
    const lon = Number(operation?.lon);
    if (!(radius > 0) || !(planet > 0)
        || ![lat, lon].every(Number.isFinite) || !geometry) return [];
    const aspect = Math.max(1, Math.min(8, Number(operation?.aspect || 1)));
    const bearing = Number(operation?.bearing_deg || 0) * Math.PI / 180;
    const irregularity = Math.max(0, Math.min(
      1, Number(operation?.irregularity || 0)));
    const detailSeed = derivedDetailSeed(operation);
    const factor = Number(multiplier || 1);
    const points = [];
    for (let index = 0; index <= 96; index += 1) {
      const angle = index / 96 * Math.PI * 2;
      const boundary = irregularBoundaryFactor(
        angle, irregularity, detailSeed);
      const along = radius * aspect * factor * boundary * Math.cos(angle);
      const across = radius * factor * boundary * Math.sin(angle);
      const north = along * Math.cos(bearing) - across * Math.sin(bearing);
      const east = along * Math.sin(bearing) + across * Math.cos(bearing);
      const distance = Math.hypot(north, east);
      const direction = Math.atan2(east, north) * 180 / Math.PI;
      points.push(geometry.destinationPoint(
        { lat, lon }, direction, distance / planet * 180 / Math.PI, planet));
    }
    return points;
  }

  /* A drawn area's outline: its edges are straight in latitude and
     longitude (the rule world/terrain_protection.py keeps cells by), traced
     from the first corner with longitudes unwrapped, so a shape over the
     date line is drawn as one shape split at the seam. */
  function polygonRing(points) {
    if (!Array.isArray(points) || points.length < 3) return [];
    if (geometry?.flatSheet?.()) return [...points, points[0]];
    const corners = [];
    for (const point of points) {
      const lat = Number(point?.lat);
      let lon = Number(point?.lon);
      if (!Number.isFinite(lat) || !Number.isFinite(lon)) return [];
      if (corners.length) {
        const previous = corners[corners.length - 1].lon;
        while (lon - previous > 180) lon -= 360;
        while (lon - previous < -180) lon += 360;
      }
      corners.push({ lat, lon });
    }
    const ring = [];
    const steps = 12;
    for (let i = 0; i < corners.length; i += 1) {
      const a = corners[i];
      const b = i + 1 < corners.length ? corners[i + 1] : { lat: corners[0].lat, lon: corners[0].lon };
      if (i + 1 >= corners.length) {
        while (b.lon - a.lon > 180) b.lon -= 360;
        while (b.lon - a.lon < -180) b.lon += 360;
      }
      for (let k = 0; k < steps; k += 1) {
        ring.push({ lat: a.lat + (b.lat - a.lat) * k / steps, lon: a.lon + (b.lon - a.lon) * k / steps });
      }
    }
    ring.push({ ...ring[0] });
    return ring.map(point => ({
      lat: Math.max(-90, Math.min(90, point.lat)),
      lon: ((point.lon + 180) % 360 + 360) % 360 - 180,
    }));
  }

  function footprintSegments(operation, planetRadiusKm, multiplier) {
    const points = Array.isArray(operation?.polygon) ? polygonRing(operation.polygon)
      : ellipsePoints(operation, planetRadiusKm, multiplier);
    return geometry.splitAtAntimeridian(points)
      .filter(segment => segment.length > 1);
  }

  /* ----- drawn ranges -------------------------------------------------
     A range is a crest the author clicked, not a centre and a bearing. The
     outline below mirrors `world/range_brush.py` exactly: the same seed, the
     same breathing half-width, so the dotted belt on the map is the belt the
     terrain engine will raise. */

  const RANGE_MIN_NODES = 2;
  const RANGE_MAX_NODES = 24;
  const RANGE_REACH = 2;
  const WIDTH_VARIATION = 0.22;

  /* A peak with no height of its own follows the range. `Number(null)` is 0,
     which would silently turn every such peak into a sea-level one. */
  function nodeHeight(value) {
    if (value === null || value === undefined || value === '') return null;
    const number = Number(value);
    return Number.isFinite(number) ? number : null;
  }

  function rangeNodes(operation) {
    const raw = operation?.path;
    if (!Array.isArray(raw)) return [];
    const nodes = [];
    for (const item of raw) {
      const lat = Number(item?.lat);
      const lon = Number(item?.lon);
      if (!Number.isFinite(lat) || !Number.isFinite(lon)) return [];
      nodes.push({ lat, lon, height_m: nodeHeight(item?.height_m) });
    }
    return nodes.length > RANGE_MAX_NODES ? nodes.slice(0, RANGE_MAX_NODES) : nodes;
  }

  function isRange(operation) {
    return String(operation?.mode || '') === 'range'
      && rangeNodes(operation).length >= RANGE_MIN_NODES;
  }

  function rangeSeed(nodes, supplied) {
    if (Number.isFinite(Number(supplied))) {
      return Math.trunc(Number(supplied)) & 0x7fffffff;
    }
    const lat = Math.round((Number(nodes[0]?.lat || 0) + 90) * 1000);
    const lon = Math.round((Number(nodes[0]?.lon || 0) + 180) * 1000);
    return Math.trunc(
      (lat * 1000003 + lon * 97 + nodes.length * 131) % 2147483648);
  }

  function seedPhases(seed) {
    return [
      (seed % 360) * Math.PI / 180,
      (Math.floor(seed / 7) % 360) * Math.PI / 180,
      (Math.floor(seed / 31) % 360) * Math.PI / 180,
    ];
  }

  function crestHeightFactor(arcKm, radiusKm, roughness, seed) {
    const [first, second, third] = seedPhases(seed);
    const turn = 2 * Math.PI * arcKm;
    const wave = 0.55 * Math.sin(turn / (2.6 * radiusKm) + first)
      + 0.30 * Math.sin(turn / (1.3 * radiusKm) + second)
      + 0.15 * Math.sin(turn / (0.65 * radiusKm) + third);
    return Math.max(0.42, Math.min(1.45, 1 + roughness * 0.42 * wave));
  }

  function crestWidthFactor(arcKm, radiusKm, roughness, seed) {
    const [first, second] = seedPhases(Math.floor(seed / 3) + 17);
    const turn = 2 * Math.PI * arcKm;
    const wave = 0.62 * Math.sin(turn / (3.4 * radiusKm) + first)
      + 0.38 * Math.sin(turn / (1.7 * radiusKm) + second);
    return Math.max(0.7, Math.min(1.3,
      1 + roughness * WIDTH_VARIATION * wave));
  }

  function rangeLengthKm(operation, planetRadiusKm) {
    const nodes = rangeNodes(operation);
    if (nodes.length < 2 || !geometry) return 0;
    return Number(geometry.pathDistanceKm(nodes, planetRadiusKm) || 0);
  }

  /** The crest itself, as great-circle display segments. */
  function crestSegments(operation) {
    const nodes = rangeNodes(operation);
    if (nodes.length < 2 || !geometry) return [];
    return geometry.greatCircleSegments(nodes, 1.5);
  }

  /** Points along the crest with the local forward bearing at each one. */
  function crestSamples(operation, planetRadiusKm) {
    const nodes = rangeNodes(operation);
    const planet = Number(planetRadiusKm);
    if (nodes.length < 2 || !(planet > 0) || !geometry) return [];
    const samples = [];
    let travelled = 0;
    for (let index = 1; index < nodes.length; index += 1) {
      const from = nodes[index - 1];
      const to = nodes[index];
      const legKm = Number(geometry.greatCircleDistanceKm(from, to, planet) || 0);
      if (!(legKm > 0)) continue;
      const leg = geometry.sampleGreatCircle(from, to, 2);
      for (let step = 0; step < leg.length; step += 1) {
        if (index > 1 && step === 0) continue;
        const forward = step + 1 < leg.length
          ? geometry.initialBearingDegrees(leg[step], leg[step + 1])
          : geometry.initialBearingDegrees(leg[step - 1], leg[step]);
        samples.push({
          point: leg[step],
          bearing: Number(forward) || 0,
          arcKm: travelled + legKm * step / (leg.length - 1 || 1),
        });
      }
      travelled += legKm;
    }
    return samples;
  }

  /** The belt a drawn range occupies, as one closed outline. */
  function rangeSegments(operation, planetRadiusKm, multiplier) {
    const samples = crestSamples(operation, planetRadiusKm);
    const radius = Number(operation?.radius_km);
    const planet = Number(planetRadiusKm);
    if (!samples.length || !(radius > 0) || !(planet > 0)) return [];
    const roughness = Math.max(0, Math.min(1,
      Number(operation?.roughness ?? 0.45) || 0));
    const seed = rangeSeed(rangeNodes(operation), operation?.detail_seed);
    const factor = Number(multiplier || 1);
    const offsetDegrees = sample => radius
      * crestWidthFactor(sample.arcKm, radius, roughness, seed)
      * factor / planet * 180 / Math.PI;
    const left = samples.map(sample => geometry.destinationPoint(
      sample.point, sample.bearing - 90, offsetDegrees(sample), planet));
    const right = samples.map(sample => geometry.destinationPoint(
      sample.point, sample.bearing + 90, offsetDegrees(sample), planet));
    const cap = (sample, from) => {
      const degrees = offsetDegrees(sample);
      const points = [];
      for (let step = 1; step < 8; step += 1) {
        points.push(geometry.destinationPoint(
          sample.point, from + 180 * step / 8, degrees, planet));
      }
      return points;
    };
    const last = samples[samples.length - 1];
    const first = samples[0];
    const ring = [
      ...left,
      ...cap(last, last.bearing - 90),
      ...right.reverse(),
      ...cap(first, first.bearing + 90),
      left[0],
    ].filter(Boolean);
    return geometry.splitAtAntimeridian(ring).filter(segment => segment.length > 1);
  }

  /** One record for the whole crest, built from a template and the clicks. */
  function rangeOperationFromPath(template, nodes, options) {
    const path = (nodes || []).map(node => {
      const record = { lat: Number(node.lat), lon: Number(node.lon) };
      const height = nodeHeight(node.height_m);
      if (height !== null) record.height_m = height;
      return record;
    });
    if (path.length < RANGE_MIN_NODES) return null;
    const source = template || {};
    const operation = {
      mode: 'range',
      lat: path[0].lat,
      lon: path[0].lon,
      radius_km: Number(source.radius_km),
      delta_m: Number(source.delta_m),
      roughness: Math.max(0, Math.min(1,
        Number(options?.roughness ?? source.roughness ?? 0.45) || 0)),
      path,
      label: Number(source.delta_m) >= 0 ? 'mountain range' : 'valley course',
    };
    if (Number.isFinite(Number(source.detail_seed))) {
      operation.detail_seed = Number(source.detail_seed);
    }
    return operation;
  }

  function axisSegments(operation, planetRadiusKm) {
    const radius = Number(operation?.radius_km);
    const aspect = Math.max(1, Math.min(8, Number(operation?.aspect || 1)));
    const planet = Number(planetRadiusKm);
    if (!(radius > 0) || !(planet > 0) || !geometry) return [];
    const degrees = radius * aspect / planet * 180 / Math.PI;
    const bearing = Number(operation?.bearing_deg || 0);
    const centre = { lat: Number(operation.lat), lon: Number(operation.lon) };
    const points = [
      geometry.destinationPoint(centre, bearing + 180, degrees, planet),
      centre,
      geometry.destinationPoint(centre, bearing, degrees, planet),
    ];
    return geometry.splitAtAntimeridian(points).filter(segment => segment.length > 1);
  }

  return {
    stableStringify,
    pendingDigest,
    previewKey,
    responseMatches,
    newEditId,
    prepareOperation,
    appliedEditsChanged,
    replacementOverrides,
    toolProfile,
    COAST_LASSO_CONTROLS,
    coastLassoSettings,
    coastLassoRecord,
    toolKind,
    isPaintTool,
    hasHeightMode,
    heightModeLabel,
    heightModeOptions,
    heightTargetFields,
    measureInput,
    readMeasure,
    createLevelPalette,
    strokeTemplate,
    terraceStepInput,
    terraceStepMetres,
    toolGesture,
    gestureHint,
    brushRadiusForFootprint,
    brushIntensityForChange,
    operationForTool,
    CRATER_KINDS,
    CRATER_REACH,
    isCrater,
    craterRimKm,
    STAMP_SHAPES,
    STAMP_SHAPE_INFO,
    STAMP_GROUPS,
    stampOptionsMarkup,
    stampUsualSettings,
    STAMP_BLENDS,
    STAMP_IMAGE_SIDE,
    isStamp,
    isMeasured,
    stampImageRecord,
    readStampImageFile,
    operationKind,
    operationGlyph,
    BUILT_ISLAND_DEFAULT_M,
    BUILT_ISLAND_MIN_M,
    BUILT_ISLAND_MAX_M,
    builtIslandHeight,
    builtIslandRecord,
    islandMoveRecord,
    drawnIslandRecord,
    moveBuiltIsland,
    scaleBuiltIsland,
    shapeCentre,
    derivedDetailSeed,
    irregularBoundaryFactor,
    ellipsePoints,
    footprintSegments,
    polygonRing,
    axisSegments,
    RANGE_MIN_NODES,
    RANGE_MAX_NODES,
    isRange,
    nodeHeight,
    rangeNodes,
    rangeSeed,
    crestHeightFactor,
    crestWidthFactor,
    crestSegments,
    crestSamples,
    rangeSegments,
    rangeLengthKm,
    rangeOperationFromPath,
  };
}));
