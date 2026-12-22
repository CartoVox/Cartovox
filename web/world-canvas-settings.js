/* Blank canvas limits, tool catalogue and palettes. */
(function attach(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasWorldCanvasSettings = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function settingsModule() {
    'use strict';



    const CANVAS_WIDTH = 1024;

    const CANVAS_HEIGHT = 512;

    /** The exported heightfield's sea level. Fixed, so a drawing never
        depends on whatever sea-level fraction a preset happens to carry. */
    const SEA_LEVEL = 0.5;

    /** Open ocean floor, and the lowland the Land brush raises it to. */
    const OCEAN_LEVEL = 0.30;

    const LAND_LEVEL = 0.58;

    const ABYSS_LEVEL = 0.12;

    /** How much one full-strength Raise or Lower dab moves the surface.
        Dabs along a stroke overlap about nine deep, so one pass at full
        strength adds roughly 0.1: lowland to hills, and mountains after
        three or four passes over the same ground. */
    const RELIEF_STEP = 0.012;

    const MIN_ZOOM = 0.1;

    const MAX_ZOOM = 24;

    const HISTORY_LIMIT = 24;


    const DRAFT_VERSION = 4;

    const MAX_RANGES = 48;

    const MAX_REGIONS = 64;

    const MAX_REGION_POINTS = 400;

    const HANDLE_PX = 7;

    const MIDPOINT_PX = 6;

    const DRAFT_DELAY_MS = 1200;

    const MIN_LAND_SHARE = 0.005;

    const MAX_LAND_SHARE = 0.995;

    /** A drawn river is carved this wide (canvas pixels) and this deep
        (surface units, about 130 m at the default 6.5 km range) below the
        running minimum of the ground it crosses, so the channel only ever
        descends and the hydrology solver has a lowest path to follow. */
    const RIVER_WIDTH_PX = 3;

    const RIVER_DEPTH = 0.02;

    const RIVER_FALL_PER_PX = 0.00015;

    const RIVER_HIT_PX = 7;

    const LABEL_HIT_PX = 14;

    const MAX_RIVERS = 20000;

    const MAX_RIVER_POINTS = 500;

    const MAX_LABELS = 600;

    const MAX_LABEL_CHARS = 80;


    const TOOLS = Object.freeze({
      land: Object.freeze({
        label: 'Land', key: '1',
        hint: '',
      }),
      water: Object.freeze({
        label: 'Water', key: '2',
        hint: '',
      }),
      raise: Object.freeze({
        label: 'Raise', key: '3',
        hint: '',
      }),
      lower: Object.freeze({
        label: 'Lower', key: '4',
        hint: '',
      }),
      smooth: Object.freeze({
        label: 'Smooth', key: '5',
        hint: '',
      }),
      flatten: Object.freeze({
        label: 'Flatten', key: '6',
        hint: '',
      }),
      mountains: Object.freeze({
        label: 'Mountains', key: 'u',
        hint: '',
      }),
      roughen: Object.freeze({
        label: 'Roughen', key: 'y',
        hint: '',
      }),
      river: Object.freeze({
        label: 'River', key: '7',
        hint: 'Enter finishes',
      }),
      source: Object.freeze({
        label: 'Source', key: 's',
        hint: 'Click or drag on land to trace live',
      }),
      islands: Object.freeze({
        label: 'Islands', key: 'i',
        hint: 'Touching islets merge',
      }),
      range: Object.freeze({
        label: 'Range', key: 'm',
        hint: 'Enter raises it',
      }),
      outline: Object.freeze({
        label: 'Outline', key: '9',
        hint: 'Enter closes it',
      }),
      label: Object.freeze({
        label: 'Label', key: '8',
        hint: 'Drag to move',
      }),
      forest: Object.freeze({ label: 'Forest', key: 'f', cover: 'forest',
        hint: '' }),
      grassland: Object.freeze({ label: 'Grassland', key: 'g', cover: 'grassland',
        hint: '' }),
      desert: Object.freeze({ label: 'Desert', key: 'd', cover: 'desert',
        hint: '' }),
      wetland: Object.freeze({ label: 'Wetland', key: 'w', cover: 'wetland',
        hint: '' }),
      tundra: Object.freeze({ label: 'Tundra', key: 't', cover: 'tundra',
        hint: '' }),
      ice: Object.freeze({ label: 'Ice', key: 'n', cover: 'ice',
        hint: '' }),
      biome: Object.freeze({ label: 'Biome', key: 'j', hint: '' }),
      uncover: Object.freeze({ label: 'Clear cover', key: 'x', cover: null,
        hint: '' }),
      realm: Object.freeze({
        label: 'Realm', key: 'k',
        hint: 'Enter closes it',
      }),
      city: Object.freeze({
        label: 'City', key: 'c',
        hint: 'Drag to move',
      }),
      road: Object.freeze({
        label: 'Road', key: 'r',
        hint: 'Enter finishes',
      }),
      region: Object.freeze({
        label: 'Region', key: 'b',
        hint: 'Enter closes it',
      }),
    });

    const TOOL_IDS = Object.freeze(Object.keys(TOOLS));

    const COVER_TOOLS = Object.freeze(['forest', 'grassland', 'desert', 'wetland', 'tundra', 'ice']);
    /* Exact biome indices an author can paint (world/biomes.py). Not cover classes. */
    const PAINT_BIOMES = Object.freeze([
      Object.freeze({ key: 'ice_cap', id: 5, rgb: Object.freeze([246, 249, 252]) }),
      Object.freeze({ key: 'polar_desert', id: 6, rgb: Object.freeze([206, 214, 222]) }),
      Object.freeze({ key: 'tundra', id: 7, rgb: Object.freeze([150, 158, 136]) }),
      Object.freeze({ key: 'alpine', id: 8, rgb: Object.freeze([176, 172, 170]) }),
      Object.freeze({ key: 'taiga', id: 9, rgb: Object.freeze([44, 86, 68]) }),
      Object.freeze({ key: 'cold_steppe', id: 10, rgb: Object.freeze([158, 156, 112]) }),
      Object.freeze({ key: 'cold_desert', id: 11, rgb: Object.freeze([188, 172, 146]) }),
      Object.freeze({ key: 'temperate_forest', id: 12, rgb: Object.freeze([78, 124, 60]) }),
      Object.freeze({ key: 'temperate_rain', id: 13, rgb: Object.freeze([36, 100, 72]) }),
      Object.freeze({ key: 'temperate_grass', id: 14, rgb: Object.freeze([154, 172, 88]) }),
      Object.freeze({ key: 'mediterranean', id: 15, rgb: Object.freeze([132, 146, 74]) }),
      Object.freeze({ key: 'hot_desert', id: 16, rgb: Object.freeze([232, 202, 132]) }),
      Object.freeze({ key: 'semi_arid', id: 17, rgb: Object.freeze([197, 179, 106]) }),
      Object.freeze({ key: 'savanna', id: 18, rgb: Object.freeze([176, 172, 76]) }),
      Object.freeze({ key: 'monsoon_forest', id: 19, rgb: Object.freeze([96, 146, 62]) }),
      Object.freeze({ key: 'tropical_rain', id: 20, rgb: Object.freeze([30, 104, 52]) }),
      Object.freeze({ key: 'marsh', id: 21, rgb: Object.freeze([96, 132, 112]) }),
      Object.freeze({ key: 'mangrove', id: 22, rgb: Object.freeze([74, 139, 113]) }),
      Object.freeze({ key: 'swamp', id: 23, rgb: Object.freeze([74, 108, 82]) }),
      Object.freeze({ key: 'bog', id: 24, rgb: Object.freeze([116, 100, 104]) }),
      Object.freeze({ key: 'salt_marsh', id: 25, rgb: Object.freeze([122, 152, 140]) }),
      Object.freeze({ key: 'sand_dunes', id: 26, rgb: Object.freeze([217, 175, 108]) }),
      Object.freeze({ key: 'tall_grass_prairie', id: 27, rgb: Object.freeze([137, 179, 84]) }),
      Object.freeze({ key: 'short_grass_prairie', id: 28, rgb: Object.freeze([172, 173, 109]) }),
      Object.freeze({ key: 'flooded_grassland', id: 29, rgb: Object.freeze([112, 160, 128]) }),
      Object.freeze({ key: 'montane_grassland', id: 30, rgb: Object.freeze([144, 166, 118]) }),
    ]);

    const COVER_TOOL_IDS = Object.freeze([...COVER_TOOLS, 'uncover']);

    /* The rail: one group per kind of work, each tool in exactly one. */
    const TOOL_GROUPS = Object.freeze({
      pan: 'navigate', land: 'land', water: 'land', islands: 'land', outline: 'land',
      raise: 'relief', lower: 'relief', smooth: 'relief', flatten: 'relief', range: 'relief',
      mountains: 'relief', roughen: 'relief',
      forest: 'cover', grassland: 'cover', desert: 'cover', wetland: 'cover', tundra: 'cover',
      ice: 'cover', biome: 'cover', uncover: 'cover', region: 'cover', river: 'water', source: 'water', realm: 'territory', city: 'territory',
      road: 'territory', label: 'annotate',
    });

    const RAIL_GROUPS = Object.freeze(['navigate', 'land', 'relief', 'cover', 'water',
      'territory', 'annotate', 'world', 'reference']);

    /* Tints match the class colours the import reader uses, so a painted
       forest on the canvas and a read forest on a map look alike. */
    const COVER_COLOURS = Object.freeze({
      forest: [40, 110, 58], grassland: [150, 186, 88], desert: [222, 186, 110],
      wetland: [72, 150, 140], tundra: [172, 186, 176], ice: [236, 244, 250],
    });

    const COVER_NONE = 255;

    const REALM_PALETTE = Object.freeze([
      '#e4b85f', '#7fb7e6', '#d97b6c', '#8fd66a', '#c78be0', '#f2a25a',
      '#6ccbc1', '#e07aa6', '#b8b06a', '#8c9ce6',
    ]);

    const MAX_REALMS = 40;

    const MAX_REALM_POINTS = 400;

    const MAX_CITIES = 600;

    const MAX_ROADS = 400;

    const MAX_ROAD_POINTS = 500;

    const CITY_KINDS = Object.freeze({ capital: 'Capital', town: 'Town' });

    const MAX_OUTLINES = 64;

    /* How close (in screen pixels) a range's end must come to another range
       to snap onto it and join. */
    const RANGE_SNAP_PX = 14;

    const MAX_RANGE_POINTS = 400;

    const CANVAS_SIZES = Object.freeze({
      '1024x512': Object.freeze([1024, 512]),
      '2048x1024': Object.freeze([2048, 1024]),
      '3072x1536': Object.freeze([3072, 1536]),
    });

    const MAX_OUTLINE_POINTS = 600;

    /* The HD region: the visible patch of the canvas refined into a working
       grid this large at most, at this many cells per canvas cell at most. */
    const HD_MAX_WIDTH = 2048;

    const HD_MAX_HEIGHT = 1024;

    const HD_MAX_FACTOR = 8;

    const HD_MIN_SIDE = 24;


    /* --- brush size ------------------------------------------------------
       A brush is chosen on a ratio scale, not a linear one. Going from 4 to 8
       is a different brush; going from 180 to 184 is the same brush. The
       slider used to run from 3 to a fifth of the canvas width, linearly,
       across 76 pixels of track: 3..205 on the standard canvas, so a pixel of
       travel was worth about three radius units and, at the sizes anyone
       actually draws a coastline with, one pixel of the hand doubled the
       brush. The bracket keys have always stepped by a constant *ratio*
       (x1.25); the slider now agrees with them, so a pixel of travel is worth
       the same proportion of the brush wherever it is grabbed.

       The top is cut to half of what it was. A 205 px radius painted a circle
       410 px across on a 1024x512 canvas -- two fifths of the world in one
       dab -- so the upper half of the track produced results nobody could
       aim, and every pixel spent crossing it was a pixel stolen from the
       sizes below. The ceiling stays a share of the canvas rather than a
       fixed number, because the HD region doubles the grid under the same
       brush; it is a share of the *height* because that is the scarcer
       dimension of a 2:1 sheet. */
    const BRUSH_MIN_RADIUS = 3;

    const BRUSH_MAX_HEIGHT_SHARE = 0.2;

    /* Enough steps that a step is finer than a pixel of the track, few enough
       that an arrow key still crosses the slider in about the number of
       presses a slider normally takes. Each one is a little under 3% of the
       brush; below about a 30 px brush, rounding to whole pixels is the
       coarser limit of the two, which is the right way round. */
    const BRUSH_SLIDER_STEPS = 120;


    const PAINT_TOOLS = Object.freeze(
      ['land', 'water', 'raise', 'lower', 'smooth', 'flatten', 'mountains', 'roughen']);

    /* The relief brushes can be told to leave one side of the coast alone:
       raise or lower only the land, or only the sea floor, and optionally
       never push a cell across sea level. The land and water brushes cross
       the coast by definition, so the filter is theirs to ignore. */
    const RELIEF_TOOLS = Object.freeze(
      ['raise', 'lower', 'smooth', 'flatten', 'mountains', 'roughen']);

    /* The tools with an Overwrite box, as the Sculptor's brushes and
       islands have: ticked, new ground replaces what is under it instead
       of building on it. Each tool keeps its own answer. */
    const OVERWRITE_TOOLS = Object.freeze(['land', 'water', 'islands', 'outline']);
    /* Alt inverts the tools that have an opposite. */
    const INVERSE_TOOLS = Object.freeze({
      land: 'water', water: 'land', raise: 'lower', lower: 'raise',
    });

    const LABEL_KINDS = Object.freeze({
      place: Object.freeze({ label: 'Place', size: 13, weight: 600, italic: false,
        upper: false, family: 'Inter, system-ui, sans-serif', colour: '#f4ecd8', dot: true }),
      region: Object.freeze({ label: 'Region or realm', size: 16, weight: 700, italic: false,
        upper: true, family: 'Cinzel, Georgia, serif', colour: '#f7e6b0', dot: false }),
      water: Object.freeze({ label: 'Sea or lake', size: 13, weight: 500, italic: true,
        upper: false, family: 'Newsreader, Georgia, serif', colour: '#bfe3ff', dot: false }),
      range: Object.freeze({ label: 'Mountains', size: 13, weight: 600, italic: false,
        upper: true, family: 'Cinzel, Georgia, serif', colour: '#e9d4b4', dot: false }),
      river: Object.freeze({ label: 'River', size: 11, weight: 500, italic: true,
        upper: false, family: 'Newsreader, Georgia, serif', colour: '#a4d3ff', dot: false }),
      landmark: Object.freeze({ label: 'Landmark', size: 12, weight: 600, italic: false,
        upper: false, family: 'Inter, system-ui, sans-serif', colour: '#f0a48a', dot: true, diamond: true }),
    });

    const LABEL_KIND_IDS = Object.freeze(Object.keys(LABEL_KINDS));


    /* A mountain range along a drawn spine, as uplift over the ground: a
       ridge across it, noise along it for peaks and passes, a low base that
       turns shallow sea along the range into land, and a taper at each free
       end. The ground itself is left alone -- the world is the ground plus
       this -- so every brush still reaches the land under a range, and a
       range drawn out to sea runs down into a submarine ridge and a string
       of islands instead of stamping a disc of land that nothing could
       edit. An end joined onto another range does not taper, so the two
       meet at full height instead of dipping into a notch, and ranges that
       overlap combine by their higher crest, never their sum. */
    const RANGE_BASE = 0.07;


    /* Islets scattered inside the brush. Each islet is a mound of "island
       mass" rather than a finished dome: the masses under a stroke add up,
       and the ground is the height that total mass stands for. Two islets
       close together therefore fill the water between them and rise into one
       island, as metaballs do, instead of stacking as a pile of separate
       coins with a channel round each (the tester's "patchy layers").

       The ground already there counts as mass too (islandMassOf inverts the
       same curve), so a new stroke over an old one, or beside a coast, joins
       it seamlessly. The curve saturates at ISLAND_TOP, so painting over the
       same spot again builds low hills, never a tower, and ground already
       above it -- mountains, a raised plateau -- is left exactly as it was.

       `rough` (0..1) frays every islet's coast with noise anchored to the
       canvas: at 0 the islets are smooth ovals, at 1 they are ragged, with
       inlets, headlands and more, smaller islets.

       `options.base` is the field before the stroke began and
       `options.mass` the stroke's running mass; a stroke passes both so its
       dabs never compound. Called without them, one call is its own stroke. */
    const ISLAND_FLOOR = SEA_LEVEL - 0.07;

    const ISLAND_TOP = SEA_LEVEL + 0.14;

    const ISLAND_GAIN = 0.85;


    /* Starting-shape templates: a mask over the seeded noise field so the
       land gathers where the template says, with a noisy edge. */
    const TEMPLATES = Object.freeze({
      scatter: Object.freeze({ label: 'Scattered continents', landShare: 0.3 }),
      pangaea: Object.freeze({ label: 'Pangaea', landShare: 0.62 }),
      twin: Object.freeze({ label: 'Twin continents', landShare: 0.6 }),
      archipelago: Object.freeze({ label: 'Archipelago', landShare: 0.2, octaves: 8 }),
      inland: Object.freeze({ label: 'Inland sea', landShare: 0.7 }),
      ring: Object.freeze({ label: 'Ring of lands', landShare: 0.6 }),
      poles: Object.freeze({ label: 'Polar caps and equatorial sea', landShare: 0.55 }),
    });


    /* A route's kind, as the Sculptor's Road tool offers it
       (world/route_kinds.py): each kind of road, a railway's two lines, and
       a sea lane between harbours. A railway rides in the drawing's roads
       and becomes a railway when the world is built (world/recipe_roads.py). */
    const ROAD_RANKS = Object.freeze(['royal', 'trunk', 'spur', 'cart', 'pass', 'causeway',
      'track', 'footpath', 'old', 'mainline', 'branch', 'sea_lane']);

    const RAIL_KINDS = Object.freeze(['mainline', 'branch']);


    /* ---- rendering ------------------------------------------------------- */

    const RAMP = Object.freeze([
      [0.00, 4, 14, 38],
      [0.30, 16, 58, 112],
      [0.44, 40, 106, 160],
      [0.495, 112, 184, 204],
      [0.50, 214, 202, 156],
      [0.53, 168, 186, 118],
      [0.60, 104, 146, 82],
      [0.70, 152, 158, 92],
      [0.80, 142, 112, 74],
      [0.90, 128, 112, 100],
      [0.95, 226, 226, 228],
      [1.00, 255, 255, 255],
    ]);
    return {
      CANVAS_WIDTH, CANVAS_HEIGHT, SEA_LEVEL, OCEAN_LEVEL, LAND_LEVEL, ABYSS_LEVEL, RELIEF_STEP,
      MIN_ZOOM, MAX_ZOOM, HISTORY_LIMIT, DRAFT_VERSION, MAX_RANGES, MAX_REGIONS,
      MAX_REGION_POINTS, HANDLE_PX, MIDPOINT_PX, DRAFT_DELAY_MS, MIN_LAND_SHARE, MAX_LAND_SHARE,
      RIVER_WIDTH_PX, RIVER_DEPTH, RIVER_FALL_PER_PX, RIVER_HIT_PX, LABEL_HIT_PX, MAX_RIVERS,
      MAX_RIVER_POINTS, MAX_LABELS, MAX_LABEL_CHARS, TOOLS, TOOL_IDS, COVER_TOOLS, COVER_TOOL_IDS,
      PAINT_BIOMES,
      TOOL_GROUPS, RAIL_GROUPS, COVER_COLOURS, COVER_NONE, REALM_PALETTE, MAX_REALMS,
      MAX_REALM_POINTS, MAX_CITIES, MAX_ROADS, MAX_ROAD_POINTS, CITY_KINDS, MAX_OUTLINES,
      RANGE_SNAP_PX, MAX_RANGE_POINTS, CANVAS_SIZES, MAX_OUTLINE_POINTS, HD_MAX_WIDTH,
      HD_MAX_HEIGHT, HD_MAX_FACTOR, HD_MIN_SIDE, BRUSH_MIN_RADIUS, BRUSH_MAX_HEIGHT_SHARE,
      BRUSH_SLIDER_STEPS, PAINT_TOOLS, RELIEF_TOOLS, OVERWRITE_TOOLS, INVERSE_TOOLS, LABEL_KINDS, LABEL_KIND_IDS,
      RANGE_BASE, ISLAND_FLOOR, ISLAND_TOP, ISLAND_GAIN, TEMPLATES, ROAD_RANKS, RAIL_KINDS, RAMP,
    };
}));
