/* The isometric art kit: what each scene object becomes when it stands up.

   Everything here is drawn by code in CartoVox's own ink-on-paper manner --
   the author's fill and stroke where the author chose them, the village kit's
   clay, timber, stone and leaf tones where they did not -- and nothing is a
   bundled picture. The kit answers three questions for the isometric view
   (scene-iso.js), which owns projection, depth order and the canvas:

   - what an object *is* (`roleOf`): a wall, a solid block, a piece of
     furniture, a tree, or paint on the floor;
   - what it is built from (`build`): boxes, cylinders, cones, balls and
     roofs, in metres, in the object's own frame;
   - how its surfaces are finished (`wallFinish`, `floorFinish`, `window`,
     `drawMark`): mortar courses, planks, flagstones, shelves of books.

   Names are read as words, never guessed from colour or shape: a rectangle
   called "Table" becomes a table, and the interiors kit's "Bed frame" a bed.
   A shape nobody named stays exactly what the author drew. */
(function (root, factory) {
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasSceneIsoKit = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  // ------------------------------------------------------------------ colour
  /* The village kit's own materials (render-structures.js). An object still
     carrying the stock parchment fill has not been given a colour by anyone,
     so the kit dresses it in these instead of painting a tree parchment. */
  const MATERIAL = Object.freeze({
    wood: '#ad8555', stone: '#b9b09c', roof: '#a35d43', cloth: '#ead9b5',
    leaves: '#829367', ink: '#493f35', water: '#6c9c9e', iron: '#4f4a44',
    ember: '#e0873c', dark: '#754b3a',
  });
  const STOCK_FILL = '#eee0bb', STOCK_STROKE = '#493d30';

  function rgb(hex) {
    const text = String(hex || '').trim();
    if (!/^#[0-9a-f]{6}$/i.test(text)) return null;
    const value = parseInt(text.slice(1), 16);
    return [value >> 16 & 255, value >> 8 & 255, value & 255];
  }
  const hex = c => '#' + c.map(v => Math.max(0, Math.min(255, Math.round(v))).toString(16).padStart(2, '0')).join('');
  function mix(a, b, t) {
    const x = rgb(a) || [0, 0, 0], y = rgb(b) || [0, 0, 0];
    return hex(x.map((v, i) => v + (y[i] - v) * t));
  }
  function rgba(color, alpha) {
    const c = rgb(color) || [0, 0, 0];
    return `rgba(${c[0]},${c[1]},${c[2]},${alpha})`;
  }
  function luminance(color) {
    const c = rgb(color) || [0, 0, 0];
    return (0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]) / 255;
  }
  /* The author's colour, unless the author never chose one. */
  function authored(color, fallback) {
    if (!rgb(color) || String(color).toLowerCase() === STOCK_FILL) return fallback;
    return String(color).toLowerCase();
  }

  /* One reproducible stream of numbers per object, so a render and its
     export -- and tomorrow's render -- lay every flagstone in the same place. */
  function random(seed) {
    let h = 2166136261 >>> 0;
    for (const ch of String(seed)) { h ^= ch.charCodeAt(0); h = Math.imul(h, 16777619) >>> 0; }
    return function next() {
      h = (h + 0x6D2B79F5) >>> 0;
      let t = h;
      t = Math.imul(t ^ (t >>> 15), t | 1);
      t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }

  // ------------------------------------------------------------------- roles
  /* Word lists, tried in order; the first list with a word in the object's
     name decides. Order matters where words overlap: "Garden soil bed" is
     soil before it is a bed, and a market "canopy" is not a tree's. */
  const FLAT = ['rug', 'carpet', 'mat', 'apron', 'floor', 'floors', 'paving', 'paved', 'path', 'road', 'street',
    'water', 'pond', 'pool', 'shallows', 'bank', 'banks', 'deck', 'landing', 'walkway', 'walk', 'garden',
    'enclosure', 'soil', 'gravel', 'crop', 'field', 'shadow', 'puddle', 'blood', 'stain', 'ripple'];
  const ROLES = [
    ['flat', FLAT],
    ['stairs', ['stair', 'stairs', 'staircase', 'steps', 'flight', 'ladder']],
    ['step', ['step', 'threshold', 'dais']],
    ['merlon', ['merlon', 'merlons', 'crenel', 'crenellation']],
    ['chimney', ['chimney', 'chimneys']],
    ['canopy', ['canopy', 'awning', 'stall', 'pergola']],
    ['tower', ['tower', 'turret', 'keep', 'donjon']],
    ['rampart', ['curtain', 'rampart', 'battlement', 'ruined', 'ruin', 'ruins']],
    ['building', ['house', 'cottage', 'hut', 'home', 'shop', 'inn', 'tavern', 'longhouse', 'hall', 'barn',
      'workshop', 'chapel', 'temple', 'shrine', 'footing', 'building', 'mill', 'granary', 'smithy', 'store']],
    ['bed', ['bed', 'beds', 'bunk', 'cot']],
    ['table', ['table', 'tabletop', 'desk', 'counter', 'workbench', 'tables']],
    ['bench', ['bench', 'benches', 'pew']],
    ['stool', ['stool', 'stools']],
    ['chair', ['chair', 'chairs', 'throne', 'seat', 'armchair']],
    ['chest', ['chest', 'trunk', 'coffer', 'strongbox']],
    ['crate', ['crate', 'crates', 'box', 'boxes']],
    ['barrel', ['barrel', 'barrels', 'cask', 'casks', 'keg']],
    ['shelf', ['bookcase', 'bookshelf', 'shelf', 'shelves', 'cabinet', 'cupboard', 'wardrobe', 'dresser', 'rack']],
    ['hearth', ['hearth', 'fireplace', 'oven', 'furnace', 'forge', 'kiln', 'stove', 'brazier']],
    ['altar', ['altar', 'plinth', 'pedestal', 'sarcophagus', 'tomb', 'coffin']],
    ['pillar', ['pillar', 'pillars', 'column', 'columns', 'post', 'posts']],
    ['statue', ['statue', 'idol', 'figure']],
    ['well', ['well']],
    ['tent', ['tent', 'tents', 'pavilion', 'yurt']],
    ['tree', ['tree', 'trees', 'oak', 'pine', 'conifer', 'fir', 'spruce', 'broadleaf', 'crown', 'grove',
      'palm', 'willow', 'birch', 'orchard']],
    ['bush', ['bush', 'bushes', 'shrub', 'shrubs', 'hedge', 'brush', 'hedgerow']],
    ['rock', ['rock', 'rocks', 'boulder', 'boulders', 'outcrop', 'crag', 'ledge', 'cliff', 'scree']],
    ['log', ['log', 'logs', 'timber', 'lumber']],
    ['reeds', ['reed', 'reeds', 'rushes', 'cattail']],
    ['banner', ['banner', 'flag', 'standard', 'pennant']],
  ];
  /* The stock stamps, read the same way whatever they are called. */
  const SYMBOL_ROLES = {
    tree: ['tree', 'conifer'], broadleaf_tree: ['tree', 'broadleaf'], palm_tree: ['tree', 'palm'],
    dead_tree: ['tree', 'dead'], marsh_reeds: ['reeds'], mountain: ['rock', 'peak'], volcano: ['rock', 'peak'],
    hill: ['rock', 'mound'], castle: ['tower'], house: ['building'], ruins: ['rampart', 'ruin'],
    camp: ['tent'], banner: ['banner'],
  };
  /* A standing thing with a flat top other pieces of its own group can lie on. */
  const TOPPED = new Set(['block', 'bed', 'table', 'bench', 'stool', 'chair', 'chest', 'crate', 'barrel', 'shelf',
    'hearth', 'altar', 'well', 'canopy', 'tower', 'rampart', 'step', 'building']);
  /* Standing things that climb onto whatever of their group they sit on,
     rather than standing on the floor beside it. */
  const STACKS = new Set(['merlon', 'chimney']);

  function words(name) {
    return String(name || '').toLowerCase().split(/[^a-z]+/).filter(Boolean);
  }

  /* What an object is, before anything about where it stands is known.

     `info` says how it was drawn: `closed` (any outline closes on itself),
     `filled` (a closed outline is filled), `open` (a line that does not
     close). The object's own `height` always wins over a kit default. */
  function roleOf(item, info = {}) {
    if (!item || item.blend === 'erase') return {role: 'skip'};
    if (item.kind === 'door') return {role: 'door'};
    const named = words(item.name);
    let role = null, variant = '';
    for (const [id, list] of ROLES) {
      if (named.some(word => list.includes(word))) { role = id; break; }
    }
    if (role === 'tree') variant = named.includes('palm') ? 'palm'
      : named.some(w => ['broadleaf', 'oak', 'willow', 'birch', 'grove', 'orchard', 'crown'].includes(w))
        && !named.some(w => ['conifer', 'pine', 'fir', 'spruce'].includes(w)) ? 'broadleaf'
        : named.includes('dead') ? 'dead' : 'conifer';
    if (role === 'rampart' && named.some(w => ['ruined', 'ruin', 'ruins'].includes(w))) variant = 'ruin';
    const symbol = SYMBOL_ROLES[item.kind];
    const raised = Number(item.height) > 0;
    // A stock stamp is what it depicts, however its lines are drawn: a palm
    // is open strokes in plan, and still a tree.
    if (symbol && (!role || role === 'flat')) {
      [role, variant = ''] = symbol;
      return {role: 'prop', prop: role, variant};
    }
    const wall = info.open || (info.closed && !info.filled);
    if (role === 'flat' && !raised) return {role: 'decal'};
    if (role && role !== 'flat') {
      // An open line called a "wall" of stairs is still drawn as a wall.
      if (wall && !['stairs', 'tree', 'bush', 'reeds', 'banner', 'pillar'].includes(role) && raised) return {role: 'wall'};
      if (wall && !raised && !['reeds', 'banner'].includes(role)) return {role: 'decal'};
      return {role: 'prop', prop: role, variant};
    }
    if (!raised) return {role: 'decal'};
    return wall ? {role: 'wall'} : {role: 'block'};
  }

  // ---------------------------------------------------------------- building
  /* A frame: centre `c`, local axes `ux`/`uy` (unit vectors, view-plan
     metres), half-extents `hw`/`hd` in metres, floor height `z`. */
  function framePoint(f, lx, ly) {
    return [f.c[0] + f.ux[0] * lx + f.uy[0] * ly, f.c[1] + f.ux[1] * lx + f.uy[1] * ly];
  }
  function ring(f, lx, ly, r, steps = 16) {
    return Array.from({length: steps}, (_, i) => {
      const a = i * Math.PI * 2 / steps;
      return framePoint(f, lx + Math.cos(a) * r, ly + Math.sin(a) * r);
    });
  }
  function ellipseRing(f, rx, ry, steps = 20) {
    return Array.from({length: steps}, (_, i) => {
      const a = i * Math.PI * 2 / steps;
      return framePoint(f, Math.cos(a) * rx, Math.sin(a) * ry);
    });
  }

  function builder(f, colours, seed) {
    const parts = [];
    const box = (lx0, ly0, lx1, ly1, z0, z1, extra = {}) => {
      const part = {type: 'prism', poly: [framePoint(f, lx0, ly0), framePoint(f, lx1, ly0), framePoint(f, lx1, ly1),
        framePoint(f, lx0, ly1)], z0: f.z + z0, z1: f.z + z1, side: colours.body, top: colours.body,
      ink: colours.ink, seed, ...extra};
      parts.push(part);
      return part;
    };
    const prism = (poly, z0, z1, extra = {}) => {
      const part = {type: 'prism', poly, z0: f.z + z0, z1: f.z + z1, side: colours.body, top: colours.body,
        ink: colours.ink, seed, ...extra};
      parts.push(part);
      return part;
    };
    const cyl = (lx, ly, r, z0, z1, extra = {}) => {
      const part = {type: 'cyl', c: framePoint(f, lx, ly), r, z0: f.z + z0, z1: f.z + z1, side: colours.body,
        top: colours.body, ink: colours.ink, ...extra};
      parts.push(part);
      return part;
    };
    const cone = (lx, ly, r, z0, z1, extra = {}) => {
      const part = {type: 'cone', c: framePoint(f, lx, ly), r, z0: f.z + z0, z1: f.z + z1, color: colours.body,
        ink: colours.ink, ...extra};
      parts.push(part);
      return part;
    };
    const ball = (lx, ly, r, z, extra = {}) => {
      const part = {type: 'ball', c: framePoint(f, lx, ly), r, z0: f.z + z - r, z1: f.z + z + r, color: colours.body,
        ink: colours.ink, ...extra};
      parts.push(part);
      return part;
    };
    const solid = (faces, extra = {}) => {
      const zs = faces.flatMap(face => face.pts.map(q => q[2]));
      const part = {type: 'solid', faces, ink: colours.ink, z0: Math.min(...zs), z1: Math.max(...zs), ...extra};
      parts.push(part);
      return part;
    };
    const mark = (name, poly, z0, z1, extra = {}) => {
      const part = {type: 'mark', mark: name, poly, z0: f.z + z0, z1: f.z + z1, frame: f, colours, seed, ...extra};
      parts.push(part);
      return part;
    };
    const P3 = (lx, ly, z) => [...framePoint(f, lx, ly), f.z + z];
    return {parts, box, prism, cyl, cone, ball, solid, mark, P3};
  }

  /* A pitched roof over the frame's rectangle, ridge along its longer side. */
  function gable(b, f, eave, pitch, colour, overhang, extra = {}) {
    const alongX = f.hw >= f.hd;
    const half = alongX ? f.hd + overhang : f.hw + overhang;
    const run = alongX ? f.hw + overhang : f.hd + overhang;
    const ridge = eave + Math.min(half * Math.tan(pitch), 9);
    const P = (a, s, z) => alongX ? b.P3(a, s, z) : b.P3(s, a, z);
    const e0 = P(-run, -half, eave), e1 = P(run, -half, eave), e2 = P(run, half, eave), e3 = P(-run, half, eave);
    const r0 = P(-run, 0, ridge), r1 = P(run, 0, ridge);
    const faces = [
      {pts: [e0, e1, r1, r0], color: colour, finish: 'tiles'},
      {pts: [e3, r0, r1, e2], color: colour, finish: 'tiles'},
      {pts: [e0, r0, e3], color: extra.gableColour || colour},
      {pts: [e1, e2, r1], color: extra.gableColour || colour},
      {pts: [e0, e3, e2, e1], color: colour, hidden: true},
    ];
    return {part: b.solid(faces, {roof: true}), ridge,
      at(point) {
        // Height of the roof surface over a plan point: linear from the
        // ridge line down to the eaves.
        const dx = point[0] - f.c[0], dy = point[1] - f.c[1];
        const across = Math.abs(alongX ? dx * f.uy[0] + dy * f.uy[1] : dx * f.ux[0] + dy * f.ux[1]);
        return f.z + Math.max(eave, ridge - (ridge - eave) * Math.min(1, across / half));
      }};
  }

  /* Windows along each long wall face of a box, evenly spaced. */
  function windowsFor(edges, height, lengths, options = {}) {
    if (height < 2.4) return [];
    const out = [];
    for (const edge of edges) {
      const length = lengths[edge];
      const count = Math.floor((length - 1.2) / (options.spacing || 3.0));
      if (count < 1) continue;
      const width = options.width || 0.75, sill = options.sill || 0.95;
      const head = Math.min(options.head || 2.0, height - 0.35);
      if (head - sill < 0.5) continue;
      for (let i = 0; i < count; i += 1) {
        const at = length * (i + 1) / (count + 1);
        if (options.avoid && options.avoid(edge, at)) continue;
        out.push({edge, u0: at - width / 2, u1: at + width / 2, v0: sill, v1: head});
      }
    }
    return out;
  }

  /* The parts a prop is built from. `f` is its frame, `o` the options:
     `height` (metres, the author's or 0), `roofs`, `wallFinish`, `seed`,
     `shape` ('box' | 'round'), `footprint` (view-plan polygon when the prop
     follows a drawn outline), `variant`, `crenellate`, `storey`, `base` (the
     piece it stands on, for chimneys). Returns `{parts, top, roofAt}`: `top`
     is the flat surface paint of its own group may lie on. */
  function build(prop, f, colourSource, o = {}) {
    const fill = colourSource.fill, stroke = authored(colourSource.stroke, MATERIAL.ink);
    const pick = fallback => authored(fill, fallback);
    /* Stone and leaves. The kits draw a tower's or a conifer's outer ring in
       their darkest tone -- an outline in plan, not the material -- so a
       near-black fill only tints the material instead of becoming it. */
    const pickLight = fallback => {
      const colour = authored(fill, fallback);
      return luminance(colour) < 0.33 ? mix(fallback, colour, 0.2) : colour;
    };
    const round = o.shape === 'round';
    const W = f.hw * 2, D = f.hd * 2, small = Math.min(W, D), big = Math.max(W, D);
    const H = Number(o.height) > 0 ? Number(o.height) : 0;
    const seed = o.seed || 'kit';
    const rng = random(seed);
    const colours = {body: pick(MATERIAL.wood), ink: stroke};
    let b = builder(f, colours, seed), top = null, roofAt = null;
    const topOf = part => ({poly: part.type === 'cyl' ? ring(f, 0, 0, part.r, 24) : part.poly, z: part.z1, part});
    switch (prop) {
      case 'bed': {
        const h = H || 0.55, wood = pick(MATERIAL.wood);
        colours.body = wood; b = builder(f, colours, seed);
        b.box(-f.hw, -f.hd, f.hw, f.hd, 0, h * 0.65, {side: wood, top: wood});
        const mattress = b.box(-f.hw * 0.9, -f.hd * 0.88, f.hw * 0.9, f.hd * 0.92, h * 0.65, h,
          {side: mix(MATERIAL.cloth, wood, 0.15), top: MATERIAL.cloth});
        b.box(-f.hw, -f.hd, f.hw, -f.hd + Math.min(0.09, f.hd * 0.1), 0, h + 0.45, {side: mix(wood, stroke, 0.25)});
        top = topOf(mattress);
        break;
      }
      case 'table': {
        const h = H || 0.76, wood = pick(MATERIAL.wood);
        colours.body = wood; b = builder(f, colours, seed);
        if (round) {
          b.cyl(0, 0, Math.min(0.12, small * 0.1), 0, h - 0.05, {side: mix(wood, stroke, 0.2)});
          b.cyl(0, 0, small * 0.3, 0, 0.06, {side: mix(wood, stroke, 0.2)});
          top = topOf(b.cyl(0, 0, small / 2, h - 0.05, h));
        } else {
          const leg = Math.min(0.08, small * 0.12), ix = f.hw - leg * 1.4, iy = f.hd - leg * 1.4;
          for (const [x, y] of [[-ix, -iy], [ix, -iy], [ix, iy], [-ix, iy]]) {
            b.box(x - leg / 2, y - leg / 2, x + leg / 2, y + leg / 2, 0, h - 0.05, {side: mix(wood, stroke, 0.2)});
          }
          top = topOf(b.box(-f.hw, -f.hd, f.hw, f.hd, h - 0.05, h));
        }
        break;
      }
      case 'bench': case 'stool': {
        const h = H || 0.45, wood = pick(MATERIAL.wood);
        colours.body = wood; b = builder(f, colours, seed);
        if (round || prop === 'stool') {
          b.cyl(0, 0, Math.min(0.05, small * 0.12), 0, h - 0.05, {side: mix(wood, stroke, 0.25)});
          top = topOf(b.cyl(0, 0, small / 2, h - 0.05, h));
        } else {
          const along = f.hw >= f.hd, t = Math.min(0.06, small * 0.2);
          for (const s of [-1, 1]) {
            if (along) b.box(s * (f.hw - t * 2) - t / 2, -f.hd * 0.8, s * (f.hw - t * 2) + t / 2, f.hd * 0.8, 0, h - 0.05);
            else b.box(-f.hw * 0.8, s * (f.hd - t * 2) - t / 2, f.hw * 0.8, s * (f.hd - t * 2) + t / 2, 0, h - 0.05);
          }
          top = topOf(b.box(-f.hw, -f.hd, f.hw, f.hd, h - 0.05, h));
        }
        break;
      }
      case 'chair': {
        const h = 0.46, back = H || 1.0, wood = pick(MATERIAL.wood), leg = Math.min(0.05, small * 0.1);
        colours.body = wood; b = builder(f, colours, seed);
        for (const [x, y] of [[-1, 1], [1, 1]]) {
          b.box(x * (f.hw - leg) - leg / 2, y * (f.hd - leg) - leg / 2, x * (f.hw - leg) + leg / 2, y * (f.hd - leg) + leg / 2, 0, h - 0.05);
        }
        top = topOf(b.box(-f.hw, -f.hd, f.hw, f.hd, h - 0.05, h));
        b.box(-f.hw, -f.hd, f.hw, -f.hd + Math.min(0.07, f.hd * 0.25), 0, back, {side: mix(wood, stroke, 0.15)});
        break;
      }
      case 'chest': case 'crate': {
        const h = H || (prop === 'chest' ? 0.55 : 0.75), wood = pick(MATERIAL.wood);
        colours.body = wood; b = builder(f, colours, seed);
        if (prop === 'chest') {
          b.box(-f.hw, -f.hd, f.hw, f.hd, 0, h * 0.72, {finish: 'straps'});
          top = topOf(b.box(-f.hw * 1.02, -f.hd * 1.02, f.hw * 1.02, f.hd * 1.02, h * 0.72, h,
            {side: mix(wood, stroke, 0.12), finish: 'straps'}));
        } else {
          top = topOf(b.box(-f.hw, -f.hd, f.hw, f.hd, 0, h, {finish: 'crate'}));
        }
        break;
      }
      case 'barrel': {
        const h = H || 0.95, wood = pick(MATERIAL.wood);
        colours.body = wood; b = builder(f, colours, seed);
        const r = small / 2;
        top = topOf(b.cyl(0, 0, r, 0, h, {bands: [0.14, 0.5, 0.86], bandColour: MATERIAL.iron, top: mix(wood, MATERIAL.cloth, 0.2)}));
        break;
      }
      case 'shelf': {
        const h = H || 1.9, wood = pick(MATERIAL.wood);
        colours.body = mix(wood, stroke, 0.18); b = builder(f, colours, seed);
        top = topOf(b.box(-f.hw, -f.hd, f.hw, f.hd, 0, h, {finish: 'shelves', top: wood}));
        break;
      }
      case 'hearth': {
        const h = H || 1.1, stone = pick(MATERIAL.stone);
        colours.body = stone; b = builder(f, colours, seed);
        // The opening faces the object's own "down", the way the interiors
        // kit draws its hearth with the ash bed toward the room.
        top = topOf(b.box(-f.hw, -f.hd, f.hw, f.hd, 0, h, {finish: 'stone', faces: {2: 'hearth'}}));
        break;
      }
      case 'altar': {
        const h = H || 1.0, stone = pick(MATERIAL.stone);
        colours.body = stone; b = builder(f, colours, seed);
        b.box(-f.hw * 0.9, -f.hd * 0.85, f.hw * 0.9, f.hd * 0.85, 0, h - 0.12, {finish: 'stone'});
        top = topOf(b.box(-f.hw, -f.hd, f.hw, f.hd, h - 0.12, h, {side: mix(stone, '#ffffff', 0.1)}));
        break;
      }
      case 'pillar': {
        const h = H || o.storey || 3.0, stone = pick(MATERIAL.stone), r = small / 2;
        colours.body = stone; b = builder(f, colours, seed);
        b.box(-f.hw, -f.hd, f.hw, f.hd, 0, 0.18);
        b.cyl(0, 0, r * 0.72, 0.18, h - 0.2);
        top = topOf(b.box(-f.hw, -f.hd, f.hw, f.hd, h - 0.2, h));
        break;
      }
      case 'statue': {
        const h = H || 2.4, stone = pickLight(MATERIAL.stone), plinth = Math.min(0.7, h * 0.3);
        colours.body = stone; b = builder(f, colours, seed);
        b.box(-f.hw, -f.hd, f.hw, f.hd, 0, plinth, {finish: 'stone'});
        const r = small * 0.3;
        b.cone(0, 0, r, plinth, plinth + (h - plinth) * 0.82, {color: mix(stone, '#ffffff', 0.12)});
        b.ball(0, 0, r * 0.55, plinth + (h - plinth) * 0.86, {color: mix(stone, '#ffffff', 0.12)});
        break;
      }
      case 'well': {
        const h = H || 0.8, stone = pickLight(MATERIAL.stone), r = small / 2;
        colours.body = stone; b = builder(f, colours, seed);
        top = topOf(b.cyl(0, 0, r, 0, h, {bands: [0.35, 0.7], bandColour: mix(stone, stroke, 0.35), top: MATERIAL.water}));
        break;
      }
      case 'step': {
        const h = H || 0.2, stone = pick(MATERIAL.stone);
        colours.body = stone; b = builder(f, colours, seed);
        top = topOf(round ? b.cyl(0, 0, small / 2, 0, h) : b.box(-f.hw, -f.hd, f.hw, f.hd, 0, h));
        break;
      }
      case 'stairs': {
        // Treads climb toward the object's own top edge, the way a stair is
        // drawn in plan with its arrow pointing up the flight.
        const rise = H || o.rise || 1.0, stone = pick(MATERIAL.stone);
        colours.body = stone; b = builder(f, colours, seed);
        const n = Math.max(2, Math.min(24, Math.round(rise / 0.19)));
        for (let i = 0; i < n; i += 1) {
          const ly0 = f.hd - (i + 1) * D / n, ly1 = f.hd - i * D / n;
          b.box(-f.hw, ly0, f.hw, ly1, 0, rise * (i + 1) / n, {top: mix(stone, '#ffffff', 0.08)});
        }
        break;
      }
      case 'merlon': {
        const h = H || 0.9, stone = pickLight(MATERIAL.stone);
        colours.body = stone; b = builder(f, colours, seed);
        b.box(-f.hw, -f.hd, f.hw, f.hd, 0, h, {finish: 'stone'});
        break;
      }
      case 'chimney': {
        const stone = pick(MATERIAL.stone);
        colours.body = stone; b = builder(f, colours, seed);
        // It stands on the roof it belongs to and clears the ridge.
        const clear = (o.ridge ? o.ridge - f.z : 0) + 0.9;
        b.box(-f.hw, -f.hd, f.hw, f.hd, 0, Math.max(H || 0, clear, 1.2), {finish: 'stone'});
        break;
      }
      case 'canopy': {
        const h = H || 2.4, cloth = pick(MATERIAL.cloth), post = Math.min(0.07, small * 0.08);
        colours.body = MATERIAL.wood; b = builder(f, colours, seed);
        for (const [x, y] of [[-1, -1], [1, -1], [1, 1], [-1, 1]]) {
          const px = x * (f.hw - post), py = y * (f.hd - post);
          b.box(px - post / 2, py - post / 2, px + post / 2, py + post / 2, 0, h - 0.06);
        }
        top = topOf(b.box(-f.hw, -f.hd, f.hw, f.hd, h - 0.06, h, {side: cloth, top: cloth}));
        break;
      }
      case 'tent': {
        const h = H || Math.min(3, Math.max(1.8, small * 0.9)), cloth = pick(MATERIAL.cloth);
        colours.body = cloth; b = builder(f, colours, seed);
        if (round) {
          b.cone(0, 0, small / 2, 0, h, {color: cloth});
        } else {
          const roof = gable(b, {...f}, 0.25, Math.atan2(h - 0.25, Math.min(f.hw, f.hd)), cloth, 0,
            {gableColour: mix(cloth, stroke, 0.15)});
          b.box(-f.hw, -f.hd, f.hw, f.hd, 0, 0.25, {side: mix(cloth, stroke, 0.1)});
          roofAt = roof.at;
        }
        break;
      }
      case 'building': {
        const walls = pick(MATERIAL.cloth), roofColour = authored(o.roofColour, mix(walls === MATERIAL.cloth ? MATERIAL.roof : walls, stroke, 0.35));
        colours.body = walls; b = builder(f, colours, seed);
        const eave = H || Math.max(2.6, Math.min(4.5, small * 0.5));
        if (round) {
          const r = small / 2;
          b.cyl(0, 0, r, 0, eave, {finish: o.wallFinish || 'stone'});
          if (o.roofs !== false) b.cone(0, 0, r + 0.25, eave, eave + r * 0.9, {color: roofColour});
          else top = {poly: ring(f, 0, 0, r, 24), z: f.z + eave};
          break;
        }
        const body = b.box(-f.hw, -f.hd, f.hw, f.hd, 0, eave, {finish: o.wallFinish || 'plaster'});
        const lengths = [W, D, W, D];
        body.windows = windowsFor([0, 1, 2, 3], eave, lengths, {spacing: 2.6,
          avoid: (edge, at) => edge === 2 && Math.abs(at - W / 2) < 1.1});
        body.doors = W > 2.4 && eave > 2.3 ? [{edge: 2, u0: W / 2 - 0.55, u1: W / 2 + 0.55, v0: 0, v1: Math.min(2.1, eave - 0.3)}] : [];
        if (o.roofs !== false) {
          const roof = gable(b, f, eave, 40 * Math.PI / 180, roofColour, 0.3, {gableColour: walls});
          roofAt = roof.at;
          top = null;
          b.ridge = roof.ridge;
        } else {
          top = topOf(body);
        }
        break;
      }
      case 'tower': {
        const stone = pickLight(MATERIAL.stone), h = H || Math.max(7, Math.min(20, small * 1.5));
        colours.body = stone; b = builder(f, colours, seed);
        const crenel = o.crenellate !== false, merlon = Math.max(0.35, Math.min(0.8, small * 0.12));
        if (round) {
          const r = small / 2;
          const shaft = b.cyl(0, 0, r, 0, h, {finish: 'stone'});
          top = topOf(shaft);
          if (crenel) {
            const count = Math.max(6, Math.round(Math.PI * 2 * r / (merlon * 2.2)));
            for (let i = 0; i < count; i += 1) {
              const a = i * Math.PI * 2 / count, cx = Math.cos(a) * (r - merlon / 2), cy = Math.sin(a) * (r - merlon / 2);
              b.box(cx - merlon / 2, cy - merlon / 2, cx + merlon / 2, cy + merlon / 2, h, h + 0.9, {finish: 'stone'});
            }
          }
        } else {
          const shaft = b.box(-f.hw, -f.hd, f.hw, f.hd, 0, h, {finish: 'stone'});
          shaft.windows = windowsFor([0, 1, 2, 3], h, [W, D, W, D], {width: 0.3, sill: h * 0.45, head: h * 0.45 + 1.0, spacing: 4});
          top = topOf(shaft);
          if (crenel) {
            for (const [ax, ay, len, horizontal] of [[0, -f.hd, W, true], [0, f.hd, W, true], [-f.hw, 0, D, false], [f.hw, 0, D, false]]) {
              const count = Math.max(2, Math.round(len / (merlon * 2)));
              for (let i = 0; i < count; i += 1) {
                const t = -len / 2 + (i + 0.5) * len / count;
                const [x, y] = horizontal ? [t, ay - Math.sign(ay) * merlon / 2] : [ax - Math.sign(ax) * merlon / 2, t];
                b.box(x - merlon / 2, y - merlon / 2, x + merlon / 2, y + merlon / 2, h, h + 0.9, {finish: 'stone'});
              }
            }
          }
        }
        break;
      }
      case 'rampart': {
        const stone = pickLight(MATERIAL.stone);
        colours.body = stone; b = builder(f, colours, seed);
        if (o.variant === 'ruin') {
          // Broken masonry: the outline stands in courses of uneven height.
          const h = H || 3.2, along = f.hw >= f.hd, n = Math.max(3, Math.round(big / 1.1));
          for (let i = 0; i < n; i += 1) {
            const t0 = -big / 2 + i * big / n, t1 = t0 + big / n, top1 = h * (0.3 + 0.7 * rng());
            if (along) b.box(t0, -f.hd, t1, f.hd, 0, top1, {finish: 'stone'});
            else b.box(-f.hw, t0, f.hw, t1, 0, top1, {finish: 'stone'});
          }
          break;
        }
        const h = H || 4.5;
        const body = o.footprint ? b.prism(o.footprint, 0, h, {finish: 'stone'})
          : b.box(-f.hw, -f.hd, f.hw, f.hd, 0, h, {finish: 'stone'});
        top = topOf(body);
        break;
      }
      case 'tree': {
        const foliage = o.variant === 'dead' ? pick(MATERIAL.wood) : pickLight(MATERIAL.leaves), bark = mix(MATERIAL.wood, stroke, 0.35);
        const crown = Math.max(0.6, big), h = H || Math.max(2.5, Math.min(28, crown * ({broadleaf: 1.25, palm: 1.2, dead: 1.1}[o.variant] || 1.7)));
        colours.body = foliage; b = builder(f, colours, seed);
        if (o.variant === 'broadleaf') {
          b.cyl(0, 0, crown * 0.06, 0, h * 0.55, {side: bark, top: bark});
          const r = crown * 0.3;
          for (let i = 0; i < 3; i += 1) {
            const a = i * Math.PI * 2 / 3 + rng() * 0.6;
            b.ball(Math.cos(a) * crown * 0.2, Math.sin(a) * crown * 0.2, r * (0.9 + rng() * 0.2), h * 0.58 + rng() * h * 0.06);
          }
          b.ball(0, 0, crown * 0.34, h - crown * 0.34);
        } else if (o.variant === 'palm') {
          b.cyl(0, 0, crown * 0.05, 0, h * 0.92, {side: bark, top: bark, bands: [0.2, 0.4, 0.6, 0.8], bandColour: mix(bark, stroke, 0.4)});
          b.mark('fronds', ring(f, 0, 0, crown / 2, 8), h * 0.7, h, {colour: foliage});
        } else if (o.variant === 'dead') {
          b.cyl(0, 0, crown * 0.05, 0, h * 0.8, {side: bark, top: bark});
          b.mark('branches', ring(f, 0, 0, crown * 0.4, 8), h * 0.35, h, {colour: bark});
        } else {
          b.cyl(0, 0, crown * 0.06, 0, h * 0.3, {side: bark, top: bark});
          const tiers = [[0.5, 0.18, 0.58], [0.4, 0.4, 0.8], [0.28, 0.6, 1.0]];
          for (const [r, z0, z1] of tiers) b.cone(0, 0, crown * r, h * z0, h * z1, {color: foliage});
        }
        break;
      }
      case 'bush': {
        const foliage = pickLight(MATERIAL.leaves), r = Math.max(0.25, small * 0.28);
        colours.body = foliage; b = builder(f, colours, seed);
        const blobs = Math.max(2, Math.min(5, Math.round(big / (r * 1.6))));
        for (let i = 0; i < blobs; i += 1) {
          const t = blobs === 1 ? 0 : -1 + 2 * i / (blobs - 1);
          const along = f.hw >= f.hd;
          const lx = along ? t * (f.hw - r) : (rng() - 0.5) * r, ly = along ? (rng() - 0.5) * r : t * (f.hd - r);
          b.ball(lx, ly, r * (0.85 + rng() * 0.3), r * 0.85);
        }
        break;
      }
      case 'reeds': {
        const h = H || 1.1;
        b.mark('reeds', ellipseRing(f, f.hw, f.hd, 8), 0, h, {colour: mix(MATERIAL.leaves, stroke, 0.3)});
        break;
      }
      case 'banner': {
        const h = H || Math.max(2.2, big * 1.2), cloth = pick(MATERIAL.roof);
        b.cyl(-f.hw * 0.6, 0, Math.max(0.03, small * 0.04), 0, h, {side: MATERIAL.wood, top: MATERIAL.wood});
        b.mark('flag', ellipseRing(f, f.hw, f.hd * 0.4, 8), h * 0.55, h, {colour: cloth});
        break;
      }
      case 'log': {
        const h = H || Math.min(0.6, Math.max(0.25, small * 0.8)), wood = pick(MATERIAL.wood);
        colours.body = mix(wood, stroke, 0.2); b = builder(f, colours, seed);
        top = topOf(b.box(-f.hw, -f.hd, f.hw, f.hd, 0, h, {finish: 'bark'}));
        break;
      }
      case 'rock': default: {
        const stone = pickLight(MATERIAL.stone);
        colours.body = stone; b = builder(f, colours, seed);
        const peak = o.variant === 'peak', mound = o.variant === 'mound';
        const h = H || Math.max(0.3, Math.min(peak ? 14 : 5, small * (peak ? 1.1 : mound ? 0.3 : 0.55)));
        let base = o.footprint;
        if (!base) {
          const n = 7 + Math.floor(rng() * 3);
          base = Array.from({length: n}, (_, i) => {
            const a = (i + rng() * 0.5) * Math.PI * 2 / n, k = 0.78 + rng() * 0.22;
            return framePoint(f, Math.cos(a) * f.hw * k, Math.sin(a) * f.hd * k);
          });
        }
        const shrink = peak ? 0.18 : mound ? 0.72 : 0.5;
        const cx = base.reduce((s, p) => s + p[0], 0) / base.length, cy = base.reduce((s, p) => s + p[1], 0) / base.length;
        const lean = [(rng() - 0.5) * small * 0.2, (rng() - 0.5) * small * 0.2];
        const topRing = base.map(p => [cx + (p[0] - cx) * shrink + lean[0], cy + (p[1] - cy) * shrink + lean[1]]);
        const z0 = f.z, z1 = f.z + h;
        const faces = base.map((p, i) => {
          const q = base[(i + 1) % base.length], tq = topRing[(i + 1) % base.length], tp = topRing[i];
          return {pts: [[...p, z0], [...q, z0], [...tq, z1], [...tp, z1]], color: stone};
        });
        faces.push({pts: topRing.map(p => [...p, z1]), color: mix(stone, '#ffffff', 0.08)});
        faces.push({pts: base.map(p => [...p, z0]).reverse(), color: stone, hidden: true});
        b.solid(faces, {rock: true});
        break;
      }
    }
    return {parts: b.parts, top, roofAt, ridge: b.ridge || null};
  }

  // ---------------------------------------------------------------- finishes
  // One snapshot per synchronous studio draw, never one deep copy of a
  // scene (including its artwork) for every face. Standalone callers can
  // supply the look explicitly and do not need the scene editor.
  let frameLook;
  function studioLook() {
    const studio = globalThis.CartoVoxSceneStudio;
    if (frameLook === undefined && studio && globalThis.AtlasSceneTextures) {
      frameLook = globalThis.AtlasSceneTextures.lookFor(studio.payload()?.appearance);
      queueMicrotask(() => { frameLook = undefined; });
    }
    return frameLook;
  }

  function surface(ctx, name, look, rect, metresPerUnit, px, opacity) {
    const materials = globalThis.CartoVoxMaterials;
    if (!look || !materials) return null;
    const id = materials.resolve(name, 'iso');
    const {x0, x1, y0, y1} = rect;
    materials.iso(id, ctx, {points: [[x0,y0],[x1,y0],[x1,y1],[x0,y1]], metresPerUnit, pxPerM: px / metresPerUnit},
      {look, opacity});
    return id;
  }

  /* Surface work on an upright face, drawn in the face's own metres: `u`
     along the wall, `v` up from its foot. `px` is pixels per metre, so no
     course is drawn finer than a reader could see. */
  function wallFinish(ctx, name, face) {
    const {length, z0, z1, base, px, seed} = face;
    const wall = Object.hasOwn(WALL_FINISHES, name) || name.startsWith('wall.');
    const look = wall && (face.look || studioLook());
    const ink = look?.ink || face.ink;
    // Keep the projected face colour (lighting and the author's paint)
    // under the mortar. Furniture details still draw on top.
    if (wall && look) {
      const id = surface(ctx, name, look, {x0:0, x1:length, y0:0, y1:z1-z0}, 1, px, .43);
      if (id === 'wall.timber-frame') name = 'timber';
      else if (id === 'wall.plaster') name = 'plaster';
      else if (id) return;
    }
    const line = mix(base, ink, 0.45);
    const lw = Math.max(0.5, Math.min(1.4, px * 0.018)) / px;
    ctx.lineWidth = lw;
    ctx.strokeStyle = rgba(line, 0.55);
    const rng = random(seed);
    const h = z1 - z0;
    if (name === 'stone' || name === 'brick') {
      const course = name === 'brick' ? 0.22 : 0.42, block = name === 'brick' ? 0.5 : 0.75;
      if (course * px < 3.5) return;
      ctx.beginPath();
      let row = 0;
      for (let v = course; v < h - 0.02; v += course, row += 1) { ctx.moveTo(0, v); ctx.lineTo(length, v); }
      row = 0;
      for (let v = 0; v < h; v += course, row += 1) {
        const top = Math.min(h, v + course);
        let u = (row % 2 ? block / 2 : 0) + (name === 'stone' ? rng() * 0.2 : 0);
        for (; u < length; u += block * (name === 'stone' ? 0.8 + rng() * 0.45 : 1)) {
          if (u <= 0.02) continue;
          ctx.moveTo(u, v); ctx.lineTo(u, top);
        }
      }
      ctx.stroke();
    } else if (name === 'timber') {
      const beam = Math.max(0.12, 1.2 / px);
      ctx.fillStyle = mix(look?.materials?.shingle?.base || MATERIAL.wood, ink, 0.45);
      ctx.fillRect(0, 0, length, beam);
      ctx.fillRect(0, h - beam, length, beam);
      if (h > 2.2) ctx.fillRect(0, h * 0.5 - beam / 2, length, beam);
      const bays = Math.max(1, Math.round(length / 1.4));
      ctx.lineWidth = beam;
      ctx.strokeStyle = ctx.fillStyle;
      ctx.beginPath();
      for (let i = 0; i <= bays; i += 1) {
        const u = length * i / bays;
        ctx.moveTo(u, 0); ctx.lineTo(u, h);
        if (i < bays && i % 2 === 0) { ctx.moveTo(u, 0); ctx.lineTo(u + length / bays, h * 0.5); }
      }
      ctx.stroke();
    } else if (name === 'plaster') {
      ctx.fillStyle = rgba(mix(base, ink, 0.35), 0.35);
      ctx.fillRect(0, 0, length, Math.min(0.45, h * 0.3));
    } else if (name === 'crate') {
      const inset = Math.min(0.08, h * 0.12);
      ctx.lineWidth = Math.max(lw * 2, inset * 0.6);
      ctx.strokeStyle = rgba(mix(base, ink, 0.5), 0.8);
      ctx.strokeRect(inset / 2, inset / 2, length - inset, h - inset);
      ctx.beginPath(); ctx.moveTo(inset, inset); ctx.lineTo(length - inset, h - inset); ctx.stroke();
    } else if (name === 'straps') {
      ctx.fillStyle = rgba(MATERIAL.iron, 0.75);
      const strap = Math.min(0.07, length * 0.08);
      for (const t of [0.22, 0.78]) ctx.fillRect(length * t - strap / 2, 0, strap, h);
    } else if (name === 'bark') {
      if (0.12 * px < 3) return;
      ctx.beginPath();
      for (let v = 0.1; v < h; v += 0.12) { ctx.moveTo(0, v + rng() * 0.03); ctx.lineTo(length, v + rng() * 0.03); }
      ctx.stroke();
    } else if (name === 'shelves') {
      const board = 0.36, frame = Math.min(0.05, length * 0.06);
      const spines = [MATERIAL.roof, MATERIAL.cloth, MATERIAL.leaves, '#586e7b', '#d8b55c', MATERIAL.dark];
      ctx.fillStyle = mix(base, ink, 0.55);
      ctx.fillRect(frame, frame, length - frame * 2, h - frame * 2);
      for (let v = frame; v < h - board * 0.6; v += board) {
        let u = frame * 1.5;
        while (u < length - frame * 2) {
          const width = 0.035 + rng() * 0.035, tall = board * (0.62 + rng() * 0.3);
          if (u + width > length - frame * 1.5) break;
          ctx.fillStyle = spines[Math.floor(rng() * spines.length)];
          ctx.fillRect(u, v + 0.02, width, tall);
          u += width + (rng() < 0.12 ? 0.08 : 0.004);
        }
        ctx.fillStyle = base;
        ctx.fillRect(0, v - 0.02, length, 0.035);
      }
    } else if (name === 'hearth') {
      const w = Math.min(length * 0.6, 1.2), hh = Math.min(h * 0.62, 0.8), u0 = (length - w) / 2;
      ctx.fillStyle = mix(MATERIAL.ink, '#000000', 0.35);
      ctx.beginPath();
      ctx.moveTo(u0, 0); ctx.lineTo(u0, hh * 0.72);
      ctx.quadraticCurveTo(u0 + w / 2, hh * 1.18, u0 + w, hh * 0.72);
      ctx.lineTo(u0 + w, 0); ctx.closePath(); ctx.fill();
      ctx.fillStyle = rgba(MATERIAL.ember, 0.85);
      ctx.beginPath(); ctx.ellipse(u0 + w / 2, hh * 0.12, w * 0.32, hh * 0.14, 0, 0, Math.PI * 2); ctx.fill();
    }
  }

  /* A window on an upright face, in the same face metres. */
  function drawWindow(ctx, w, base, ink, px) {
    const frame = Math.max(0.04, 1 / px);
    ctx.fillStyle = mix(base, ink, 0.25);
    ctx.fillRect(w.u0 - frame, w.v0 - frame * 1.6, w.u1 - w.u0 + frame * 2, w.v1 - w.v0 + frame * 2.6);
    ctx.fillStyle = mix(MATERIAL.ink, '#1d2630', 0.5);
    ctx.fillRect(w.u0, w.v0, w.u1 - w.u0, w.v1 - w.v0);
    ctx.strokeStyle = rgba(MATERIAL.cloth, 0.55);
    ctx.lineWidth = frame * 0.8;
    ctx.beginPath();
    ctx.moveTo((w.u0 + w.u1) / 2, w.v0); ctx.lineTo((w.u0 + w.u1) / 2, w.v1);
    ctx.moveTo(w.u0, (w.v0 + w.v1) / 2); ctx.lineTo(w.u1, (w.v0 + w.v1) / 2);
    ctx.stroke();
  }

  /* A doorway painted on a building's front: dark opening, timber leaf. */
  function doorway(ctx, d, base, ink, px) {
    ctx.fillStyle = mix(MATERIAL.wood, ink, 0.35);
    ctx.fillRect(d.u0, d.v0, d.u1 - d.u0, d.v1 - d.v0);
    ctx.strokeStyle = rgba(ink, 0.8);
    ctx.lineWidth = Math.max(0.6, px * 0.02) / px;
    ctx.strokeRect(d.u0, d.v0, d.u1 - d.u0, d.v1 - d.v0);
  }

  const FLOOR_FINISHES = Object.freeze({
    none: 'Plain', planks: 'Timber planks', flagstones: 'Flagstones', tiles: 'Chequered tiles',
    cobbles: 'Cobbles', grass: 'Grass', earth: 'Packed earth',
  });

  /* Surface work on a floor, drawn in sheet units under the floor's own
     projection. `rect` is the area in sheet units, `m` metres per sheet unit,
     `px` screen pixels per sheet unit. The module grows rather than the count
     exploding, so a 3 km encounter field is not a million cobbles. */
  function floorFinish(ctx, name, rect, m, px, base, ink, seed, look = studioLook()) {
    if (!name || name === 'none') return;
    if (look) {
      const id = surface(ctx, name, look, rect, m, px, .62);
      if (id && id !== 'floor.tiles') return;
      if (id) { name = 'tiles'; ink = look.ink; } // keep the checkerboard
    }
    const rng = random(seed + name);
    const W = rect.x1 - rect.x0, H = rect.y1 - rect.y0;
    const perM = 1 / m;
    const module = {planks: 0.22, flagstones: 0.65, tiles: 0.5, cobbles: 0.28, grass: 0.35, earth: 0.3}[name] || 0.5;
    let size = module * perM;
    const budget = 40000;
    if ((W / size) * (H / size) > budget) size = Math.sqrt(W * H / budget);
    if (size * px < 4) size = 4 / px;
    const tone = mix(base, ink, 0.4);
    ctx.lineWidth = Math.max(0.5, Math.min(1.2, size * px * 0.05)) / px;
    ctx.strokeStyle = rgba(tone, 0.45);
    ctx.fillStyle = rgba(tone, 0.16);
    if (name === 'planks') {
      ctx.beginPath();
      for (let y = rect.y0; y <= rect.y1; y += size) {
        ctx.moveTo(rect.x0, y); ctx.lineTo(rect.x1, y);
        let x = rect.x0 + rng() * size * 8;
        while (x < rect.x1) { ctx.moveTo(x, y); ctx.lineTo(x, Math.min(rect.y1, y + size)); x += size * (5 + rng() * 6); }
      }
      ctx.stroke();
    } else if (name === 'tiles') {
      for (let y = rect.y0, row = 0; y < rect.y1; y += size, row += 1) {
        for (let x = rect.x0 + (row % 2) * size, col = 0; x < rect.x1; x += size * 2, col += 1) {
          ctx.fillRect(x, y, Math.min(size, rect.x1 - x), Math.min(size, rect.y1 - y));
        }
      }
    } else if (name === 'flagstones') {
      ctx.beginPath();
      for (let y = rect.y0, row = 0; y < rect.y1; y += size, row += 1) {
        ctx.moveTo(rect.x0, y); ctx.lineTo(rect.x1, y);
        let x = rect.x0 - rng() * size;
        while (x < rect.x1) {
          const next = x + size * (0.7 + rng() * 0.8);
          if (x > rect.x0) { ctx.moveTo(x, y); ctx.lineTo(x + (rng() - 0.5) * size * 0.15, Math.min(rect.y1, y + size)); }
          x = next;
        }
      }
      ctx.stroke();
    } else if (name === 'cobbles') {
      ctx.beginPath();
      for (let y = rect.y0 + size / 2, row = 0; y < rect.y1; y += size * 0.86, row += 1) {
        for (let x = rect.x0 + (row % 2 ? size / 2 : 0); x < rect.x1; x += size) {
          const r = size * (0.36 + rng() * 0.08);
          ctx.moveTo(x + r, y);
          ctx.ellipse(x, y, r, r * (0.8 + rng() * 0.2), rng() * Math.PI, 0, Math.PI * 2);
        }
      }
      ctx.stroke();
    } else if (name === 'grass') {
      ctx.strokeStyle = rgba(mix(MATERIAL.leaves, ink, 0.25), 0.5);
      ctx.beginPath();
      for (let y = rect.y0; y < rect.y1; y += size) {
        for (let x = rect.x0; x < rect.x1; x += size) {
          if (rng() < 0.45) continue;
          const px0 = x + rng() * size, py0 = y + rng() * size, blade = size * 0.35;
          ctx.moveTo(px0 - blade * 0.3, py0); ctx.lineTo(px0 - blade * 0.5, py0 - blade);
          ctx.moveTo(px0, py0); ctx.lineTo(px0 + blade * 0.1, py0 - blade * 1.2);
          ctx.moveTo(px0 + blade * 0.3, py0); ctx.lineTo(px0 + blade * 0.6, py0 - blade * 0.9);
        }
      }
      ctx.stroke();
    } else if (name === 'earth') {
      for (let y = rect.y0; y < rect.y1; y += size) {
        for (let x = rect.x0; x < rect.x1; x += size) {
          if (rng() < 0.55) continue;
          const r = size * (0.05 + rng() * 0.08);
          ctx.fillRect(x + rng() * size, y + rng() * size, r * 2, r * 1.4);
        }
      }
    }
  }

  const WALL_FINISHES = Object.freeze({stone: 'Coursed stone', brick: 'Brick', timber: 'Timber frame', plaster: 'Plaster'});

  /* Ornaments that are not solids: fronds, bare branches, reeds, a flag.
     `pen.P(x, y, z)` projects view-plan metres to the canvas. */
  function drawMark(ctx, pen, part) {
    const f = part.frame, P = (lx, ly, z) => pen.P(...framePoint(f, lx, ly), z);
    const rng = random(part.seed + part.mark);
    ctx.lineCap = 'round';
    ctx.lineJoin = 'round';
    const ink = part.colours.ink;
    if (part.mark === 'fronds') {
      const top = part.z1 - f.z, reach = Math.max(f.hw, f.hd) * 1.15;
      for (let i = 0; i < 7; i += 1) {
        const a = i * Math.PI * 2 / 7 + rng() * 0.4;
        const tip = [Math.cos(a) * reach, Math.sin(a) * reach];
        const mid = [tip[0] * 0.55, tip[1] * 0.55];
        const [x0, y0] = P(0, 0, f.z + top), [x1, y1] = P(mid[0], mid[1], f.z + top + reach * 0.15), [x2, y2] = P(tip[0], tip[1], f.z + top - reach * 0.45);
        ctx.fillStyle = pen.light(part.colour, [Math.cos(a) * 0.5, Math.sin(a) * 0.5, 0.7]);
        ctx.strokeStyle = rgba(ink, 0.55);
        ctx.lineWidth = pen.ink * 0.8;
        const nx = -(y2 - y0), ny = x2 - x0, n = Math.hypot(nx, ny) || 1, wide = pen.s * reach * 0.28;
        ctx.beginPath();
        ctx.moveTo(x0, y0);
        ctx.quadraticCurveTo(x1 + nx / n * wide, y1 + ny / n * wide, x2, y2);
        ctx.quadraticCurveTo(x1 - nx / n * wide, y1 - ny / n * wide, x0, y0);
        ctx.fill(); ctx.stroke();
      }
    } else if (part.mark === 'branches') {
      ctx.strokeStyle = part.colour;
      for (let i = 0; i < 5; i += 1) {
        const a = i * Math.PI * 2 / 5 + rng(), z0 = part.z0 + (part.z1 - part.z0) * rng() * 0.5;
        const reach = Math.max(f.hw, f.hd) * (0.7 + rng() * 0.5);
        const [x0, y0] = P(0, 0, z0), [x1, y1] = P(Math.cos(a) * reach, Math.sin(a) * reach, z0 + reach * 0.9);
        ctx.lineWidth = Math.max(pen.ink * 1.5, pen.s * 0.05);
        ctx.beginPath(); ctx.moveTo(x0, y0); ctx.lineTo(x1, y1); ctx.stroke();
      }
    } else if (part.mark === 'reeds') {
      ctx.strokeStyle = part.colour;
      ctx.lineWidth = Math.max(pen.ink, pen.s * 0.02);
      ctx.beginPath();
      const count = Math.max(5, Math.min(40, Math.round(f.hw * f.hd * 30)));
      for (let i = 0; i < count; i += 1) {
        const lx = (rng() * 2 - 1) * f.hw * 0.9, ly = (rng() * 2 - 1) * f.hd * 0.9;
        if ((lx / f.hw) ** 2 + (ly / f.hd) ** 2 > 1) continue;
        const h = (part.z1 - part.z0) * (0.6 + rng() * 0.4);
        const [x0, y0] = P(lx, ly, part.z0), [x1, y1] = P(lx + (rng() - 0.5) * 0.2, ly, part.z0 + h);
        ctx.moveTo(x0, y0); ctx.lineTo(x1, y1);
      }
      ctx.stroke();
    } else if (part.mark === 'flag') {
      const pole = -f.hw * 0.6, len = f.hw * 1.5, top = part.z1, drop = (part.z1 - part.z0) * 0.8;
      const pts = [P(pole, 0, top), P(pole + len, 0, top - drop * 0.1), P(pole + len * 0.8, 0, top - drop * 0.5),
        P(pole + len, 0, top - drop * 0.9), P(pole, 0, top - drop)];
      ctx.fillStyle = pen.light(part.colour, [f.uy[0], f.uy[1], 0]);
      ctx.strokeStyle = ink;
      ctx.lineWidth = pen.ink;
      ctx.beginPath();
      pts.forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y)));
      ctx.closePath(); ctx.fill(); ctx.stroke();
    }
  }

  return {MATERIAL, STOCK_FILL, STOCK_STROKE, ROLES, SYMBOL_ROLES, TOPPED, STACKS, FLOOR_FINISHES, WALL_FINISHES,
    rgb, mix, rgba, luminance, authored, random, words, roleOf, build, framePoint, ring, wallFinish, floorFinish,
    drawWindow, doorway, drawMark};
}));
