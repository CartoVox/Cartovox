/**
 * Hybrid Slime Mold (Physarum) Regional Empire Engine.
 *
 * Layer 1: Jones 2D pheromone scout particles bounded by Metabolic Reach stamina.
 * Layer 2: Tero Hagen-Poiseuille conductance network on a 48x48 regional graph
 *          solving 4-channel resource flux conservation (Food, Timber, Metal, Energy)
 *          with tech-tier terrain friction and automatic vein reinforcement/pruning.
 * Output:  Emergent settlements classified into the 9 CartoVox settlement archetypes.
 */

// Interface text (web/interface-language.js). On the page the live catalog
// says a message; in the simulation worker, the catalog the worker loaded
// (setEngineMessages). It is called uiText, never t: t names a town all
// through this engine. Names in the tables below stay English keys and are
// said with uiText() where they are shown (tests/test_empire_sim.py checks
// each has a message), because the tables are built before a catalog loads.
let engineMessages = null;
export function setEngineMessages(messages) { engineMessages = messages || null; }
export function uiText(key, values = {}) {
  const live = globalThis.__atlasInterfaceLanguage;
  if (live) return live.t(key, values);
  const api = globalThis.AtlasInterfaceLanguage;
  if (api && engineMessages) return api.message(engineMessages, key, values);
  return String(key).replace(/\|[a-z][a-z0-9-]*$/, "")
    .replace(/\{(\w+)\}/g, (whole, name) => (name in values ? String(values[name]) : whole));
}

export const TECH_TIERS = [
  { id: 0, slug: "pre_industrial", name: "Pre-Industrial", maxRailGrade: 0.0, seaCost: 0.32, riverCost: 0.24, roadSlopeScale: 55.0, baseFriction: 1.15 },
  { id: 1, slug: "early_industrial", name: "Early Industrial", maxRailGrade: 0.015, seaCost: 0.22, riverCost: 0.22, roadSlopeScale: 42.0, baseFriction: 0.90 },
  { id: 2, slug: "industrial", name: "Industrial", maxRailGrade: 0.025, seaCost: 0.16, riverCost: 0.20, roadSlopeScale: 34.0, baseFriction: 0.72 },
  { id: 3, slug: "modern", name: "Modern", maxRailGrade: 0.040, seaCost: 0.14, riverCost: 0.22, roadSlopeScale: 20.0, baseFriction: 0.50 },
];

export const MAX_EMPIRES = 6;

export const GOVERNANCE_TYPES = {
  chiefdom: {
    id: "chiefdom", name: "Chiefdom", bodyName: "Council of Elders", rulerTitle: "High Chief",
    levyMult: 0.95, upkeepMult: 0.85, overextMult: 1.25, tradeMult: 0.85, peacefulBias: 0.45, draftLegitBonus: 0.05, reignMin: 18, reignMax: 34,
  },
  autocracy: {
    id: "autocracy", name: "Autocracy", bodyName: "Royal Court", rulerTitle: "Sovereign",
    levyMult: 1.20, upkeepMult: 1.00, overextMult: 1.15, tradeMult: 0.95, peacefulBias: 0.25, draftLegitBonus: 0.00, reignMin: 20, reignMax: 42,
  },
  merchant_republic: {
    id: "merchant_republic", name: "Merchant Republic", bodyName: "Merchant Senate", rulerTitle: "Grand Doge",
    levyMult: 0.85, upkeepMult: 0.95, overextMult: 0.95, tradeMult: 1.25, peacefulBias: 0.75, draftLegitBonus: -0.06, reignMin: 6, reignMax: 12,
  },
  federal_commonwealth: {
    id: "federal_commonwealth", name: "Federal Commonwealth", bodyName: "Federal Assembly", rulerTitle: "Chancellor",
    levyMult: 1.00, upkeepMult: 1.10, overextMult: 0.65, tradeMult: 1.12, peacefulBias: 0.80, draftLegitBonus: 0.02, reignMin: 6, reignMax: 10,
  },
  theocracy: {
    id: "theocracy", name: "Theocracy", bodyName: "Sacred Conclave", rulerTitle: "Hierophant",
    levyMult: 1.05, upkeepMult: 0.95, overextMult: 0.90, tradeMult: 0.82, peacefulBias: 0.40, draftLegitBonus: 0.16, reignMin: 22, reignMax: 45,
  },
};

export const RULER_TRAITS = ["Builder", "Vain", "Belligerent", "Reformer", "Merchant-Prince", "Pious", "Isolationist"];

export const ORG_TYPES = {
  free_guild: { id: "free_guild", name: "Free Guild", desc: "Mutual merchant league lifting local trade & QoL" },
  peasant_commune: { id: "peasant_commune", name: "Peasant Commune", desc: "Agrarian solidarity dampening famine & opposing distant drafts" },
  reformist_assembly: { id: "reformist_assembly", name: "Reformist Assembly", desc: "Civic coalition pushing Autocracies toward peaceful constitutional reform" },
  militant_brotherhood: { id: "militant_brotherhood", name: "Militant Brotherhood", desc: "Armed underground rallying stronger rebel militias if suppressed" },
};

export const POI_TYPES = {
  grand_harbor: { id: "grand_harbor", name: "Grand Harbor", ethos: "Maritime", vanity: false, color: "#4cc9f0" },
  great_sanctuary: { id: "great_sanctuary", name: "Great Sanctuary", ethos: "Devout", vanity: false, color: "#ffd6ff" },
  iron_citadel: { id: "iron_citadel", name: "Iron Citadel", ethos: "Metallurgical", vanity: false, color: "#e07a5f" },
  great_aqueduct: { id: "great_aqueduct", name: "Great Aqueduct", ethos: "Agrarian", vanity: false, color: "#80ed99" },
  grand_monument: { id: "grand_monument", name: "Grand Monument", ethos: "Monumental", vanity: true, color: "#f6d365" },
  planned_hub: { id: "planned_hub", name: "Planned Model City", ethos: "Builder", vanity: false, color: "#f0b44c" },
};

const TOWN_ROOTS = [
  "Alder", "Amber", "Ash", "Aspen", "Barrow", "Birch", "Black", "Boulder", "Briar", "Broad",
  "Bronze", "Brook", "Cedar", "Cinder", "Clear", "Cold", "Copper", "Crag", "Crow", "Crystal",
  "Dawn", "Deep", "Dun", "Dusk", "Eagle", "Elder", "Elm", "Ember", "Fair", "Fern",
  "Flint", "Frost", "Gale", "Glass", "Gold", "Granite", "Green", "Grey", "Hart", "Hawk",
  "Hazel", "Heather", "High", "Hollow", "Iron", "Ivory", "Jade", "Lark", "Linden", "Long",
  "Maple", "Meadow", "Mist", "Moss", "North", "Oak", "Ochre", "Pine", "Quiet", "Raven",
  "Red", "Reed", "River", "Rowan", "Rust", "Sable", "Salt", "Sand", "Shale", "Silver",
  "Slate", "Snow", "South", "Star", "Stone", "Storm", "Summer", "Sun", "Swift", "Thorn",
  "Timber", "Twin", "White", "Willow", "Wind", "Winter", "Wolf", "Wren",
];
const TOWN_SUFFIX = [
  "ford", "watch", "mere", "hold", "haven", "wick", "crest", "stead", "gate", "reach",
  "hollow", "spire", "wall", "port", "field", "helm", "vale", "bridge", "keep", "bay",
  "cove", "barrow", "marsh", "brook", "ridge", "fell", "ton", "burg", "thorpe", "dale",
  "cliff", "bluff", "cross", "moor", "glade", "cairn",
];
const TOWN_SYL_A = [
  "Val", "Kor", "Sol", "Vel", "Tar", "Ost", "Cal", "Zev", "Bel", "Mar", "Dun", "Sar",
  "Or", "Lyr", "Aet", "Drak", "Nym", "Hal", "Vor", "Ser", "Thal", "Kyr", "Eld", "Mir",
  "Rov", "Fen", "Tov", "Al", "Ber", "Cael", "Dorn", "Syr", "Ar", "Vyr", "Mor", "Kel",
];
const TOWN_SYL_B = [
  "en", "or", "in", "ar", "is", "on", "el", "ur", "an", "os", "ia", "eth",
  "ak", "ov", "ir", "al", "um", "es", "av", "ol", "ik", "un", "as", "ey",
];
const TOWN_SYL_C = [
  "a", "ia", "os", "on", "en", "is", "ar", "um", "esh", "ava", "ora", "in", "ek", "ol", "yr", "an",
];
const TOWN_PREFIX = [
  "Port", "Fort", "New", "Old", "High", "East", "West", "North", "South", "Saint", "Great", "Upper", "Lower",
];
const RULER_FIRST = [
  "Aelric", "Alaric", "Amara", "Anselm", "Astrid", "Aurelia", "Beren", "Brennan", "Brynn", "Caelum",
  "Camilla", "Cassian", "Cedric", "Cyrus", "Daria", "Dorian", "Draven", "Edric", "Elara", "Elowen",
  "Eryk", "Faelan", "Freya", "Galen", "Garrick", "Gideon", "Hadrian", "Helena", "Idris", "Iliana",
  "Ivor", "Jorvik", "Kaelen", "Kaspar", "Leander", "Linnea", "Lucian", "Lyra", "Magnus", "Maren",
  "Mirabel", "Nero", "Nikolai", "Nora", "Orin", "Oskar", "Petra", "Quentin", "Ronan", "Rowan",
  "Sabine", "Seraphina", "Soren", "Stellan", "Sylvia", "Talia", "Theron", "Torin", "Ulric", "Valen",
  "Vesper", "Yara", "Zander", "Zora",
];
const DYNASTY_NAMES = [
  "Alden", "Ashford", "Barrow", "Blackwood", "Brant", "Cairn", "Caldwell", "Castor", "Corvus", "Crest",
  "Crowley", "Daven", "Drummond", "Dunwall", "Eldridge", "Fallow", "Fenwick", "Garran", "Grey", "Haldor",
  "Hawthorne", "Kestrel", "Korr", "Larkin", "Locke", "Marlow", "Mercer", "Mirell", "Montclair", "Morvain",
  "Northcott", "Oakhart", "Redgrave", "Riven", "Rook", "Sable", "Sterling", "Strath", "Thorne", "Vael",
  "Valen", "Vance", "Vane", "Waverly", "Whitmore", "Winter",
];

export const EMPIRE_PALETTES = [
  { name: "Empire I", hex: "#f0b44c", rgb: [240, 180, 76] },
  { name: "Empire II", hex: "#4cc9f0", rgb: [76, 201, 240] },
  { name: "Empire III", hex: "#f26b6b", rgb: [242, 107, 107] },
  { name: "Empire IV", hex: "#9ef01a", rgb: [158, 240, 26] },
  { name: "Empire V", hex: "#c77dff", rgb: [199, 125, 255] },
  { name: "Empire VI", hex: "#ff9f1c", rgb: [255, 159, 28] },
];

export const ARCHETYPE_META = {
  planned_capital: { code: "CAP", name: "Planned / Capital", color: "#f6d365" },
  extraction: { code: "EXT", name: "Extraction / Boom", color: "#e07a5f" },
  break_of_bulk: { code: "BOB", name: "Break-of-Bulk", color: "#4ea8de" },
  chokepoint: { code: "CHK", name: "Chokepoint / Bridgehead", color: "#c77dff" },
  frontier: { code: "FRT", name: "Frontier / Garrison", color: "#ef476f" },
  processing: { code: "PRC", name: "Processing / Satellite", color: "#a8dadc" },
  market_hub: { code: "MKT", name: "Market-Day Hub", color: "#80ed99" },
  waystation: { code: "WAY", name: "Waystation / Coaching", color: "#f4a261" },
  pilgrimage: { code: "SHR", name: "Pilgrimage / Shrine", color: "#ffd6ff" },
};

function decodeB64(b64, TypedArrayCtor) {
  const bin = atob(b64);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  return new TypedArrayCtor(bytes.buffer);
}

/* Map/canvas positions have one conversion, used by the engine and the page.
   Pixel 0 is the first cell's edge and W-1 the last, matching the server's
   frame fractions; every returned lat/lon uses the same rule. */
function wrapLonDeg(lon) {
  return ((((lon + 180) % 360) + 360) % 360) - 180;
}

export function projectionFrameToLatLon(frame, fx, fy) {
  if (!frame) return null;
  const fr = frame;
  const x = Number(fr.x_min_km) + Number(fx) * Number(fr.width) * Number(fr.cell_km);
  const y = Number(fr.y_max_km) - Number(fy) * Number(fr.height) * Number(fr.cell_km);
  if (fr.sheet) {
    let lat = Number(fr.lat0) + (y / Number(fr.sheet.height_km)) * 180;
    let lon = Number(fr.lon0) + (x / Number(fr.sheet.width_km)) * 360;
    if (fr.sheet.wraps) {
      lat = (fr.sheet.edge === "ring" || fr.sheet.wraps_y === false)
        ? Math.max(-90, Math.min(90, lat))
        : ((((lat + 90) % 180) + 180) % 180) - 90;
      lon = wrapLonDeg(lon);
    } else {
      lat = Math.max(-90, Math.min(90, lat));
      lon = Math.max(-180, Math.min(180, lon));
    }
    return { lat, lon };
  }
  const rho = Math.hypot(x, y);
  const rKm = Number(fr.radius_km);
  if (!(rKm > 0)) return null;
  if (rho === 0) return { lat: Number(fr.lat0), lon: wrapLonDeg(Number(fr.lon0)) };
  if (rho > 2 * rKm) return null;
  const RAD = Math.PI / 180;
  const c = 2 * Math.asin(Math.min(1, rho / (2 * rKm)));
  const phi0 = Number(fr.lat0) * RAD;
  const sinC = Math.sin(c);
  const cosC = Math.cos(c);
  const lat = Math.asin(Math.max(-1, Math.min(1, cosC * Math.sin(phi0) + (y * sinC * Math.cos(phi0)) / rho))) / RAD;
  const lon = wrapLonDeg((Number(fr.lon0) * RAD + Math.atan2(x * sinC, rho * Math.cos(phi0) * cosC - y * Math.sin(phi0) * sinC)) / RAD);
  return { lat, lon };
}

export function latLonToProjectionFrameFraction(frame, lat, lon) {
  if (!frame) return null;
  const fr = frame;
  const lat0 = Number(fr.lat0), lon0 = Number(fr.lon0);
  const cellKm = Number(fr.cell_km), width = Number(fr.width), height = Number(fr.height);
  const xMin = Number(fr.x_min_km), yMax = Number(fr.y_max_km);
  let x, y;
  if (fr.sheet) {
    const wKm = Number(fr.sheet.width_km), hKm = Number(fr.sheet.height_km);
    x = ((Number(lon) - lon0) / 360) * wKm;
    y = ((Number(lat) - lat0) / 180) * hKm;
    if (fr.sheet.wraps) {
      x -= wKm * Math.round(x / wKm);
      if (fr.sheet.edge !== "ring" && fr.sheet.wraps_y !== false) y -= hKm * Math.round(y / hKm);
    }
  } else {
    const rKm = Number(fr.radius_km);
    if (!(rKm > 0)) return null;
    const RAD = Math.PI / 180;
    const phi = Number(lat) * RAD, phi0 = lat0 * RAD, dl = (Number(lon) - lon0) * RAD;
    const sinPhi = Math.sin(phi), cosPhi = Math.cos(phi);
    const sin0 = Math.sin(phi0), cos0 = Math.cos(phi0);
    const denom = 1 + sin0 * sinPhi + cos0 * cosPhi * Math.cos(dl);
    if (!(denom > 1e-12)) return null;
    const k = Math.sqrt(2 / denom);
    x = rKm * k * cosPhi * Math.sin(dl);
    y = rKm * k * (cos0 * sinPhi - sin0 * cosPhi * Math.cos(dl));
  }
  return { fx: (x - xMin) / (width * cellKm), fy: (yMax - y) / (height * cellKm) };
}

export function pixelToLatLon(sim, px, py) {
  if (!sim) return { lat: 0, lon: 0 };
  const W = Math.max(1, Number(sim.W) || 256), H = Math.max(1, Number(sim.H) || 256);
  const p = sim.projection;
  if (p?.mode === "frame" && p.frame) {
    const u = (Number(px) || 0) / (W - 1);
    const v = (Number(py) || 0) / (H - 1);
    const fx = Number(p.u0) + u * (Number(p.u1) - Number(p.u0));
    const fy = Number(p.v0) + v * (Number(p.v1) - Number(p.v0));
    const ll = projectionFrameToLatLon(p.frame, fx, fy);
    if (ll) return { lat: +ll.lat.toFixed(5), lon: +ll.lon.toFixed(5) };
  }
  if (!sim.bounds) return { lat: 0, lon: 0 };
  const u = (Number(px) || 0) / (W - 1);
  const v = (Number(py) || 0) / (H - 1);
  return {
    lat: +(sim.bounds.lat_n - v * (sim.bounds.lat_n - sim.bounds.lat_s)).toFixed(5),
    lon: +(sim.bounds.lon_w + u * (sim.bounds.lon_e - sim.bounds.lon_w)).toFixed(5),
  };
}

export function latLonToPixel(sim, lat, lon) {
  if (!sim) return { x: 0, y: 0, inBounds: false };
  const W = Math.max(1, Number(sim.W) || 256), H = Math.max(1, Number(sim.H) || 256);
  const p = sim.projection;
  if (p?.mode === "frame" && p.frame) {
    const frac = latLonToProjectionFrameFraction(p.frame, lat, lon);
    const spanU = Number(p.u1) - Number(p.u0);
    const spanV = Number(p.v1) - Number(p.v0);
    if (frac && spanU && spanV) {
      const u = (frac.fx - Number(p.u0)) / spanU;
      const v = (frac.fy - Number(p.v0)) / spanV;
      const x = u * (W - 1), y = v * (H - 1);
      const inBounds = u >= 0 && u <= 1 && v >= 0 && v <= 1 && (sim.inSimBounds ? sim.inSimBounds(x, y) : true);
      return { x, y, inBounds };
    }
  }
  if (!sim.bounds) return { x: 0, y: 0, inBounds: false };
  const spanLon = (sim.bounds.lon_e - sim.bounds.lon_w) || 1;
  const spanLat = (sim.bounds.lat_n - sim.bounds.lat_s) || 1;
  const u = (Number(lon) - sim.bounds.lon_w) / spanLon;
  const v = (sim.bounds.lat_n - Number(lat)) / spanLat;
  const x = u * (W - 1), y = v * (H - 1);
  const inBounds = u >= 0 && u <= 1 && v >= 0 && v <= 1 && (sim.inSimBounds ? sim.inSimBounds(x, y) : true);
  return { x, y, inBounds };
}

const DIRS_8 = [
  [1, 0, 1.0],
  [0, 1, 1.0],
  [1, 1, Math.SQRT2],
  [-1, 1, Math.SQRT2],
];

export class EmpireSlimeSim {
  constructor(regionPayload) {
    this.meta = regionPayload.world;
    this.W = regionPayload.width;
    this.H = regionPayload.height;
    this.spanKm = regionPayload.span_km;
    this.cellKm = regionPayload.cell_km;
    this.center = regionPayload.center;
    this.bounds = regionPayload.bounds;
    this.wrapX = Boolean(regionPayload.wrap_x);
    this.wrapY = Boolean(regionPayload.wrap_y);
    this.projection = regionPayload.projection || null;

    // Decoded 256x256 regional layers
    this.elevation = decodeB64(regionPayload.elevation_i16_b64, Int16Array);
    this.slope = decodeB64(regionPayload.slope_u8_b64, Uint8Array);       // / 1000.0 = m/m
    this.water = decodeB64(regionPayload.water_u8_b64, Uint8Array);       // 0 land, 1 riv, 2 maj_riv, 3 lake, 4 sea
    this.baseWater = new Uint8Array(this.water);
    this.discharge = decodeB64(regionPayload.discharge_u8_b64, Uint8Array);
    this.food = decodeB64(regionPayload.food_u8_b64, Uint8Array);
    this.fish = regionPayload.fish_u8_b64 ? decodeB64(regionPayload.fish_u8_b64, Uint8Array) : new Uint8Array(this.W * this.H);
    this.timber = decodeB64(regionPayload.timber_u8_b64, Uint8Array);
    this.metal = decodeB64(regionPayload.metal_u8_b64, Uint8Array);
    this.energy = decodeB64(regionPayload.energy_u8_b64, Uint8Array);
    this.wilderness = regionPayload.wilderness_u8_b64
      ? decodeB64(regionPayload.wilderness_u8_b64, Uint8Array)
      : new Uint8Array(this.W * this.H);
    this.aridity = regionPayload.aridity_u8_b64
      ? decodeB64(regionPayload.aridity_u8_b64, Uint8Array)
      : new Uint8Array(this.W * this.H).fill(64);
    this.windU = decodeB64(regionPayload.wind_u_i8_b64, Int8Array);
    this.windV = decodeB64(regionPayload.wind_v_i8_b64, Int8Array);

    // Cloneable resource nodes
    this.baseNodes = (regionPayload.nodes || []).map((n) => ({ ...n }));
    this.nodes = [];
    this.plannedSites = []; // User-stamped planned cities (#7) & shrines (#8)
    this.infraMods = new Float32Array(this.W * this.H); // 0..1 friction discount from user bridges/cuts
    this.terrainPenalty = new Float32Array(this.W * this.H); // multiplicative difficult-terrain friction (>= 1.0)
    this.terrainPenalty.fill(1.0);

    // Precompute diffuse resource scent field for Layer 1 scouts
    this.scent = new Float32Array(this.W * this.H);

    // Layer 2 high-density aspect-preserving conductance graph
    // Wide cylindrical ringworlds (e.g. 2400x400) get ~384x64 square cells.
    const aspect = this.W / Math.max(1, this.H);
    if (aspect > 2.2) {
      const targetNodes = this.W * this.H >= 750000 ? 24576 : 16384;
      this.GX = Math.max(48, Math.min(480, Math.round(Math.sqrt(targetNodes * aspect))));
      this.GY = Math.max(48, Math.min(320, Math.round(this.GX / aspect)));
    } else {
      const maxG = this.W >= 900 ? 192 : (this.W >= 700 ? 160 : 128);
      this.GX = maxG;
      this.GY = Math.max(48, Math.min(maxG, Math.round(maxG * this.H / Math.max(1, this.W))));
    }
    this.cellStepX = this.W / this.GX;
    this.cellStepY = this.H / this.GY;
    this._buildGraph();

    this.empires = [];
    this.settlements = [];
    this.ruins = [];
    this.townMemory = new Map(); // gi -> { pop, peakPop, archetype, foundedYear, history }
    this.pressureConfig = {
      intensity: "historical", // "off" | "mild" | "historical" | "harsh" | "custom"
      disease: 1.0,
      famine: 1.0,
      civilWar: 1.0,
      banditWar: 1.0,
      rivalWar: 1.0,
      wilderness: 1.0,
      disasters: 1.0,
      ethnogenesis: 1.0,
    };
    this.pressures = { plagues: [], droughts: [], wars: [], disasters: [] };
    this.armies = [];
    this._armySeq = 0;
    this.migrations = [];
    this._migSeq = 0;
    this.migrationCooldown = new Map();
    this.defectionCooldown = new Map(); // gi -> untilYear
    this._warSeq = 0;
    this.nameRegistry = new Map();
    this._empUid = 0;
    this._rulUid = 0;
    this._orgUid = 0;
    this._poiUid = 0;
    this._chronSeq = 0;
    this._lastHistoryYear = -10;
    this.pacifiedUntil = new Map();
    this.organizations = [];
    this.pois = [];
    this.historySeries = [];
    this.plagueImmunity = new Map(); // gi -> untilYear
    this.suppressedHubs = new Map(); // "empId:gi" -> count
    this.civilRebellion = new Map(); // "empId:gi" -> tension 0..1
    this.townCasualties = new Map(); // gi -> recent war dead
    this.relations = new Map(); // "minId:maxId" -> { score, stance, truceUntil, warActive }
    this.chronicle = []; // rolling event log { year, kind, title, x, y }
    this._pendingEvents = [];
    this._historyDirty = true;
    this._namesDirty = true;
    this.areaResourcesDirty = false;
    this.dismissedSecessions = new Set();
    this.secessionTimers = new Map(); // "empId:gi" -> { startedYear, expiresYear, durationYears }
    this.secessionEmpCooldown = new Map(); // empId -> untilYear
    this.provincialCapitals = new Map(); // gi -> { empId, grantedYear, x, y }
    this.topSecessionCandidate = null;
    this.tickCount = 0;
    this.year = 0;
    this.techMode = "auto"; // "auto" or 0..3
    this.boundShape = "square"; // "square" | "circle"
    this.reset();
  }

  inSimBounds(px, py) {
    if (!this.wrapX && (px < 1 || px >= this.W - 1)) return false;
    if (!this.wrapY && (py < 1 || py >= this.H - 1)) return false;
    const wx = this.wrapX ? (((px % this.W) + this.W) % this.W) : px;
    const wy = this.wrapY ? (((py % this.H) + this.H) % this.H) : py;
    const idx = (wy | 0) * this.W + (wx | 0);
    if (this.water[idx] === 5) return false; // void past ringworld rim wall
    if (this.boundShape === "circle") {
      const cx = this.W * 0.5;
      const cy = this.H * 0.5;
      const r = Math.min(this.W, this.H) * 0.5 - 1;
      const dx = wx - cx;
      const dy = wy - cy;
      if (dx * dx + dy * dy > r * r) return false;
    }
    return true;
  }

  setBoundShape(shape) {
    this.boundShape = shape === "circle" ? "circle" : "square";
    this.classifySettlements();
  }

  reset() {
    this.nodes = this.baseNodes.map((n) => ({
      ...n,
      reserve: n.max_reserve,
      owner: -1,
      recentFlux: 0,
      prevFlux: 0,
    }));
    this.plannedSites = [];
    this.infraMods.fill(0);
    this.terrainPenalty.fill(1.0);
    if (this.edgePenalty) this.edgePenalty.fill(1.0);
    this.empires = [];
    this.settlements = [];
    this.ruins = [];
    this.townMemory = new Map();
    this.pressures = { plagues: [], droughts: [], wars: [], disasters: [] };
    this.armies = [];
    this._armySeq = 0;
    this.migrations = [];
    this._migSeq = 0;
    this.migrationCooldown = new Map();
    this.defectionCooldown = new Map();
    this._warSeq = 0;
    this.nameRegistry = new Map();
    this._empUid = 0;
    this._rulUid = 0;
    this._orgUid = 0;
    this._poiUid = 0;
    this._chronSeq = 0;
    this._lastHistoryYear = -10;
    this.pacifiedUntil = new Map();
    this.organizations = [];
    this.pois = [];
    this.historySeries = [];
    this.plagueImmunity = new Map();
    this.suppressedHubs = new Map();
    this.civilRebellion = new Map();
    this.townCasualties = new Map();
    this.relations = new Map();
    this.chronicle = [];
    this._pendingEvents = [];
    this._historyDirty = true;
    this._namesDirty = true;
    this.areaResourcesDirty = true;
    this.dismissedSecessions = new Set();
    this.secessionTimers = new Map();
    this.secessionEmpCooldown = new Map();
    this.provincialCapitals = new Map();
    this.topSecessionCandidate = null;
    this.tickCount = 0;
    this.year = 0;
    this._rebuildScent();
    this._recomputeGraphBaseCosts();
  }

  _rebuildScent() {
    this.scent.fill(0);
    const W = this.W;
    const H = this.H;
    for (const n of this.nodes) {
      const r = 18;
      const x0 = Math.max(0, n.x - r);
      const x1 = Math.min(W - 1, n.x + r);
      const y0 = Math.max(0, n.y - r);
      const y1 = Math.min(H - 1, n.y + r);
      for (let y = y0; y <= y1; y++) {
        for (let x = x0; x <= x1; x++) {
          const d = Math.hypot(x - n.x, y - n.y);
          if (d < r) {
            const val = (1 - d / r) * (0.5 + 0.5 * n.richness);
            const idx = y * W + x;
            if (val > this.scent[idx]) this.scent[idx] = val;
          }
        }
      }
    }
  }

  _buildGraph() {
    const GX = this.GX;
    const GY = this.GY;
    const numNodes = GX * GY;
    const gPosX = new Float32Array(numNodes);
    const gPosY = new Float32Array(numNodes);

    // Deterministic organic jitter (±36% of cell size) to break rectilinear grid uniformity
    for (let gy = 0; gy < GY; gy++) {
      for (let gx = 0; gx < GX; gx++) {
        const u = gy * GX + gx;
        const onEdge = gx === 0 || gx === GX - 1 || gy === 0 || gy === GY - 1;
        let ox = 0;
        let oy = 0;
        if (!onEdge) {
          const h1 = Math.sin(gx * 127.1 + gy * 311.7) * 43758.5453;
          const h2 = Math.sin(gx * 269.5 + gy * 183.3) * 43758.5453;
          ox = ((h1 - Math.floor(h1)) - 0.5) * 0.72;
          oy = ((h2 - Math.floor(h2)) - 0.5) * 0.72;
        }
        gPosX[u] = Math.max(0.5, Math.min(this.W - 0.5, (gx + 0.5 + ox) * this.cellStepX));
        gPosY[u] = Math.max(0.5, Math.min(this.H - 0.5, (gy + 0.5 + oy) * this.cellStepY));
      }
    }
    this.gPosX = gPosX;
    this.gPosY = gPosY;

    const edgesU = [];
    const edgesV = [];
    const edgesLen = [];
    const adj = Array.from({ length: numNodes }, () => []);

    for (let gy = 0; gy < GY; gy++) {
      for (let gx = 0; gx < GX; gx++) {
        const u = gy * GX + gx;
        for (const [dx, dy] of DIRS_8) {
          let nx = gx + dx;
          let ny = gy + dy;
          if (this.wrapX) nx = ((nx % GX) + GX) % GX;
          else if (nx < 0 || nx >= GX) continue;
          if (this.wrapY) ny = ((ny % GY) + GY) % GY;
          else if (ny < 0 || ny >= GY) continue;
          const v = ny * GX + nx;
          let segDx = gPosX[v] - gPosX[u];
          let segDy = gPosY[v] - gPosY[u];
          if (this.wrapX && Math.abs(segDx) > this.W * 0.5) {
            segDx -= Math.sign(segDx) * this.W;
          }
          if (this.wrapY && Math.abs(segDy) > this.H * 0.5) {
            segDy -= Math.sign(segDy) * this.H;
          }
          const eid = edgesU.length;
          edgesU.push(u);
          edgesV.push(v);
          edgesLen.push(Math.hypot(segDx, segDy) * this.cellKm);
          adj[u].push({ to: v, eid });
          adj[v].push({ to: u, eid });
        }
      }
    }
    this.numGraphNodes = numNodes;
    this.numEdges = edgesU.length;
    this.edgeU = new Int32Array(edgesU);
    this.edgeV = new Int32Array(edgesV);
    this.edgeLenKm = new Float32Array(edgesLen);
    this.adj = adj;

    // Per-graph-node terrain summaries
    this.gWater = new Uint8Array(numNodes);
    this.gSlope = new Float32Array(numNodes);
    this.gFood = new Float32Array(numNodes);
    this.gFoodMax = new Float32Array(numNodes);
    this.gFish = new Float32Array(numNodes);
    this.gFishMax = new Float32Array(numNodes);
    this.gTimber = new Float32Array(numNodes);
    this.gTimberMax = new Float32Array(numNodes);
    this.gElev = new Float32Array(numNodes);
    this.gWilderness = new Float32Array(numNodes);
    this.gWildernessMax = new Float32Array(numNodes);
    this.gAridity = new Float32Array(numNodes);
    this.gWindU = new Float32Array(numNodes);
    this.gWindV = new Float32Array(numNodes);

    this.edgeSlope = new Float32Array(this.numEdges);
    this.edgeModeBase = new Uint8Array(this.numEdges); // 0=land, 1=river, 2=sea, 3=river_crossing
    this.edgePenalty = new Float32Array(this.numEdges);
    this.edgePenalty.fill(1.0);
    this.edgeJitter = new Float32Array(this.numEdges);
    this.edgeMidX = new Float32Array(this.numEdges);
    this.edgeMidY = new Float32Array(this.numEdges);
    this._condSources = [
      new Float32Array(numNodes),
      new Float32Array(numNodes),
      new Float32Array(numNodes),
      new Float32Array(numNodes),
    ];
    this._condGEff = new Float32Array(this.numEdges);
    this._condMu = new Float32Array(this.numEdges);
    this._condActiveDeg = new Uint8Array(numNodes);
    for (let e = 0; e < this.numEdges; e++) {
      // Deterministic organic symmetry-breaker so trunks prune to single curving veins
      const s = Math.sin((e + 1) * 12.9898) * 43758.5453;
      this.edgeJitter[e] = 0.88 + (s - Math.floor(s)) * 0.24;
      const u = this.edgeU[e];
      const v = this.edgeV[e];
      this.edgeMidX[e] = 0.5 * (gPosX[u] + gPosX[v]);
      this.edgeMidY[e] = 0.5 * (gPosY[u] + gPosY[v]);
    }
    this._recomputeGraphBaseCosts();
  }

  _recomputeGraphBaseCosts() {
    const GX = this.GX;
    const GY = this.GY;
    const W = this.W;
    for (let gy = 0; gy < GY; gy++) {
      for (let gx = 0; gx < GX; gx++) {
        const gi = gy * GX + gx;
        const px = Math.min(W - 1, Math.floor(this.gPosX[gi]));
        const py = Math.min(this.H - 1, Math.floor(this.gPosY[gi]));
        const idx = py * W + px;
        // Sample 3x3 neighborhood for river/water presence so thin rivers aren't missed
        let maxW = this.water[idx];
        let sumSlope = 0;
        let sumFood = 0;
        let sumFish = 0;
        let sumTimber = 0;
        let sumWild = 0;
        let sumArid = 0;
        let cnt = 0;
        for (let oy = -2; oy <= 2; oy += 2) {
          for (let ox = -2; ox <= 2; ox += 2) {
            const sx = Math.max(0, Math.min(W - 1, px + ox));
            const sy = Math.max(0, Math.min(this.H - 1, py + oy));
            const sidx = sy * W + sx;
            const wv = this.water[sidx];
            if (wv === 2 || (wv === 1 && maxW === 0)) maxW = wv;
            sumSlope += this.slope[sidx] / 1000.0;
            sumFood += this.food[sidx] / 255.0;
            sumFish += this.fish[sidx] / 255.0;
            sumTimber += this.timber[sidx] / 255.0;
            sumWild += this.wilderness[sidx] / 255.0;
            sumArid += (this.aridity[sidx] / 255.0) * 2.5;
            cnt++;
          }
        }
        if (this.water[idx] >= 3) maxW = this.water[idx];
        this.gWater[gi] = maxW;
        this.gSlope[gi] = sumSlope / cnt;
        this.gFood[gi] = sumFood / cnt;
        this.gFoodMax[gi] = this.gFood[gi];
        this.gFish[gi] = sumFish / cnt;
        this.gFishMax[gi] = this.gFish[gi];
        this.gTimber[gi] = sumTimber / cnt;
        this.gTimberMax[gi] = this.gTimber[gi];
        this.gWilderness[gi] = sumWild / cnt;
        this.gWildernessMax[gi] = this.gWilderness[gi];
        this.gAridity[gi] = sumArid / cnt;
        this.gElev[gi] = this.elevation[idx];
        this.gWindU[gi] = this.windU[idx] / 120.0;
        this.gWindV[gi] = this.windV[idx] / 120.0;
      }
    }

    for (let e = 0; e < this.numEdges; e++) {
      const u = this.edgeU[e];
      const v = this.edgeV[e];
      const wu = this.gWater[u];
      const wv = this.gWater[v];
      const avgSlope = 0.5 * (this.gSlope[u] + this.gSlope[v]);
      const elevSlope = Math.abs(this.gElev[u] - this.gElev[v]) / Math.max(100, this.edgeLenKm[e] * 1000);
      this.edgeSlope[e] = Math.max(avgSlope, elevSlope);

      if ((wu === 4 || wu === 3) && (wv === 4 || wv === 3)) {
        this.edgeModeBase[e] = 2; // sea/lake lane
      } else if ((wu === 2 || wu === 1) && (wv === 2 || wv === 1)) {
        this.edgeModeBase[e] = 1; // river corridor
      } else if (wu === 4 || wv === 4) {
        this.edgeModeBase[e] = 2; // coastal embarkation
      } else if (wu === 2 || wv === 2) {
        this.edgeModeBase[e] = 3; // river crossing
      } else {
        this.edgeModeBase[e] = 0; // land
      }
    }
  }

  toGraphIdx(px, py) {
    if (!Number.isFinite(px) || !Number.isFinite(py)) return 0;
    const gx = Math.max(0, Math.min(this.GX - 1, Math.floor(px / this.cellStepX)));
    const gy = Math.max(0, Math.min(this.GY - 1, Math.floor(py / this.cellStepY)));
    return gy * this.GX + gx;
  }

  toPixelCoords(gi) {
    if (this.gPosX && gi >= 0 && gi < this.numGraphNodes) {
      return { x: this.gPosX[gi], y: this.gPosY[gi] };
    }
    const gx = gi % this.GX;
    const gy = Math.floor(gi / this.GX);
    return {
      x: (gx + 0.5) * this.cellStepX,
      y: (gy + 0.5) * this.cellStepY,
    };
  }

  pixelToLatLon(px, py) {
    return pixelToLatLon(this, px, py);
  }

  latLonToPixel(lat, lon) {
    return latLonToPixel(this, lat, lon);
  }

  addEmpire(px, py) {
    if (this.empires.length >= MAX_EMPIRES) return null;
    const x = Math.max(4, Math.min(this.W - 5, Math.round(px)));
    const y = Math.max(4, Math.min(this.H - 5, Math.round(py)));
    if (!this.inSimBounds(x, y)) return null;
    if (this.water[y * this.W + x] >= 3) return null; // must be land

    const id = this.empires.length;
    const palette = EMPIRE_PALETTES[id] || EMPIRE_PALETTES[0];
    const numAgents = 4200;
    const ax = new Float32Array(numAgents);
    const ay = new Float32Array(numAgents);
    const aHeading = new Float32Array(numAgents);
    const aStamina = new Float32Array(numAgents);

    const entityId = `emp-${++this._empUid}`;
    const regName = this.registerEntityName(entityId, "empire", uiText(palette.name));
    const emp = {
      id,
      entityId,
      name: regName,
      color: palette.hex,
      rgb: palette.rgb,
      temperament: "Neutral",
      governance: "chiefdom",
      ethos: ["Agrarian"],
      govChangedYear: this.year,
      civilWarCount: 0,
      reignHistory: [],
      ruler: null,
      capital: { x, y, gi: this.toGraphIdx(x, y) },
      techTier: 0,
      pheromone: new Float32Array(this.W * this.H),
      pheromoneTmp: new Float32Array(this.W * this.H),
      numAgents,
      ax,
      ay,
      aHeading,
      aStamina,
      discovered: new Set(),
      // Layer 2 conductance & 4-channel potentials
      D: new Float32Array(this.numEdges),
      Q: new Float32Array(this.numEdges),
      edgeModeActive: new Uint8Array(this.numEdges), // 0 road, 1 river, 2 sea, 3 rail
      nodeRoadBonus: new Float32Array(this.numGraphNodes), // 0..0.75 travel friction discount from built roads/rail
      potentials: [
        new Float32Array(this.numGraphNodes),
        new Float32Array(this.numGraphNodes),
        new Float32Array(this.numGraphNodes),
        new Float32Array(this.numGraphNodes),
      ],
      nodeChFlux: [
        new Float32Array(this.numGraphNodes),
        new Float32Array(this.numGraphNodes),
        new Float32Array(this.numGraphNodes),
        new Float32Array(this.numGraphNodes),
      ],
      stats: {
        food: 0,
        fish: 0,
        timber: 0,
        salt: 0,
        metal: 0,
        coal: 0,
        oil: 0,
        precious: 0,
        upkeep: 0,
        surplus: 0,
        capitalQoL: 1.0,
        deficitAge: { food: 0, materials: 0, fuel: 0 },
        demand: { food: 0.5, materials: 0.4, fuel: 0.2 },
        ratios: { food: 1.0, materials: 1.0, fuel: 1.0, bottleneck: 1.0 },
        reachKm: 140,
        maxStamina: 140, // stamina is now measured directly in effective km
        discoveredCount: 0,
      },
    };

    emp.D.fill(0.06);
    // Respawn scouts around capital
    for (let i = 0; i < numAgents; i++) {
      this._respawnAgent(emp, i);
    }
    // Auto-discover nearby nodes within ~65 km of capital
    const initDiscPx = Math.max(12, Math.min(48, 65 / Math.max(0.5, this.cellKm)));
    for (const n of this.nodes) {
      if (Math.hypot(n.x - x, n.y - y) <= initDiscPx) {
        emp.discovered.add(n.id);
        if (n.owner === -1) n.owner = id;
      }
    }
    emp.ruler = this._createRuler(emp, "chiefdom", true);
    this.empires.push(emp);
    this.classifySettlements();
    return emp;
  }

  moveCapital(empId, px, py) {
    const emp = this.empires.find((e) => e.id === empId);
    if (!emp) return false;
    const x = Math.max(4, Math.min(this.W - 5, Math.round(px)));
    const y = Math.max(4, Math.min(this.H - 5, Math.round(py)));
    if (!this.inSimBounds(x, y)) return false;
    if (this.water[y * this.W + x] >= 3) return false; // must be land

    const oldGi = emp.capital.gi;
    const newGi = this.toGraphIdx(x, y);
    emp.capital = { x, y, gi: newGi };
    this.provincialCapitals.delete(newGi);

    if (oldGi !== newGi) {
      if (this.townMemory.has(oldGi) && !this.townMemory.has(newGi)) {
        const oldMem = this.townMemory.get(oldGi);
        this.townMemory.delete(oldGi);
        this.townMemory.set(newGi, { ...oldMem, gi: newGi });
      }
      const oldSetKey = `set-${oldGi}`;
      const newSetKey = `set-${newGi}`;
      if (this.nameRegistry.has(oldSetKey) && !this.nameRegistry.has(newSetKey)) {
        this.nameRegistry.set(newSetKey, { ...this.nameRegistry.get(oldSetKey) });
      }
    }

    emp.pheromone[y * this.W + x] = Math.max(emp.pheromone[y * this.W + x], 0.85);
    for (let ch = 0; ch < 4; ch++) {
      if (emp.potentials[ch]) emp.potentials[ch][newGi] = 0.0;
    }
    for (let i = 0; i < emp.numAgents; i++) {
      this._respawnAgent(emp, i);
    }

    const initDiscPx = Math.max(12, Math.min(48, 65 / Math.max(0.5, this.cellKm)));
    for (const n of this.nodes) {
      if (Math.hypot(n.x - x, n.y - y) <= initDiscPx) {
        emp.discovered.add(n.id);
        if (n.owner === -1) n.owner = emp.id;
      }
    }

    const townRef = `set-${newGi}`;
    this.registerEntityName(townRef, "settlement", this._genTownName(newGi));
    this.logEvent("governance", uiText("{emp} relocates the capital to {town}"), x, y, {
      refs: { emp: emp.entityId, town: townRef },
      empireIds: [emp.id],
    });
    this.classifySettlements();
    return true;
  }

  removeEmpire(empId) {
    const idx = this.empires.findIndex((e) => e.id === empId);
    if (idx < 0) return false;
    this.empires.splice(idx, 1);
    // Re-index remaining empires and update node owners cleanly while keeping custom names
    for (const n of this.nodes) {
      if (n.owner === empId) n.owner = -1;
      else if (n.owner > empId) n.owner -= 1;
    }
    this.empires.forEach((e, i) => {
      e.id = i;
      const pal = EMPIRE_PALETTES[i] || EMPIRE_PALETTES[0];
      e.name = this.getEntityName(e.entityId, pal.name);
      e.color = pal.hex;
      e.rgb = pal.rgb;
    });
    const nextRels = new Map();
    for (const [k, v] of this.relations.entries()) {
      const [sa, sb] = k.split(":").map(Number);
      if (sa === empId || sb === empId) continue;
      const na = sa > empId ? sa - 1 : sa;
      const nb = sb > empId ? sb - 1 : sb;
      nextRels.set(this._relKey(na, nb), { ...v });
    }
    this.relations = nextRels;
    this.pressures.wars = this.pressures.wars.filter((w) => {
      if (w.kind === "rival" && (w.empA === empId || w.empB === empId)) return false;
      if (w.kind === "civil" && w.empId === empId) return false;
      if (w.empA > empId) w.empA -= 1;
      if (w.empB > empId) w.empB -= 1;
      if (w.empId > empId) w.empId -= 1;
      return true;
    });
    const liveWarIds = new Set(this.pressures.wars.map((w) => w.id));
    this.armies = this.armies
      .filter((a) => a.empId !== empId && (!a.warId || liveWarIds.has(a.warId)))
      .map((a) => (a.empId > empId ? { ...a, empId: a.empId - 1 } : a));
    this.organizations = this.organizations
      .filter((o) => o.empId !== empId)
      .map((o) => (o.empId > empId ? { ...o, empId: o.empId - 1 } : o));
    this.pois = this.pois
      .filter((p) => p.empId !== empId)
      .map((p) => (p.empId > empId ? { ...p, empId: p.empId - 1 } : p));
    for (const mem of this.townMemory.values()) {
      if (mem.ownerId === empId) mem.ownerId = undefined;
      else if (mem.ownerId > empId) mem.ownerId -= 1;
    }
    const remapKeyMap = (mp) => {
      const out = new Map();
      for (const [k, v] of mp.entries()) {
        const parts = k.split(":");
        const eId = Number(parts[0]);
        if (eId === empId) continue;
        out.set(`${eId > empId ? eId - 1 : eId}:${parts[1]}`, v);
      }
      return out;
    };
    this.civilRebellion = remapKeyMap(this.civilRebellion);
    this.suppressedHubs = remapKeyMap(this.suppressedHubs);
    this.secessionTimers = remapKeyMap(this.secessionTimers);

    const nextDismissed = new Set();
    for (const k of this.dismissedSecessions) {
      const [eStr, giStr] = String(k).split(":");
      const eId = Number(eStr);
      if (eId === empId) continue;
      nextDismissed.add(`${eId > empId ? eId - 1 : eId}:${giStr}`);
    }
    this.dismissedSecessions = nextDismissed;

    const nextEmpCooldown = new Map();
    for (const [eId, untilYr] of this.secessionEmpCooldown.entries()) {
      if (eId === empId) continue;
      nextEmpCooldown.set(eId > empId ? eId - 1 : eId, untilYr);
    }
    this.secessionEmpCooldown = nextEmpCooldown;

    for (const [pgi, pc] of this.provincialCapitals.entries()) {
      if (pc.empId === empId) {
        this.provincialCapitals.delete(pgi);
      } else if (pc.empId > empId) {
        pc.empId -= 1;
      }
    }

    for (const m of this.migrations) {
      if (m.originEmpId === empId) m.originEmpId = -1;
      else if (m.originEmpId > empId) m.originEmpId -= 1;
    }

    this.classifySettlements();
    return true;
  }

  captureSnapshot(rivers) {
    return {
      nodes: this.nodes.map((n) => ({ ...n })),
      plannedSites: this.plannedSites.map((s) => ({ ...s })),
      empires: this.empires.map((e) => ({
        entityId: e.entityId,
        x: e.capital.x,
        y: e.capital.y,
        techTier: e.techTier,
        temperament: e.temperament,
        governance: e.governance,
        ethos: (e.ethos || []).slice(),
        govChangedYear: e.govChangedYear,
        civilWarCount: e.civilWarCount || 0,
        ruler: e.ruler ? { ...e.ruler, traits: (e.ruler.traits || []).slice() } : null,
        reignHistory: (e.reignHistory || []).map((rh) => ({ ...rh, traits: (rh.traits || []).slice() })),
        discovered: Array.from(e.discovered),
      })),
      rivers: (rivers || []).map((rv) => ({
        pts: rv.pts.map((p) => [p[0], p[1]]),
        q: rv.q,
        o: rv.o,
      })),
      infraMods: new Float32Array(this.infraMods),
      terrainPenalty: new Float32Array(this.terrainPenalty),
      ruins: this.ruins.map((r) => ({ ...r, popHistory: (r.popHistory || []).map((pt) => ({ ...pt })) })),
      pressures: {
        plagues: this.pressures.plagues.map((p) => ({ ...p })),
        droughts: this.pressures.droughts.map((d) => ({ ...d })),
        wars: this.pressures.wars.map((w) => ({ ...w })),
        disasters: this.pressures.disasters.map((d) => ({ ...d })),
      },
      relations: Array.from(this.relations.entries()).map(([k, v]) => [k, { ...v }]),
      armies: this.armies.map((a) => ({ ...a, path: Array.isArray(a.path) ? a.path.slice() : [] })),
      migrations: this.migrations.map((m) => ({ ...m, path: Array.isArray(m.path) ? m.path.slice() : [] })),
      _armySeq: this._armySeq,
      _migSeq: this._migSeq,
      migrationCooldown: Array.from(this.migrationCooldown.entries()),
      defectionCooldown: Array.from(this.defectionCooldown.entries()),
      _warSeq: this._warSeq,
      _empUid: this._empUid,
      _rulUid: this._rulUid,
      _orgUid: this._orgUid,
      _poiUid: this._poiUid,
      _chronSeq: this._chronSeq,
      _lastHistoryYear: this._lastHistoryYear,
      nameRegistry: Array.from(this.nameRegistry.entries()).map(([k, v]) => [k, { ...v }]),
      pacifiedUntil: Array.from(this.pacifiedUntil.entries()),
      organizations: this.organizations.map((o) => ({ ...o, memberTownGis: (o.memberTownGis || []).slice() })),
      pois: this.pois.map((p) => ({ ...p })),
      historySeries: this.historySeries.map((pt) => ({ ...pt, empires: (pt.empires || []).map((e) => ({ ...e })) })),
      suppressedHubs: Array.from(this.suppressedHubs.entries()),
      secessionTimers: Array.from(this.secessionTimers.entries()).map(([k, v]) => [k, { ...v }]),
      secessionEmpCooldown: Array.from(this.secessionEmpCooldown.entries()),
      provincialCapitals: Array.from(this.provincialCapitals.entries()).map(([k, v]) => [k, { ...v }]),
      civilRebellion: Array.from(this.civilRebellion.entries()),
      townCasualties: Array.from(this.townCasualties.entries()),
      chronicle: this.chronicle.map((c) => ({ ...c, refs: c.refs ? { ...c.refs } : null, empireIds: (c.empireIds || []).slice() })),
      year: this.year,
    };
  }

  restoreSnapshot(snap) {
    if (!snap) return [];
    this.nodes = snap.nodes.map((n) => ({ ...n }));
    this.plannedSites = snap.plannedSites.map((s) => ({ ...s }));
    this.ruins = (snap.ruins || []).map((r) => ({ ...r, popHistory: (r.popHistory || []).map((pt) => ({ ...pt })) }));
    this.pressures = snap.pressures
      ? {
          plagues: (snap.pressures.plagues || []).map((p) => ({ ...p })),
          droughts: (snap.pressures.droughts || []).map((d) => ({ ...d })),
          wars: (snap.pressures.wars || []).map((w) => ({ ...w })),
          disasters: (snap.pressures.disasters || []).map((d) => ({ ...d })),
        }
      : { plagues: [], droughts: [], wars: [], disasters: [] };
    this.relations = new Map((snap.relations || []).map(([k, v]) => [k, { ...v }]));
    this.armies = (snap.armies || []).map((a) => ({ ...a, path: Array.isArray(a.path) ? a.path.slice() : [] }));
    this.migrations = (snap.migrations || []).map((m) => ({ ...m, path: Array.isArray(m.path) ? m.path.slice() : [] }));
    this._armySeq = snap._armySeq || this.armies.length;
    this._migSeq = snap._migSeq || this.migrations.length;
    this.migrationCooldown = new Map(snap.migrationCooldown || []);
    this.defectionCooldown = new Map(snap.defectionCooldown || []);
    this._warSeq = snap._warSeq || this.pressures.wars.length;
    this._empUid = snap._empUid || 0;
    this._rulUid = snap._rulUid || 0;
    this._orgUid = snap._orgUid || 0;
    this._poiUid = snap._poiUid || 0;
    this._chronSeq = snap._chronSeq || 0;
    this._lastHistoryYear = snap._lastHistoryYear ?? -10;
    this.nameRegistry = new Map((snap.nameRegistry || []).map(([k, v]) => [k, { ...v }]));
    this.pacifiedUntil = new Map(snap.pacifiedUntil || []);
    this.organizations = (snap.organizations || []).map((o) => ({ ...o, memberTownGis: (o.memberTownGis || []).slice() }));
    this.pois = (snap.pois || []).map((p) => ({ ...p }));
    this.historySeries = (snap.historySeries || []).map((pt) => ({ ...pt, empires: (pt.empires || []).map((e) => ({ ...e })) }));
    this.suppressedHubs = new Map(snap.suppressedHubs || []);
    this.secessionTimers = new Map((snap.secessionTimers || []).map(([k, v]) => [k, { ...v }]));
    this.secessionEmpCooldown = new Map(snap.secessionEmpCooldown || []);
    this.provincialCapitals = new Map((snap.provincialCapitals || []).map(([k, v]) => [k, { ...v }]));
    this.civilRebellion = new Map(snap.civilRebellion || []);
    this.townCasualties = new Map(snap.townCasualties || []);
    this.chronicle = (snap.chronicle || []).map((c) => ({ ...c, refs: c.refs ? { ...c.refs } : null, empireIds: (c.empireIds || []).slice() }));
    this.infraMods.set(snap.infraMods);
    this.terrainPenalty.set(snap.terrainPenalty);
    this.year = snap.year || 0;
    this.empires = [];
    this.dismissedSecessions.clear();
    this._rebuildScent();
    this._recomputeGraphPenalties();

    const riversCopy = (snap.rivers || []).map((rv) => ({
      pts: rv.pts.map((p) => [p[0], p[1]]),
      q: rv.q,
      o: rv.o,
    }));
    if (riversCopy.length > 0) this.rasterizeVectorRivers(riversCopy);
    else this._recomputeGraphBaseCosts();

    for (const ec of snap.empires) {
      const emp = this.addEmpire(ec.x, ec.y);
      if (emp) {
        if (ec.entityId) {
          emp.entityId = ec.entityId;
          emp.name = this.getEntityName(emp.entityId, emp.name);
        }
        emp.techTier = ec.techTier;
        if (ec.temperament) emp.temperament = ec.temperament;
        if (ec.governance) emp.governance = ec.governance;
        if (Array.isArray(ec.ethos)) emp.ethos = ec.ethos.slice();
        if (ec.govChangedYear != null) emp.govChangedYear = ec.govChangedYear;
        if (ec.civilWarCount != null) emp.civilWarCount = ec.civilWarCount;
        if (ec.ruler) emp.ruler = { ...ec.ruler, traits: (ec.ruler.traits || []).slice() };
        if (Array.isArray(ec.reignHistory)) emp.reignHistory = ec.reignHistory.map((rh) => ({ ...rh, traits: (rh.traits || []).slice() }));
        emp.discovered = new Set(ec.discovered);
      }
    }
    this.classifySettlements();
    return riversCopy;
  }

  stampSite(px, py, kind) {
    const x = Math.max(4, Math.min(this.W - 5, Math.round(px)));
    const y = Math.max(4, Math.min(this.H - 5, Math.round(py)));
    if (this.water[y * this.W + x] >= 3) return null;
    const site = {
      id: `user-${this.plannedSites.length + 1}`,
      x,
      y,
      gi: this.toGraphIdx(x, y),
      archetype: kind === "shrine" ? "pilgrimage" : "planned_capital",
      label: kind === "shrine" ? uiText("Grand shrine") : uiText("Planned city"),
    };
    this.plannedSites.push(site);
    this.classifySettlements();
    return site;
  }

  addInfraCut(px, py) {
    const r = 9;
    const x0 = Math.max(0, Math.round(px) - r);
    const x1 = Math.min(this.W - 1, Math.round(px) + r);
    const y0 = Math.max(0, Math.round(py) - r);
    const y1 = Math.min(this.H - 1, Math.round(py) + r);
    for (let y = y0; y <= y1; y++) {
      for (let x = x0; x <= x1; x++) {
        const d = Math.hypot(x - px, y - py);
        if (d < r) {
          const idx = y * this.W + x;
          this.infraMods[idx] = Math.min(0.75, this.infraMods[idx] + (1 - d / r) * 0.65);
        }
      }
    }
  }

  addResourceNode(px, py, kind = "food") {
    const x = Math.max(3, Math.min(this.W - 4, Math.round(px)));
    const y = Math.max(3, Math.min(this.H - 4, Math.round(py)));
    const specs = {
      food: { label: uiText("Grain breadbasket"), renewable: true, reserve: 0 },
      fish: { label: uiText("Coastal fishery"), renewable: true, reserve: 0 },
      timber: { label: uiText("Timber basin"), renewable: true, reserve: 0 },
      salt: { label: uiText("Salt and evaporite basin"), renewable: false, reserve: 2200 },
      metal: { label: uiText("Iron and copper vein"), renewable: false, reserve: 1400 },
      coal: { label: uiText("Coal seam"), renewable: false, reserve: 1500 },
      oil: { label: uiText("Oil and gas field"), renewable: false, reserve: 1500 },
      precious: { label: uiText("Gold and gem deposit"), renewable: false, reserve: 750 },
    };
    const sp = specs[kind] || specs.food;
    const node = {
      id: `res-custom-${Date.now().toString(36)}-${Math.floor(Math.random() * 999)}`,
      x,
      y,
      kind,
      richness: 0.88,
      reserve: sp.reserve,
      max_reserve: sp.reserve,
      renewable: sp.renewable,
      label: sp.label,
      owner: -1,
      recentFlux: 0,
      prevFlux: 0,
    };
    this.nodes.push(node);
    this._rebuildScent();
    return node;
  }

  moveResourceNode(nodeId, px, py) {
    const node = this.nodes.find((n) => n.id === nodeId);
    if (!node) return null;
    node.x = Math.max(3, Math.min(this.W - 4, Math.round(px)));
    node.y = Math.max(3, Math.min(this.H - 4, Math.round(py)));
    this._rebuildScent();
    return node;
  }

  removeResourceNode(nodeId) {
    const idx = this.nodes.findIndex((n) => n.id === nodeId);
    if (idx < 0) return false;
    this.nodes.splice(idx, 1);
    for (const emp of this.empires) emp.discovered.delete(nodeId);
    this._rebuildScent();
    this.classifySettlements();
    return true;
  }

  rasterizeVectorRivers(rivers) {
    // Restore non-river base water (keeps lakes=3 and sea=4 intact, clears old rivers=1,2 to land=0)
    const len = this.W * this.H;
    for (let i = 0; i < len; i++) {
      const bw = this.baseWater[i];
      this.water[i] = (bw === 3 || bw === 4) ? bw : 0;
      if (this.water[i] === 0) this.discharge[i] = 0;
    }

    const W = this.W;
    const H = this.H;
    const paint = (x, y, major, dischVal) => {
      const ix = Math.round(x);
      const iy = Math.round(y);
      const r = major ? 2 : 1;
      for (let dy = -r; dy <= r; dy++) {
        const py = iy + dy;
        if (py < 0 || py >= H) continue;
        for (let dx = -r; dx <= r; dx++) {
          const px = ix + dx;
          if (px < 0 || px >= W) continue;
          if (dx * dx + dy * dy > r * r + 1) continue;
          const idx = py * W + px;
          if (this.water[idx] >= 3) continue; // don't overwrite sea/lake
          const nextCode = major ? 2 : 1;
          if (nextCode > this.water[idx]) this.water[idx] = nextCode;
          if (dischVal > this.discharge[idx]) this.discharge[idx] = dischVal;
        }
      }
    };

    for (const rv of rivers || []) {
      const pts = rv.pts;
      if (!pts || pts.length < 2) continue;
      const major = (rv.q || 0) >= 80 || (rv.o || 1) >= 4;
      const dischVal = Math.min(255, Math.round((Math.log1p(Math.max(0, rv.q || 40)) / 9.5) * 255));
      for (let k = 0; k < pts.length - 1; k++) {
        const x0 = pts[k][0];
        const y0 = pts[k][1];
        const x1 = pts[k + 1][0];
        const y1 = pts[k + 1][1];
        const dist = Math.hypot(x1 - x0, y1 - y0);
        const steps = Math.max(1, Math.ceil(dist * 1.5));
        for (let s = 0; s <= steps; s++) {
          const t = s / steps;
          paint(x0 + (x1 - x0) * t, y0 + (y1 - y0) * t, major, dischVal);
        }
      }
    }

    this._recomputeGraphBaseCosts();
    this.classifySettlements();
  }

  paintTerrainPenalty(px, py, radiusPx, mult) {
    const r = Math.max(3, Math.round(radiusPx));
    const x0 = Math.max(0, Math.round(px) - r);
    const x1 = Math.min(this.W - 1, Math.round(px) + r);
    const y0 = Math.max(0, Math.round(py) - r);
    const y1 = Math.min(this.H - 1, Math.round(py) + r);
    const erase = mult <= 1.01;

    for (let y = y0; y <= y1; y++) {
      for (let x = x0; x <= x1; x++) {
        const d = Math.hypot(x - px, y - py);
        if (d > r) continue;
        const idx = y * this.W + x;
        if (erase) {
          this.terrainPenalty[idx] = 1.0;
        } else {
          // Soft outer feathering while preserving full multiplier inside inner 65%
          const t = d <= r * 0.65 ? 1.0 : Math.max(0, 1.0 - (d - r * 0.65) / (r * 0.35));
          const target = 1.0 + (mult - 1.0) * t;
          if (target > this.terrainPenalty[idx]) this.terrainPenalty[idx] = target;
        }
      }
    }
    this._recomputeGraphPenalties();
  }

  _recomputeGraphPenalties() {
    for (let e = 0; e < this.numEdges; e++) {
      const pu = this.toPixelCoords(this.edgeU[e]);
      const pv = this.toPixelCoords(this.edgeV[e]);
      const mx = Math.max(0, Math.min(this.W - 1, Math.floor(0.5 * (pu.x + pv.x))));
      const my = Math.max(0, Math.min(this.H - 1, Math.floor(0.5 * (pu.y + pv.y))));
      const ux = Math.max(0, Math.min(this.W - 1, Math.floor(pu.x)));
      const uy = Math.max(0, Math.min(this.H - 1, Math.floor(pu.y)));
      const vx = Math.max(0, Math.min(this.W - 1, Math.floor(pv.x)));
      const vy = Math.max(0, Math.min(this.H - 1, Math.floor(pv.y)));
      this.edgePenalty[e] = Math.max(
        this.terrainPenalty[my * this.W + mx],
        0.5 * (this.terrainPenalty[uy * this.W + ux] + this.terrainPenalty[vy * this.W + vx]),
      );
    }
  }

  setTechMode(mode) {
    this.techMode = mode;
    if (mode !== "auto") {
      const cap = Math.max(0, Math.min(3, Number(mode) || 0));
      for (const emp of this.empires) {
        if (emp.techTier > cap) emp.techTier = cap;
      }
    }
  }

  _respawnAgent(emp, i) {
    // Spawn at capital (75%) or an owned node (25%) with remaining stamina reduced by distance from Capital
    // so scouts cannot infinitely daisy-chain across the entire continent.
    let sx = emp.capital.x;
    let sy = emp.capital.y;
    let usedKm = 0;
    if (emp.discovered.size > 0 && Math.random() < 0.25) {
      const list = Array.from(emp.discovered);
      const pickId = list[Math.floor(Math.random() * list.length)];
      const node = this.nodes.find((n) => n.id === pickId);
      if (node) {
        const dKm = Math.hypot(node.x - emp.capital.x, node.y - emp.capital.y) * this.cellKm;
        if (dKm < emp.stats.maxStamina * 0.85) {
          sx = node.x;
          sy = node.y;
          usedKm = dKm * 0.9;
        }
      }
    }
    const ang = Math.random() * Math.PI * 2;
    emp.ax[i] = sx + Math.cos(ang) * 1.5;
    emp.ay[i] = sy + Math.sin(ang) * 1.5;
    emp.aHeading[i] = ang;
    const rem = Math.max(18, emp.stats.maxStamina - usedKm);
    const age = emp.stats.deficitAge || { food: 0, materials: 0, fuel: 0 };
    const maxDefAge = Math.max(age.food, age.materials, age.fuel);
    // When a resource deficit persists, Capital commissions long-range prospecting expeditions (+45% range)
    const charterBoost = (maxDefAge >= 4 && Math.random() < 0.22) ? (1.15 + Math.min(0.35, maxDefAge * 0.012)) : 1.0;
    emp.aStamina[i] = rem * (0.65 + 0.45 * Math.random()) * charterBoost;
  }

  _pixelFriction(px, py, tier, emp = null) {
    const x = Math.max(0, Math.min(this.W - 1, px | 0));
    const y = Math.max(0, Math.min(this.H - 1, py | 0));
    const idx = y * this.W + x;
    const w = this.water[idx];
    const infra = this.infraMods[idx];
    let cost = tier.baseFriction;
    if (w === 4) {
      cost = tier.id === 0 ? 1.8 : tier.seaCost * 2.5;
    } else if (w === 3) {
      cost = 0.8;
    } else if (w === 2) {
      cost = tier.riverCost;
    } else if (w === 1) {
      cost = tier.riverCost * 1.3;
    } else {
      const sl = this.slope[idx] / 1000.0;
      cost = tier.baseFriction + sl * tier.roadSlopeScale;
      if (tier.maxRailGrade > 0 && sl <= tier.maxRailGrade) {
        cost *= 0.55; // rail-viable flat corridor
      }
    }
    const pen = this.terrainPenalty[idx] || 1.0;
    const wildScale = this._pressureScale("wilderness");
    const wildPen = wildScale > 0
      ? (1.0 + (this.wilderness[idx] / 255.0) * 0.60 * wildScale)
      : 1.0;
    let total = cost * (1.0 - infra) * pen * wildPen;

    // Scout trails (beaten footpaths) ease travel up to 25%; built roads & railways up to 60–75%!
    if (emp) {
      const trailDiscount = Math.min(0.25, emp.pheromone[idx] * 0.35);
      const gi = this.toGraphIdx(x, y);
      const roadDiscount = emp.nodeRoadBonus ? (emp.nodeRoadBonus[gi] || 0) : 0;
      total *= (1.0 - Math.max(trailDiscount, roadDiscount));
    }
    return Math.max(0.12, total);
  }

  _edgeFriction(e, tier, modeTarget = null, modeIdx = 0) {
    const base = this.edgeModeBase[e];
    const sl = this.edgeSlope[e];
    const u = this.edgeU[e];
    const v = this.edgeV[e];
    const mx = this.edgeMidX ? (this.edgeMidX[e] | 0) : Math.floor(0.5 * (this.gPosX[u] + this.gPosX[v]));
    const my = this.edgeMidY ? (this.edgeMidY[e] | 0) : Math.floor(0.5 * (this.gPosY[u] + this.gPosY[v]));
    const infra = this.infraMods[my * this.W + mx];

    let mu = tier.baseFriction;
    let mode = 0; // 0=road, 1=river, 2=sea, 3=rail
    if (base === 2) {
      mu = tier.seaCost;
      mode = 2;
    } else if (base === 1) {
      mu = tier.riverCost;
      mode = 1;
    } else if (base === 3) {
      mu = (tier.baseFriction * 1.65) * (1 - infra * 0.7);
      mode = 0;
    } else {
      if (tier.maxRailGrade > 0 && sl <= tier.maxRailGrade) {
        mu = 0.24 + sl * 8.0;
        mode = 3; // rail-viable
      } else {
        mu = tier.baseFriction + sl * tier.roadSlopeScale;
        mode = 0;
      }
    }
    const pen = this.edgePenalty ? (this.edgePenalty[e] || 1.0) : 1.0;
    const wildScale = this._pressureScale("wilderness");
    const wildPen = wildScale > 0
      ? (1.0 + 0.5 * (this.gWilderness[u] + this.gWilderness[v]) * 0.55 * wildScale)
      : 1.0;
    const pMult = this._pressureFrictionMult(mx, my);
    const outMu = Math.max(0.14, mu * (1 - infra) * this.edgeJitter[e] * pen * wildPen * pMult);
    if (modeTarget) {
      modeTarget[modeIdx] = mode;
      return outMu;
    }
    return { mu: outMu, mode };
  }

  _pressureScale(key) {
    const cfg = this.pressureConfig;
    if (!cfg || cfg.intensity === "off") return 0;
    const raw = cfg[key];
    if (typeof raw === "number") return Number.isFinite(raw) ? Math.max(0, Math.min(2.5, raw)) : 0;
    if (raw === false) return 0;
    return cfg.intensity === "harsh" ? 1.65 : cfg.intensity === "mild" ? 0.55 : 1.0;
  }

  setPressureConfig(partial) {
    Object.assign(this.pressureConfig, partial || {});
  }

  _hashSeed(n, salt = 0) {
    let h = Math.imul((n | 0) ^ (salt | 0), 0x45d9f3b);
    h = Math.imul(h ^ (h >>> 16), 0x45d9f3b);
    return (h ^ (h >>> 16)) >>> 0;
  }

  _genTownName(gi) {
    const h1 = this._hashSeed(gi, 0x9e3779b9);
    const h2 = this._hashSeed(gi, 0x85ebca6b);
    const h3 = this._hashSeed(gi, 0xc2b2ae35);
    const style = h3 % 100;

    if (style < 52) {
      const root = TOWN_ROOTS[h1 % TOWN_ROOTS.length];
      let sufIdx = h2 % TOWN_SUFFIX.length;
      if (TOWN_SUFFIX[sufIdx] === root.toLowerCase()) {
        sufIdx = (sufIdx + 1) % TOWN_SUFFIX.length;
      }
      return root + TOWN_SUFFIX[sufIdx];
    }

    const sylA = TOWN_SYL_A[h1 % TOWN_SYL_A.length];
    const sylB = TOWN_SYL_B[h2 % TOWN_SYL_B.length];
    const lyrical = sylA + sylB + ((h3 % 2 === 0) ? TOWN_SYL_C[(h3 >>> 4) % TOWN_SYL_C.length] : "");

    if (style < 82) {
      return lyrical;
    }

    const prefix = TOWN_PREFIX[(h3 >>> 8) % TOWN_PREFIX.length];
    const stem = (h2 % 2 === 0) ? TOWN_ROOTS[h1 % TOWN_ROOTS.length] : lyrical;
    if (stem.toLowerCase() === prefix.toLowerCase()) {
      return `${prefix} ${lyrical}`;
    }
    return `${prefix} ${stem}`;
  }

  _genRulerName(seed) {
    return RULER_FIRST[this._hashSeed(seed, 0x517cc1b7) % RULER_FIRST.length];
  }

  _genDynastyName(seed) {
    return DYNASTY_NAMES[this._hashSeed(seed, 0x27d4eb2d) % DYNASTY_NAMES.length];
  }

  registerEntityName(id, kind, defaultName) {
    let entry = this.nameRegistry.get(id);
    if (!entry) {
      entry = { id, kind, defaultName, customName: null };
      this.nameRegistry.set(id, entry);
    } else if (defaultName && !entry.defaultName) {
      entry.defaultName = defaultName;
    }
    return entry.customName || entry.defaultName;
  }

  getEntityName(id, fallback = "") {
    if (!id) return fallback;
    const entry = this.nameRegistry.get(id);
    return entry ? (entry.customName || entry.defaultName || fallback) : fallback;
  }

  renameEntity(id, newName) {
    const clean = String(newName || "").trim().slice(0, 60);
    let entry = this.nameRegistry.get(id);
    if (!entry) {
      entry = { id, kind: "custom", defaultName: clean || id, customName: clean || null };
      this.nameRegistry.set(id, entry);
    } else {
      entry.customName = clean || null;
    }
    const resolved = entry.customName || entry.defaultName;
    for (const e of this.empires) {
      if (e.entityId === id) e.name = resolved;
      if (e.ruler && e.ruler.id === id) e.ruler.name = resolved;
      for (const rh of e.reignHistory || []) {
        if (rh.id === id) rh.name = resolved;
      }
    }
    for (const t of this.settlements) {
      if (t.entityId === id) t.name = resolved;
    }
    for (const r of this.ruins) {
      if (r.entityId === id) r.name = resolved;
    }
    for (const o of this.organizations) {
      if (o.id === id) o.name = resolved;
    }
    for (const p of this.pois) {
      if (p.id === id) p.name = resolved;
    }
    for (const ev of this.chronicle) {
      ev.title = this.formatChronicleTitle(ev);
    }
    this._namesDirty = true;
    return { ok: true, id, name: resolved };
  }

  formatChronicleTitle(ev) {
    if (!ev) return "";
    const tpl = ev.template || ev.title || "";
    if (!ev.refs) return tpl;
    return tpl.replace(/\{([a-zA-Z0-9_]+)\}/g, (m, k) => {
      const refId = ev.refs[k];
      return refId ? this.getEntityName(refId, m) : m;
    });
  }

  getFormattedChronicle() {
    return this.chronicle.map((ev) => ({ ...ev, title: this.formatChronicleTitle(ev) }));
  }

  logEvent(kind, template, x, y, opts = {}) {
    const ev = {
      id: ++this._chronSeq,
      year: this.year,
      kind,
      template,
      refs: opts.refs || null,
      empireIds: opts.empireIds || [],
      townId: opts.townId || null,
      x: Math.round(x || 0),
      y: Math.round(y || 0),
    };
    ev.title = this.formatChronicleTitle(ev);
    this.chronicle.unshift(ev);
    this._pendingEvents.push(ev);
  }

  _relKey(idA, idB) {
    const a = Math.min(idA, idB);
    const b = Math.max(idA, idB);
    return `${a}:${b}`;
  }

  getRelation(idA, idB) {
    if (idA === idB) return null;
    const key = this._relKey(idA, idB);
    let rel = this.relations.get(key);
    if (!rel) {
      rel = { score: 0, stance: "Unaware", contacted: false, firstContactYear: null, truceUntil: 0, warActive: false };
      this.relations.set(key, rel);
    }
    return rel;
  }

  _stanceForScore(score, warActive, contacted = true) {
    if (!contacted) return "Unaware";
    if (warActive) return "At War";
    if (score >= 50) return "Allied";
    if (score >= 15) return "Cordial";
    if (score >= -25) return "Wary";
    if (score >= -55) return "Hostile";
    return "Bitter";
  }

  adjustRelation(idA, idB, delta, reason = "") {
    if (idA === idB) return null;
    const rel = this.getRelation(idA, idB);
    const contacted = rel.contacted !== false && rel.stance !== "Unaware";
    rel.score = Math.max(-100, Math.min(100, +(rel.score + delta).toFixed(1)));
    rel.stance = this._stanceForScore(rel.score, rel.warActive, contacted);
    if (contacted) {
      const empA = this.empires[idA];
      const empB = this.empires[idB];
      for (const emp of [empA, empB]) {
        if (!emp) continue;
        if (rel.score <= -65 && emp.temperament !== "Hostile") emp.temperament = "Hostile";
        else if (rel.score <= -30 && emp.temperament === "Mercantile") emp.temperament = "Expansionist";
        else if (rel.score >= 35 && emp.temperament === "Hostile") emp.temperament = "Defensive";
      }
      if (reason && Math.abs(delta) >= 15 && empA && empB) {
        this.logEvent("diplomacy", uiText("{empA} and {empB}: {reason} ({score})", { reason, score: `${rel.score > 0 ? "+" : ""}${Math.round(rel.score)}` }), empB.capital.x, empB.capital.y, {
          refs: { empA: empA.entityId, empB: empB.entityId },
          empireIds: [empA.id, empB.id],
        });
      }
    }
    return rel;
  }

  _resolveFirstContact(empA, empB, rel, cx, cy, touchesA, touchesB) {
    const botA = empA.stats?.ratios?.bottleneck ?? 1.0;
    const botB = empB.stats?.ratios?.bottleneck ?? 1.0;
    const selfA = empA.stats?.selfSuff ?? 0.5;
    const selfB = empB.stats?.selfSuff ?? 0.5;
    const qolA = empA.stats?.capitalQoL ?? 1.0;
    const qolB = empB.stats?.capitalQoL ?? 1.0;

    const rA = empA.stats?.ratios || {};
    const rB = empB.stats?.ratios || {};
    const complementary = ["food", "materials", "fuel"].some((k) =>
      ((rA[k] ?? 1) >= 1.15 && (rB[k] ?? 1) < 0.90) || ((rB[k] ?? 1) >= 1.15 && (rA[k] ?? 1) < 0.90)
    );
    const bothProsperous = botA >= 0.95 && qolA >= 1.10 && botB >= 0.95 && qolB >= 1.10;

    const W = this.W;
    let contestedNodes = 0;
    for (const n of this.nodes) {
      if (Math.hypot(n.x - cx, n.y - cy) <= 45) {
        const idx = (n.y | 0) * W + (n.x | 0);
        if (empA.pheromone[idx] > 0.08 && empB.pheromone[idx] > 0.08) contestedNodes++;
      }
    }

    let score = 0;
    if (touchesA === 0 && touchesB === 0) score += 8;
    else score -= Math.min(28, (touchesA + touchesB) * 10);
    if (contestedNodes > 0) score -= Math.min(18, contestedNodes * 6);
    if (botA < 0.85) score -= 10;
    if (botB < 0.85) score -= 10;
    if (complementary || bothProsperous) score += 14;
    const avgSelf = 0.5 * (selfA + selfB);
    if (avgSelf < 0.55) score += 8;
    else if (avgSelf > 0.75) score -= 6;
    score = Math.max(-45, Math.min(45, Math.round(score)));

    for (const [e, ownBot, ownSelf, encroachedByOther, encroachingOnOther] of [
      [empA, botA, selfA, touchesA, touchesB],
      [empB, botB, selfB, touchesB, touchesA],
    ]) {
      if (e.temperament !== "Neutral") continue;
      if (ownBot < 0.85 || encroachingOnOther > 0) e.temperament = "Expansionist";
      else if (encroachedByOther > 0 || ownSelf >= 0.72) e.temperament = "Defensive";
      else if (ownBot >= 0.95 && ownSelf < 0.65) e.temperament = "Mercantile";
      else e.temperament = "Opportunistic";
    }

    rel.contacted = true;
    rel.firstContactYear = this.year;
    rel.score = score;
    rel.stance = this._stanceForScore(score, false, true);

    const context = (touchesA + touchesB > 0)
      ? uiText("scouts clash on the frontier")
      : (contestedNodes > 0 ? uiText("rivals cross paths over rich deposits") : uiText("scouts meet in unclaimed wilds"));
    this.logEvent(
      "diplomacy",
      uiText("First contact: {empA} and {empB} ({context}) → {stance} ({score})", {
        context,
        stance: uiText(rel.stance),
        score: `${score > 0 ? "+" : ""}${score}`,
      }),
      cx,
      cy,
      {
        refs: { empA: empA.entityId, empB: empB.entityId },
        empireIds: [empA.id, empB.id],
      },
    );
    return rel;
  }

  listRelations(empId) {
    const out = [];
    for (const other of this.empires) {
      if (other.id === empId) continue;
      const rel = this.getRelation(empId, other.id);
      out.push({ id: other.id, name: other.name, color: other.color, ...rel });
    }
    return out;
  }

  _pressureFoodMult(px, py) {
    if (!this.pressureConfig || this.pressureConfig.intensity === "off") return 1.0;
    let mult = 1.0;
    if (this.pressureConfig.famine) {
      for (const d of this.pressures.droughts) {
        if (Math.hypot(px - d.x, py - d.y) <= d.r) {
          mult = Math.min(mult, d.foodMult ?? 0.48);
        }
      }
    }
    return mult;
  }

  _pressureFrictionMult(px, py) {
    if (!this.pressureConfig || this.pressureConfig.intensity === "off") return 1.0;
    let mult = 1.0;
    for (const w of this.pressures.wars) {
      if (w.kind === "civil" && !this.pressureConfig.civilWar) continue;
      if (w.kind === "bandit" && !this.pressureConfig.banditWar) continue;
      if (w.kind === "rival" && !this.pressureConfig.rivalWar) continue;
      if (Math.hypot(px - w.x, py - w.y) <= w.r) {
        mult = Math.max(mult, w.frictionMult || 2.3);
      }
    }
    if (this.pressureConfig.disasters) {
      for (const ds of this.pressures.disasters) {
        if (Math.hypot(px - ds.x, py - ds.y) <= ds.r) {
          mult = Math.max(mult, 2.6);
        }
      }
    }
    return mult;
  }

  triggerDisaster(kind, px, py) {
    const x = Math.max(4, Math.min(this.W - 5, Math.round(px)));
    const y = Math.max(4, Math.min(this.H - 5, Math.round(py)));
    const gi = this.toGraphIdx(x, y);
    let nearestTown = null;
    let bestD = 999999;
    for (const t of this.settlements) {
      const d = Math.hypot(t.x - x, t.y - y);
      if (d < bestD) { bestD = d; nearestTown = t; }
    }
    if (kind === "plague") {
      const target = nearestTown || { gi, x, y, meta: { name: "Region" } };
      if (!this.pressures.plagues.some((p) => p.gi === target.gi)) {
        this.pressures.plagues.push({ gi: target.gi, x: target.x, y: target.y, untilYear: this.year + 6, severity: 0.055 });
        this.logEvent("plague", uiText("Plague outbreak at {place}", { place: (target.name || uiText(target.meta.name)) }), target.x, target.y);
      }
    } else if (kind === "drought") {
      this.pressures.droughts.push({ x, y, r: 44, untilYear: this.year + 7, foodMult: 0.45 });
      this.logEvent("drought", uiText("Severe 7-year drought strikes the basin"), x, y);
    } else if (kind === "bandit") {
      this._addWar({ kind: "bandit", x, y, r: 28, untilYear: this.year + 6, frictionMult: 2.3, popDrain: 0.045, gi });
      this.logEvent("war", uiText("Bandit host fortifies the border wilds"), x, y);
    } else if (kind === "civil") {
      const target = (nearestTown && nearestTown.archetype !== "planned_capital") ? nearestTown : null;
      const wx = target ? target.x : x;
      const wy = target ? target.y : y;
      const wgi = target ? target.gi : gi;
      this._addWar({ kind: "civil", x: wx, y: wy, r: 34, untilYear: this.year + 7, frictionMult: 2.8, popDrain: 0.055, gi: wgi, townId: target?.id, empId: target?.empireId ?? 0 });
      this.logEvent("war", target ? uiText("Civil war erupts around {place}", { place: (target.name || uiText(target.meta.name)) }) : uiText("Civil war erupts"), wx, wy);
    } else if (kind === "rival") {
      if (this.empires.length >= 2) {
        const empA = this.empires[0];
        const empB = this.empires[1];
        const rel = this.getRelation(empA.id, empB.id);
        const preWarScore = rel ? rel.score : -20;
        if (rel) {
          rel.contacted = true;
          rel.firstContactYear = rel.firstContactYear ?? this.year;
          rel.warActive = true;
        }
        this.adjustRelation(empA.id, empB.id, -50, uiText("Border conflict"));
        if (rel) rel.stance = "At War";
        this._addWar({ kind: "rival", x, y, r: 46, untilYear: this.year + 9, frictionMult: 2.6, popDrain: 0.05, empA: empA.id, empB: empB.id, preWarScore });
        this.logEvent("war", uiText("Rival war: {empA} against {empB}"), x, y, {
          refs: { empA: empA.entityId, empB: empB.entityId },
          empireIds: [empA.id, empB.id],
        });
      } else {
        this._addWar({ kind: "bandit", x, y, r: 32, untilYear: this.year + 6, frictionMult: 2.4, popDrain: 0.045, gi });
        this.logEvent("war", uiText("Raider warband invades the frontier"), x, y);
        kind = "bandit";
      }
    } else {
      const wv = this.water[y * this.W + x];
      const subKind = (wv === 1 || wv === 2) ? "Flood" : (this.gTimber[gi] > 0.45 ? "Wildfire" : "Quake");
      this.pressures.disasters.push({ subKind, x, y, r: 26, untilYear: this.year + 3, timberHit: subKind === "Wildfire" });
      this.logEvent("disaster", subKind === "Flood"
        ? uiText("Flood hits the local corridor")
        : subKind === "Wildfire" ? uiText("Wildfire hits the local corridor") : uiText("Earthquake hits the local corridor"), x, y);
    }
    this.classifySettlements();
    return kind;
  }

  getTownMobilized(gi) {
    let sum = 0;
    for (const a of this.armies) {
      if (a.homeGi === gi) {
        sum += a.state === "returning" ? a.strength : a.initialStrength;
      }
    }
    return sum;
  }

  getTownLaborFactor(gi, totalPop = null) {
    const mob = this.getTownMobilized(gi);
    if (mob <= 0) return 1.0;
    const basePop = totalPop || this.townMemory.get(gi)?.pop || 1500;
    return Math.max(0.30, (basePop - mob) / Math.max(1, basePop));
  }

  _addWar(war) {
    war.id = war.id || `war-${++this._warSeq}`;
    this.pressures.wars.push(war);
    this._mobilizeForWar(war);
    return war;
  }

  _computeArmyPath(startGi, goalGi, emp = null) {
    const N = this.numGraphNodes;
    if (startGi === goalGi || startGi < 0 || startGi >= N || goalGi < 0 || goalGi >= N) {
      return [startGi, goalGi];
    }
    const GX = this.GX;
    const stepX = this.cellStepX;
    const stepY = this.cellStepY;
    const gx = goalGi % GX;
    const gy = (goalGi / GX) | 0;
    const tier = TECH_TIERS[emp ? emp.techTier : 0];
    const hScale = this.cellKm * 0.45;
    const heuristic = (gi) => Math.hypot(((gi % GX) - gx) * stepX, (((gi / GX) | 0) - gy) * stepY) * hScale;

    const gScore = new Float32Array(N);
    gScore.fill(Infinity);
    const parent = new Int32Array(N);
    parent.fill(-1);
    const closed = new Uint8Array(N);

    gScore[startGi] = 0;
    const heapN = [startGi];
    const heapF = [heuristic(startGi)];
    const pushHeap = (node, f) => {
      let i = heapN.length;
      heapN.push(node);
      heapF.push(f);
      while (i > 0) {
        const p = (i - 1) >> 1;
        if (heapF[p] <= f) break;
        heapN[i] = heapN[p];
        heapF[i] = heapF[p];
        i = p;
      }
      heapN[i] = node;
      heapF[i] = f;
    };
    const popHeap = () => {
      const top = heapN[0];
      const lastN = heapN.pop();
      const lastF = heapF.pop();
      if (heapN.length > 0) {
        let i = 0;
        const len = heapN.length;
        while (true) {
          let s = i;
          const l = (i << 1) + 1;
          const r = l + 1;
          if (l < len && heapF[l] < lastF) s = l;
          if (r < len && heapF[r] < (s === i ? lastF : heapF[s])) s = r;
          if (s === i) break;
          heapN[i] = heapN[s];
          heapF[i] = heapF[s];
          i = s;
        }
        heapN[i] = lastN;
        heapF[i] = lastF;
      }
      return top;
    };

    let bestNode = startGi;
    let bestH = heuristic(startGi);
    let expansions = 0;
    let found = false;

    while (heapN.length > 0 && expansions < 5000) {
      const cur = popHeap();
      if (closed[cur]) continue;
      if (cur === goalGi) {
        found = true;
        break;
      }
      closed[cur] = 1;
      expansions++;

      const curH = heuristic(cur);
      if (curH < bestH) {
        bestH = curH;
        bestNode = cur;
      }

      const curG = gScore[cur];
      for (const nb of this.adj[cur]) {
        const nxt = nb.to;
        if (closed[nxt]) continue;
        const { mu } = this._edgeFriction(nb.eid, tier);
        const roadBoost = emp ? (1.0 + (emp.D[nb.eid] || 0) * 1.4) : 1.0;
        const ng = curG + (mu * this.edgeLenKm[nb.eid]) / roadBoost;
        if (ng < gScore[nxt]) {
          gScore[nxt] = ng;
          parent[nxt] = cur;
          pushHeap(nxt, ng + heuristic(nxt));
        }
      }
    }

    let cursor = found ? goalGi : bestNode;
    const rev = [];
    while (cursor !== -1) {
      rev.push(cursor);
      if (cursor === startGi) break;
      cursor = parent[cursor];
    }
    rev.reverse();
    if (!found && rev[rev.length - 1] !== goalGi) rev.push(goalGi);
    return rev.length >= 2 ? rev : [startGi, goalGi];
  }

  _computeDraftLegitimacy(emp, town, war, kind) {
    if (!emp || !town || !war) return 1.0;
    const distKm = Math.hypot(town.x - war.x, town.y - war.y) * this.cellKm;
    let base = 0.85;
    if (kind === "bandit") {
      base = distKm < 220 ? 1.15 : 0.82;
    } else if (kind === "civil") {
      base = (town.satisfaction ?? 1.0) < 0.78 ? 0.48 : 0.74;
    } else if (kind === "rival") {
      const enemyId = war.empA === emp.id ? war.empB : war.empA;
      const preScore = war.preWarScore ?? this.getRelation(emp.id, enemyId)?.score ?? -30;
      if (preScore <= -40 || distKm < 170) base = 1.05;
      else if (preScore <= -10) base = 0.72;
      else base = emp.temperament === "Mercantile" ? 0.36 : 0.44;
    }
    const distPen = distKm > 280 ? Math.min(0.28, (distKm - 280) / 1100) : 0;
    const satFactor = Math.min(1.12, 0.42 + 0.68 * (town.satisfaction ?? 1.0));
    const gov = GOVERNANCE_TYPES[emp.governance || "chiefdom"] || GOVERNANCE_TYPES.chiefdom;
    let govMod = gov.draftLegitBonus || 0;
    const traits = emp.ruler?.traits || [];
    if (traits.includes("Belligerent")) govMod += 0.12;
    if (traits.includes("Pious") && emp.governance === "theocracy") govMod += 0.08;
    const hasCommune = this.organizations.some((o) => o.empId === emp.id && o.type === "peasant_commune" && o.memberTownGis.includes(town.gi));
    if (hasCommune) govMod -= 0.22;
    return Math.max(0.12, Math.min(1.25, (base - distPen) * satFactor + govMod));
  }

  _raiseArmy(emp, town, war, kind, targetX, targetY) {
    if (this.armies.length >= 16 || !town) return null;
    const avail = Math.max(0, town.population - this.getTownMobilized(town.gi));
    if (avail < 400) return null;
    const govMult = emp ? (GOVERNANCE_TYPES[emp.governance || "chiefdom"]?.levyMult || 1.0) : 1.0;
    const broBoost = (!emp && kind === "civil" && this.organizations.some((o) => o.type === "militant_brotherhood" && o.memberTownGis.includes(town.gi))) ? 1.25 : 1.0;
    const rawLevy = Math.max(120, Math.min(5400, Math.round(avail * (town.archetype === "planned_capital" ? 0.18 : 0.28) * govMult * broBoost)));

    let levy = rawLevy;
    if (emp) {
      const legit = this._computeDraftLegitimacy(emp, town, war, kind);
      const dCapKm = Math.hypot(town.x - emp.capital.x, town.y - emp.capital.y) * this.cellKm;
      const sat = town.satisfaction ?? 1.0;
      const unmet = Math.max(0, 0.85 - sat);
      const key = `${emp.id}:${town.gi}`;

      if (town.archetype !== "planned_capital" && legit < 0.46 && sat < 0.74) {
        const nextUnrest = (this.civilRebellion.get(key) || 0) + 0.38;
        this.civilRebellion.set(key, nextUnrest);
        const townRef = town.entityId || `set-${town.gi}`;
        this.registerEntityName(townRef, "settlement", town.name || this._genTownName(town.gi));
        this.logEvent("war", uiText("{town} refuses the war levy (unmet needs and an unpopular war)"), town.x, town.y, { refs: { town: townRef, emp: emp.entityId }, empireIds: [emp.id] });
        if (nextUnrest >= 1.0 && dCapKm >= 95 && this.pressureConfig?.civilWar && !this.pressures.wars.some((w) => w.gi === town.gi)) {
          this.civilRebellion.set(key, 0);
          emp.civilWarCount = (emp.civilWarCount || 0) + 1;
          this._addWar({ kind: "civil", x: town.x, y: town.y, r: 34, untilYear: this.year + 7, frictionMult: 2.8, popDrain: 0.055, gi: town.gi, townId: town.id, empId: emp.id });
          this.logEvent("war", uiText("Conscription mutiny: {town} rises in civil war against {emp}"), town.x, town.y, { refs: { town: townRef, emp: emp.entityId }, empireIds: [emp.id] });
        }
        return null;
      }

      const turnout = legit >= 0.85 ? 1.0 : Math.max(0.50, Math.min(1.0, 0.52 + ((legit - 0.46) / 0.39) * 0.48));
      levy = Math.max(120, Math.round(rawLevy * turnout));

      if (town.archetype !== "planned_capital" && dCapKm >= 95) {
        const draftUnrest = Math.max(0.015, (1.02 - legit) * (0.18 + unmet * 0.42));
        this.civilRebellion.set(key, (this.civilRebellion.get(key) || 0) + draftUnrest);
      }
    }

    const goalGi = this.toGraphIdx(targetX, targetY);
    const path = this._computeArmyPath(town.gi, goalGi, emp);
    const army = {
      id: `army-${++this._armySeq}`,
      empId: emp ? emp.id : -1,
      kind,
      warId: war.id,
      homeGi: town.gi,
      homeTownName: town.name || uiText(town.meta.name),
      originX: town.x,
      originY: town.y,
      x: town.x,
      y: town.y,
      targetX,
      targetY,
      strength: levy,
      initialStrength: levy,
      state: "marching",
      path,
      pathIdx: path.length > 1 ? 1 : 0,
      supply: 1.0,
      heading: Math.atan2(targetY - town.y, targetX - town.x),
      color: emp ? emp.color : (kind === "civil" ? "#ff758f" : "#f4a261"),
    };
    this.armies.push(army);
    return army;
  }

  _mobilizeForWar(war) {
    if (!war || this.armies.length >= 16) return;
    if (war.kind === "rival") {
      for (const empId of [war.empA, war.empB]) {
        const emp = this.empires[empId];
        if (!emp) continue;
        const active = this.armies.filter((a) => a.warId === war.id && a.empId === empId && a.state !== "returning").length;
        if (active >= 2) continue;
        const eligible = this.settlements
          .filter((t) =>
            t.empireId === empId &&
            (t.population - this.getTownMobilized(t.gi)) >= 400 &&
            !this.armies.some((a) => a.warId === war.id && a.homeGi === t.gi)
          )
          .sort((a, b) =>
            (b.population / (1 + Math.hypot(b.x - war.x, b.y - war.y) / 220)) -
            (a.population / (1 + Math.hypot(a.x - war.x, a.y - war.y) / 220))
          );
        const need = Math.min(2 - active, eligible.length);
        for (let i = 0; i < need; i++) {
          this._raiseArmy(emp, eligible[i], war, "rival", war.x, war.y);
        }
      }
    } else if (war.kind === "civil") {
      const empId = war.empId ?? 0;
      const emp = this.empires[empId];
      if (emp && !this.armies.some((a) => a.warId === war.id && a.empId === empId && a.state !== "returning")) {
        const loyal = this.settlements
          .filter((t) => t.empireId === empId && t.gi !== war.gi && (t.population - this.getTownMobilized(t.gi)) >= 400)
          .sort((a, b) =>
            ((b.archetype === "planned_capital" ? 1.5 : 1.0) * b.population / (1 + Math.hypot(b.x - war.x, b.y - war.y) / 220)) -
            ((a.archetype === "planned_capital" ? 1.5 : 1.0) * a.population / (1 + Math.hypot(a.x - war.x, a.y - war.y) / 220))
          );
        if (loyal.length > 0) this._raiseArmy(emp, loyal[0], war, "civil", war.x, war.y);
      }
      if (!this.armies.some((a) => a.warId === war.id && a.empId === -1 && a.state !== "returning")) {
        const rebelTown = this.settlements.find((t) => t.gi === war.gi);
        if (rebelTown) this._raiseArmy(null, rebelTown, war, "civil", war.x, war.y);
      }
    } else if (war.kind === "bandit") {
      if (!this.armies.some((a) => a.warId === war.id && a.empId === -1 && a.state !== "returning") && this.armies.length < 16) {
        const ang = Math.random() * Math.PI * 2;
        const ox = Math.max(4, Math.min(this.W - 5, Math.round(war.x + Math.cos(ang) * 22)));
        const oy = Math.max(4, Math.min(this.H - 5, Math.round(war.y + Math.sin(ang) * 22)));
        const levy = 450 + Math.floor(Math.random() * 650);
        const startGi = this.toGraphIdx(ox, oy);
        const goalGi = this.toGraphIdx(war.x, war.y);
        const path = this._computeArmyPath(startGi, goalGi, null);
        this.armies.push({
          id: `army-${++this._armySeq}`,
          empId: -1,
          kind: "bandit",
          warId: war.id,
          homeGi: -1,
          homeTownName: uiText("Frontier wilds"),
          originX: ox,
          originY: oy,
          x: ox,
          y: oy,
          targetX: war.x,
          targetY: war.y,
          strength: levy,
          initialStrength: levy,
          state: "marching",
          path,
          pathIdx: path.length > 1 ? 1 : 0,
          supply: 0.9,
          heading: Math.atan2(war.y - oy, war.x - ox),
          color: "#f4a261",
        });
      }
      let targetEmpId = war.empId;
      if (targetEmpId === undefined) {
        let nearTown = null;
        let bestD = Infinity;
        for (const t of this.settlements) {
          const d = Math.hypot(t.x - war.x, t.y - war.y);
          if (d < bestD) { bestD = d; nearTown = t; }
        }
        targetEmpId = nearTown ? nearTown.empireId : (this.empires[0]?.id ?? 0);
      }
      const emp = this.empires[targetEmpId];
      if (emp && !this.armies.some((a) => a.warId === war.id && a.empId === emp.id && a.state !== "returning")) {
        const defenders = this.settlements
          .filter((t) => t.empireId === emp.id && (t.population - this.getTownMobilized(t.gi)) >= 400)
          .sort((a, b) =>
            (b.population / (1 + Math.hypot(b.x - war.x, b.y - war.y) / 220)) -
            (a.population / (1 + Math.hypot(a.x - war.x, a.y - war.y) / 220))
          );
        if (defenders.length > 0) this._raiseArmy(emp, defenders[0], war, "bandit", war.x, war.y);
      }
    }
  }

  _transferTerritory(winnerEmp, loserEmp, cx, cy, radiusPx) {
    if (!winnerEmp || !loserEmp) return;
    for (const [gi, mem] of this.townMemory.entries()) {
      if (gi === loserEmp.capital.gi) continue;
      const p = this.toPixelCoords(gi);
      if (Math.hypot(p.x - cx, p.y - cy) <= radiusPx) {
        mem.ownerId = winnerEmp.id;
        this.civilRebellion.set(`${winnerEmp.id}:${gi}`, 0.20);
        this.civilRebellion.delete(`${loserEmp.id}:${gi}`);
        this.suppressedHubs.delete(`${loserEmp.id}:${gi}`);
      }
    }
    const nodeR = radiusPx * 1.25;
    for (const n of this.nodes) {
      if (Math.hypot(n.x - cx, n.y - cy) <= nodeR && (n.owner === loserEmp.id || loserEmp.discovered.has(n.id))) {
        loserEmp.discovered.delete(n.id);
        winnerEmp.discovered.add(n.id);
        n.owner = winnerEmp.id;
      }
    }
    const r = Math.max(6, Math.round(radiusPx));
    const r2 = r * r;
    const ix0 = Math.max(0, Math.round(cx) - r);
    const ix1 = Math.min(this.W - 1, Math.round(cx) + r);
    const iy0 = Math.max(0, Math.round(cy) - r);
    const iy1 = Math.min(this.H - 1, Math.round(cy) + r);
    for (let py = iy0; py <= iy1; py++) {
      const dy = py - cy;
      for (let px = ix0; px <= ix1; px++) {
        const dx = px - cx;
        if (dx * dx + dy * dy <= r2) {
          const idx = py * this.W + px;
          winnerEmp.pheromone[idx] = Math.max(winnerEmp.pheromone[idx], Math.max(0.48, loserEmp.pheromone[idx]));
          loserEmp.pheromone[idx] *= 0.08;
        }
      }
    }
    const edgeR = radiusPx * 1.15;
    for (let e = 0; e < this.numEdges; e++) {
      const pu = this.toPixelCoords(this.edgeU[e]);
      if (Math.hypot(pu.x - cx, pu.y - cy) <= edgeR) {
        winnerEmp.D[e] = Math.max(winnerEmp.D[e], loserEmp.D[e] * 0.85);
        winnerEmp.Q[e] = Math.max(winnerEmp.Q[e], loserEmp.Q[e]);
        loserEmp.D[e] *= 0.12;
      }
    }
  }

  _findBestDefectionTarget(town, originEmp, { force = false } = {}) {
    if (!town || !originEmp || this.empires.length < 2) return null;
    const tx = town.x;
    const ty = town.y;
    const idx = (Math.round(ty) | 0) * this.W + (Math.round(tx) | 0);
    let best = null;
    let bestScore = force ? -Infinity : 0.15;

    const avgUnrest = (empId) => {
      const owned = this.settlements.filter((s) => s.empireId === empId && s.archetype !== "planned_capital");
      if (owned.length === 0) return 0;
      return owned.reduce((acc, s) => acc + (s.unrest || 0), 0) / owned.length;
    };
    const activeWarCnt = (empId) => this.pressures.wars.filter((w) => w.empA === empId || w.empB === empId || w.empId === empId).length;
    const originAvgUnrest = avgUnrest(originEmp.id);
    const originWars = activeWarCnt(originEmp.id);

    for (const cand of this.empires) {
      if (cand.id === originEmp.id) continue;
      if (!force) {
        if (avgUnrest(cand.id) > originAvgUnrest + 0.08) continue;
        if (originWars < 2 && activeWarCnt(cand.id) >= 2) continue;
      }
      let minDistPx = Math.hypot(cand.capital.x - tx, cand.capital.y - ty);
      for (const st of this.settlements) {
        if (st.empireId === cand.id) {
          const d = Math.hypot(st.x - tx, st.y - ty);
          if (d < minDistPx) minDistPx = d;
        }
      }
      const minDistKm = minDistPx * this.cellKm;
      const ph = cand.pheromone?.[idx] || 0;
      const reachLimitKm = Math.max(320, (cand.stats?.reachKm || 220) * 1.45);
      if (!force && minDistKm > reachLimitKm && ph < 0.04) continue;

      const rel = this.getRelation(originEmp.id, cand.id);
      const foodDiff = ((cand.stats?.ratios?.food ?? 1) - (originEmp.stats?.ratios?.food ?? 1)) * 2.0;
      const qolDiff = ((cand.stats?.capitalQoL ?? 1) - (originEmp.stats?.capitalQoL ?? 1)) * 0.8;
      const govBonus = (cand.governance === "federal_commonwealth" || cand.governance === "merchant_republic")
        ? 0.6
        : (cand.governance === "autocracy" ? -0.3 : 0);
      const proxBonus = 1.2 / (1 + minDistKm / 180);
      const rivalBonus = (rel && rel.contacted && rel.score <= -15) ? 0.45 : 0;
      const score = foodDiff + qolDiff + govBonus + proxBonus + rivalBonus;
      if (score > bestScore) {
        bestScore = score;
        best = cand;
      }
    }
    return best;
  }

  defectTownToEmpire(townOrId, targetEmpOrId = null, { reason = uiText("unrest") } = {}) {
    const town = (typeof townOrId === "string")
      ? this.settlements.find((t) => t.id === townOrId)
      : (townOrId?.gi != null ? (this.settlements.find((t) => t.gi === townOrId.gi) || townOrId) : null);
    if (!town || town.archetype === "planned_capital") return null;
    const originEmp = this.empires[town.empireId];
    if (!originEmp || this.empires.length < 2) return null;

    let targetEmp = null;
    if (targetEmpOrId != null) {
      const tid = typeof targetEmpOrId === "object" ? targetEmpOrId.id : Number(targetEmpOrId);
      targetEmp = this.empires.find((e) => e.id === tid) || null;
    }
    if (!targetEmp || targetEmp.id === originEmp.id) {
      targetEmp = this._findBestDefectionTarget(town, originEmp, { force: true });
    }
    if (!targetEmp || targetEmp.id === originEmp.id) return null;

    const rPx = Math.max(14, Math.min(28, 55 / Math.max(0.5, this.cellKm)));
    this._transferTerritory(targetEmp, originEmp, town.x, town.y, rPx);

    // Ensure the town node & memory belong cleanly to targetEmp even outside tight radius
    const mem = this.townMemory.get(town.gi);
    if (mem) mem.ownerId = targetEmp.id;
    this.provincialCapitals.delete(town.gi);
    this.civilRebellion.delete(`${originEmp.id}:${town.gi}`);
    this.civilRebellion.set(`${targetEmp.id}:${town.gi}`, 0);
    this.suppressedHubs.delete(`${originEmp.id}:${town.gi}`);
    this.dismissedSecessions.delete(`${originEmp.id}:${town.gi}`);
    this.secessionTimers.delete(`${originEmp.id}:${town.gi}`);
    this.pacifiedUntil.set(town.gi, this.year + 20);
    this.defectionCooldown.set(town.gi, this.year + 60);

    const rel = this.getRelation(originEmp.id, targetEmp.id);
    if (rel && !rel.contacted) {
      rel.contacted = true;
      rel.firstContactYear = this.year;
    }
    this.adjustRelation(originEmp.id, targetEmp.id, -14);

    const townRef = town.entityId || `set-${town.gi}`;
    this.registerEntityName(townRef, "settlement", town.name || this._genTownName(town.gi));
    this.logEvent("conquest", uiText("{town} defects from {origin} to {target} ({reason})", { reason }), town.x, town.y, {
      refs: { town: townRef, origin: originEmp.entityId, target: targetEmp.entityId },
      empireIds: [originEmp.id, targetEmp.id],
    });
    this.classifySettlements();
    return targetEmp;
  }

  mergeEmpires(seniorId, juniorId, { reason = uiText("provincial union") } = {}) {
    if (seniorId === juniorId) return null;
    const senior = this.empires.find((e) => e.id === seniorId);
    const junior = this.empires.find((e) => e.id === juniorId);
    if (!senior || !junior) return null;

    // 1) Merge territory pheromone & Physarum road conductance into senior empire
    for (let i = 0; i < senior.pheromone.length; i++) {
      if (junior.pheromone[i] > senior.pheromone[i]) senior.pheromone[i] = junior.pheromone[i];
    }
    for (let eid = 0; eid < senior.D.length; eid++) {
      if (junior.D[eid] > senior.D[eid]) senior.D[eid] = junior.D[eid];
      if (junior.Q[eid] > senior.Q[eid]) senior.Q[eid] = junior.Q[eid];
    }

    // 2) Merge discovered & owned resource nodes
    for (const nid of junior.discovered) senior.discovered.add(nid);
    for (const n of this.nodes) {
      if (n.owner === junior.id) n.owner = senior.id;
    }

    // 3) Demote junior Capital into a chartered Provincial Capital & transfer existing provincial capitals
    for (const pc of this.provincialCapitals.values()) {
      if (pc.empId === junior.id) pc.empId = senior.id;
    }
    this.provincialCapitals.set(junior.capital.gi, {
      empId: senior.id,
      grantedYear: this.year,
      x: junior.capital.x,
      y: junior.capital.y,
    });

    // 4) Transfer settlement ownership, organizations, and POIs
    for (const mem of this.townMemory.values()) {
      if (mem.ownerId === junior.id) mem.ownerId = senior.id;
    }
    for (const o of this.organizations) {
      if (o.empId === junior.id) o.empId = senior.id;
    }
    for (const p of this.pois) {
      if (p.empId === junior.id) p.empId = senior.id;
    }

    // Pacify the newly incorporated Provincial Capital
    this.civilRebellion.delete(`${junior.id}:${junior.capital.gi}`);
    this.civilRebellion.set(`${senior.id}:${junior.capital.gi}`, 0);
    this.suppressedHubs.delete(`${junior.id}:${junior.capital.gi}`);
    this.dismissedSecessions.delete(`${junior.id}:${junior.capital.gi}`);
    this.secessionTimers.delete(`${junior.id}:${junior.capital.gi}`);
    this.pacifiedUntil.set(junior.capital.gi, Math.max(this.pacifiedUntil.get(junior.capital.gi) || 0, this.year + 25));

    // 5) Adopt Federal Commonwealth governance unless already Republic/Federation and keep highest tech tier
    if (senior.governance !== "federal_commonwealth" && senior.governance !== "merchant_republic") {
      senior.governance = "federal_commonwealth";
    }
    senior.techTier = Math.max(senior.techTier || 0, junior.techTier || 0);

    const juniorCapRef = `set-${junior.capital.gi}`;
    this.registerEntityName(juniorCapRef, "settlement", this.getEntityName(juniorCapRef, this._genTownName(junior.capital.gi)));
    this.logEvent(
      "governance",
      uiText("{senior} and {junior} unify into a provincial empire ({juniorCap} becomes a provincial capital, freeing an empire slot; {reason})", { reason }),
      junior.capital.x,
      junior.capital.y,
      {
        refs: { senior: senior.entityId, junior: junior.entityId, juniorCap: juniorCapRef },
        empireIds: [senior.id, junior.id],
      },
    );

    // removeEmpire re-indexes remaining empire IDs cleanly and re-classifies settlements
    this.removeEmpire(junior.id);
    return senior;
  }

  _collapseOrAnnexEmpire(loserEmp, winnerEmp = null) {
    if (!loserEmp) return "none";
    const fallbacks = this.settlements
      .filter((t) =>
        t.empireId === loserEmp.id &&
        t.gi !== loserEmp.capital.gi &&
        t.population >= 1600 &&
        Math.hypot(t.x - loserEmp.capital.x, t.y - loserEmp.capital.y) >= 32
      )
      .sort((a, b) => b.population - a.population);

    if (winnerEmp && fallbacks.length > 0) {
      const fb = fallbacks[0];
      const ox = loserEmp.capital.x;
      const oy = loserEmp.capital.y;
      loserEmp.capital = { x: fb.x, y: fb.y, gi: fb.gi };
      this._transferTerritory(winnerEmp, loserEmp, ox, oy, 34);
      const rel = this.getRelation(winnerEmp.id, loserEmp.id);
      if (rel) {
        rel.warActive = false;
        rel.truceUntil = this.year + 15;
        rel.stance = this._stanceForScore(rel.score, false, rel.contacted);
      }
      const fbRef = fb.entityId || `set-${fb.gi}`;
      this.logEvent(
        "war",
        uiText("{winner} captures the capital of {loser}; the court relocates to {fb}"),
        ox,
        oy,
        { refs: { winner: winnerEmp.entityId, loser: loserEmp.entityId, fb: fbRef }, empireIds: [winnerEmp.id, loserEmp.id] },
      );
      this.classifySettlements();
      return "relocated";
    }

    const ox = loserEmp.capital.x;
    const oy = loserEmp.capital.y;
    if (winnerEmp) {
      this._transferTerritory(winnerEmp, loserEmp, ox, oy, 64);
      for (const n of this.nodes) {
        if (loserEmp.discovered.has(n.id)) {
          const idx = (n.y | 0) * this.W + (n.x | 0);
          if (winnerEmp.pheromone[idx] > 0.08 || Math.hypot(n.x - ox, n.y - oy) <= 64) {
            winnerEmp.discovered.add(n.id);
            n.owner = winnerEmp.id;
          }
        }
      }
    }
    const ruinDupRadius = Math.max(4, Math.round(14 / Math.max(0.5, this.cellKm)));
    for (const t of this.settlements) {
      if (t.empireId !== loserEmp.id) continue;
      if (winnerEmp && Math.hypot(t.x - ox, t.y - oy) <= 64 && t.gi !== loserEmp.capital.gi) continue;
      const hasRuin = this.ruins.some((r) => r.gi === t.gi || Math.hypot(r.x - t.x, r.y - t.y) <= ruinDupRadius);
      if (!hasRuin) {
        const setId = `set-${t.gi}`;
        const tName = this.registerEntityName(setId, "settlement", t.name || this._genTownName(t.gi));
        this.ruins.push({
          id: `ruin-${t.gi}-${this.year}`,
          entityId: setId,
          name: tName,
          gi: t.gi,
          x: t.x,
          y: t.y,
          lat: t.lat,
          lon: t.lon,
          archetype: t.archetype,
          peakPop: t.peakPop || t.population,
          diedYear: this.year,
          foundedYear: t.foundedYear || 0,
          popHistory: (t.popHistory || []).slice(),
        });
      }
      this.townMemory.delete(t.gi);
    }
    if (this.ruins.length > 80) this.ruins = this.ruins.slice(-80);
    this.logEvent(
      "war",
      winnerEmp
        ? uiText("{loser} collapses after its capital falls to {winner}")
        : uiText("{loser} collapses under famine and internal decay"),
      ox,
      oy,
      { refs: winnerEmp ? { loser: loserEmp.entityId, winner: winnerEmp.entityId } : { loser: loserEmp.entityId }, empireIds: winnerEmp ? [loserEmp.id, winnerEmp.id] : [loserEmp.id] },
    );
    this.removeEmpire(loserEmp.id);
    return "collapsed";
  }

  seedNaturalCradles(count = null) {
    const targetCount = count == null ? (1 + Math.floor(Math.random() * 3)) : Math.max(1, Math.round(count));
    const slots = Math.min(targetCount, MAX_EMPIRES - this.empires.length);
    if (slots <= 0) return [];
    const scored = [];
    let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
    for (let gi = 0; gi < this.numGraphNodes; gi++) {
      if (this.gWater[gi] >= 3) continue;
      const p = this.toPixelCoords(gi);
      if (!this.inSimBounds(p.x, p.y) || this.water[p.y * this.W + p.x] >= 3) continue;
      let coastalFish = 0;
      for (const nb of this.adj[gi]) {
        if (this.gWater[nb.to] === 4) coastalFish = Math.max(coastalFish, this.gFish[nb.to] || 0);
      }
      const rivBonus = (this.gWater[gi] === 1 || this.gWater[gi] === 2) ? 0.35 : 0;
      const sc = (this.gFood[gi] || 0) * 1.45 + coastalFish * 0.85 + rivBonus - (this.gWilderness?.[gi] || 0) * 0.30 - (this.gSlope[gi] || 0) * 2.5;
      if (sc > 0.20) {
        scored.push({ gi, x: p.x, y: p.y, sc });
        if (p.x < minX) minX = p.x;
        if (p.x > maxX) maxX = p.x;
        if (p.y < minY) minY = p.y;
        if (p.y > maxY) maxY = p.y;
      }
    }
    if (scored.length === 0) return [];
    scored.sort((a, b) => b.sc - a.sc);

    const poolSize = Math.max(Math.min(scored.length, 40), Math.ceil(scored.length * 0.55));
    const pool = scored.slice(0, poolSize);
    const availSpan = Math.max(1, Math.hypot(maxX - minX, maxY - minY));
    const totalExpected = this.empires.length + slots;
    const idealSpacing = Math.max(28, availSpan / Math.max(1.35, totalExpected * 0.92));

    const placedCoords = this.empires.map((e) => ({ x: e.capital.x, y: e.capital.y }));
    const added = [];
    const relaxMults = [1.0, 0.80, 0.62, 0.45, 0.25, 0.08, 0];

    const pickWeighted = (items) => {
      let totalW = 0;
      for (const it of items) totalW += it.w;
      if (totalW <= 0) return items[Math.floor(Math.random() * items.length)].c;
      let r = Math.random() * totalW;
      for (const it of items) {
        r -= it.w;
        if (r <= 0) return it.c;
      }
      return items[items.length - 1].c;
    };

    for (let sIdx = 0; sIdx < slots; sIdx++) {
      let chosen = null;
      if (placedCoords.length === 0) {
        const weighted = pool.map((c) => ({ c, w: Math.pow(Math.max(0.05, c.sc + 0.15), 2) }));
        chosen = pickWeighted(weighted);
      } else {
        for (const mult of relaxMults) {
          const thresh = mult > 0 ? Math.max(mult <= 0.25 ? 8 : 16, idealSpacing * mult) : 1;
          const qualified = [];
          for (const c of pool) {
            let dMin = Infinity;
            for (const pt of placedCoords) {
              const d = Math.hypot(pt.x - c.x, pt.y - c.y);
              if (d < dMin) dMin = d;
            }
            if (dMin >= thresh) {
              const w = Math.pow(Math.max(1, dMin), 2.2) * Math.pow(Math.max(0.05, c.sc + 0.15), 1.4);
              qualified.push({ c, w });
            }
          }
          if (qualified.length > 0) {
            chosen = pickWeighted(qualified);
            break;
          }
        }
      }
      if (!chosen) break;
      const emp = this.addEmpire(chosen.x, chosen.y);
      if (emp) {
        added.push(emp);
        placedCoords.push({ x: emp.capital.x, y: emp.capital.y });
      }
    }
    if (added.length > 0) {
      const mid = added[0];
      this.logEvent(
        "diplomacy",
        uiText("Natural civilization cradles seeded: {count}", { count: added.length }),
        mid.capital.x,
        mid.capital.y,
      );
    }
    return added;
  }

  importVaultLandmarks(landmarks, mode = "ruins") {
    if (!Array.isArray(landmarks) || landmarks.length === 0) {
      return { capitalsAdded: 0, ruinsAdded: 0 };
    }
    const ruinDupR = Math.max(4, Math.round(14 / Math.max(0.5, this.cellKm)));
    let capitalsAdded = 0;
    let ruinsAdded = 0;

    // Sort active capitals first if importing as capitals
    const ordered = landmarks.slice().sort((a, b) => {
      const aCap = (a.kind === "capital" || a.archetype === "planned_capital") ? 0 : 1;
      const bCap = (b.kind === "capital" || b.archetype === "planned_capital") ? 0 : 1;
      if (aCap !== bCap) return aCap - bCap;
      return (b.peak_pop || 0) - (a.peak_pop || 0);
    });

    for (const lm of ordered) {
      const lat = Number(lm.lat);
      const lon = Number(lm.lon);
      if (!Number.isFinite(lat) || !Number.isFinite(lon)) continue;
      const pt = this.latLonToPixel(lat, lon);
      if (!pt.inBounds) continue;
      const px = Math.max(4, Math.min(this.W - 5, Math.round(pt.x)));
      const py = Math.max(4, Math.min(this.H - 5, Math.round(pt.y)));
      if (this.water[py * this.W + px] >= 3) continue;

      const gi = this.toGraphIdx(px, py);
      const lmName = String(lm.name || "").trim() || this._genTownName(gi);
      const setId = `set-${gi}`;
      this.registerEntityName(setId, "settlement", lmName);

      const isPriorCap = lm.kind === "capital" || lm.archetype === "planned_capital";
      if (mode === "capitals" && isPriorCap && this.empires.length < MAX_EMPIRES) {
        const minCapDist = Math.max(18, Math.min(this.W, this.H) * 0.14);
        const tooClose = this.empires.some((e) => Math.hypot(e.capital.x - px, e.capital.y - py) < minCapDist);
        if (!tooClose) {
          const emp = this.addEmpire(px, py);
          if (emp) {
            this.renameEntity(setId, lmName);
            if (lm.empire_name) this.renameEntity(emp.entityId, String(lm.empire_name));
            capitalsAdded++;
            continue;
          }
        }
      }

      const dup = this.ruins.some((r) => r.gi === gi || Math.hypot(r.x - px, r.y - py) <= ruinDupR);
      if (!dup) {
        this.ruins.push({
          id: `ruin-vault-${gi}-${this.ruins.length}`,
          entityId: setId,
          name: lmName,
          gi,
          x: px,
          y: py,
          lat: +lat.toFixed(4),
          lon: +lon.toFixed(4),
          archetype: lm.archetype || "market_hub",
          peakPop: Math.max(800, Number(lm.peak_pop || lm.pop || 2500)),
          diedYear: 0,
          foundedYear: Math.min(0, Number(lm.world_year_start || 0)),
          popHistory: [{ year: 0, pop: Math.max(800, Number(lm.peak_pop || 2500)) }],
        });
        ruinsAdded++;
      }
    }

    if (ruinsAdded > 0 || capitalsAdded > 0) {
      if (this.ruins.length > 100) this.ruins = this.ruins.slice(-100);
      const firstPt = this.ruins[this.ruins.length - 1] || this.empires[this.empires.length - 1]?.capital;
      if (firstPt) {
        this.logEvent(
          "diplomacy",
          uiText("Surveyed the legacy of earlier eras (existing capitals: {capitals}, ancient ruins: {ruins})", { capitals: capitalsAdded, ruins: ruinsAdded }),
          firstPt.x,
          firstPt.y,
        );
      }
      this.classifySettlements();
    }
    return { capitalsAdded, ruinsAdded };
  }

  _stepArmies() {
    const warById = new Map(this.pressures.wars.map((w) => [w.id, w]));
    const remaining = [];

    for (const army of this.armies) {
      const emp = army.empId >= 0 ? this.empires[army.empId] : null;
      const tier = TECH_TIERS[emp ? emp.techTier : 0];
      const war = warById.get(army.warId);

      // Route shattered or post-war armies back home (or disband raider hosts)
      if (army.state !== "returning" && (!war || army.strength < army.initialStrength * 0.22)) {
        if (army.homeGi < 0) continue;
        army.state = "returning";
        army.path = this._computeArmyPath(this.toGraphIdx(army.x, army.y), army.homeGi, emp);
        army.pathIdx = army.path.length > 1 ? 1 : 0;
      }

      if (army.state === "marching" || army.state === "returning") {
        let tx = army.state === "returning" ? army.originX : army.targetX;
        let ty = army.state === "returning" ? army.originY : army.targetY;
        if (army.path && army.pathIdx < army.path.length) {
          const wp = this.toPixelCoords(army.path[army.pathIdx]);
          if (Math.hypot(wp.x - army.x, wp.y - army.y) <= 2.5 && army.pathIdx < army.path.length - 1) {
            army.pathIdx++;
          }
          const curWp = this.toPixelCoords(army.path[army.pathIdx]);
          tx = curWp.x;
          ty = curWp.y;
        }
        const dx = tx - army.x;
        const dy = ty - army.y;
        const dist = Math.hypot(dx, dy);
        const speedKm = [7.5, 11.5, 18.0, 26.0][tier.id] || 7.5;
        const fric = this._pixelFriction(army.x, army.y, tier, emp);
        const stepPx = Math.max(0.6, Math.min(8.0, (speedKm / Math.max(0.35, fric)) / Math.max(0.25, this.cellKm)));
        if (dist > 0.05) {
          const move = Math.min(dist, stepPx);
          army.x += (dx / dist) * move;
          army.y += (dy / dist) * move;
          army.heading = Math.atan2(dy, dx);
        }

        // Road resupply vs wilderness foraging & march attrition
        const gi = this.toGraphIdx(army.x, army.y);
        const onFriendlyRoad = Boolean(emp?.nodeRoadBonus && emp.nodeRoadBonus[gi] >= 0.15);
        if (onFriendlyRoad) {
          army.supply = Math.min(1.0, army.supply + 0.03);
        } else {
          army.supply = Math.max(0.15, army.supply - (0.008 + (this.gWilderness?.[gi] || 0) * 0.015));
        }
        if (army.supply < 0.45) {
          army.strength = Math.max(40, Math.round(army.strength * 0.992));
        }

        if (army.state === "marching") {
          const atEnd = !army.path || (army.pathIdx >= army.path.length - 1 && dist <= stepPx + 1.5);
          const distGoal = Math.hypot(army.x - army.targetX, army.y - army.targetY);
          if (atEnd || distGoal <= Math.max(12, (war?.r || 28) * 0.65)) {
            army.state = "fighting";
          }
        } else if (army.state === "returning") {
          const atHome = Math.hypot(army.x - army.originX, army.y - army.originY) <= Math.max(8, stepPx + 2);
          if (atHome) {
            const mem = this.townMemory.get(army.homeGi);
            const dead = Math.max(0, army.initialStrength - army.strength);
            if (mem) mem.pop = Math.max(150, mem.pop - dead);
            if (dead > 0 && army.homeGi >= 0) {
              this.townCasualties.set(army.homeGi, (this.townCasualties.get(army.homeGi) || 0) + dead);
            }
            continue; // disbanded back into town
          }
        }
      }
      remaining.push(army);
    }

    // Combat pass among fighting armies sharing the same war
    const survivors = [];
    const warsWithCombat = new Set();
    for (const army of remaining) {
      if (army.state !== "fighting") {
        survivors.push(army);
        continue;
      }
      const war = warById.get(army.warId);
      const emp = army.empId >= 0 ? this.empires[army.empId] : null;
      const tierId = emp ? emp.techTier : 0;
      if (war) {
        const jx = army.x + (Math.random() - 0.5) * 3.0;
        const jy = army.y + (Math.random() - 0.5) * 3.0;
        const dFront = Math.hypot(jx - war.x, jy - war.y);
        const maxR = Math.max(8, (war.r || 28) * 0.5);
        if (dFront <= maxR) {
          army.x = jx;
          army.y = jy;
        } else {
          army.x = war.x + ((jx - war.x) / dFront) * maxR;
          army.y = war.y + ((jy - war.y) / dFront) * maxR;
        }
      }

      const ownPow = army.strength * (1 + tierId * 0.25) * (0.55 + 0.45 * army.supply);
      let enemyPow = 0;
      for (const other of remaining) {
        if (other !== army && other.warId === army.warId && other.empId !== army.empId && other.state === "fighting") {
          const oEmp = other.empId >= 0 ? this.empires[other.empId] : null;
          const oTier = oEmp ? oEmp.techTier : 0;
          enemyPow += other.strength * (1 + oTier * 0.25) * (0.55 + 0.45 * other.supply);
        }
      }

      if (enemyPow > 0) {
        warsWithCombat.add(army.warId);
        const ratio = Math.max(0.4, Math.min(2.5, enemyPow / Math.max(1, ownPow)));
        const lossRate = 0.012 + 0.018 * Math.min(1.3, ratio * 0.65);
        army.strength = Math.max(0, Math.round(army.strength * (1 - lossRate)));
      } else {
        army.strength = Math.max(0, Math.round(army.strength * 0.994));
        if (war) war.untilYear -= 0.06;
      }

      if (army.strength <= 0) {
        if (army.homeGi >= 0) {
          const mem = this.townMemory.get(army.homeGi);
          if (mem) mem.pop = Math.max(150, mem.pop - army.initialStrength);
          this.townCasualties.set(army.homeGi, (this.townCasualties.get(army.homeGi) || 0) + army.initialStrength);
        }
        continue;
      }
      if (army.strength < army.initialStrength * 0.22) {
        if (army.homeGi < 0) continue;
        army.state = "returning";
        army.path = this._computeArmyPath(this.toGraphIdx(army.x, army.y), army.homeGi, emp);
        army.pathIdx = army.path.length > 1 ? 1 : 0;
      }
      survivors.push(army);
    }

    // Decisive victory Check & Siege Conquest Progression
    const pendingCollapses = [];
    for (const warId of warsWithCombat) {
      const war = warById.get(warId);
      if (!war) continue;
      const activeSides = new Set(survivors.filter((a) => a.warId === warId && a.state !== "returning").map((a) => a.empId));
      if (activeSides.size <= 1) {
        war.untilYear = Math.min(war.untilYear, this.year + 1);
      }
    }

    for (const war of this.pressures.wars) {
      if (war.kind === "civil") {
        const hasRebel = survivors.some((a) => a.warId === war.id && a.empId === -1 && a.state !== "returning");
        const hasLoyalFighting = survivors.some((a) => a.warId === war.id && a.empId >= 0 && a.state === "fighting");
        if (!hasRebel && hasLoyalFighting) war.loyalistWon = true;
        continue;
      }
      if (war.kind !== "rival") continue;
      war.captureProgress = war.captureProgress || {};
      const fighters = survivors.filter((a) => a.warId === war.id && a.state === "fighting" && a.empId >= 0);
      const fightingSides = Array.from(new Set(fighters.map((a) => a.empId)));
      if (fightingSides.length === 1) {
        const winId = fightingSides[0];
        war.captureProgress[winId] = (war.captureProgress[winId] || 0) + 0.15;
        if (war.captureProgress[winId] >= 1.0) {
          war.captureProgress[winId] = 0;
          const winEmp = this.empires[winId];
          const loseId = war.empA === winId ? war.empB : war.empA;
          const loseEmp = this.empires[loseId];
          if (winEmp && loseEmp) {
            const maxSiegeR = Math.max(war.r * 1.8, 76);
            let targetTown = null;
            let bestDist = maxSiegeR;
            for (const t of this.settlements) {
              if (t.empireId !== loseId) continue;
              const d = Math.hypot(t.x - war.x, t.y - war.y);
              if (d <= bestDist) { bestDist = d; targetTown = t; }
            }
            if (targetTown) {
              if (targetTown.archetype === "planned_capital") {
                pendingCollapses.push({ loseEmp, winEmp });
                war.untilYear = this.year;
              } else {
                this._transferTerritory(winEmp, loseEmp, targetTown.x, targetTown.y, 32);
                const tRef = targetTown.entityId || `set-${targetTown.gi}`;
                this.logEvent("conquest", uiText("{win} conquers {town} from {lose}"), targetTown.x, targetTown.y, {
                  refs: { win: winEmp.entityId, lose: loseEmp.entityId, town: tRef },
                  empireIds: [winEmp.id, loseEmp.id],
                });
                war.untilYear = Math.min(war.untilYear, this.year + 2);
                this.classifySettlements();
              }
            }
          }
        }
      } else if (fightingSides.length > 1) {
        for (const k of Object.keys(war.captureProgress)) {
          war.captureProgress[k] = Math.max(0, war.captureProgress[k] - 0.04);
        }
      }
    }

    this.armies = survivors;
    for (const { loseEmp, winEmp } of pendingCollapses) {
      if (this.empires.includes(loseEmp) && this.empires.includes(winEmp)) {
        this._collapseOrAnnexEmpire(loseEmp, winEmp);
      }
    }
  }

  _createRuler(emp, govId = "chiefdom", isFounder = false, prevDynasty = null, seedOffset = 0) {
    const gov = GOVERNANCE_TYPES[govId] || GOVERNANCE_TYPES.chiefdom;
    const rid = `rul-${++this._rulUid}`;
    const seed = this._rulUid * 131 + emp.capital.gi + this.year + seedOffset;
    const name = this.registerEntityName(rid, "ruler", this._genRulerName(seed));
    const hereditary = govId === "autocracy" || govId === "chiefdom";
    const dynasty = (hereditary && prevDynasty && !isFounder)
      ? prevDynasty
      : this._genDynastyName(seed + 41);
    const t1 = RULER_TRAITS[Math.abs(seed) % RULER_TRAITS.length];
    const t2 = RULER_TRAITS[Math.abs(seed + 3) % RULER_TRAITS.length];
    const traits = t1 === t2 ? [t1] : [t1, t2];
    const span = gov.reignMin + Math.floor(Math.random() * (gov.reignMax - gov.reignMin + 1));
    return {
      id: rid,
      name,
      title: gov.rulerTitle,
      dynasty,
      traits,
      startYear: this.year,
      expectedEndYear: this.year + span,
    };
  }

  _endRulerReign(emp, newGovId = null, reason = uiText("term ended"), forceNewDynasty = false) {
    const govId = newGovId || emp.governance || "chiefdom";
    const old = emp.ruler;
    if (old) {
      emp.reignHistory = emp.reignHistory || [];
      emp.reignHistory.push({
        id: old.id,
        name: this.getEntityName(old.id, old.name),
        title: old.title,
        dynasty: old.dynasty,
        governance: emp.governance,
        traits: (old.traits || []).slice(),
        startYear: old.startYear,
        endYear: this.year,
        reason,
      });
      if (emp.reignHistory.length > 40) emp.reignHistory.shift();
    }
    emp.governance = govId;
    emp.ruler = this._createRuler(emp, govId, forceNewDynasty, forceNewDynasty ? null : old?.dynasty);
    this.logEvent(
      "governance",
      uiText("{ruler} ({title}, {dynasty}) takes power in {emp} ({reason})", {
        title: uiText(emp.ruler.title),
        dynasty: emp.ruler.dynasty,
        reason,
      }),
      emp.capital.x,
      emp.capital.y,
      { refs: { ruler: emp.ruler.id, emp: emp.entityId }, empireIds: [emp.id] },
    );
  }

  _updateEmpireEthos(emp) {
    const ethos = [];
    const empTowns = this.settlements.filter((t) => t.empireId === emp.id);
    const ports = empTowns.filter((t) => t.waterKind === 4 || t.archetype === "break_of_bulk").length;
    const s = emp.stats || {};
    const traits = emp.ruler?.traits || [];
    const warCnt = this.pressures.wars.filter((w) => w.empA === emp.id || w.empB === emp.id || w.empId === emp.id).length;

    if (ports >= 1 && ((s.fish || 0) >= 0.4 || emp.governance === "merchant_republic")) ethos.push("Maritime");
    if ((s.metal || 0) + (s.coal || 0) >= 1.2 || empTowns.some((t) => t.archetype === "processing")) ethos.push("Metallurgical");
    if ((s.food || 0) >= 1.5 || empTowns.filter((t) => t.archetype === "market_hub").length >= 2) ethos.push("Agrarian");
    if ((s.tradeIncome || 0) > 0.15 || emp.governance === "merchant_republic" || traits.includes("Merchant-Prince")) ethos.push("Mercantile");
    if (emp.governance === "theocracy" || traits.includes("Pious") || this.plannedSites.some((p) => p.archetype === "pilgrimage")) ethos.push("Devout");
    if (emp.temperament === "Hostile" || emp.temperament === "Expansionist" || warCnt >= 1 || traits.includes("Belligerent")) ethos.push("Militaristic");
    if (traits.includes("Builder") || traits.includes("Vain") || (s.capitalQoL || 1) >= 1.45) ethos.push("Monumental");

    const allUnaware = this.empires.length > 1 && this.empires.every((o) => o.id === emp.id || !this.getRelation(emp.id, o.id)?.contacted);
    if (allUnaware && (s.ratios?.bottleneck ?? 1) >= 0.95) ethos.push("Insular");

    if (ethos.length === 0) ethos.push("Agrarian");
    emp.ethos = ethos.slice(0, 3);
  }

  _stepGovernanceAndRulers() {
    for (const emp of this.empires) {
      if (!emp.ruler) emp.ruler = this._createRuler(emp, emp.governance || "chiefdom", true);
      this._updateEmpireEthos(emp);

      // 1) Scheduled succession / election
      if (this.year >= emp.ruler.expectedEndYear) {
        const g = emp.governance || "chiefdom";
        const rsn = (g === "merchant_republic" || g === "federal_commonwealth") ? uiText("elected mandate") : uiText("succession");
        this._endRulerReign(emp, g, rsn, g === "merchant_republic" || g === "federal_commonwealth");
      }

      // 2) Organic governance evolution (at least 24 years between transitions)
      if (this.year - (emp.govChangedYear ?? 0) < 24) continue;
      const empTowns = this.settlements.filter((t) => t.empireId === emp.id);
      const s = emp.stats || {};
      const ports = empTowns.filter((t) => this._isPortTown(t)).length;
      const highUnrestCount = empTowns.filter((t) => (t.unrest || 0) >= 0.55).length;
      const activeWars = this.pressures.wars.filter((w) => w.empA === emp.id || w.empB === emp.id || w.empId === emp.id).length;
      const traits = emp.ruler?.traits || [];
      let nextGov = null;
      let reason = "";

      if (emp.governance === "chiefdom" && this.year >= 24 && empTowns.length >= 3) {
        if ((s.tradeIncome || 0) >= 0.12 || (ports >= 1 && (traits.includes("Merchant-Prince") || emp.ethos.includes("Maritime") || (s.selfSuff ?? 1) < 0.85))) {
          nextGov = "merchant_republic"; reason = uiText("rise of merchant guilds");
        } else if (empTowns.length >= 6 && (traits.includes("Reformer") || highUnrestCount >= 2)) {
          nextGov = "federal_commonwealth"; reason = uiText("constitutional covenant");
        } else if (emp.temperament === "Expansionist" || emp.temperament === "Hostile" || activeWars >= 1 || traits.includes("Belligerent") || traits.includes("Vain") || empTowns.length >= 7) {
          nextGov = "autocracy"; reason = uiText("wartime centralization");
        } else if (traits.includes("Pious") && (emp.ethos.includes("Devout") || this.pois.some((p) => p.empId === emp.id && p.type === "great_sanctuary") || Math.random() < 0.35)) {
          nextGov = "theocracy"; reason = uiText("conclave consolidation");
        } else if (emp.techTier >= 1) {
          nextGov = "autocracy"; reason = uiText("court consolidation");
        }
      } else if (emp.governance === "autocracy") {
        if (emp.techTier >= 1 && (highUnrestCount >= 2 || this.organizations.some((o) => o.empId === emp.id && o.type === "reformist_assembly"))) {
          nextGov = "federal_commonwealth"; reason = uiText("constitutional reform");
        } else if ((s.tradeIncome || 0) >= 0.25 && activeWars === 0 && (traits.includes("Reformer") || traits.includes("Merchant-Prince") || ports >= 2)) {
          nextGov = "merchant_republic"; reason = uiText("mercantile charter transition");
        }
      } else if (emp.governance === "merchant_republic") {
        if (activeWars >= 2 && (s.ratios?.food ?? 1) < 0.78) {
          nextGov = "autocracy"; reason = uiText("emergency war dictatorship");
        } else if (empTowns.length >= 10 && emp.techTier >= 1) {
          nextGov = "federal_commonwealth"; reason = uiText("federal expansion");
        }
      } else if (emp.governance === "theocracy") {
        if ((emp.techTier >= 1 && (highUnrestCount >= 2 || empTowns.length >= 14 || traits.includes("Reformer"))) || ((s.tradeIncome || 0) >= 0.35 && emp.techTier >= 1)) {
          nextGov = "federal_commonwealth"; reason = uiText("secular civic reform");
        } else if ((activeWars >= 2 || (emp.temperament === "Hostile" && activeWars >= 1)) && (traits.includes("Belligerent") || traits.includes("Vain"))) {
          nextGov = "autocracy"; reason = uiText("royal secularization");
        } else if (ports >= 2 && (traits.includes("Merchant-Prince") || (s.tradeIncome || 0) >= 0.25)) {
          nextGov = "merchant_republic"; reason = uiText("burgher charter");
        }
      } else if (emp.governance === "federal_commonwealth") {
        if ((s.ratios?.food ?? 1) < 0.62 && activeWars >= 2) {
          nextGov = "autocracy"; reason = uiText("crisis strongman seizure");
        }
      }

      if (nextGov && nextGov !== emp.governance) {
        emp.govChangedYear = this.year;
        this._endRulerReign(emp, nextGov, reason, true);
        if (nextGov === "federal_commonwealth" || nextGov === "merchant_republic") {
          for (const t of empTowns) {
            const key = `${emp.id}:${t.gi}`;
            if (this.civilRebellion.has(key)) this.civilRebellion.set(key, Math.max(0, this.civilRebellion.get(key) * 0.35));
            this.pacifiedUntil.set(t.gi, Math.max(this.pacifiedUntil.get(t.gi) || 0, this.year + 18));
          }
        }
      }
    }
  }

  _stepOrganizations() {
    if (this.organizations.length >= 10) return;
    for (const emp of this.empires) {
      const empOrgs = this.organizations.filter((o) => o.empId === emp.id);
      if (empOrgs.length >= 2) continue;
      const restless = this.settlements.filter((t) =>
        t.empireId === emp.id &&
        t.archetype !== "planned_capital" &&
        ((t.unrest || 0) >= 0.42 || (t.satisfaction ?? 1) < 0.74) &&
        !empOrgs.some((o) => o.memberTownGis.includes(t.gi))
      );
      if (restless.length >= 2 || ((emp.civilWarCount || 0) >= 1 && restless.length >= 1)) {
        const lead = restless[0];
        const supTotal = restless.reduce((sum, t) => sum + (this.suppressedHubs.get(`${emp.id}:${t.gi}`) || 0), 0);
        let typeId = "peasant_commune";
        if (supTotal >= 1 || ((emp.civilWarCount || 0) >= 2 && Math.random() < 0.42)) typeId = "militant_brotherhood";
        else if ((emp.governance === "autocracy" || emp.governance === "theocracy") && (emp.techTier >= 1 || restless.length >= 2)) typeId = "reformist_assembly";
        else if (restless.some((t) => t.archetype === "market_hub" || t.archetype === "break_of_bulk" || t.waterKind === 4)) typeId = "free_guild";

        const meta = ORG_TYPES[typeId];
        const orgId = `org-${++this._orgUid}`;
        const leadName = this.getEntityName(lead.entityId || `set-${lead.gi}`, this._genTownName(lead.gi));
        const orgName = this.registerEntityName(orgId, "organization", uiText("{town} {organization}", { town: leadName, organization: uiText(meta.name) }));
        const durationYears = 32;
        this.organizations.push({
          id: orgId,
          empId: emp.id,
          type: typeId,
          name: orgName,
          desc: uiText(meta.desc),
          formedYear: this.year,
          durationYears,
          expiresYear: this.year + durationYears,
          strength: 1.0,
          memberTownGis: restless.slice(0, 4).map((t) => t.gi),
        });
        this.logEvent("organization", uiText("{org} bands together across {emp} ({lead})"), lead.x, lead.y, {
          refs: { org: orgId, emp: emp.entityId, lead: lead.entityId || `set-${lead.gi}` },
          empireIds: [emp.id],
        });
      }
    }
  }

  _stepPOIs() {
    for (const poi of this.pois) {
      const emp = this.empires[poi.empId];
      if (!emp) continue;
      if (poi.status === "building") {
        const bot = emp.stats?.ratios?.bottleneck ?? 1.0;
        const speed = bot >= 0.90 ? 0.18 : 0.11;
        poi.progress = Math.min(1.0, +(poi.progress + speed).toFixed(2));
        if (poi.vanity && bot < 0.88) {
          const key = `${emp.id}:${poi.gi}`;
          this.civilRebellion.set(key, (this.civilRebellion.get(key) || 0) + 0.12);
        }
        if (poi.progress >= 1.0) {
          poi.status = "completed";
          poi.completedYear = this.year;
          if (poi.type === "planned_hub" && !this.plannedSites.some((s) => s.gi === poi.gi)) {
            this.plannedSites.push({ id: poi.id, x: poi.x, y: poi.y, gi: poi.gi, archetype: "planned_capital" });
          }
          this.logEvent("poi", uiText("{emp} completes {poi} in {town}"), poi.x, poi.y, {
            refs: { emp: emp.entityId, poi: poi.id, town: `set-${poi.gi}` },
            empireIds: [emp.id],
          });
        }
      }
    }

    if (this.pois.length >= 36) return;
    for (const emp of this.empires) {
      const empPois = this.pois.filter((p) => p.empId === emp.id);
      const maxEmpPois = 3 + Math.min(3, Math.floor(this.year / 250)) + (emp.techTier || 0);
      if (empPois.length >= maxEmpPois || empPois.some((p) => p.status === "building")) continue;
      if (this.year - (emp.lastPoiYear ?? -100) < 35) continue;
      const traits = emp.ruler?.traits || [];
      const surplus = emp.stats?.surplus ?? 0;
      const wantsVanity = traits.includes("Vain") || (traits.includes("Builder") && surplus > 1.5);
      if (surplus < 2.5 && !wantsVanity) continue;
      if (Math.random() > (wantsVanity ? 0.35 : 0.18)) continue;

      const empTowns = this.settlements.filter((t) => t.empireId === emp.id && !empPois.some((p) => p.gi === t.gi));
      if (empTowns.length === 0) continue;
      const ethos = emp.ethos || [];
      let typeKey = "grand_monument";
      if (traits.includes("Vain") && surplus < 4.0) typeKey = "grand_monument";
      else if (traits.includes("Builder") && surplus >= 3.5 && empTowns.some((t) => t.population >= 3000 && t.archetype !== "planned_capital")) typeKey = "planned_hub";
      else if (ethos.includes("Maritime") && empTowns.some((t) => this._isPortTown(t))) typeKey = "grand_harbor";
      else if (ethos.includes("Devout")) typeKey = "great_sanctuary";
      else if (ethos.includes("Metallurgical") || ethos.includes("Militaristic")) typeKey = "iron_citadel";
      else if (ethos.includes("Agrarian")) typeKey = "great_aqueduct";

      const meta = POI_TYPES[typeKey];
      let target = empTowns.find((t) =>
        (typeKey === "grand_harbor" && this._isPortTown(t)) ||
        (typeKey === "planned_hub" && t.archetype !== "planned_capital" && t.population >= 2500)
      ) || empTowns[0];

      const poiId = `poi-${++this._poiUid}`;
      const townRef = target.entityId || `set-${target.gi}`;
      const townName = this.registerEntityName(townRef, "settlement", target.name || this._genTownName(target.gi));
      const poiName = this.registerEntityName(poiId, "poi", uiText("{town} {wonder}", { town: townName, wonder: uiText(meta.name) }));
      this.pois.push({
        id: poiId,
        type: typeKey,
        name: poiName,
        empId: emp.id,
        gi: target.gi,
        x: target.x,
        y: target.y,
        vanity: meta.vanity,
        color: meta.color,
        status: "building",
        progress: 0.20,
        startedYear: this.year,
        completedYear: null,
      });
      emp.lastPoiYear = this.year;
      this.logEvent("poi", uiText("{emp} breaks ground on {poi} at {town}"), target.x, target.y, {
        refs: { emp: emp.entityId, poi: poiId, town: townRef },
        empireIds: [emp.id],
      });
    }
  }

  negotiateTownRelief(empId, gi) {
    const emp = this.empires[empId];
    if (!emp) return false;
    const key = `${empId}:${gi}`;
    this.civilRebellion.set(key, Math.max(0, (this.civilRebellion.get(key) || 0) - 0.55));
    this.pacifiedUntil.set(gi, this.year + 20);
    const townRef = `set-${gi}`;
    const pos = this.toPixelCoords(gi);
    this.registerEntityName(townRef, "settlement", this._genTownName(gi));
    this.logEvent("governance", uiText("{emp} grants a charter and relief to {town}"), pos.x, pos.y, {
      refs: { emp: emp.entityId, town: townRef },
      empireIds: [emp.id],
    });
    this.classifySettlements();
    return true;
  }

  evaluateOrgDecision(org) {
    const emp = this.empires[org?.empId];
    if (!emp || !org) {
      return { action: "integrate", bodyName: "Council", score: 0, factors: [] };
    }
    const govKey = emp.governance || "chiefdom";
    const gov = GOVERNANCE_TYPES[govKey] || GOVERNANCE_TYPES.chiefdom;
    const temp = emp.temperament || "Neutral";
    const traits = emp.ruler?.traits || [];
    const ethos = emp.ethos || [];
    const contribs = [];
    const add = (w, label) => {
      if (Math.abs(w) >= 0.01) contribs.push({ w, label });
    };

    // 1. Governance style baseline
    if (govKey === "federal_commonwealth") add(0.42, uiText(gov.name));
    else if (govKey === "merchant_republic") add(0.36, uiText(gov.name));
    else if (govKey === "chiefdom") add(0.04, uiText(gov.name));
    else if (govKey === "theocracy") {
      if (org.type === "peasant_commune" && ethos.includes("Agrarian")) add(0.16, uiText("Agrarian conclave"));
      else add(-0.16, uiText(gov.name));
    } else if (govKey === "autocracy") {
      add(org.type === "reformist_assembly" && !traits.includes("Reformer") ? -0.44 : -0.28, uiText(gov.name));
    }

    // 2. Empire temperament
    if (temp === "Mercantile") add(0.26, uiText("Mercantile"));
    else if (temp === "Defensive") add(0.14, uiText("Defensive"));
    else if (temp === "Opportunistic") add(0.06, uiText("Opportunistic"));
    else if (temp === "Expansionist") add(-0.16, uiText("Expansionist"));
    else if (temp === "Hostile") add(-0.32, uiText("Hostile"));

    // 3. Ruler outlook & cultural ethos
    if (traits.includes("Reformer")) add(0.38, uiText("Reformer"));
    if (traits.includes("Merchant-Prince")) add(0.22, uiText("Merchant-Prince"));
    if (traits.includes("Builder")) add(0.10, uiText("Builder"));
    if (traits.includes("Isolationist")) add(0.10, uiText("Isolationist"));
    if (traits.includes("Vain")) add(-0.20, uiText("Vain"));
    if (traits.includes("Belligerent")) add(-0.34, uiText("Belligerent"));
    if (ethos.includes("Mercantile") && temp !== "Mercantile") add(0.12, uiText("Mercantile ethos"));
    if (ethos.includes("Militaristic")) add(-0.18, uiText("Militaristic"));

    // 4. Situational pragmatism & movement character
    if (org.type === "free_guild") add(0.14, uiText("Trade guild"));
    else if (org.type === "peasant_commune") add(0.06, uiText("Agrarian commune"));
    else if (org.type === "militant_brotherhood") add(-0.24, uiText("Armed underground"));

    const activeWars = this.pressures.wars.filter((w) => w.empA === emp.id || w.empB === emp.id || w.empId === emp.id).length;
    if (activeWars >= 1 && !(traits.includes("Belligerent") && temp === "Hostile")) {
      add(0.20, uiText("Avoiding a war on two fronts"));
    }
    if ((emp.stats?.ratios?.food ?? 1) < 0.78) {
      add(0.15, uiText("Famine relief"));
    }

    const score = +contribs.reduce((s, c) => s + c.w, 0).toFixed(2);
    const action = score >= 0 ? "integrate" : "suppress";
    const aligned = contribs
      .filter((c) => (action === "integrate" ? c.w > 0 : c.w < 0))
      .sort((a, b) => Math.abs(b.w) - Math.abs(a.w))
      .slice(0, 3)
      .map((c) => c.label);

    return { action, bodyName: gov.bodyName, score, factors: aligned };
  }

  getRegionalCapitalRelation(town) {
    const emp = this.empires[town?.empireId];
    if (!emp || !town) return { score: 0, stance: "Strained", factors: [] };
    let score = 12;
    const factors = [];
    const sat = town.satisfaction ?? 1.0;
    const satDelta = Math.round((sat - 0.82) * 85);
    score += satDelta;
    if (sat >= 0.92) factors.push(uiText("Needs well met"));
    else if (sat < 0.74) factors.push(uiText("Unmet local needs"));

    const unr = town.unrest || 0;
    if (unr > 0.05) {
      score -= Math.round(unr * 65);
      if (unr >= 0.35) factors.push(uiText("High unrest"));
    }

    const supCnt = this.suppressedHubs.get(`${emp.id}:${town.gi}`) || 0;
    if (supCnt > 0) {
      score -= supCnt * 24;
      factors.push(uiText("Suppressed {count}×", { count: supCnt }));
    }

    if ((this.pacifiedUntil.get(town.gi) || 0) > this.year) {
      score += 20;
      factors.push(uiText("Active charter"));
    }

    const conn = town.connFactor ?? 0.6;
    if (conn >= 0.68) {
      score += 12;
      factors.push(uiText("Strong trunk road"));
    } else if (conn < 0.35) {
      score -= 12;
      factors.push(uiText("Weak capital link"));
    }

    const dCapKm = town.secession?.distanceKm ?? Math.round(Math.hypot(town.x - emp.capital.x, town.y - emp.capital.y) * this.cellKm);
    const reachKm = emp.stats?.reachKm || 220;
    if (dCapKm > reachKm * 1.15) {
      score -= 18;
      factors.push(uiText("Beyond capital reach"));
    }

    const govKey = emp.governance || "chiefdom";
    if (govKey === "federal_commonwealth") { score += 18; factors.push(uiText("Federal ties")); }
    else if (govKey === "merchant_republic") { score += 10; }
    else if (govKey === "autocracy") { score -= 8; }

    const localOrgs = this.organizations.filter((o) => o.empId === emp.id && o.memberTownGis.includes(town.gi));
    if (localOrgs.some((o) => o.type === "militant_brotherhood")) {
      score -= 26;
      factors.push(uiText("Militant underground"));
    } else if (localOrgs.some((o) => o.type === "free_guild")) {
      score += 6;
    }

    score = Math.max(-100, Math.min(100, Math.round(score)));
    const stance = score >= 35 ? "Loyal" : score >= 15 ? "Content" : score >= -15 ? "Strained" : "Alienated";
    return { score, stance, factors: factors.slice(0, 3) };
  }

  evaluateSecessionDecision(town) {
    const emp = this.empires[town?.empireId];
    if (!emp || !town) {
      return { action: "suppress", bodyName: "Council", score: -0.2, factors: [], regionalRelation: { score: 0, stance: "Strained", factors: [] } };
    }
    const rel = this.getRegionalCapitalRelation(town);
    const govKey = emp.governance || "chiefdom";
    const gov = GOVERNANCE_TYPES[govKey] || GOVERNANCE_TYPES.chiefdom;
    const temp = emp.temperament || "Neutral";
    const traits = emp.ruler?.traits || [];
    const ethos = emp.ethos || [];
    const contribs = [];
    const add = (w, label) => {
      if (Math.abs(w) >= 0.01) contribs.push({ w, label });
    };

    if (govKey === "federal_commonwealth") add(0.26, uiText(gov.name));
    else if (govKey === "merchant_republic") add(0.20, uiText(gov.name));
    else if (govKey === "chiefdom") add(-0.06, uiText(gov.name));
    else if (govKey === "theocracy") add(-0.24, uiText(gov.name));
    else if (govKey === "autocracy") add(-0.36, uiText(gov.name));

    if (temp === "Mercantile") add(0.24, uiText("Mercantile"));
    else if (temp === "Defensive") add(0.08, uiText("Defensive"));
    else if (temp === "Expansionist") add(-0.30, uiText("Expansionist"));
    else if (temp === "Hostile") add(-0.36, uiText("Hostile"));

    if (ethos.includes("Insular")) add(0.12, uiText("Insular"));
    if (ethos.includes("Militaristic")) add(-0.16, uiText("Militaristic"));

    if (traits.includes("Reformer")) add(0.24, uiText("Reformer"));
    if (traits.includes("Isolationist")) add(0.22, uiText("Isolationist"));
    if (traits.includes("Merchant-Prince")) add(0.18, uiText("Merchant-Prince"));
    if (traits.includes("Vain")) add(-0.28, uiText("Vain"));
    if (traits.includes("Belligerent")) add(-0.34, uiText("Belligerent"));

    const dCapKm = town.secession?.distanceKm ?? Math.round(Math.hypot(town.x - emp.capital.x, town.y - emp.capital.y) * this.cellKm);
    const reachKm = emp.stats?.reachKm || 220;
    if (dCapKm > reachKm * 1.15) add(0.24, uiText("Beyond reach"));

    const activeWars = this.pressures.wars.filter((w) => w.empA === emp.id || w.empB === emp.id || w.empId === emp.id).length;
    if (activeWars >= 1) add(0.18, uiText("War strain"));
    if ((emp.stats?.ratios?.bottleneck ?? 1) < 0.80) add(0.14, uiText("Supply strain"));

    const supCnt = this.suppressedHubs.get(`${emp.id}:${town.gi}`) || 0;
    if (supCnt > 0) add(-0.22, uiText("Prior bitterness"));

    const score = +contribs.reduce((s, c) => s + c.w, 0).toFixed(2);
    // If regional relationship with Capital is positive (Content/Loyal), the hub chooses to stay as a
    // chartered Provincial Capital unless an extreme hardline regime rejects any devolution outright.
    if (rel.score >= 15 && score >= -0.45) {
      const provFactors = [`${uiText(rel.stance)} (${rel.score >= 0 ? "+" : ""}${rel.score})`, uiText(gov.name)];
      if (rel.factors[0]) provFactors.push(rel.factors[0]);
      return { action: "provincial", bodyName: gov.bodyName, score, factors: provFactors.slice(0, 3), regionalRelation: rel };
    }

    const action = (score >= 0 && this.empires.length < MAX_EMPIRES) ? "grant" : "suppress";
    const aligned = contribs
      .filter((c) => (action === "grant" ? c.w > 0 : c.w < 0))
      .sort((a, b) => Math.abs(b.w) - Math.abs(a.w))
      .slice(0, 2)
      .map((c) => c.label);
    aligned.unshift(`${uiText(rel.stance)} (${rel.score >= 0 ? "+" : ""}${rel.score})`);

    return { action, bodyName: gov.bodyName, score, factors: aligned.slice(0, 3), regionalRelation: rel };
  }

  _stepDecisionTimers() {
    // 1. Auto-resolve expired Alternative Organization mandates
    const expiredOrgs = this.organizations.filter((o) => this.year >= (o.expiresYear ?? (o.formedYear + 32)));
    for (const org of expiredOrgs) {
      const rec = this.evaluateOrgDecision(org);
      this.resolveOrganization(org.id, rec.action, {
        auto: true,
        bodyName: rec.bodyName,
        factors: rec.factors,
      });
    }

    // 2. Auto-resolve expired Secession / Autonomy petition on the governing body's docket
    const cand = this.topSecessionCandidate;
    if (cand && cand.secession) {
      const key = `${cand.empireId}:${cand.gi}`;
      const timer = this.secessionTimers.get(key);
      if (timer && this.year >= timer.expiresYear) {
        const rec = this.evaluateSecessionDecision(cand);
        if (rec.action === "provincial") {
          this.charterProvincialCapital(cand, { auto: true, bodyName: rec.bodyName, factors: rec.factors });
        } else if (rec.action === "grant" && this.empires.length < MAX_EMPIRES) {
          this.secedeTown(cand.id, { auto: true, bodyName: rec.bodyName, factors: rec.factors });
        } else {
          this.dismissSecession(cand, { auto: true, bodyName: rec.bodyName, factors: rec.factors });
        }
      }
    }
  }

  resolveOrganization(orgId, action = "integrate", opts = {}) {
    const idx = this.organizations.findIndex((o) => o.id === orgId);
    if (idx < 0) return false;
    const org = this.organizations[idx];
    const emp = this.empires[org.empId];
    if (!emp) return false;
    // Whole sentences for each speaker: the governing body (with its
    // reasons when the docket decided) or the empire itself.
    const body = opts.auto && opts.bodyName ? uiText(opts.bodyName) : "";
    const why = opts.auto && opts.factors?.length ? opts.factors.slice(0, 2).join(" · ") : "";
    if (action === "integrate") {
      for (const gi of org.memberTownGis) {
        this.civilRebellion.set(`${emp.id}:${gi}`, 0);
        this.pacifiedUntil.set(gi, this.year + 25);
      }
      if (org.type === "reformist_assembly" && (emp.governance === "autocracy" || emp.governance === "theocracy")) {
        this._endRulerReign(emp, "federal_commonwealth", uiText("civic integration"), true);
      } else if (org.type === "free_guild" && emp.governance === "chiefdom") {
        this._endRulerReign(emp, "merchant_republic", uiText("guild charter"), true);
      }
      this.organizations.splice(idx, 1);
      const integrated = body
        ? (why
          ? uiText("{body} of {emp} integrates {org} into the civic body ({factors})", { body, factors: why })
          : uiText("{body} of {emp} integrates {org} into the civic body", { body }))
        : uiText("{emp} integrates {org} into the civic body");
      this.logEvent("governance", integrated, emp.capital.x, emp.capital.y, {
        refs: { emp: emp.entityId, org: org.id },
        empireIds: [emp.id],
      });
    } else {
      for (const gi of org.memberTownGis) {
        const key = `${emp.id}:${gi}`;
        this.suppressedHubs.set(key, (this.suppressedHubs.get(key) || 0) + 1);
        this.civilRebellion.set(key, (this.civilRebellion.get(key) || 0) + 0.45);
      }
      const pos = this.toPixelCoords(org.memberTownGis[0] ?? emp.capital.gi);
      this.organizations.splice(idx, 1);
      const crushed = body
        ? (why
          ? uiText("{body} of {emp} cracks down on {org} ({factors})", { body, factors: why })
          : uiText("{body} of {emp} cracks down on {org}", { body }))
        : uiText("{emp} cracks down on {org}");
      this.logEvent("war", crushed, pos.x, pos.y, {
        refs: { emp: emp.entityId, org: org.id },
        empireIds: [emp.id],
      });
      if (org.type === "militant_brotherhood" && this.pressureConfig?.civilWar) {
        const gi = org.memberTownGis[0];
        if (gi != null && !this.pressures.wars.some((w) => w.gi === gi)) {
          emp.civilWarCount = (emp.civilWarCount || 0) + 1;
          this._addWar({ kind: "civil", x: pos.x, y: pos.y, r: 34, untilYear: this.year + 7, frictionMult: 2.8, popDrain: 0.055, gi, empId: emp.id });
        }
      }
    }
    this.classifySettlements();
    return true;
  }

  _recordHistoryPoint() {
    this._lastHistoryYear = this.year;
    let totalPop = 0;
    const empSnap = this.empires.map((emp) => {
      const empTowns = this.settlements.filter((t) => t.empireId === emp.id);
      const pop = empTowns.reduce((s, t) => s + t.population, 0);
      totalPop += pop;
      const avgUnrest = empTowns.length
        ? +(empTowns.reduce((s, t) => s + (t.unrest || 0), 0) / empTowns.length).toFixed(2)
        : 0;
      const s = emp.stats || {};
      const econIndex = Math.round(
        100 * Math.max(0.1,
          (pop / 12000) * 0.45 +
          (s.surplus || 0) * 2.2 +
          (s.tradeIncome || 0) * 14.0 +
          (s.capitalQoL || 1) * 18.0 -
          avgUnrest * 25.0
        )
      );
      return {
        id: emp.id,
        entityId: emp.entityId,
        name: emp.name,
        color: emp.color,
        pop,
        towns: empTowns.length,
        techTier: emp.techTier,
        governance: emp.governance || "chiefdom",
        temperament: emp.temperament || "Neutral",
        foodRatio: s.ratios?.food ?? 1,
        matRatio: s.ratios?.materials ?? 1,
        fuelRatio: s.ratios?.fuel ?? 1,
        tradeIncome: +(s.tradeIncome || 0).toFixed(2),
        avgUnrest,
        deployed: s.deployedSoldiers || 0,
        econIndex,
      };
    });
    this.historySeries.push({
      year: this.year,
      totalPop,
      activeWars: this.pressures.wars.length,
      ruins: this.ruins.length,
      pois: this.pois.length,
      empires: empSnap,
    });
    if (this.historySeries.length > 250) this.historySeries.shift();
    this._historyDirty = true;
  }

  _stepPressures() {
    const cfg = this.pressureConfig;
    if (!cfg || cfg.intensity === "off" || this.empires.length === 0) return;
    const wildScale = this._pressureScale("wilderness");
    const disScale = this._pressureScale("disease");
    const famScale = this._pressureScale("famine");
    const civScale = this._pressureScale("civilWar");
    const banScale = this._pressureScale("banditWar");
    const rivScale = this._pressureScale("rivalWar");
    const natScale = this._pressureScale("disasters");
    const ethScale = this._pressureScale("ethnogenesis");

    // 1) Expire finished pressures cleanly
    const finishedPlagues = this.pressures.plagues.filter((p) => this.year >= p.untilYear);
    for (const p of finishedPlagues) this.plagueImmunity.set(p.gi, this.year + 40);
    this.pressures.plagues = this.pressures.plagues.filter((p) => this.year < p.untilYear);
    this.pressures.droughts = this.pressures.droughts.filter((d) => this.year < d.untilYear);
    this.pressures.disasters = this.pressures.disasters.filter((d) => this.year < d.untilYear);

    const activeWars = [];
    for (const w of this.pressures.wars) {
      if (this.year < w.untilYear) {
        activeWars.push(w);
        continue;
      }
      if (w.kind === "rival" && w.empA !== undefined && w.empB !== undefined) {
        const rel = this.getRelation(w.empA, w.empB);
        if (rel) {
          rel.warActive = false;
          rel.truceUntil = this.year + 15;
          rel.score = Math.max(-40, rel.score + 20);
          rel.stance = this._stanceForScore(rel.score, false);
        }
        this.logEvent("diplomacy", uiText("Truce signed (15 years of peace)"), w.x, w.y);
      } else if (w.kind === "civil") {
        const emp = this.empires[w.empId ?? 0];
        const rebelTown = this.settlements.find((t) => t.gi === w.gi && t.empireId === (w.empId ?? 0));
        if (w.gi != null) {
          this.pacifiedUntil.set(w.gi, this.year + 22);
          this.civilRebellion.delete(`${w.empId ?? 0}:${w.gi}`);
        }
        if (emp && rebelTown && !w.loyalistWon && rebelTown.population >= 1200) {
          if (this.empires.length < MAX_EMPIRES) {
            this.secedeTown(rebelTown.id, { hostile: true, force: true });
          } else {
            const defTarget = this._findBestDefectionTarget(rebelTown, emp, { force: true });
            if (defTarget) {
              this.defectTownToEmpire(rebelTown, defTarget, { reason: uiText("rebel defection") });
            } else {
              this.logEvent("war", uiText("Civil uprising quelled at {town}"), w.x, w.y, { refs: { town: `set-${w.gi}` }, empireIds: w.empId != null ? [w.empId] : [] });
            }
          }
        } else {
          this.logEvent("war", uiText("Civil uprising quelled at {town}"), w.x, w.y, { refs: { town: `set-${w.gi}` }, empireIds: w.empId != null ? [w.empId] : [] });
        }
      } else {
        this.logEvent("war", uiText("Border raiders dispersed"), w.x, w.y);
      }
    }
    this.pressures.wars = activeWars;

    // 2) Wilderness taming along roads & reclamation around abandoned ruins
    if (wildScale > 0) {
      const roadMax = new Float32Array(this.numGraphNodes);
      for (const emp of this.empires) {
        if (!emp.nodeRoadBonus) continue;
        for (let i = 0; i < this.numGraphNodes; i++) {
          if (emp.nodeRoadBonus[i] > roadMax[i]) roadMax[i] = emp.nodeRoadBonus[i];
        }
      }
      for (let i = 0; i < this.numGraphNodes; i++) {
        if (roadMax[i] > 0.15) {
          this.gWilderness[i] = Math.max(0.0, this.gWilderness[i] - 0.012 * wildScale);
        } else if (this.gWilderness[i] < this.gWildernessMax[i]) {
          this.gWilderness[i] = Math.min(this.gWildernessMax[i], this.gWilderness[i] + 0.0025 * wildScale);
        }
      }
      for (const r of this.ruins) {
        if (roadMax[r.gi] <= 0.10) {
          this.gWilderness[r.gi] = Math.min(0.95, Math.max(this.gWilderness[r.gi], 0.25) + 0.01 * wildScale);
        }
      }
    }

    // 3) Disease / Plague: sparks in dense/coastal hubs and spreads along trade trunks
    if (disScale > 0 && this.settlements.length > 0) {
      const townByGi = new Map(this.settlements.map((t) => [t.gi, t]));
      for (const p of [...this.pressures.plagues]) {
        const emp = this.empires[0];
        if (!emp) continue;
        for (const nb of this.adj[p.gi]) {
          if (emp.D[nb.eid] > 0.25 && Math.random() < 0.08 * disScale) {
            const nt = townByGi.get(nb.to);
            const imm = this.plagueImmunity.get(nb.to) || 0;
            if (nt && this.year >= imm && !this.pressures.plagues.some((q) => q.gi === nt.gi) && this.pressures.plagues.length < 5) {
              this.pressures.plagues.push({ gi: nt.gi, x: nt.x, y: nt.y, untilYear: this.year + 5, severity: +(0.05 * Math.min(1.5, 0.5 + 0.5 * disScale)).toFixed(3) });
              this.logEvent("plague", uiText("Plague spreads along trade routes to {place}", { place: (nt.name || uiText(nt.meta.name)) }), nt.x, nt.y);
              break;
            }
          }
        }
      }
      if (this.pressures.plagues.length < 3 && Math.random() < 0.032 * disScale) {
        const dense = this.settlements.filter((t) => t.population >= 3800 && this.year >= (this.plagueImmunity.get(t.gi) || 0) && !this.pressures.plagues.some((p) => p.gi === t.gi));
        if (dense.length > 0) {
          const pick = dense[Math.floor(Math.random() * dense.length)];
          const tierDrop = 1.0 - Math.min(0.60, (pick.techTier?.id || 0) * 0.18);
          this.pressures.plagues.push({
            gi: pick.gi,
            x: pick.x,
            y: pick.y,
            untilYear: this.year + 4 + Math.floor(Math.random() * 4),
            severity: +(0.058 * tierDrop * Math.min(1.55, 0.45 + 0.55 * disScale)).toFixed(3),
          });
          this.logEvent("plague", uiText("Plague outbreak in {place} (population {population})", { place: (pick.name || uiText(pick.meta.name)), population: pick.population.toLocaleString() }), pick.x, pick.y);
        }
      }
    }

    // 4) Regional Droughts biased toward higher-aridity basins
    if (famScale > 0 && this.pressures.droughts.length < 2 && Math.random() < 0.028 * famScale) {
      let bestGi = -1;
      let bestScore = -1;
      for (let k = 0; k < 16; k++) {
        const gi = Math.floor(Math.random() * this.numGraphNodes);
        if (this.gWater[gi] >= 3 || this.gFood[gi] < 0.15) continue;
        const sc = this.gAridity[gi] * 0.7 + Math.random() * 0.5;
        if (sc > bestScore) { bestScore = sc; bestGi = gi; }
      }
      if (bestGi >= 0) {
        const pos = this.toPixelCoords(bestGi);
        const dur = Math.max(3, Math.round((4 + Math.floor(Math.random() * 5)) * (0.7 + 0.3 * famScale)));
        const foodMult = +Math.max(0.22, Math.min(0.75, 0.45 - (famScale - 1.0) * 0.18)).toFixed(2);
        this.pressures.droughts.push({ x: pos.x, y: pos.y, r: 36 + Math.floor(Math.random() * 24), untilYear: this.year + dur, foodMult });
        this.logEvent("drought", uiText("{years}-year drought parches regional farmland", { years: dur }), pos.x, pos.y);
      }
    }

    // Decay lingering town war casualties
    for (const [gi, cnt] of this.townCasualties.entries()) {
      const next = cnt * 0.85;
      if (next < 15) this.townCasualties.delete(gi);
      else this.townCasualties.set(gi, next);
    }

    this._stepGovernanceAndRulers();
    this._stepOrganizations();
    this._stepPOIs();

    // 5) Civil War tension, Peaceful Resolution & Pacification Cooldowns
    if (civScale > 0 && this.pressures.wars.filter((w) => w.kind === "civil").length < 3) {
      for (const t of this.settlements) {
        if (t.archetype === "planned_capital") continue;
        const emp = this.empires[t.empireId];
        if (!emp) continue;
        if (this.year < (this.pacifiedUntil.get(t.gi) || 0)) continue;
        const dCapKm = Math.hypot(t.x - emp.capital.x, t.y - emp.capital.y) * this.cellKm;
        if (dCapKm < 95) continue;
        let effAdminKm = dCapKm;
        for (const pc of this.provincialCapitals.values()) {
          if (pc.empId === emp.id) {
            const dProvKm = Math.hypot(t.x - pc.x, t.y - pc.y) * this.cellKm * 1.15;
            if (dProvKm < effAdminKm) effAdminKm = dProvKm;
          }
        }
        const key = `${emp.id}:${t.gi}`;
        const supCnt = this.suppressedHubs.get(key) || 0;
        const unmet = Math.max(0, 0.82 - (t.satisfaction ?? 1.0));
        const reachKm = emp.stats?.reachKm || 220;
        const gov = GOVERNANCE_TYPES[emp.governance || "chiefdom"] || GOVERNANCE_TYPES.chiefdom;
        const overextPress = Math.min(0.14, (Math.max(0, effAdminKm - reachKm) / 350) * 0.09) * (gov.overextMult || 1.0);
        if (unmet > 0.04 || supCnt > 0 || overextPress > 0.025) {
          const cur = (this.civilRebellion.get(key) || 0) + (unmet * 0.26 + supCnt * 0.07 + overextPress) * civScale;
          const traits = emp.ruler?.traits || [];
          const hasReformOrg = this.organizations.some((o) => o.empId === emp.id && o.type === "reformist_assembly");
          const peaceChance = Math.min(0.65, (gov.peacefulBias + (traits.includes("Reformer") ? 0.20 : 0) + (hasReformOrg ? 0.25 : 0)) * 0.45);
          if (cur >= 0.55 && cur < 1.0 && Math.random() < peaceChance) {
            this.civilRebellion.set(key, Math.max(0, cur - 0.55));
            this.pacifiedUntil.set(t.gi, this.year + 20);
            const tRef = t.entityId || `set-${t.gi}`;
            this.logEvent("governance", uiText("{emp} grants a municipal charter to {town}, averting civil war"), t.x, t.y, {
              refs: { emp: emp.entityId, town: tRef },
              empireIds: [emp.id],
            });
            continue;
          }
          this.civilRebellion.set(key, cur);
          if (cur >= 1.0 && !this.pressures.wars.some((w) => w.gi === t.gi)) {
            this.civilRebellion.set(key, 0);
            emp.civilWarCount = (emp.civilWarCount || 0) + 1;
            this._addWar({ kind: "civil", x: t.x, y: t.y, r: 34, untilYear: this.year + 7, frictionMult: 2.8, popDrain: 0.055, gi: t.gi, townId: t.id, empId: emp.id });
            const tRef = t.entityId || `set-${t.gi}`;
            this.logEvent("war", uiText("Civil war: {town} rebels against {emp}"), t.x, t.y, {
              refs: { town: tRef, emp: emp.entityId },
              empireIds: [emp.id],
            });
            if (emp.civilWarCount >= 2 && Math.random() < 0.45) {
              this._endRulerReign(emp, emp.governance, uiText("ousted in civil upheaval"), true);
            }
            break;
          }
        } else if (this.civilRebellion.has(key)) {
          const next = Math.max(0, this.civilRebellion.get(key) - 0.08);
          if (next <= 0) this.civilRebellion.delete(key);
          else this.civilRebellion.set(key, next);
        }
      }
    }

    // 5b) Mass Migration from crowded, unhappy colonies
    this._checkMassMigrations();

    // 5c) Unhappy non-capital towns defecting to rival empires when no new-state slots remain
    this._checkTownDefections();

    // 5d) Compatible neighboring empires unifying into Provincial Empires, freeing empire slots
    this._checkProvincialUnions();

    // 6) Bandit / Raider Wars near untamed wilderness
    if (banScale > 0 && this.pressures.wars.filter((w) => w.kind === "bandit").length < 2 && Math.random() < 0.030 * banScale) {
      const wildTowns = this.settlements.filter((t) => {
        if (t.archetype === "planned_capital" || this.pressures.wars.some((w) => w.gi === t.gi)) return false;
        let maxWild = this.gWilderness[t.gi] || 0;
        for (const nb of this.adj[t.gi]) maxWild = Math.max(maxWild, this.gWilderness[nb.to] || 0);
        return maxWild >= 0.26;
      });
      if (wildTowns.length > 0) {
        const pick = wildTowns[Math.floor(Math.random() * wildTowns.length)];
        this._addWar({ kind: "bandit", x: pick.x, y: pick.y, r: 28, untilYear: this.year + 5 + Math.floor(Math.random() * 4), frictionMult: 2.2, popDrain: 0.04, gi: pick.gi, empId: pick.empireId });
        this.logEvent("war", uiText("Bandit raids strike the frontier around {place}", { place: (pick.name || uiText(pick.meta.name)) }), pick.x, pick.y);
      }
    }

    // 7) Pairwise Empire Diplomacy Drift & Rival Wars
    for (let a = 0; a < this.empires.length; a++) {
      for (let b = a + 1; b < this.empires.length; b++) {
        const empA = this.empires[a];
        const empB = this.empires[b];
        const rel = this.getRelation(empA.id, empB.id);
        let touchesA = 0;
        let touchesB = 0;
        let contactX = 0;
        let contactY = 0;
        for (const t of this.settlements) {
          const idx = (t.y | 0) * this.W + (t.x | 0);
          if (t.empireId === empA.id && empB.pheromone[idx] > 0.10) {
            touchesA++;
            contactX += t.x;
            contactY += t.y;
          } else if (t.empireId === empB.id && empA.pheromone[idx] > 0.10) {
            touchesB++;
            contactX += t.x;
            contactY += t.y;
          }
        }
        const frontierTouches = touchesA + touchesB;

        if (!rel.contacted) {
          let overlapCount = 0;
          let sumX = 0;
          let sumY = 0;
          const phA = empA.pheromone;
          const phB = empB.pheromone;
          for (let y = 0; y < this.H; y += 4) {
            const row = y * this.W;
            for (let x = 0; x < this.W; x += 4) {
              const idx = row + x;
              if (phA[idx] >= 0.12 && phB[idx] >= 0.12) {
                overlapCount++;
                sumX += x;
                sumY += y;
              }
            }
          }
          if (overlapCount === 0 && frontierTouches === 0) {
            // Content insular empires remain unaware; desperate or outward-looking coastal states send maritime envoys
            const isOutward = (e) => {
              const def = e.stats?.deficitAge || {};
              const tr = e.ruler?.traits || [];
              const et = e.ethos || [];
              return (def.materials || 0) >= 20 || (def.fuel || 0) >= 20 ||
                e.temperament === "Expansionist" || e.temperament === "Mercantile" ||
                et.includes("Maritime") || tr.includes("Merchant-Prince");
            };
            let marPortA = null, marPortB = null;
            if (isOutward(empA) || isOutward(empB)) {
              const portsA = this.settlements.filter((t) => t.empireId === empA.id && (t.waterKind === 4 || t.waterKind === 2 || t.archetype === "break_of_bulk"));
              const portsB = this.settlements.filter((t) => t.empireId === empB.id && (t.waterKind === 4 || t.waterKind === 2 || t.archetype === "break_of_bulk"));
              const maxPortPx = (500 + Math.max(empA.techTier, empB.techTier) * 150) / Math.max(0.5, this.cellKm);
              let bestPD = maxPortPx;
              for (const pa of portsA) {
                for (const pb of portsB) {
                  const d = Math.hypot(pa.x - pb.x, pa.y - pb.y);
                  if (d <= bestPD) { bestPD = d; marPortA = pa; marPortB = pb; }
                }
              }
            }
            if (!marPortA || !marPortB) {
              rel.stance = "Unaware";
              rel.score = 0;
              continue;
            }
            const mcx = 0.5 * (marPortA.x + marPortB.x);
            const mcy = 0.5 * (marPortA.y + marPortB.y);
            this._resolveFirstContact(empA, empB, rel, mcx, mcy, 0, 0);
          } else {
            const cx = overlapCount > 0 ? sumX / overlapCount : contactX / Math.max(1, frontierTouches);
            const cy = overlapCount > 0 ? sumY / overlapCount : contactY / Math.max(1, frontierTouches);
            this._resolveFirstContact(empA, empB, rel, cx, cy, touchesA, touchesB);
          }
        }

        if (!rel.warActive) {
          let drift = 0.25; // peaceful contact gently warms relations
          if ((rel.activeTrade || 0) > 0.05) drift += 0.45;
          else if (this.year < rel.truceUntil) drift += 0.40;
          if (empA.temperament === "Mercantile" && empB.temperament === "Mercantile") drift += 0.45;
          if (frontierTouches > 0) drift -= Math.min(2.6, 0.35 + frontierTouches * 0.55);
          if (empA.temperament === "Expansionist" || empB.temperament === "Expansionist") {
            drift -= frontierTouches > 0 ? 0.95 : 0.35;
          }
          if (empA.temperament === "Hostile" || empB.temperament === "Hostile") {
            drift -= frontierTouches > 0 ? 1.15 : 0.40;
          }
          this.adjustRelation(empA.id, empB.id, drift);
        }
        if (rivScale > 0 && !rel.warActive && this.year >= rel.truceUntil && rel.score <= -45 && frontierTouches > 0 && Math.random() < 0.25 * rivScale) {
          const wx = contactX / frontierTouches;
          const wy = contactY / frontierTouches;
          const preWarScore = rel.score;
          rel.warActive = true;
          rel.stance = "At War";
          this._addWar({
            kind: "rival",
            x: wx,
            y: wy,
            r: 46,
            untilYear: this.year + 6 + Math.floor(Math.random() * 8),
            frictionMult: 2.6,
            popDrain: 0.055,
            empA: empA.id,
            empB: empB.id,
            preWarScore,
          });
          this.logEvent("war", uiText("Rival war: {empA} against {empB}"), wx, wy, {
            refs: { empA: empA.entityId, empB: empB.entityId },
            empireIds: [empA.id, empB.id],
          });
        }
      }
    }

    // 7b) Replenish levies for ongoing wars if earlier armies were shattered
    for (const w of this.pressures.wars) {
      this._mobilizeForWar(w);
    }

    // 8) Rare Natural Disasters (Flood, Wildfire, Quake)
    if (natScale > 0 && this.pressures.disasters.length < 2 && Math.random() < 0.018 * natScale && this.settlements.length > 0) {
      const pick = this.settlements[Math.floor(Math.random() * this.settlements.length)];
      const wv = this.gWater[pick.gi];
      const subKind = (wv === 1 || wv === 2) ? "Flood" : (this.gTimber[pick.gi] > 0.45 && this.gAridity[pick.gi] > 0.35 ? "Wildfire" : "Quake");
      this.pressures.disasters.push({ subKind, x: pick.x, y: pick.y, r: 24, untilYear: this.year + 3 });
      const place = (pick.name || uiText(pick.meta.name));
      this.logEvent("disaster", subKind === "Flood"
        ? uiText("Flood disrupts {place}", { place })
        : subKind === "Wildfire" ? uiText("Wildfire disrupts {place}", { place }) : uiText("Earthquake disrupts {place}", { place }), pick.x, pick.y);
    }

    // 9) Prolonged Starvation Collapse & Frontier Ethnogenesis
    const collapsing = this.empires.find((e) =>
      (e.stats?.deficitAge?.food || 0) >= 28 &&
      (e.stats?.ratios?.food ?? 1) < 0.45 &&
      this.settlements.filter((t) => t.empireId === e.id).length <= 1
    );
    if (collapsing) {
      this._collapseOrAnnexEmpire(collapsing, null);
    }

    if (ethScale > 0 && this.year >= 30 && this.empires.length >= 1 && this.empires.length < MAX_EMPIRES && Math.random() < 0.03 * ethScale) {
      const minCapPx = Math.max(36, 220 / Math.max(0.5, this.cellKm));
      let bestPos = null;
      let bestScore = -1;
      for (let k = 0; k < 24; k++) {
        const gi = Math.floor(Math.random() * this.numGraphNodes);
        if (this.gWater[gi] >= 3 || (this.gFood[gi] || 0) < 0.32) continue;
        const pos = this.toPixelCoords(gi);
        if (!this.inSimBounds(pos.x, pos.y) || this.water[pos.y * this.W + pos.x] >= 3) continue;
        const idx = (pos.y | 0) * this.W + (pos.x | 0);
        if (this.empires.some((e) => e.pheromone[idx] >= 0.03 || Math.hypot(e.capital.x - pos.x, e.capital.y - pos.y) < minCapPx)) continue;
        const nearRuin = this._findNearRuin(gi, Math.max(12, Math.round(30 / Math.max(0.5, this.cellKm))));
        const sc = (this.gFood[gi] || 0) * 1.3 + (nearRuin ? 0.35 : 0) - (this.gWilderness?.[gi] || 0) * 0.25;
        if (sc > bestScore) { bestScore = sc; bestPos = pos; }
      }
      if (bestPos) {
        const ne = this.addEmpire(bestPos.x, bestPos.y);
        if (ne) {
          this.logEvent("diplomacy", uiText("New frontier state emerges: {emp}"), bestPos.x, bestPos.y, {
            refs: { emp: ne.entityId },
            empireIds: [ne.id],
          });
        }
      }
    }
  }

  _checkMassMigrations() {
    if (this.migrations.length >= 6 || this.settlements.length < 3 || this.empires.length === 0) return;
    const crowdR = Math.max(22, 115 / Math.max(0.5, this.cellKm));
    const minDestDistPx = Math.max(32, 150 / Math.max(0.5, this.cellKm));
    const empTownCounts = new Map();
    for (const st of this.settlements) {
      empTownCounts.set(st.empireId, (empTownCounts.get(st.empireId) || 0) + 1);
    }

    for (const t of this.settlements) {
      if (t.archetype === "planned_capital" || t.population < 2400) continue;
      if (this.year < (this.migrationCooldown.get(t.gi) || 0)) continue;
      if (this.migrations.some((m) => m.originGi === t.gi)) continue;
      const emp = this.empires[t.empireId];
      if (!emp) continue;

      let nearbyTowns = 0;
      for (const other of this.settlements) {
        if (other.gi !== t.gi && Math.hypot(other.x - t.x, other.y - t.y) <= crowdR) {
          nearbyTowns++;
        }
      }
      const empTownCount = empTownCounts.get(emp.id) || 0;
      const isCrowded = nearbyTowns >= 3 || (t.population >= 8500 && nearbyTowns >= 2) || (empTownCount >= 7 && t.population >= 3600);
      if (!isCrowded) continue;

      const sat = t.satisfaction ?? 1.0;
      const unrest = t.unrest || 0;
      const isUnhappy = sat < 0.78 || unrest >= 0.35 || (emp.stats?.ratios?.food ?? 1) < 0.85 || (t.activePressures?.length || 0) > 0;
      if (!isUnhappy) continue;

      const prob = Math.min(0.38, 0.08 + Math.max(0, 0.80 - sat) * 0.35 + unrest * 0.25) * (0.6 + 0.4 * Math.min(2, this._pressureScale("civilWar") || 1));
      if (Math.random() > prob) continue;

      let bestGi = -1;
      let bestPos = null;
      let bestScore = 0.25;
      for (let k = 0; k < 32; k++) {
        const gi = Math.floor(Math.random() * this.numGraphNodes);
        if (this.gWater[gi] >= 3 || (this.gFood[gi] || 0) < 0.26) continue;
        const pos = this.toPixelCoords(gi);
        if (Math.hypot(pos.x - t.x, pos.y - t.y) < minDestDistPx) continue;
        if (!this.inSimBounds(pos.x, pos.y) || this.water[(pos.y | 0) * this.W + (pos.x | 0)] >= 3) continue;

        let localTowns = 0;
        for (const st of this.settlements) {
          if (Math.hypot(st.x - pos.x, st.y - pos.y) <= crowdR * 0.8) localTowns++;
        }
        const nearRuin = this._findNearRuin(gi, Math.max(10, Math.round(28 / Math.max(0.5, this.cellKm))));
        const idx = (pos.y | 0) * this.W + (pos.x | 0);
        const outsideAllPheromone = !this.empires.some((e) => e.pheromone[idx] >= 0.08);
        const sc = (this.gFood[gi] * 1.4 + (this.gTimber[gi] || 0) * 0.35) - localTowns * 0.65 - (this.gWilderness?.[gi] || 0) * 0.28 + (nearRuin ? 0.45 : 0) + (outsideAllPheromone ? 0.35 : 0);
        if (sc > bestScore) {
          bestScore = sc;
          bestGi = gi;
          bestPos = pos;
        }
      }
      if (bestGi < 0 || !bestPos) continue;

      const migrants = Math.max(700, Math.min(6500, Math.round(t.population * (0.24 + Math.random() * 0.12))));
      const mem = this.townMemory.get(t.gi);
      if (mem) {
        mem.pop = Math.max(600, mem.pop - migrants);
        mem.history.push({ year: this.year, pop: Math.round(mem.pop) });
        if (mem.history.length > 48) mem.history.shift();
      }
      const key = `${emp.id}:${t.gi}`;
      if (this.civilRebellion.has(key)) {
        const nextU = Math.max(0, this.civilRebellion.get(key) - 0.30);
        if (nextU <= 0) this.civilRebellion.delete(key);
        else this.civilRebellion.set(key, nextU);
      }
      this.migrationCooldown.set(t.gi, this.year + 24);

      const path = this._computeArmyPath(t.gi, bestGi, emp);
      const townRef = t.entityId || `set-${t.gi}`;
      this.registerEntityName(townRef, "settlement", t.name || this._genTownName(t.gi));
      this.migrations.push({
        id: `mig-${++this._migSeq}`,
        originEmpId: emp.id,
        originColor: emp.color,
        originGi: t.gi,
        originTownRef: townRef,
        originUnrest: unrest,
        originSat: sat,
        x: t.x,
        y: t.y,
        targetGi: bestGi,
        targetX: bestPos.x,
        targetY: bestPos.y,
        migrants,
        initialMigrants: migrants,
        path,
        pathIdx: path.length > 1 ? 1 : 0,
        heading: Math.atan2(bestPos.y - t.y, bestPos.x - t.x),
        departedYear: this.year,
      });
      this.logEvent("migration", uiText("Mass exodus of {count} people departs crowded {town} ({emp})", { count: migrants.toLocaleString() }), t.x, t.y, {
        refs: { town: townRef, emp: emp.entityId },
        empireIds: [emp.id],
      });
      break;
    }
  }

  _stepMigrations() {
    if (this.migrations.length === 0) return;
    const minCapDistPx = Math.max(36, 190 / Math.max(0.5, this.cellKm));
    const remaining = [];
    let anyArrived = false;

    for (const m of this.migrations) {
      const originEmp = m.originEmpId >= 0 ? this.empires[m.originEmpId] : null;
      const tier = TECH_TIERS[originEmp ? originEmp.techTier : 0];
      let tx = m.targetX;
      let ty = m.targetY;
      if (m.path && m.pathIdx < m.path.length) {
        const wp = this.toPixelCoords(m.path[m.pathIdx]);
        if (Math.hypot(wp.x - m.x, wp.y - m.y) <= 2.5 && m.pathIdx < m.path.length - 1) {
          m.pathIdx++;
        }
        const curWp = this.toPixelCoords(m.path[m.pathIdx]);
        tx = curWp.x;
        ty = curWp.y;
      }

      const dx = tx - m.x;
      const dy = ty - m.y;
      const distWp = Math.hypot(dx, dy);
      const speedKm = [5.8, 9.0, 14.5, 20.0][tier.id] || 5.8;
      const fric = this._pixelFriction(m.x, m.y, tier, originEmp);
      const stepPx = Math.max(0.5, Math.min(6.5, (speedKm / Math.max(0.4, fric)) / Math.max(0.25, this.cellKm)));
      if (distWp > 0.05) {
        const move = Math.min(distWp, stepPx);
        m.x += (dx / distWp) * move;
        m.y += (dy / distWp) * move;
        m.heading = Math.atan2(dy, dx);
      }

      // Light pioneer attrition in high wilderness or active war zones
      const giNow = this.toGraphIdx(m.x, m.y);
      const wildHaz = this.gWilderness?.[giNow] || 0;
      const inWarZone = this.pressures.wars.some((w) => Math.hypot(w.x - m.x, w.y - m.y) <= (w.r || 30));
      if (wildHaz >= 0.45 || inWarZone) {
        const lossRate = (wildHaz >= 0.45 ? 0.008 : 0) + (inWarZone ? 0.015 : 0);
        m.migrants = Math.max(Math.round(m.initialMigrants * 0.45), Math.round(m.migrants * (1 - lossRate)));
      }

      const distGoal = Math.hypot(m.targetX - m.x, m.targetY - m.y);
      const atEnd = (!m.path || m.pathIdx >= m.path.length - 1) && distWp <= 4.5;
      if (distGoal > 4.5 && !atEnd) {
        remaining.push(m);
        continue;
      }

      // Arrival at frontier destination
      anyArrived = true;
      const destRef = `set-${m.targetGi}`;
      this.registerEntityName(destRef, "settlement", this._genTownName(m.targetGi));
      const idx = (Math.round(m.targetY) | 0) * this.W + (Math.round(m.targetX) | 0);
      const farFromCaps = this.empires.every((e) => Math.hypot(e.capital.x - m.targetX, e.capital.y - m.targetY) >= minCapDistPx);
      const lowPheromone = !this.empires.some((e) => e.pheromone[idx] >= 0.08);

      if (farFromCaps && lowPheromone && this.empires.length < MAX_EMPIRES) {
        const newEmp = this.addEmpire(m.targetX, m.targetY);
        if (newEmp) {
          if (originEmp) {
            newEmp.techTier = Math.max(0, originEmp.techTier - 1);
            const rel = this.getRelation(originEmp.id, newEmp.id);
            const bitter = m.originUnrest >= 0.45 || m.originSat < 0.72;
            rel.contacted = true;
            rel.firstContactYear = this.year;
            rel.score = bitter ? -18 : 20;
            rel.stance = bitter ? "Wary" : "Cordial";
            newEmp.temperament = bitter ? "Defensive" : "Mercantile";
          }
          const capMem = this.townMemory.get(newEmp.capital.gi);
          const popSeed = Math.max(1200, m.migrants);
          if (capMem) {
            capMem.pop = popSeed;
            capMem.peakPop = Math.max(capMem.peakPop || popSeed, popSeed);
          } else {
            this.townMemory.set(newEmp.capital.gi, {
              gi: newEmp.capital.gi,
              pop: popSeed,
              peakPop: popSeed,
              archetype: "planned_capital",
              ownerId: newEmp.id,
              foundedYear: this.year,
              lastTickYear: this.year,
              lastHistYear: this.year,
              history: [{ year: this.year, pop: popSeed }],
            });
          }
          this.logEvent("migration", uiText("Pioneers from {originTown} found the colony {child} at {destTown} (population {population})", { population: m.migrants.toLocaleString() }), m.targetX, m.targetY, {
            refs: { originTown: m.originTownRef, child: newEmp.entityId, destTown: destRef },
            empireIds: originEmp ? [originEmp.id, newEmp.id] : [newEmp.id],
          });
          continue;
        }
      }

      // Join nearest host empire frontier or reclaim ruins
      let hostEmp = originEmp || this.empires[0] || null;
      let bestPh = -1;
      for (const e of this.empires) {
        const pv = e.pheromone[idx] || 0;
        if (pv > bestPh && pv >= 0.05) {
          bestPh = pv;
          hostEmp = e;
        }
      }
      if (hostEmp) {
        const rad = 10;
        const x0 = Math.max(0, Math.round(m.targetX) - rad);
        const x1 = Math.min(this.W - 1, Math.round(m.targetX) + rad);
        const y0 = Math.max(0, Math.round(m.targetY) - rad);
        const y1 = Math.min(this.H - 1, Math.round(m.targetY) + rad);
        for (let py = y0; py <= y1; py++) {
          for (let px = x0; px <= x1; px++) {
            const d = Math.hypot(px - m.targetX, py - m.targetY);
            if (d <= rad) {
              const pIdx = py * this.W + px;
              hostEmp.pheromone[pIdx] = Math.max(hostEmp.pheromone[pIdx], 0.55 * (1 - d / (rad + 2)));
            }
          }
        }
      }
      this.ruins = this.ruins.filter((r) => Math.hypot(r.x - m.targetX, r.y - m.targetY) > 12);
      const mem = this.townMemory.get(m.targetGi);
      if (mem) {
        mem.pop += m.migrants;
        mem.peakPop = Math.max(mem.peakPop || mem.pop, Math.round(mem.pop));
        mem.history.push({ year: this.year, pop: Math.round(mem.pop) });
        if (mem.history.length > 48) mem.history.shift();
      } else {
        this.townMemory.set(m.targetGi, {
          gi: m.targetGi,
          pop: m.migrants,
          peakPop: m.migrants,
          archetype: "market_hub",
          ownerId: hostEmp ? hostEmp.id : 0,
          foundedYear: this.year,
          lastTickYear: this.year,
          lastHistYear: this.year,
          history: [{ year: this.year, pop: m.migrants }],
        });
      }
      this.logEvent("migration", uiText("{count} migrants from {originTown} settle {destTown}", { count: m.migrants.toLocaleString() }), m.targetX, m.targetY, {
        refs: { originTown: m.originTownRef, destTown: destRef },
        empireIds: hostEmp ? [hostEmp.id] : [],
      });
    }

    this.migrations = remaining;
    if (anyArrived) {
      this.classifySettlements();
    }
  }

  _checkTownDefections() {
    if (this.empires.length < MAX_EMPIRES || this.settlements.length < 2) return;
    for (const t of this.settlements) {
      if (t.archetype === "planned_capital") continue;
      if (this.year < (this.pacifiedUntil.get(t.gi) || 0)) continue;
      if (this.year < (this.defectionCooldown.get(t.gi) || 0)) continue;
      const emp = this.empires[t.empireId];
      if (!emp) continue;
      const unrest = t.unrest || 0;
      const sat = t.satisfaction ?? 1.0;
      const supCnt = t.suppressedCount || 0;
      if (!(unrest >= 0.72 || (sat < 0.68 && supCnt >= 1))) continue;

      const target = this._findBestDefectionTarget(t, emp);
      if (!target) continue;
      const prob = Math.min(0.42, 0.14 + unrest * 0.25);
      if (Math.random() <= prob) {
        this.defectTownToEmpire(t, target, { reason: uiText("unhappy border secession") });
        break;
      }
    }
  }

  _checkProvincialUnions() {
    if (this.empires.length < 2 || this.year < 35) return;
    const atCap = this.empires.length >= MAX_EMPIRES;
    const nearCap = this.empires.length >= MAX_EMPIRES - 1;
    const prob = atCap ? 0.22 : (nearCap ? 0.08 : 0.025);
    if (Math.random() > prob) return;

    const maxDistKm = Math.max(atCap ? 420 : 300, this.spanKm * (atCap ? 0.34 : 0.24));
    const townCounts = new Map();
    const popTotals = new Map();
    const portsByEmp = new Map();
    for (const e of this.empires) {
      townCounts.set(e.id, 0);
      popTotals.set(e.id, 0);
      portsByEmp.set(e.id, false);
    }
    for (const t of this.settlements) {
      townCounts.set(t.empireId, (townCounts.get(t.empireId) || 0) + 1);
      popTotals.set(t.empireId, (popTotals.get(t.empireId) || 0) + (t.population || 0));
      if (this._isPortTown(t)) {
        portsByEmp.set(t.empireId, true);
      }
    }

    let bestPair = null;
    let bestUnionScore = 0;

    for (let i = 0; i < this.empires.length; i++) {
      for (let j = i + 1; j < this.empires.length; j++) {
        const empA = this.empires[i];
        const empB = this.empires[j];
        const rel = this.getRelation(empA.id, empB.id);
        if (!rel || !rel.contacted || rel.warActive) continue;
        const friendlyEnough = rel.score >= (atCap ? 15 : 35) || (atCap && rel.score >= 5 && (rel.activeTrade || 0) > 0);
        if (!friendlyEnough) continue;

        const distKm = Math.hypot(empA.capital.x - empB.capital.x, empA.capital.y - empB.capital.y) * this.cellKm;
        const idxB = (Math.round(empB.capital.y) | 0) * this.W + (Math.round(empB.capital.x) | 0);
        const idxA = (Math.round(empA.capital.y) | 0) * this.W + (Math.round(empA.capital.x) | 0);
        const sharedBorder = (empA.pheromone?.[idxB] || 0) >= 0.05 || (empB.pheromone?.[idxA] || 0) >= 0.05;
        const sharedMaritime = Boolean(portsByEmp.get(empA.id) && portsByEmp.get(empB.id) && rel.score >= (atCap ? 12 : 30));
        if (distKm > maxDistKm && !sharedBorder && !sharedMaritime) continue;

        const uScore = rel.score + (rel.activeTrade || 0) * 18 + (sharedBorder ? 15 : 0) + (sharedMaritime ? 10 : 0) - distKm * 0.06;
        if (uScore > bestUnionScore) {
          bestUnionScore = uScore;
          const cntA = townCounts.get(empA.id) || 0;
          const cntB = townCounts.get(empB.id) || 0;
          const popA = popTotals.get(empA.id) || 0;
          const popB = popTotals.get(empB.id) || 0;
          const aIsSenior = cntA > cntB || (cntA === cntB && popA >= popB);
          bestPair = aIsSenior ? [empA, empB] : [empB, empA];
        }
      }
    }

    if (bestPair) {
      this.mergeEmpires(bestPair[0].id, bestPair[1].id, {
        reason: atCap ? uiText("regional federation") : uiText("provincial union"),
      });
    }
  }

  _isPortTown(t) {
    if (!t) return false;
    if (t.waterKind === 4 || t.waterKind === 2 || t.archetype === "break_of_bulk") return true;
    const nbs = this.adj[t.gi];
    return Boolean(nbs && nbs.some((nb) => this.gWater[nb.to] === 4));
  }

  _stepInterEmpireTrade() {
    if (this.empires.length === 0) return;
    const portsByEmp = new Map();
    for (const e of this.empires) portsByEmp.set(e.id, false);
    for (const t of this.settlements) {
      if (this._isPortTown(t)) {
        portsByEmp.set(t.empireId, true);
      }
    }

    const bonuses = new Map();
    for (const e of this.empires) {
      bonuses.set(e.id, { food: 0, materials: 0, fuel: 0, gold: 0, partners: [] });
    }

    for (let a = 0; a < this.empires.length; a++) {
      for (let b = a + 1; b < this.empires.length; b++) {
        const empA = this.empires[a];
        const empB = this.empires[b];
        const rel = this.getRelation(empA.id, empB.id);
        if (!rel) continue;
        if (!rel.contacted) {
          if (this.year >= 40 && portsByEmp.get(empA.id) && portsByEmp.get(empB.id) && Math.random() < 0.08) {
            rel.contacted = true;
            rel.firstContactYear = this.year;
            rel.score = 12;
            rel.stance = this._stanceForScore(12, false, true);
            const mx = Math.round(0.5 * (empA.capital.x + empB.capital.x));
            const my = Math.round(0.5 * (empA.capital.y + empB.capital.y));
            this.logEvent("diplomacy", uiText("First contact: {empA} and {empB} (merchant ships meet at sea) → Cordial (+12)"), mx, my, {
              refs: { empA: empA.entityId, empB: empB.entityId },
              empireIds: [empA.id, empB.id],
            });
          } else {
            rel.activeTrade = 0;
            continue;
          }
        }
        if (rel.contacted && !rel.warActive && rel.score < 0) {
          const thaw = this.year < (rel.truceUntil || 0) ? 2.5 : 1.5;
          rel.score = Math.min(0, +(rel.score + thaw).toFixed(2));
          rel.stance = this._stanceForScore(rel.score, false, true);
        }
        if (rel.warActive || rel.score < 0) {
          rel.activeTrade = 0;
          continue;
        }

        let hasCorridor = Boolean(portsByEmp.get(empA.id) && portsByEmp.get(empB.id));
        if (!hasCorridor) {
          for (const t of this.settlements) {
            const idx = (t.y | 0) * this.W + (t.x | 0);
            if ((t.empireId === empA.id && empB.pheromone[idx] > 0.06) ||
                (t.empireId === empB.id && empA.pheromone[idx] > 0.06)) {
              hasCorridor = true;
              break;
            }
          }
        }
        if (!hasCorridor) {
          const phA = empA.pheromone;
          const phB = empB.pheromone;
          for (let y = 0; y < this.H && !hasCorridor; y += 4) {
            const row = y * this.W;
            for (let x = 0; x < this.W; x += 4) {
              const idx = row + x;
              if (phA[idx] >= 0.10 && phB[idx] >= 0.10) {
                hasCorridor = true;
                break;
              }
            }
          }
        }
        if (!hasCorridor) {
          rel.activeTrade = 0;
          continue;
        }

        const tradeMultA = GOVERNANCE_TYPES[empA.governance || "chiefdom"]?.tradeMult || 1.0;
        const tradeMultB = GOVERNANCE_TYPES[empB.governance || "chiefdom"]?.tradeMult || 1.0;
        const mpBonus = ((empA.ruler?.traits || []).includes("Merchant-Prince") || (empB.ruler?.traits || []).includes("Merchant-Prince")) ? 1.12 : 1.0;
        const eff = (rel.stance === "Allied" ? 0.95 : rel.score >= 15 ? 0.65 : 0.28) * 0.5 * (tradeMultA + tradeMultB) * mpBonus;
        const rawA = empA.stats?.rawSupply || empA.stats?.supply || { food: 0, materials: 0, fuel: 0 };
        const rawB = empB.stats?.rawSupply || empB.stats?.supply || { food: 0, materials: 0, fuel: 0 };
        const demA = empA.stats?.demand || { food: 0.5, materials: 0.4, fuel: 0.2 };
        const demB = empB.stats?.demand || { food: 0.5, materials: 0.4, fuel: 0.2 };
        const bonA = bonuses.get(empA.id);
        const bonB = bonuses.get(empB.id);

        let pairVol = 0;
        for (const k of ["food", "materials", "fuel"]) {
          const surA = Math.max(0, rawA[k] - demA[k] * 1.05);
          const defB = Math.max(0, demB[k] * 1.05 - rawB[k]);
          const flowAB = Math.min(surA * 0.45, defB * 0.75) * eff;

          const surB = Math.max(0, rawB[k] - demB[k] * 1.05);
          const defA = Math.max(0, demA[k] * 1.05 - rawA[k]);
          const flowBA = Math.min(surB * 0.45, defA * 0.75) * eff;

          bonB[k] += flowAB;
          bonA[k] += flowBA;
          bonA.gold += flowAB * 0.55;
          bonB.gold += flowBA * 0.55;
          pairVol += flowAB + flowBA;
        }

        const luxuryVol = Math.min((rawA.food + rawA.materials), (rawB.food + rawB.materials)) * 0.035 * eff;
        let luxury = luxuryVol;
        if (pairVol < 0.1) {
          luxury = Math.max(luxuryVol, 0.15 * eff);
        }
        if (luxury > 0) {
          bonA.gold += luxury;
          bonB.gold += luxury;
          pairVol += luxury * 2;
        }
        rel.activeTrade = +pairVol.toFixed(2);
        if (pairVol >= 0.05) {
          bonA.partners.push(`${empB.name} (+${pairVol.toFixed(1)})`);
          bonB.partners.push(`${empA.name} (+${pairVol.toFixed(1)})`);
        }
      }
    }

    for (const emp of this.empires) {
      const s = emp.stats;
      if (!s || !s.rawSupply) continue;
      const bon = bonuses.get(emp.id);
      const foodSupply = s.rawSupply.food + bon.food;
      const matSupply = s.rawSupply.materials + bon.materials;
      const fuelSupply = s.rawSupply.fuel + bon.fuel;
      const foodDemand = Math.max(0.1, s.demand.food);
      const matDemand = Math.max(0.1, s.demand.materials);
      const fuelDemand = Math.max(0.1, s.demand.fuel);
      const foodRatio = Math.min(1.6, foodSupply / foodDemand);
      const matRatio = Math.min(1.6, matSupply / matDemand);
      const fuelRatio = Math.min(1.6, fuelSupply / fuelDemand);
      const bottleneck = Math.max(0.65, Math.min(1.30, Math.min(foodRatio, Math.min(matRatio, fuelRatio * 1.1))));
      const effectiveGold = ((s.rawGold ?? s.precious ?? 0) + bon.gold) * (s.goldTradeMult ?? 1);
      const capDiv = s.capDiv ?? 0;
      const capitalQoL = +(1.0 + emp.techTier * 0.22 + capDiv * 0.10 + Math.min(0.30, effectiveGold * 0.10)).toFixed(2);

      s.supply = {
        food: +foodSupply.toFixed(1),
        materials: +matSupply.toFixed(1),
        fuel: +fuelSupply.toFixed(1),
      };
      s.ratios = {
        food: +foodRatio.toFixed(2),
        materials: +matRatio.toFixed(2),
        fuel: +fuelRatio.toFixed(2),
        bottleneck: +bottleneck.toFixed(2),
      };
      s.effectiveGold = effectiveGold;
      s.capitalQoL = capitalQoL;
      s.tradeIncome = +bon.gold.toFixed(2);
      s.tradePartners = bon.partners;
    }
  }

  step() {
    if (this.empires.length === 0) return;
    this.tickCount++;
    if (this.tickCount % 6 === 0) {
      this.year += 1;
      this._stepDecisionTimers();
    }

    // 1. Layer 1: Pheromone Scout Front
    for (const emp of this.empires) {
      this._stepScouts(emp);
      if (this.tickCount % 2 === 0) this._diffuseAndDecayPheromone(emp);
    }

    // 1b. Marching Armies & Mass Migrations (every 2 ticks for smooth visible movement)
    if (this.tickCount % 2 === 0) {
      if (this.armies.length > 0) this._stepArmies();
      if (this.migrations.length > 0) this._stepMigrations();
    }

    // 2. Layer 2: Tero Conductance Logistics Network (every 4 ticks for smooth 60fps at 192-wide density)
    if (this.tickCount % 4 === 0) {
      for (const emp of this.empires) {
        this._stepConductance(emp);
      }
      this._stepInterEmpireTrade();
      if (this.year >= 0 && (this.year - this._lastHistoryYear >= 10 || this.historySeries.length === 0)) {
        this._recordHistoryPoint();
      }
    }

    // 2b. Logistic Ecological Regeneration (Forests, Soil, Coastal Fisheries) & Pressures every 12 ticks
    if (this.tickCount % 12 === 0) {
      this._stepEcologicalRegrowth();
      this._stepPressures();
    }

    // 3. Reclassify emergent settlements every 24 ticks
    if (this.tickCount % 24 === 0) {
      this.classifySettlements();
    }
  }

  _stepScouts(emp) {
    const W = this.W;
    const H = this.H;
    const tier = TECH_TIERS[emp.techTier];
    const ph = emp.pheromone;
    const scent = this.scent;
    const sensorDist = 5.4;
    const sensorAng = 0.52;
    const turnSpeed = 0.36;
    const stepSize = 1.65;

    const rivals = this.empires.filter((o) => o.id !== emp.id);

    const ratios = emp.stats.ratios || { food: 1, materials: 1, fuel: 1 };
    const age = emp.stats.deficitAge || { food: 0, materials: 0, fuel: 0 };
    const foodUrg = Math.max(0, 1.15 - ratios.food) * (1 + age.food * 0.08);
    const matUrg = Math.max(0, 1.15 - ratios.materials) * (1 + age.materials * 0.08);
    const fuelUrg = Math.max(0, 1.15 - ratios.fuel) * (1 + age.fuel * 0.08);

    const sample = (x, y) => {
      if (!this.inSimBounds(x, y)) return -8.0;
      const wx = this.wrapX ? (((x % W) + W) % W) : x;
      const wy = this.wrapY ? (((y % H) + H) % H) : y;
      const ix = wx | 0;
      const iy = wy | 0;
      const idx = iy * W + ix;
      // Inverted-U pheromone saturation breaks circular "ant mill" loops and pushes scouts outward
      const pVal = ph[idx];
      let val = pVal * (1.0 - 0.78 * pVal) * 2.2 + scent[idx] * 2.4;
      // Capital demand incentives steer scouts toward whatever resource category is currently scarce!
      if (foodUrg > 0.15) {
        val += ((this.food[idx] + this.fish[idx]) / 255.0) * foodUrg * 1.8;
      }
      if (matUrg > 0.15) {
        val += ((this.timber[idx] * 0.6 + this.metal[idx]) / 255.0) * matUrg * 1.8;
      }
      if (fuelUrg > 0.15) {
        val += ((this.energy[idx] + (emp.techTier <= 1 ? this.timber[idx] * 0.5 : 0)) / 255.0) * fuelUrg * 1.9;
      }
      // Avoid deep open ocean unless coastal fishery shelf, higher maritime tech, or desperate/outward state
      const w = this.water[idx];
      const outwardSea = (age.materials >= 20 || age.fuel >= 20 || (emp.ethos || []).includes("Maritime") || (emp.ruler?.traits || []).includes("Merchant-Prince") || emp.temperament === "Expansionist" || emp.temperament === "Mercantile");
      if (w === 4) {
        if (this.fish[idx] >= 76) val += 0.35; // attract scouts to rich coastal fisheries
        else val -= (tier.id === 0 && !outwardSea) ? 1.6 : 0.42;
      } else if (w === 2) val += 0.45; // follow navigable rivers
      val -= (this.slope[idx] / 1000.0) * 6.0;
      const pen = this.terrainPenalty[idx];
      if (pen > 1.05) val -= Math.log2(pen) * 1.8;
      for (const r of rivals) {
        val -= r.pheromone[idx] * 1.8;
      }
      return val;
    };

    const activeCount = Math.min(emp.numAgents, Math.round(emp.numAgents / Math.max(1, 0.75 + 0.25 * this.empires.length)));
    for (let i = 0; i < activeCount; i++) {
      let x = emp.ax[i];
      let y = emp.ay[i];
      let h = emp.aHeading[i];
      let st = emp.aStamina[i];

      const fC = sample(x + Math.cos(h) * sensorDist, y + Math.sin(h) * sensorDist);
      const fL = sample(x + Math.cos(h - sensorAng) * sensorDist, y + Math.sin(h - sensorAng) * sensorDist);
      const fR = sample(x + Math.cos(h + sensorAng) * sensorDist, y + Math.sin(h + sensorAng) * sensorDist);

      if (fC > fL && fC > fR) {
        h += (Math.random() - 0.5) * 0.14;
      } else if (fL > fR) {
        h -= turnSpeed * (0.7 + 0.6 * Math.random());
      } else if (fR > fL) {
        h += turnSpeed * (0.7 + 0.6 * Math.random());
      } else {
        h += (Math.random() - 0.5) * 0.55;
      }

      let nx = x + Math.cos(h) * stepSize;
      let ny = y + Math.sin(h) * stepSize;
      if (this.wrapX) nx = ((nx % W) + W) % W;
      if (this.wrapY) ny = ((ny % this.H) + this.H) % this.H;
      if (!this.inSimBounds(nx, ny)) {
        this._respawnAgent(emp, i);
        continue;
      }

      // Deduct real-world km travel cost (stepSize * cellKm * terrain/trail/road friction)
      const costKm = this._pixelFriction(nx, ny, tier, emp) * stepSize * this.cellKm;
      st -= costKm;
      if (st <= 0) {
        this._respawnAgent(emp, i);
        continue;
      }

      emp.ax[i] = nx;
      emp.ay[i] = ny;
      emp.aHeading[i] = h;
      emp.aStamina[i] = st;

      const idx = (ny | 0) * W + (nx | 0);
      ph[idx] = Math.min(1.0, ph[idx] + 0.18);
    }

    // Check discovery of resource nodes by pheromone presence
    for (const n of this.nodes) {
      if (emp.discovered.has(n.id)) continue;
      const val = ph[n.y * W + n.x];
      if (val > 0.22) {
        // Only claim if no stronger rival already holds it
        let blocked = false;
        for (const r of rivals) {
          if (r.discovered.has(n.id) && r.pheromone[n.y * W + n.x] > val) blocked = true;
        }
        if (!blocked) {
          emp.discovered.add(n.id);
          if (n.owner === -1) n.owner = emp.id;
        }
      }
    }
  }

  _diffuseAndDecayPheromone(emp) {
    const W = this.W;
    const H = this.H;
    const src = emp.pheromone;
    const dst = emp.pheromoneTmp;
    const decay = 0.962;

    for (let y = 1; y < H - 1; y++) {
      const row = y * W;
      for (let x = 1; x < W - 1; x++) {
        const i = row + x;
        const avg = (
          src[i] * 4 +
          src[i - 1] + src[i + 1] +
          src[i - W] + src[i + W]
        ) * 0.125;
        dst[i] = avg * decay;
      }
    }
    emp.pheromone = dst;
    emp.pheromoneTmp = src;
  }

  _stepConductance(emp) {
    const tier = TECH_TIERS[emp.techTier];
    const N = this.numGraphNodes;
    const E = this.numEdges;

    // Map 8 resource types into 4 transport channels (0: sustenance, 1: construction, 2: fuel, 3: wealth)
    const kindToCh = {
      food: 0, fish: 0, salt: 0,
      timber: 1, metal: 1,
      coal: 2, oil: 2,
      precious: 3,
    };
    const sources = this._condSources;
    sources[0].fill(0);
    sources[1].fill(0);
    sources[2].fill(0);
    sources[3].fill(0);
    const chTotals = [0, 0, 0, 0];
    const resTotals = { food: 0, fish: 0, timber: 0, salt: 0, metal: 0, coal: 0, oil: 0, precious: 0 };

    const laborMult = new Float32Array(N).fill(1.0);
    let deployedSoldiers = 0;
    let activeArmies = 0;
    for (const a of this.armies) {
      if (a.empId !== emp.id) continue;
      activeArmies++;
      deployedSoldiers += a.strength;
      if (a.homeGi >= 0 && a.homeGi < N) {
        const lf = this.getTownLaborFactor(a.homeGi);
        if (lf < laborMult[a.homeGi]) laborMult[a.homeGi] = lf;
        const hintLf = 0.45 + 0.55 * lf;
        for (const nb of this.adj[a.homeGi]) {
          if (hintLf < laborMult[nb.to]) laborMult[nb.to] = hintLf;
        }
      }
    }
    let laborSum = 0;
    let laborCnt = 0;
    for (const t of this.settlements) {
      if (t.empireId === emp.id && t.gi >= 0 && t.gi < N) {
        laborSum += laborMult[t.gi];
        laborCnt++;
      }
    }
    const avgLaborPct = laborCnt > 0 ? Math.round((laborSum / laborCnt) * 100) : 100;

    for (const n of this.nodes) {
      if (!emp.discovered.has(n.id)) continue;
      const ch = kindToCh[n.kind] ?? 0;
      const gi = this.toGraphIdx(n.x, n.y);
      let yieldMult = 1.4;
      if (!n.renewable) {
        const frac = n.max_reserve > 0 ? Math.max(0, n.reserve / n.max_reserve) : 1.0;
        // Mechanized shaft/deep-seam extraction sustains higher deep-vein yield instead of a 100% -> 0% cliff
        const deepFloor = emp.techTier >= 2 ? 0.44 : (emp.techTier === 1 ? 0.32 : 0.14);
        yieldMult = 1.8 * (deepFloor + (1.0 - deepFloor) * Math.min(1.0, frac / 0.35));
      }
      const supply = n.richness * yieldMult * laborMult[gi];
      sources[ch][gi] += supply;
      chTotals[ch] += supply;
      if (n.kind in resTotals) resTotals[n.kind] += supply;
    }

    // Continuous area-resource harvesting from BOTH active scout territory AND built road networks!
    // Uses smooth sustainable-yield floors (no hard step-cliffs!) so farms, fisheries & managed
    // woodlots settle at stable historical equilibria instead of crashing to zero.
    const burningCharcoal = emp.techTier >= 1 && resTotals.coal < 0.8 && resTotals.oil < 0.8;
    const timberWearRate = burningCharcoal ? 0.0026 : 0.0009;
    const timberFloorFrac = burningCharcoal ? 0.24 : 0.42; // managed woodlots sustain ~42%; charcoal coppicing thins to 24%
    const soilFloorFrac = Math.min(0.94, 0.76 + emp.techTier * 0.06); // 2/3-field rotation -> modern fertilizer

    const areaScale = 3.1 / Math.max(48, Math.sqrt(N));
    const gPosX = this.gPosX;
    const gPosY = this.gPosY;
    for (let i = 0; i < N; i++) {
      const px = gPosX[i];
      const py = gPosY[i];
      const pIdx = (py | 0) * this.W + (px | 0);
      const roadPresence = emp.nodeRoadBonus ? (emp.nodeRoadBonus[i] * 0.9) : 0;
      const presence = Math.max(emp.pheromone[pIdx], roadPresence);
      if (presence <= 0.12) continue;
      const lf = laborMult[i];
      const drawIntensity = Math.min(1.0, (presence - 0.12) * 1.5) * lf;
      const wv = this.gWater[i];
      if (wv < 3) {
        const grain = this.gFood[i];
        if (grain >= 0.14) {
          const yG = (grain - 0.04) * areaScale * 1.55 * this._pressureFoodMult(px, py) * lf;
          sources[0][i] += yG;
          chTotals[0] += yG;
          resTotals.food += yG;
          const soilFloor = Math.max(0.14, this.gFoodMax[i] * soilFloorFrac);
          const soilWear = 0.00045 / (1 + emp.techTier * 0.6);
          this.gFood[i] = Math.max(soilFloor, grain - soilWear * drawIntensity);
        }
        // Freshwater river fisheries along rivers & major river corridors
        if (wv === 1 || wv === 2) {
          const yRiv = (wv === 2 ? 0.38 : 0.20) * areaScale * lf;
          sources[0][i] += yRiv;
          chTotals[0] += yRiv;
          resTotals.fish += yRiv;
        }
        const canopy = this.gTimber[i];
        if (canopy >= 0.16) {
          const yT = (canopy - 0.10) * areaScale * 1.15 * lf;
          sources[1][i] += yT;
          chTotals[1] += yT;
          resTotals.timber += yT;
          const timberFloor = Math.max(0.06, this.gTimberMax[i] * timberFloorFrac);
          const nextCanopy = Math.max(timberFloor, canopy - timberWearRate * drawIntensity);
          this.gTimber[i] = nextCanopy;
          // Cleared forests on workable slopes convert cleanly into permanent productive Farmland!
          if (nextCanopy < 0.28 && this.gSlope[i] < 0.085) {
            this.gFoodMax[i] = Math.min(0.62, Math.max(this.gFoodMax[i], 0.36) + 0.006 * drawIntensity);
            this.gFood[i] = Math.min(this.gFoodMax[i], this.gFood[i] + 0.007 * drawIntensity);
          }
        }
        // Coastal ports/beaches harvest up to 3 adjacent coastal fishery shelf cells
        let coastalHits = 0;
        for (const nb of this.adj[i]) {
          const j = nb.to;
          if (this.gWater[j] === 4 && this.gFish[j] >= 0.18) {
            const fsh = this.gFish[j];
            const yF = (fsh - 0.08) * areaScale * 0.95 * lf;
            sources[0][i] += yF;
            chTotals[0] += yF;
            resTotals.fish += yF;
            const fishFloor = Math.max(0.16, this.gFishMax[j] * 0.58);
            this.gFish[j] = Math.max(fishFloor, fsh - 0.0006 * drawIntensity);
            if (++coastalHits >= 3) break;
          }
        }
      } else if (wv === 3) {
        const yLake = 0.34 * areaScale * lf;
        sources[0][i] += yLake;
        chTotals[0] += yLake;
        resTotals.fish += yLake;
      } else if (wv === 4) {
        const fsh = this.gFish[i];
        if (fsh >= 0.18) {
          const yF = (fsh - 0.08) * areaScale * 1.35 * lf;
          sources[0][i] += yF;
          chTotals[0] += yF;
          resTotals.fish += yF;
          const fishFloor = Math.max(0.16, this.gFishMax[i] * 0.58);
          this.gFish[i] = Math.max(fishFloor, fsh - 0.0007 * drawIntensity);
        }
      }
    }

    // Capital + user-stamped Planned Cities act as consumption sinks
    const sinks = [emp.capital.gi];
    for (const ps of this.plannedSites) {
      if (ps.archetype === "planned_capital") sinks.push(ps.gi);
    }

    // Precompute effective edge conductance G_eff = D / (mu * L)
    const gEff = this._condGEff;
    const muArr = this._condMu;
    const edgeModeActive = emp.edgeModeActive;
    const edgeU = this.edgeU;
    const edgeV = this.edgeV;
    const edgeLenKm = this.edgeLenKm;
    const empD = emp.D;
    for (let e = 0; e < E; e++) {
      const u = edgeU[e];
      const v = edgeV[e];
      if (!this.inSimBounds(gPosX[u], gPosY[u]) || !this.inSimBounds(gPosX[v], gPosY[v])) {
        muArr[e] = 999.0;
        edgeModeActive[e] = 0;
        gEff[e] = 0.0;
        continue;
      }
      const mu = this._edgeFriction(e, tier, edgeModeActive, e);
      muArr[e] = mu;
      gEff[e] = empD[e] / Math.max(1.0, mu * edgeLenKm[e] * 0.08);
    }

    // Gauss-Seidel potential relaxation per resource channel
    const Qtotal = emp.Q;
    Qtotal.fill(0);

    for (let ch = 0; ch < 4; ch++) {
      const p = emp.potentials[ch];
      const nf = emp.nodeChFlux[ch];
      nf.fill(0);
      const src = sources[ch];
      if (chTotals[ch] <= 0.001) {
        p.fill(0);
        continue;
      }
      const sinkSet = new Set(sinks);
      for (const s of sinks) p[s] = 0.0;

      // Successive Over-Relaxation (SOR, omega=1.38, 8 warm-started iters)
      const omega = 1.38;
      for (let it = 0; it < 8; it++) {
        for (let i = 0; i < N; i++) {
          if (sinkSet.has(i)) {
            p[i] = 0.0;
            continue;
          }
          const neighbors = this.adj[i];
          let sumGP = src[i];
          let sumG = 0.0;
          for (let k = 0; k < neighbors.length; k++) {
            const nb = neighbors[k];
            const g = gEff[nb.eid];
            sumGP += g * p[nb.to];
            sumG += g;
          }
          if (sumG > 1e-6) {
            const gs = sumGP / sumG;
            p[i] = Math.max(0, p[i] + omega * (gs - p[i]));
          }
        }
      }

      const prevRatios = emp.stats.ratios || { food: 1, materials: 1, fuel: 1 };
      const prevAge = emp.stats.deficitAge || { food: 0, materials: 0, fuel: 0 };
      const chUrg = [
        1.0 + Math.max(0, 1.15 - prevRatios.food) * (1.35 + prevAge.food * 0.09),
        1.0 + Math.max(0, 1.15 - prevRatios.materials) * (1.35 + prevAge.materials * 0.09),
        1.0 + Math.max(0, 1.15 - prevRatios.fuel) * (1.45 + prevAge.fuel * 0.09),
        1.0,
      ][ch];

      for (let e = 0; e < E; e++) {
        const u = this.edgeU[e];
        const v = this.edgeV[e];
        const q = Math.abs(gEff[e] * (p[u] - p[v]));
        Qtotal[e] += q * chUrg; // Capital subsidizes roads carrying scarce resources!
        nf[u] += q * 0.5;
        nf[v] += q * 0.5;
      }
      for (let i = 0; i < N; i++) {
        if (src[i] > 0) nf[i] += src[i];
      }
    }

    // Mark true discrete road anchors: Capital, Planned Cities, Provincial Capitals,
    // Discovered Resource Deposits, and Established Towns. (Continuous farmland/forest
    // cells still feed supply into the network without sprouting dead-end road stubs!)
    const validTerminals = new Set(sinks);
    for (const [pgi, pc] of this.provincialCapitals.entries()) {
      if (pc.empId === emp.id) validTerminals.add(pgi);
    }
    for (const n of this.nodes) {
      if (emp.discovered.has(n.id)) validTerminals.add(this.toGraphIdx(n.x, n.y));
    }
    for (const t of this.settlements) {
      if (t.empireId === emp.id) validTerminals.add(t.gi);
    }

    // Count active degree per node to prune barren dead-end road stubs
    const activeDeg = this._condActiveDeg;
    activeDeg.fill(0);
    for (let e = 0; e < E; e++) {
      if (empD[e] > 0.22 && Qtotal[e] >= 0.024) {
        activeDeg[edgeU[e]]++;
        activeDeg[edgeV[e]]++;
      }
    }

    // Adapt tube conductances D_ij with sharper Physarum winner-take-all pruning
    // so parallel side-paths collapse into single decisive trunks instead of spaghetti grids
    let upkeep = 0;
    let roadKm = 0;
    let waterKm = 0;
    let railKm = 0;
    const dt = 0.20;
    emp.nodeRoadBonus.fill(0);
    const baseReach = emp.stats?.reachKm || ([140, 230, 370, 560][emp.techTier] || 140);
    const edgeMidX = this.edgeMidX;
    const edgeMidY = this.edgeMidY;
    for (let e = 0; e < E; e++) {
      const u = edgeU[e];
      const v = edgeV[e];
      const deadEnd = (activeDeg[u] <= 1 && !validTerminals.has(u)) || (activeDeg[v] <= 1 && !validTerminals.has(v));
      const rawQ = deadEnd ? Qtotal[e] * 0.20 : Qtotal[e];
      const q = rawQ * 2.85;
      const qPow = q * q;
      const reinforce = qPow / (1.0 + qPow);
      const isAbandoned = rawQ < 0.025;
      const decay = deadEnd ? 0.78 : (isAbandoned ? 0.62 : (empD[e] > 0.65 ? 0.32 : 0.48));
      let dNext = empD[e] + dt * (reinforce - decay * empD[e]);
      dNext = Math.max(0.016, Math.min(2.4, dNext));
      empD[e] = dNext;
      if (dNext > 0.26 && !isAbandoned) {
        const lenKm = edgeLenKm[e];
        const dCapKm = Math.hypot(edgeMidX[e] - emp.capital.x, edgeMidY[e] - emp.capital.y) * this.cellKm;
        const govCfg = GOVERNANCE_TYPES[emp.governance || "chiefdom"] || GOVERNANCE_TYPES.chiefdom;
        const overRatio = Math.max(0, (dCapKm - baseReach * 0.85) / Math.max(90, baseReach));
        const adminMult = (1.0 + overRatio * overRatio * 2.0 * (govCfg.overextMult || 1.0)) * (govCfg.upkeepMult || 1.0);
        upkeep += dNext * muArr[e] * lenKm * 0.00025 * adminMult;
        const m = emp.edgeModeActive[e];
        if (m === 3) railKm += lenKm;
        else if (m === 1 || m === 2) waterKm += lenKm;
        else roadKm += lenKm;

        // Built roads/rail slash travel friction for scouts moving along them (up to 60% road, 75% rail)
        const bonus = m === 3
          ? Math.min(0.75, 0.35 + dNext * 0.35)
          : Math.min(0.60, 0.22 + dNext * 0.30);
        if (bonus > emp.nodeRoadBonus[u]) emp.nodeRoadBonus[u] = bonus;
        if (bonus > emp.nodeRoadBonus[v]) emp.nodeRoadBonus[v] = bonus;
      }
    }

    // Deplete finite extraction nodes gently across centuries (booming for 300-500+ years before tapering to deep seams)
    for (const n of this.nodes) {
      if (!emp.discovered.has(n.id)) continue;
      const gi = this.toGraphIdx(n.x, n.y);
      let nodeFlux = 0;
      for (const nb of this.adj[gi]) nodeFlux += Qtotal[nb.eid];
      n.prevFlux = n.recentFlux;
      n.recentFlux = nodeFlux;
      if (!n.renewable && n.reserve > 0) {
        n.reserve = Math.max(0, n.reserve - Math.min(0.42, 0.05 + nodeFlux * 0.055));
      }
    }

    // Per-Resource Supply & Demand:
    // Decouple subsistence calorie demand from luxury-gold QoL (wealth buys materials & trade goods,
    // not 2x calories per person). Gold's value scales dynamically with trade volume and external need:
    // a mostly self-sufficient empire derives less value from gold than a trade-dependent one.
    const capProfile = this.getNodeSupplyProfile(emp.capital.gi, emp);
    const prevCapQoL = emp.stats?.capitalQoL || 1.0;

    let weightedPopUnits = 0.55; // baseline capital core
    let foodPopUnits = 0.55;
    let empTownCount = 0;
    for (const t of this.settlements) {
      if (t.empireId !== emp.id) continue;
      empTownCount += 1;
      const dCapKm = Math.hypot(t.x - emp.capital.x, t.y - emp.capital.y) * this.cellKm;
      const proxWeight = Math.exp(-dCapKm / 190.0);
      const townQoL = 1.0 + (prevCapQoL - 1.0) * proxWeight;
      const foodQoL = 1.0 + (townQoL - 1.0) * 0.22;
      const popTerm = Math.pow(t.population / 15000.0, 0.82) * 0.18;
      weightedPopUnits += popTerm * townQoL;
      foodPopUnits += popTerm * foodQoL;
    }

    const totalNetKm = roadKm + waterKm + railKm;
    const saltMult = 1.0 + Math.min(0.45, resTotals.salt * 0.14);

    // Calibrated per-category Supply vs Demand
    const fieldRations = (deployedSoldiers / 18000.0) * 0.35;
    const foodSupply = (resTotals.food + resTotals.fish * 0.95) * saltMult;
    const foodDemand = Math.max(0.35, foodPopUnits * 0.44 + totalNetKm * 0.00012 + fieldRations);

    const matSupply = resTotals.timber * 0.90 + resTotals.metal * 1.40;
    const matDemand = Math.max(0.28, weightedPopUnits * 0.34 + (roadKm * 0.00014 + waterKm * 0.00022 + railKm * 0.00045));

    const fuelSupply = emp.techTier === 0
      ? resTotals.timber * 0.75 + resTotals.coal * 0.9
      : emp.techTier === 1
        ? resTotals.coal * 1.45 + resTotals.timber * 0.58 + resTotals.oil * 1.0
        : emp.techTier === 2
          ? resTotals.coal * 1.75 + resTotals.oil * 1.70 + resTotals.timber * 0.50
          : resTotals.oil * 2.0 + resTotals.coal * 1.1 + resTotals.timber * 0.25;
    const fuelDemand = Math.max(0.18, weightedPopUnits * (0.14 + emp.techTier * 0.09) + railKm * 0.00022 + (emp.techTier >= 3 ? roadKm * 0.00018 : 0));

    const foodRatioRaw = foodSupply / foodDemand;
    const matRatioRaw = matSupply / matDemand;
    const fuelRatioRaw = fuelSupply / fuelDemand;
    const selfSuff = Math.min(
      1.0,
      (Math.min(1.2, foodRatioRaw) + Math.min(1.2, matRatioRaw) + Math.min(1.2, fuelRatioRaw)) / 3.6,
    );
    const tradeVolume = Math.min(
      1.0,
      (totalNetKm / 1800.0) * 0.55 + Math.min(1.0, empTownCount / 20.0) * 0.25 + (this.empires.length > 1 ? 0.35 : 0.0),
    );
    const externalNeed = 1.0 - 0.65 * selfSuff;
    const goldTradeMult = +Math.max(
      0.30,
      Math.min(1.75, (0.35 + 1.15 * tradeVolume) * (0.55 + 0.95 * externalNeed)),
    ).toFixed(2);
    const effectiveGold = resTotals.precious * goldTradeMult;

    const capitalQoL = +(1.0 + emp.techTier * 0.22 + capProfile.diversity * 0.10 + Math.min(0.30, effectiveGold * 0.10)).toFixed(2);
    const wealthOffset = Math.min(upkeep * 0.45, effectiveGold * 0.40);
    const effectiveUpkeep = Math.max(0, upkeep - wealthOffset);

    const foodRatio = Math.min(1.6, foodRatioRaw);
    const matRatio = Math.min(1.6, matRatioRaw);
    const fuelRatio = Math.min(1.6, fuelRatioRaw);
    const bottleneck = Math.max(0.65, Math.min(1.30, Math.min(foodRatio, Math.min(matRatio, fuelRatio * 1.1))));

    const delivered = foodSupply * 1.1 + matSupply * 0.95 + fuelSupply * 0.9 + effectiveGold * 1.2;
    const surplus = Math.max(0, delivered - (foodDemand + matDemand + fuelDemand + effectiveUpkeep * 0.5));

    // Never collapse reach below 85% of tierBaseKm (prevents positive-feedback severing of existing farms!)
    const tierBaseKm = [140, 230, 370, 560][emp.techTier] || 140;
    const tierCapKm = [320, 540, 950, 1650][emp.techTier] || 320;
    const saltReachMult = 1 + Math.min(0.28, resTotals.salt * 0.08);
    const rawReach = (tierBaseKm + Math.sqrt(surplus) * 38) * saltReachMult * Math.min(1.12, 0.55 + 0.45 * bottleneck);
    const reachKm = Math.max(tierBaseKm * 0.85, Math.min(tierCapKm, rawReach));

    const prevDef = emp.stats.deficitAge || { food: 0, materials: 0, fuel: 0 };
    const deficitAge = {
      food: foodRatio < 0.90 ? Math.min(40, +(prevDef.food + 0.35).toFixed(1)) : Math.max(0, +(prevDef.food - 0.8).toFixed(1)),
      materials: matRatio < 0.90 ? Math.min(40, +(prevDef.materials + 0.35).toFixed(1)) : Math.max(0, +(prevDef.materials - 0.8).toFixed(1)),
      fuel: fuelRatio < 0.90 ? Math.min(40, +(prevDef.fuel + 0.35).toFixed(1)) : Math.max(0, +(prevDef.fuel - 0.8).toFixed(1)),
    };
    const activeCharters = [];
    if (foodRatio < 0.90) activeCharters.push(deficitAge.food >= 2 ? uiText("Food ({years} y)", { years: Math.round(deficitAge.food) }) : uiText("Food"));
    if (matRatio < 0.90) activeCharters.push(deficitAge.materials >= 2 ? uiText("Materials ({years} y)", { years: Math.round(deficitAge.materials) }) : uiText("Materials"));
    if (fuelRatio < 0.90) activeCharters.push(deficitAge.fuel >= 2 ? uiText("Fuel ({years} y)", { years: Math.round(deficitAge.fuel) }) : uiText("Fuel"));

    emp.stats = {
      ...resTotals,
      upkeep: effectiveUpkeep,
      surplus,
      capitalQoL,
      goldTradeMult,
      effectiveGold,
      selfSuff: +selfSuff.toFixed(2),
      deficitAge,
      activeCharters,
      demand: {
        food: +foodDemand.toFixed(1),
        materials: +matDemand.toFixed(1),
        fuel: +fuelDemand.toFixed(1),
      },
      rawSupply: {
        food: foodSupply,
        materials: matSupply,
        fuel: fuelSupply,
      },
      rawGold: resTotals.precious,
      capDiv: capProfile.diversity,
      tradePartners: [],
      tradeIncome: 0,
      supply: {
        food: +foodSupply.toFixed(1),
        materials: +matSupply.toFixed(1),
        fuel: +fuelSupply.toFixed(1),
      },
      ratios: {
        food: +foodRatio.toFixed(2),
        materials: +matRatio.toFixed(2),
        fuel: +fuelRatio.toFixed(2),
        bottleneck: +bottleneck.toFixed(2),
      },
      maxStamina: reachKm,
      reachKm: Math.round(reachKm),
      discoveredCount: emp.discovered.size,
      deployedSoldiers,
      activeArmies,
      avgLaborPct,
    };

    const maxTier = this.techMode === "auto" ? 3 : Math.max(0, Math.min(3, Number(this.techMode) || 0));
    if (emp.techTier > maxTier) emp.techTier = maxTier;
    if (emp.techTier < maxTier && bottleneck >= 0.88 && fuelRatio >= 0.85) {
      // Early Industrial (T1) can run on Charcoal Timber or Coal; Full Industrial Rail (T2) requires Coal/Oil!
      const hasMineralFuel = resTotals.coal >= 1.35 || resTotals.oil >= 1.20;
      if (maxTier >= 3 && foodSupply >= 2.0 && resTotals.metal >= 2.2 && resTotals.oil >= 1.5 && surplus > 10 && this.year >= 110) {
        emp.techTier = Math.max(emp.techTier, 3);
      } else if (maxTier >= 2 && foodSupply >= 1.4 && resTotals.metal >= 1.5 && hasMineralFuel && surplus > 6 && this.year >= 55) {
        emp.techTier = Math.max(emp.techTier, 2);
      } else if (
        maxTier >= 1 &&
        ((foodSupply >= 0.5 && resTotals.metal >= 0.45 && (resTotals.coal + resTotals.timber * 0.65) >= 1.1 && this.year >= 20) ||
          (this.year >= 220 && foodSupply >= 0.6 && (resTotals.timber + resTotals.metal + (emp.stats?.tradeIncome || 0)) >= 1.0))
      ) {
        emp.techTier = Math.max(emp.techTier, 1);
      }
    }
  }

  _stepEcologicalRegrowth() {
    const N = this.numGraphNodes;
    const maxTier = this.empires.reduce((m, e) => Math.max(m, e.techTier), 0);
    // Matched to 3x conductance steps per 12 ticks so active landscapes reach a healthy non-zero equilibrium
    const soilRegen = 0.018 * (1 + maxTier * 0.45);
    const fishRegen = 0.018;
    const forestRegen = 0.016;

    for (let i = 0; i < N; i++) {
      if (this.gTimberMax[i] > 0.05 && this.gTimber[i] < this.gTimberMax[i]) {
        const c = this.gTimber[i];
        this.gTimber[i] = Math.min(
          this.gTimberMax[i],
          c + forestRegen * Math.max(0.08, c) * (1.0 - c / this.gTimberMax[i]),
        );
      }
      if (this.gFoodMax[i] > 0.05 && this.gFood[i] < this.gFoodMax[i]) {
        this.gFood[i] = Math.min(this.gFoodMax[i], this.gFood[i] + soilRegen * (this.gFoodMax[i] - this.gFood[i]));
      }
      if (this.gFishMax[i] > 0.05 && this.gFish[i] < this.gFishMax[i]) {
        this.gFish[i] = Math.min(this.gFishMax[i], this.gFish[i] + fishRegen * (this.gFishMax[i] - this.gFish[i]));
      }
    }
    if (this.tickCount % 36 === 0) {
      this.areaResourcesDirty = true;
    }
  }

  getNodeSupplyProfile(gi, emp) {
    if (!emp || gi < 0 || gi >= this.numGraphNodes) {
      return {
        mix: { grain: 0, fish: 0, timber: 0, salt: 0, metal: 0, coal: 0, oil: 0, gold: 0 },
        diversity: 0,
        totalQty: 0,
        capabilities: [],
        capMult: 1.0,
      };
    }
    const f0 = emp.nodeChFlux[0][gi] || 0; // Sustenance channel (grain, fish, salt)
    const f1 = emp.nodeChFlux[1][gi] || 0; // Construction channel (timber, metal)
    const f2 = emp.nodeChFlux[2][gi] || 0; // Fuel channel (coal, oil)
    const f3 = emp.nodeChFlux[3][gi] || 0; // Wealth channel (gold)
    const st = emp.stats;

    // Split each channel's actual local flux by the empire's active supply shares + local terrain presence
    const s0 = Math.max(0.01, st.food + st.fish + st.salt);
    const s1 = Math.max(0.01, st.timber + st.metal);
    const s2 = Math.max(0.01, st.coal + st.oil);

    const mix = {
      grain: +(f0 * (st.food / s0) + (this.gFood[gi] >= 0.26 ? this.gFood[gi] * 0.15 : 0)).toFixed(2),
      fish: +(f0 * (st.fish / s0) + (this.gFish[gi] >= 0.30 ? this.gFish[gi] * 0.15 : 0)).toFixed(2),
      salt: +(f0 * (st.salt / s0)).toFixed(2),
      timber: +(f1 * (st.timber / s1) + (this.gTimber[gi] >= 0.35 ? this.gTimber[gi] * 0.15 : 0)).toFixed(2),
      metal: +(f1 * (st.metal / s1)).toFixed(2),
      coal: +(f2 * (st.coal / s2)).toFixed(2),
      oil: +(f2 * (st.oil / s2)).toFixed(2),
      gold: +(f3).toFixed(2),
    };

    const present = Object.values(mix).filter((v) => v >= 0.04);
    const diversity = present.length;
    const totalQty = +(f0 + f1 + f2 + f3).toFixed(2);
    const capabilities = [];
    let capMult = 1.0 + Math.max(0, diversity - 1) * 0.12;

    const foodSup = mix.grain + mix.fish;
    if (foodSup >= 0.12) {
      capabilities.push(uiText("Provisioned market"));
      capMult += 0.10;
    }
    if (mix.salt >= 0.05 && foodSup >= 0.12) {
      capabilities.push(uiText("Salted supply depot"));
      capMult += 0.10;
    }
    if (mix.timber >= 0.12 && (this.gWater[gi] === 1 || this.gWater[gi] === 2 || this.gWater[gi] === 4)) {
      capabilities.push(uiText("Shipyard and wharf"));
      capMult += 0.12;
    }
    if (mix.metal >= 0.08 && (mix.timber + mix.coal) >= 0.12) {
      capabilities.push(uiText("Ironworks and tooling"));
      capMult += 0.18;
    }
    if (mix.coal >= 0.08 && mix.metal >= 0.08 && emp.techTier >= 1) {
      capabilities.push(uiText("Steam foundry"));
      capMult += 0.24;
    }
    if (mix.oil >= 0.08 && mix.metal >= 0.08 && emp.techTier >= 2) {
      capabilities.push(uiText("Motorized logistics"));
      capMult += 0.28;
    }
    if (mix.gold >= 0.06 && diversity >= 4) {
      capabilities.push(uiText("Merchant guild and mint"));
      capMult += 0.20;
    }
    if (diversity >= 6) {
      capabilities.push(uiText("Cosmopolitan hub"));
      capMult += 0.22;
    }

    return { mix, diversity, totalQty, capabilities, capMult };
  }

  _findNearRuin(gi, maxPx) {
    if (!this.ruins || this.ruins.length === 0) return null;
    const { x, y } = this.toPixelCoords(gi);
    let best = null;
    let bestD = maxPx;
    for (const r of this.ruins) {
      const d = Math.hypot(r.x - x, r.y - y);
      if (d <= bestD) {
        bestD = d;
        best = r;
      }
    }
    return best;
  }

  classifySettlements() {
    const prevTowns = this.settlements || [];
    const towns = [];
    const usedCells = new Set();
    const perEmpCount = new Map();
    const ruinPxRadius = Math.max(4, Math.round(22 / Math.max(0.5, this.cellKm)));

    const addTown = (gi, empId, archetype, reason, extra = {}) => {
      // Prevent duplicate towns on adjacent coarse cells unless Capital
      const gx = gi % this.GX;
      const gy = Math.floor(gi / this.GX);
      if (archetype !== "planned_capital" && !extra.allowDense) {
        for (let dy = -2; dy <= 2; dy++) {
          for (let dx = -2; dx <= 2; dx++) {
            if (usedCells.has((gy + dy) * this.GX + (gx + dx))) return;
          }
        }
      }
      usedCells.add(gi);

      const { x, y } = this.toPixelCoords(gi);
      const { lat, lon } = this.pixelToLatLon(x, y);
      const emp = this.empires[empId] || this.empires[0];
      const tier = emp ? TECH_TIERS[emp.techTier] : TECH_TIERS[0];

      // Incoming trunk bearings & modes + Rail Viability Gate
      const bearings = [];
      let minGrade = 1.0;
      let totalFlux = 0;
      for (const nb of this.adj[gi]) {
        minGrade = Math.min(minGrade, this.edgeSlope[nb.eid]);
        if (emp && emp.D[nb.eid] > 0.22) {
          const p2 = this.toPixelCoords(nb.to);
          const deg = Math.round(((Math.atan2(p2.y - y, p2.x - x) * 180) / Math.PI + 360) % 360);
          bearings.push({ deg, mode: emp.edgeModeActive[nb.eid], strength: +emp.D[nb.eid].toFixed(2) });
          totalFlux += emp.Q[nb.eid];
        }
      }

      const railViable = tier.maxRailGrade > 0 && minGrade <= tier.maxRailGrade;
      const railNote = tier.maxRailGrade === 0
        ? uiText("Pre-industrial: rail not yet unlocked")
        : railViable
          ? uiText("Rail viable (gentlest corridor grade {grade}%, limit {limit}%)", { grade: (minGrade * 100).toFixed(1), limit: (tier.maxRailGrade * 100).toFixed(1) })
          : uiText("Rail blocked by terrain (gentlest corridor grade {grade}% is steeper than the {limit}% limit)", { grade: (minGrade * 100).toFixed(1), limit: (tier.maxRailGrade * 100).toFixed(1) });

      // Local node supply profile (diversity & quantity directly drive capabilities & population!)
      const supply = this.getNodeSupplyProfile(gi, emp);

      // Order-of-magnitude compact populations scaled by local resource diversity & empire supply health
      const fluxFactor = Math.sqrt(Math.max(0, totalFlux));
      const basePop = archetype === "planned_capital"
        ? 3800 + Math.round(fluxFactor * 6800)
        : 380 + Math.round(fluxFactor * 1450);
      const tierMult = [1.0, 1.20, 1.45, 1.75][tier.id] || 1.0;
      const capPop = archetype === "planned_capital" ? 95000 : 34000;
      const healthMult = emp?.stats?.ratios ? Math.max(0.55, Math.min(1.15, emp.stats.ratios.bottleneck)) : 1.0;
      const targetPop = Math.min(capPop, Math.round(basePop * tierMult * supply.capMult * healthMult));
      const dCapKmTown = emp ? Math.hypot(x - emp.capital.x, y - emp.capital.y) * this.cellKm : 0;
      const capQoL = emp?.stats?.capitalQoL || 1.0;
      const qolDemandMult = +(1.0 + (capQoL - 1.0) * Math.exp(-dCapKmTown / 190.0)).toFixed(2);

      const mem = this.townMemory.get(gi);
      let pop = targetPop;
      let lifecycle = extra.lifecycle || null;
      if (mem) {
        const rate = targetPop >= mem.pop ? 0.09 : 0.07;
        pop = Math.round(mem.pop * (1.0 - rate) + targetPop * rate);
        const delta = pop - mem.pop;
        if (!lifecycle) {
          if (mem.archetype !== archetype && mem.archetype === "extraction" && archetype === "market_hub") {
            lifecycle = uiText("Pivoted (cleared to farmland)");
          } else if (delta > Math.max(18, mem.pop * 0.012)) {
            lifecycle = uiText("Growing");
          } else if (delta < -Math.max(18, mem.pop * 0.012)) {
            lifecycle = uiText("Declining");
          } else {
            lifecycle = uiText("Stable|growth");
          }
        }
        mem.pop = pop;
        mem.peakPop = Math.max(mem.peakPop, pop);
        mem.archetype = archetype;
        mem.ownerId = empId;
        if (!mem.history) mem.history = [{ year: mem.foundedYear ?? this.year, pop }];
        const lastPt = mem.history[mem.history.length - 1];
        if (!lastPt || (this.year - lastPt.year) >= 8) {
          mem.history.push({ year: this.year, pop });
          if (mem.history.length > 40) mem.history.shift();
        }
      } else {
        // Newly founded settlements start as modest pioneer villages/capitals and grow organically over decades
        let initPop = archetype === "planned_capital"
          ? Math.min(targetPop, 4200)
          : Math.min(targetPop, 480 + Math.round(targetPop * 0.14));
        const reclaimedRuin = archetype !== "planned_capital" ? this._findNearRuin(gi, ruinPxRadius) : null;
        if (reclaimedRuin) {
          this.ruins = this.ruins.filter((r) => r.id !== reclaimedRuin.id);
          initPop = Math.round(initPop * 1.35);
          if (!lifecycle) lifecycle = uiText("Rebuilt on ruins");
        }
        pop = initPop;
        this.townMemory.set(gi, {
          pop,
          peakPop: pop,
          archetype,
          ownerId: empId,
          foundedYear: this.year,
          history: [{ year: this.year, pop }],
        });
        if (!lifecycle) lifecycle = uiText("Newly founded");
      }

      const activeMem = this.townMemory.get(gi);
      const townPressures = [];
      let shockDrag = 0;
      if (this.pressureConfig?.intensity !== "off") {
        for (const pl of this.pressures.plagues) {
          if (pl.gi === gi || Math.hypot(pl.x - x, pl.y - y) <= 12) {
            townPressures.push("Plague");
            shockDrag += pl.severity || 0.05;
            break;
          }
        }
        for (const w of this.pressures.wars) {
          if (Math.hypot(w.x - x, w.y - y) <= w.r) {
            townPressures.push(w.kind === "civil" ? "Civil War" : w.kind === "bandit" ? "Bandit Raids" : "At War");
            shockDrag += w.popDrain || 0.045;
            break;
          }
        }
        for (const d of this.pressures.droughts) {
          if (Math.hypot(d.x - x, d.y - y) <= d.r) {
            townPressures.push("Drought");
            shockDrag += 0.02;
            break;
          }
        }
        for (const ds of this.pressures.disasters) {
          if (Math.hypot(ds.x - x, ds.y - y) <= ds.r) {
            townPressures.push(ds.subKind);
            shockDrag += 0.04;
            break;
          }
        }
      }
      if (shockDrag > 0 && archetype !== "planned_capital") {
        pop = Math.max(120, Math.round(pop * (1.0 - Math.min(0.18, shockDrag))));
        if (activeMem) activeMem.pop = pop;
        lifecycle = uiText(townPressures[0]);
      }

      const mobilizedPop = this.getTownMobilized(gi);
      const laborMult = +this.getTownLaborFactor(gi, pop).toFixed(2);
      const adjSupply = laborMult < 1.0
        ? {
            ...supply,
            totalQty: +(supply.totalQty * laborMult).toFixed(2),
            mix: Object.fromEntries(Object.entries(supply.mix).map(([k, v]) => [k, +(v * laborMult).toFixed(2)])),
          }
        : supply;

      const mix = adjSupply.mix || {};
      const localFood = (mix.grain || 0) + (mix.fish || 0) + (mix.salt || 0) * 0.5 + (this.gFood[gi] || 0) * 0.25;
      const reqFood = 0.08 + Math.pow(pop / 12000, 0.75) * 0.14;
      const localFoodRatio = Math.min(1.35, localFood / Math.max(0.06, reqFood));
      let maxConnD = 0;
      if (emp) {
        for (const nb of this.adj[gi]) {
          if (emp.D[nb.eid] > maxConnD) maxConnD = emp.D[nb.eid];
        }
      }
      const connFactor = Math.min(1.0, maxConnD / 0.40);
      const empFoodRatio = emp?.stats?.ratios?.food ?? 1.0;
      const effFood = (emp && gi === emp.capital.gi)
        ? Math.max(localFoodRatio, empFoodRatio)
        : (0.58 * localFoodRatio + 0.42 * empFoodRatio * (0.35 + 0.65 * connFactor));
      const townEntityId = `set-${gi}`;
      const townName = this.registerEntityName(townEntityId, "settlement", this._genTownName(gi));
      const localOrgs = this.organizations.filter((o) => o.empId === empId && o.memberTownGis.includes(gi));
      const localPois = this.pois.filter((p) => p.empId === empId && p.gi === gi);
      const hasGuild = localOrgs.some((o) => o.type === "free_guild");
      const hasCommune = localOrgs.some((o) => o.type === "peasant_commune");
      const famineFactor = hasCommune ? 0.60 : 1.0;

      const casPen = Math.min(0.25, ((this.townCasualties.get(gi) || 0) / Math.max(400, pop)) * 0.8);
      const shockPen =
        (townPressures.includes("Plague") ? 0.20 : 0) +
        (townPressures.includes("Drought") ? 0.18 * famineFactor : 0) +
        (townPressures.includes("Bandit Raids") ? 0.12 : 0) +
        (1 - laborMult) * 0.40 +
        casPen;
      const guildBoost = hasGuild ? 0.14 : 0;
      const poiBoost = localPois.some((p) => p.status === "completed") ? 0.08 : 0;
      const provRec = this.provincialCapitals.get(gi);
      const isProvincialCapital = Boolean(provRec && provRec.empId === empId && archetype !== "planned_capital");
      const provBoost = isProvincialCapital ? 0.12 : 0;
      const satisfaction = +Math.max(0.10, Math.min(1.35, effFood - shockPen + guildBoost + poiBoost + provBoost)).toFixed(2);
      const unrest = +Math.min(1.0, this.civilRebellion.get(`${empId}:${gi}`) || 0).toFixed(2);

      const defTarget = (this.empires.length >= MAX_EMPIRES && archetype !== "planned_capital" && (unrest >= 0.35 || satisfaction < 0.75) && emp)
        ? this._findBestDefectionTarget({ gi, x, y, empireId: empId, satisfaction, unrest }, emp)
        : null;

      towns.push({
        id: `town-${towns.length + 1}`,
        entityId: townEntityId,
        name: townName,
        gi,
        x,
        y,
        lat: +lat.toFixed(3),
        lon: +lon.toFixed(3),
        empireId: empId,
        archetype,
        isProvincialCapital,
        defectionTarget: defTarget
          ? {
              empId: defTarget.id,
              empName: defTarget.name,
              empColor: defTarget.color,
              distKm: Math.round(Math.hypot(defTarget.capital.x - x, defTarget.capital.y - y) * this.cellKm),
            }
          : null,
        meta: ARCHETYPE_META[archetype],
        reason,
        population: pop,
        mobilizedPop,
        laborMult,
        satisfaction,
        unrest,
        pacifiedUntil: Math.max(0, this.pacifiedUntil.get(gi) || 0),
        suppressedCount: this.suppressedHubs.get(`${empId}:${gi}`) || 0,
        casualties: Math.round(this.townCasualties.get(gi) || 0),
        localFoodRatio: +localFoodRatio.toFixed(2),
        connFactor: +connFactor.toFixed(2),
        orgIds: localOrgs.map((o) => o.id),
        poiIds: localPois.map((p) => p.id),
        peakPop: activeMem?.peakPop || pop,
        foundedYear: activeMem?.foundedYear ?? this.year,
        popHistory: activeMem?.history ? activeMem.history.slice() : [{ year: this.year, pop }],
        activePressures: townPressures,
        wilderness: +(this.gWilderness?.[gi] || 0).toFixed(2),
        techTier: tier,
        railViable,
        railNote,
        bearings,
        lifecycle,
        supply: adjSupply,
        qolDemandMult,
        waterKind: this.gWater[gi],
      });
      perEmpCount.set(empId, (perEmpCount.get(empId) || 0) + 1);
    };

    // 1. Capitals & User-Stamped Planned Cities / Shrines
    for (const emp of this.empires) {
      addTown(emp.capital.gi, emp.id, "planned_capital", uiText("Imperial capital (where the supply network delivers)"));
    }
    for (const ps of this.plannedSites) {
      const memOwner = this.townMemory.get(ps.gi)?.ownerId;
      const psEmpId = (memOwner !== undefined && this.empires[memOwner]) ? memOwner : 0;
      addTown(
        ps.gi,
        psEmpId,
        ps.archetype || "planned_hub",
        ps.archetype === "pilgrimage" ? uiText("Pilgrimage shrine placed by you") : uiText("Planned city placed by you"),
      );
    }

    // 2. Emergent Nodes per Empire
    for (const emp of this.empires) {
      const rivals = this.empires.filter((o) => o.id !== emp.id);

      // Extraction towns on discovered finite nodes
      for (const n of this.nodes) {
        if (!emp.discovered.has(n.id) || n.renewable) continue;
        const gi = this.toGraphIdx(n.x, n.y);
        const frac = n.max_reserve > 0 ? n.reserve / n.max_reserve : 1;
        const lifecycle = frac < 0.15 ? uiText("Bust, ghost town") : n.recentFlux >= n.prevFlux * 0.95 ? uiText("Boom|growth") : uiText("Mature|growth");
        addTown(
          gi,
          emp.id,
          "extraction",
          uiText("{resource} ({percent}% of the reserve left · {lifecycle})", { resource: n.label, percent: Math.round(frac * 100), lifecycle }),
          { lifecycle },
        );
      }

      // Scan active conductance graph nodes (plus established towns in townMemory so towns persist smoothly!)
      const hasCharter = (emp.stats?.activeCharters?.length || 0) > 0;
      const maxTotalTowns = Math.min(110, 36 + this.empires.length * 14);
      const candidates = [];
      for (let i = 0; i < this.numGraphNodes; i++) {
        if (this.gWater[i] >= 3) continue; // keep towns on land/coast
        const remembered = this.townMemory.get(i);
        if (remembered && remembered.ownerId !== undefined && remembered.ownerId !== emp.id) continue;
        const ownsRemembered = Boolean(remembered && (remembered.ownerId === undefined || remembered.ownerId === emp.id));
        const dThresh = ownsRemembered ? 0.16 : (hasCharter ? 0.30 : 0.40);
        let deg = 0;
        let flux = 0;
        let hasSea = false;
        let hasRiver = false;
        let hasLand = false;
        let hasRail = false;
        let hasSteep = false;
        let hasCrossing = false;
        for (const nb of this.adj[i]) {
          if (emp.D[nb.eid] > dThresh) {
            deg++;
            flux += emp.Q[nb.eid];
            const m = emp.edgeModeActive[nb.eid];
            if (m === 2) hasSea = true;
            else if (m === 1) hasRiver = true;
            else if (m === 3) hasRail = true;
            else hasLand = true;
            if (this.edgeModeBase[nb.eid] === 3) hasCrossing = true;
            if (this.edgeSlope[nb.eid] > 0.03) hasSteep = true;
          }
        }
        const nearRuin = !ownsRemembered && this._findNearRuin(i, ruinPxRadius);
        const wildBonus = (this.pressureConfig?.intensity !== "off" && this.pressureConfig?.wilderness) ? (this.gWilderness[i] * 0.35) : 0;
        const fluxThresh = ((ownsRemembered ? 0.012 : (hasCharter ? 0.045 : 0.085)) + (ownsRemembered ? 0 : wildBonus * 0.05)) * (nearRuin ? 0.62 : 1.0);
        if (deg === 0 || flux < fluxThresh) {
          // Retire long-disconnected ghost towns only after population decays below 320
          if (ownsRemembered && !this.provincialCapitals.has(i)) {
            remembered.pop = Math.round(remembered.pop * 0.88);
            if (remembered.pop < 320) this.townMemory.delete(i);
          }
          continue;
        }
        candidates.push({ i, deg, flux, hasSea, hasRiver, hasLand, hasRail, hasSteep, hasCrossing, remembered: ownsRemembered });
      }
      candidates.sort((a, b) => (b.flux + (b.remembered ? 0.45 : 0)) - (a.flux + (a.remembered ? 0.45 : 0)));

      // Organic multi-century settlement expansion capacity (never evicts already-founded towns)
      const charterSlots = Math.min(28, 4 + Math.floor(Math.sqrt(Math.max(1, this.year)) * 1.25) + emp.techTier * 3);

      for (const c of candidates) {
        if (towns.length >= maxTotalTowns) break;
        if (!c.remembered && (perEmpCount.get(emp.id) || 0) >= charterSlots) continue;
        const { x, y } = this.toPixelCoords(c.i);
        const pIdx = (y | 0) * this.W + (x | 0);

        // Frontier / Garrison near rival pheromone
        let nearRival = false;
        for (const r of rivals) {
          if (r.pheromone[pIdx] > 0.12) nearRival = true;
        }
        if (nearRival) {
          addTown(c.i, emp.id, "frontier", uiText("Contested border between rival empires"));
          continue;
        }

        // Break-of-Bulk (sea/river <-> land, or rail <-> mountain pass)
        if ((hasAny(c.hasSea, c.hasRiver) && (c.hasLand || c.hasRail)) || (c.hasRail && c.hasSteep)) {
          const why = c.hasSea
            ? uiText("Deepwater port where sea cargo meets the land routes")
            : c.hasRiver
              ? uiText("Navigable river wharf where barges meet the land routes")
              : uiText("Railhead where the line meets a steep mountain pass");
          addTown(c.i, emp.id, "break_of_bulk", why);
          continue;
        }

        // Chokepoint / Bridgehead
        if (c.hasCrossing || (c.hasSteep && c.flux > 0.22)) {
          addTown(c.i, emp.id, "chokepoint", c.hasCrossing ? uiText("Fortified river bridgehead") : uiText("Mountain pass toll chokepoint"));
          continue;
        }

        // Processing / Satellite (5-25 km downwind of capital)
        const dCapKm = Math.hypot(x - emp.capital.x, y - emp.capital.y) * this.cellKm;
        if (dCapKm >= 12 && dCapKm <= 60) {
          const dx = x - emp.capital.x;
          const dy = y - emp.capital.y;
          const dot = dx * this.gWindU[emp.capital.gi] + dy * this.gWindV[emp.capital.gi];
          if (dot > 0 && c.flux > 0.18) {
            addTown(c.i, emp.id, "processing", uiText("Downwind industrial satellite ({distance} km from the capital)", { distance: Math.round(dCapKm) }));
            continue;
          }
        }

        const empRatios = emp.stats.ratios || { food: 1, materials: 1, fuel: 1 };
        const foodCharter = empRatios.food < 0.90;
        const timberCharter = empRatios.materials < 0.90 || (empRatios.fuel < 0.90 && emp.techTier <= 2);

        // Market-Day Hub / Agrarian Farming Satellite (Capital actively charters farming towns under Food demand!)
        if (
          (c.deg >= 2 && this.gFood[c.i] >= 0.26)
          || (dCapKm >= 16 && this.gFood[c.i] >= (foodCharter ? 0.26 : 0.36) && c.flux > (foodCharter ? 0.04 : 0.10))
        ) {
          addTown(
            c.i,
            emp.id,
            "market_hub",
            foodCharter
              ? uiText("Chartered farming satellite (capital food demand · {percent}% farmland)", { percent: Math.round(this.gFood[c.i] * 100) })
              : c.deg >= 3
                ? uiText("Agrarian market hub (converging feeder roads: {count} · {percent}% fertility)", { count: c.deg, percent: Math.round(this.gFood[c.i] * 100) })
                : uiText("Agrarian farming satellite ({percent}% farmland · {distance} km from the capital)", { percent: Math.round(this.gFood[c.i] * 100), distance: Math.round(dCapKm) }),
          );
          continue;
        }

        // Timber / Logging & Sawmill Satellite (Capital charters logging towns under Materials/Fuel demand!)
        if (dCapKm >= 16 && this.gTimber[c.i] >= (timberCharter ? 0.40 : 0.50) && c.flux > (timberCharter ? 0.04 : 0.10)) {
          const isMill = c.hasRiver || this.gWater[c.i] === 1 || this.gWater[c.i] === 2;
          addTown(
            c.i,
            emp.id,
            isMill ? "processing" : "extraction",
            timberCharter
              ? (isMill ? uiText("Chartered sawmill town (capital timber and fuel demand)") : uiText("Chartered logging camp (capital timber and fuel demand)"))
              : (isMill
                ? uiText("River-powered sawmill satellite ({percent}% forest canopy)", { percent: Math.round(this.gTimber[c.i] * 100) })
                : uiText("Timber and logging satellite ({percent}% forest canopy)", { percent: Math.round(this.gTimber[c.i] * 100) })),
            { lifecycle: timberCharter ? uiText("Chartered boom") : uiText("Steady harvest") },
          );
          continue;
        }

        // Waystation / Coaching along long trunks
        if (c.deg === 2 && c.flux > 0.24) {
          addTown(c.i, emp.id, "waystation", uiText("Highway staging post along a busy supply trunk"));
        }
      }
    }

    // Ensure every chartered Provincial Capital persists even during frontier flux dips or right after unification
    for (const [pgi, pc] of this.provincialCapitals.entries()) {
      if (!this.empires[pc.empId] || towns.some((t) => t.gi === pgi)) continue;
      const pMem = this.townMemory.get(pgi);
      const provArch = (pMem?.archetype && pMem.archetype !== "planned_capital") ? pMem.archetype : "market_hub";
      addTown(pgi, pc.empId, provArch, uiText("Chartered provincial capital (autonomous regional seat)"), { allowDense: true });
    }

    // Preserve abandoned settlements as Town Carcasses so later expansion reclaims them more easily.
    const liveRadius = Math.max(4, Math.round(18 / Math.max(0.5, this.cellKm)));
    const ruinDupRadius = Math.max(4, Math.round(16 / Math.max(0.5, this.cellKm)));
    for (const prev of prevTowns) {
      if (prev.archetype === "planned_capital") continue;
      const alive = towns.some((t) => t.gi === prev.gi || Math.hypot(t.x - prev.x, t.y - prev.y) <= liveRadius);
      if (alive) continue;
      const livedLongEnough = (prev.population >= 450) || ((this.year - (prev.foundedYear || 0)) >= 15);
      if (!livedLongEnough) continue;
      const hasRuin = this.ruins.some((r) => r.gi === prev.gi || Math.hypot(r.x - prev.x, r.y - prev.y) <= ruinDupRadius);
      if (!hasRuin) {
        this.ruins.push({
          id: `ruin-${prev.gi}-${this.year}`,
          gi: prev.gi,
          x: prev.x,
          y: prev.y,
          lat: prev.lat,
          lon: prev.lon,
          archetype: prev.archetype,
          peakPop: prev.peakPop || prev.population,
          diedYear: this.year,
          foundedYear: prev.foundedYear || 0,
          popHistory: (prev.popHistory || []).slice(),
        });
      }
    }
    if (this.ruins.length > 80) this.ruins = this.ruins.slice(-80);

    this.settlements = towns;
    this._evaluateSecessionCandidates();
    return towns;
  }

  _evaluateSecessionCandidates() {
    this.topSecessionCandidate = null;
    if (this.empires.length >= MAX_EMPIRES || this.empires.length === 0) return;

    let best = null;
    let bestScore = 0;

    for (const t of this.settlements) {
      t.selfSufficient = false;
      t.secession = null;
      if (t.archetype === "planned_capital" || t.isProvincialCapital) continue;
      const emp = this.empires[t.empireId];
      if (!emp) continue;

      const dCapPx = Math.hypot(t.x - emp.capital.x, t.y - emp.capital.y);
      const dCapKm = dCapPx * this.cellKm;
      if (dCapKm < 105 || t.population < 2600) continue;

      // Identify downstream/local resource nodes closer to this city than to the mother Capital
      const downstreamIds = [];
      let sustenance = 0;
      let materials = 0;
      let fuel = 0;
      let wealth = 0;
      const maxLocalPx = Math.max(45, dCapPx * 0.72);

      for (const n of this.nodes) {
        if (!emp.discovered.has(n.id)) continue;
        if (!n.renewable && n.reserve <= 1.0) continue;
        const dTown = Math.hypot(n.x - t.x, n.y - t.y);
        const dCap = Math.hypot(n.x - emp.capital.x, n.y - emp.capital.y);
        if (dTown < dCap * 0.92 && dTown <= maxLocalPx) {
          downstreamIds.push(n.id);
          const yieldVal = n.richness * (n.renewable ? 1.4 : 1.8);
          if (n.kind === "food" || n.kind === "fish" || n.kind === "salt") sustenance += yieldVal;
          else if (n.kind === "timber" || n.kind === "metal") materials += yieldVal;
          else if (n.kind === "coal" || n.kind === "oil") fuel += yieldVal;
          else if (n.kind === "precious") wealth += yieldVal;
        }
      }

      // Also include continuous local farmland, fisheries & forests around this regional hub
      const localAreaR = Math.min(8, Math.max(3, Math.round(maxLocalPx / Math.max(1, this.cellStepX) * 0.5)));
      const tgx = t.gi % this.GX;
      const tgy = Math.floor(t.gi / this.GX);
      for (let dy = -localAreaR; dy <= localAreaR; dy++) {
        const gy = tgy + dy;
        if (gy < 0 || gy >= this.GY) continue;
        for (let dx = -localAreaR; dx <= localAreaR; dx++) {
          const gx = tgx + dx;
          if (gx < 0 || gx >= this.GX) continue;
          const gi = gy * this.GX + gx;
          if (this.gFood[gi] >= 0.36) sustenance += this.gFood[gi] * 0.04;
          if (this.gFish[gi] >= 0.30) sustenance += this.gFish[gi] * 0.04;
          if (this.gTimber[gi] >= 0.35) materials += this.gTimber[gi] * 0.04;
        }
      }

      const materialBase = materials + fuel + wealth;
      const localIncome = sustenance * 1.2 + materialBase * 1.0;
      const estLocalUpkeep = Math.max(1.0, downstreamIds.length * 0.35);
      const localSurplus = localIncome - estLocalUpkeep;

      if ((downstreamIds.length >= 1 || sustenance >= 0.85) && sustenance >= 0.70 && materialBase >= 0.60 && localSurplus > 0.45) {
        t.selfSufficient = true;
        t.secession = {
          townId: t.id,
          parentEmpireId: emp.id,
          parentName: emp.name,
          downstreamIds,
          count: downstreamIds.length,
          sustenance: +sustenance.toFixed(1),
          materials: +materials.toFixed(1),
          fuel: +fuel.toFixed(1),
          wealth: +wealth.toFixed(1),
          distanceKm: Math.round(dCapKm),
          surplus: +localSurplus.toFixed(1),
          regionalRelation: this.getRegionalCapitalRelation(t),
        };
        const cellKey = `${emp.id}:${t.gi}`;
        const onEmpCooldown = this.year < (this.secessionEmpCooldown.get(emp.id) || 0);
        const score = localSurplus * (1 + dCapKm / 300) * (1 + t.population / 50000);
        if (!onEmpCooldown && !this.dismissedSecessions.has(cellKey) && score > bestScore) {
          bestScore = score;
          best = t;
        }
      }
    }
    if (best) {
      const bKey = `${best.empireId}:${best.gi}`;
      if (!this.secessionTimers.has(bKey)) {
        this.secessionTimers.set(bKey, {
          startedYear: this.year,
          durationYears: 28,
          expiresYear: this.year + 28,
        });
      }
      // Prune stale timers on towns that are not the active docket candidate
      for (const k of [...this.secessionTimers.keys()]) {
        if (k !== bKey) this.secessionTimers.delete(k);
      }
    } else {
      this.secessionTimers.clear();
    }
    this.topSecessionCandidate = best;
  }

  charterProvincialCapital(townOrId, opts = {}) {
    const town = (typeof townOrId === "string")
      ? this.settlements.find((t) => t.id === townOrId)
      : (townOrId?.gi != null ? (this.settlements.find((t) => t.gi === townOrId.gi) || townOrId) : null);
    if (!town) return false;
    const emp = this.empires[town.empireId];
    if (!emp) return false;
    const key = `${emp.id}:${town.gi}`;
    this.provincialCapitals.set(town.gi, { empId: emp.id, grantedYear: this.year, x: town.x, y: town.y });
    this.dismissedSecessions.add(key);
    this.secessionTimers.delete(key);
    this.secessionEmpCooldown.set(emp.id, this.year + 16);
    this.civilRebellion.set(key, 0);
    this.pacifiedUntil.set(town.gi, Math.max(this.pacifiedUntil.get(town.gi) || 0, this.year + 35));
    const townRef = town.entityId || `set-${town.gi}`;
    this.registerEntityName(townRef, "settlement", town.name || this._genTownName(town.gi));
    const why = opts.auto && opts.factors?.length ? opts.factors.slice(0, 2).join(" · ") : "";
    const body = opts.auto && opts.bodyName ? uiText(opts.bodyName) : "";
    const msg = body
      ? (why
        ? uiText("{body} of {emp} charters {town} as a provincial capital ({factors})", { body, factors: why })
        : uiText("{body} of {emp} charters {town} as a provincial capital", { body }))
      : uiText("{emp} charters {town} as a provincial capital");
    this.logEvent("governance", msg, town.x, town.y, {
      refs: { emp: emp.entityId, town: townRef },
      empireIds: [emp.id],
    });
    this.classifySettlements();
    return true;
  }

  dismissSecession(town, opts = {}) {
    if (!town) return;
    const key = `${town.empireId}:${town.gi}`;
    this.dismissedSecessions.add(key);
    this.secessionTimers.delete(key);
    if (town.empireId != null) {
      this.secessionEmpCooldown.set(town.empireId, this.year + 16);
    }
    const prev = this.suppressedHubs.get(key) || 0;
    this.suppressedHubs.set(key, prev + 1);
    const townRef = town.entityId || `set-${town.gi}`;
    const emp = town.empireId != null ? this.empires[town.empireId] : null;
    this.registerEntityName(townRef, "settlement", town.name || this._genTownName(town.gi));
    const why = opts.auto && opts.factors?.length ? opts.factors.slice(0, 2).join(" · ") : "";
    const body = opts.auto && opts.bodyName && emp ? uiText(opts.bodyName) : "";
    const msg = body
      ? (why
        ? uiText("{body} of {emp} denies autonomy to {town} ({factors})", { body, factors: why })
        : uiText("{body} of {emp} denies autonomy to {town}", { body }))
      : uiText("Autonomy suppressed at {town} (unrest rises)");
    this.logEvent("war", msg, town.x, town.y, {
      refs: emp ? { emp: emp.entityId, town: townRef } : { town: townRef },
      empireIds: town.empireId != null ? [town.empireId] : [],
    });
    this._evaluateSecessionCandidates();
  }

  secedeTown(townId, { hostile = false, force = false, auto = false, bodyName = "", factors = [] } = {}) {
    if (this.empires.length >= MAX_EMPIRES) return null;
    const town = this.settlements.find((t) => t.id === townId);
    if (!town || (!town.secession && !force)) return null;
    const parent = this.empires[town.empireId];
    if (!parent) return null;
    this.secessionTimers.delete(`${parent.id}:${town.gi}`);
    this.secessionEmpCooldown.set(parent.id, this.year + 18);

    let downstreamIds = town.secession?.downstreamIds || [];
    if (!town.secession && force) {
      const maxLocalPx = Math.max(40, Math.hypot(town.x - parent.capital.x, town.y - parent.capital.y) * 0.72);
      downstreamIds = [];
      for (const n of this.nodes) {
        if (!parent.discovered.has(n.id)) continue;
        const dTown = Math.hypot(n.x - town.x, n.y - town.y);
        const dCap = Math.hypot(n.x - parent.capital.x, n.y - parent.capital.y);
        if (dTown < dCap * 0.92 && dTown <= maxLocalPx) downstreamIds.push(n.id);
      }
    }

    const newEmp = this.addEmpire(town.x, town.y);
    if (!newEmp) return null;
    newEmp.techTier = parent.techTier;

    const supCnt = this.suppressedHubs.get(`${parent.id}:${town.gi}`) || 0;
    const bitter = hostile || supCnt > 0 || (parent.stats?.ratios?.food ?? 1.0) < 0.80;
    const rel = this.getRelation(parent.id, newEmp.id);
    rel.contacted = true;
    rel.firstContactYear = this.year;
    const townRef = town.entityId || `set-${town.gi}`;
    this.registerEntityName(townRef, "settlement", town.name || this._genTownName(town.gi));
    if (bitter) {
      rel.score = -65;
      newEmp.temperament = "Hostile";
      if (this.pressureConfig?.intensity !== "off" && this.pressureConfig?.rivalWar) {
        rel.warActive = true;
        rel.stance = "At War";
        const mx = Math.round(0.5 * (parent.capital.x + newEmp.capital.x));
        const my = Math.round(0.5 * (parent.capital.y + newEmp.capital.y));
        this._addWar({
          kind: "rival",
          x: mx,
          y: my,
          r: 46,
          untilYear: this.year + 8,
          frictionMult: 2.6,
          popDrain: 0.055,
          empA: parent.id,
          empB: newEmp.id,
        });
      } else {
        rel.stance = "Bitter";
      }
      this.logEvent("diplomacy", uiText("Bitter secession: {town} ({child}) breaks from {parent} (-65)"), town.x, town.y, {
        refs: { town: townRef, child: newEmp.entityId, parent: parent.entityId },
        empireIds: [parent.id, newEmp.id],
      });
    } else {
      rel.score = 22;
      rel.stance = "Cordial";
      newEmp.temperament = "Mercantile";
      const why = auto && factors?.length ? factors.slice(0, 2).join(" · ") : "";
      const body = auto && bodyName ? uiText(bodyName) : "";
      const grantMsg = body
        ? (why
          ? uiText("{body} of {parent} grants peaceful autonomy to {child} (+22) ({factors})", { body, factors: why })
          : uiText("{body} of {parent} grants peaceful autonomy to {child} (+22)", { body }))
        : uiText("{parent} grants peaceful autonomy to {child} (+22)");
      this.logEvent("diplomacy", grantMsg, town.x, town.y, {
        refs: { parent: parent.entityId, child: newEmp.entityId },
        empireIds: [parent.id, newEmp.id],
      });
    }

    // Transfer owned downstream resource nodes from parent empire to the new rival
    const transferSet = new Set(downstreamIds);
    for (const nid of transferSet) {
      parent.discovered.delete(nid);
      newEmp.discovered.add(nid);
      const node = this.nodes.find((n) => n.id === nid);
      if (node) {
        node.owner = newEmp.id;
        // Clear parent pheromone right around transferred nodes and seed new rival pheromone
        const r = 14;
        for (let dy = -r; dy <= r; dy++) {
          const py = node.y + dy;
          if (py < 0 || py >= this.H) continue;
          for (let dx = -r; dx <= r; dx++) {
            const px = node.x + dx;
            if (px < 0 || px >= this.W) continue;
            if (dx * dx + dy * dy <= r * r) {
              const idx = py * this.W + px;
              parent.pheromone[idx] *= 0.15;
              newEmp.pheromone[idx] = Math.max(newEmp.pheromone[idx], 0.55);
            }
          }
        }
      }
    }

    // Transfer nearby conductance edges cleanly so the new rival starts with its local sub-network intact
    for (let e = 0; e < this.numEdges; e++) {
      const pu = this.toPixelCoords(this.edgeU[e]);
      const dNew = Math.hypot(pu.x - town.x, pu.y - town.y);
      const dOld = Math.hypot(pu.x - parent.capital.x, pu.y - parent.capital.y);
      if (dNew < dOld * 0.85) {
        newEmp.D[e] = Math.max(newEmp.D[e], parent.D[e]);
        parent.D[e] *= 0.25;
      }
    }

    this.classifySettlements();
    return newEmp;
  }

  inspectCell(px, py) {
    const x = Math.max(0, Math.min(this.W - 1, Math.round(px)));
    const y = Math.max(0, Math.min(this.H - 1, Math.round(py)));
    const idx = y * this.W + x;
    const gi = this.toGraphIdx(x, y);
    const { lat, lon } = this.pixelToLatLon(x, y);
    const modeNames = [uiText("Road"), uiText("River barge"), uiText("Sea lane"), uiText("Rail")];
    let bestD = 0;
    let activeMode = uiText("Unconnected");
    let ctrlEmp = null;
    let ctrlEmpObj = null;
    for (const emp of this.empires) {
      for (const nb of this.adj[gi]) {
        if (emp.D[nb.eid] > bestD && emp.D[nb.eid] > 0.25) {
          bestD = emp.D[nb.eid];
          activeMode = `${modeNames[emp.edgeModeActive[nb.eid]]} (D=${bestD.toFixed(2)})`;
          ctrlEmp = emp.name;
          ctrlEmpObj = emp;
        }
      }
    }
    return {
      x,
      y,
      gi,
      elev: this.elevation[idx],
      slopePct: (this.slope[idx] / 10).toFixed(1),
      lat,
      lon,
      waterCode: this.water[idx],
      foodPct: Math.round((this.gFood[gi] || 0) * 100),
      timberPct: Math.round((this.gTimber[gi] || 0) * 100),
      wildPct: Math.round((this.gWilderness?.[gi] || 0) * 100),
      ctrlEmp,
      activeMode,
      supply: ctrlEmpObj ? this.getNodeSupplyProfile(gi, ctrlEmpObj) : null,
    };
  }

  exportRoadSegments() {
    const out = [];
    const gPosX = this.gPosX;
    const gPosY = this.gPosY;
    const edgeU = this.edgeU;
    const edgeV = this.edgeV;

    for (let empIdx = 0; empIdx < this.empires.length; empIdx++) {
      const emp = this.empires[empIdx];
      const D = emp.D;
      const Q = emp.Q;
      const modeArr = emp.edgeModeActive;

      // Discrete visual anchors that are allowed to be degree-1 road endpoints
      const anchors = new Set([emp.capital.gi]);
      for (const ps of this.plannedSites) anchors.add(ps.gi);
      for (const [pgi, pc] of this.provincialCapitals.entries()) {
        if (pc.empId === emp.id) anchors.add(pgi);
      }
      for (const t of this.settlements) {
        if (t.empireId === emp.id) anchors.add(t.gi);
      }
      for (const n of this.nodes) {
        if (emp.discovered.has(n.id)) anchors.add(this.toGraphIdx(n.x, n.y));
      }

      // 1. Collect active edges above meaningful conductance & flux thresholds
      const activeEdges = new Set();
      const adj = new Map();
      const addAdj = (a, b, eid) => {
        let m = adj.get(a);
        if (!m) { m = new Map(); adj.set(a, m); }
        m.set(b, eid);
      };
      const removeEdge = (eid) => {
        if (!activeEdges.delete(eid)) return;
        const u = edgeU[eid];
        const v = edgeV[eid];
        adj.get(u)?.delete(v);
        adj.get(v)?.delete(u);
      };

      for (let e = 0; e < this.numEdges; e++) {
        const d = D[e];
        const q = Q[e];
        if ((d >= 0.28 && q >= 0.032) || (d >= 0.44 && q >= 0.018)) {
          activeEdges.add(e);
          addAdj(edgeU[e], edgeV[e], e);
          addAdj(edgeV[e], edgeU[e], e);
        }
      }

      // 2. Break 1-cell triangular micro-loops (drop weakest chord while keeping connectivity)
      const weightOf = (eid) => Q[eid] * (0.45 + D[eid]);
      const sorted = Array.from(activeEdges).sort((a, b) => weightOf(a) - weightOf(b));
      for (const e of sorted) {
        if (!activeEdges.has(e)) continue;
        const u = edgeU[e];
        const v = edgeV[e];
        const nu = adj.get(u);
        const nv = adj.get(v);
        if (!nu || !nv || nu.size <= 1 || nv.size <= 1) continue;
        let redundant = false;
        for (const [w, eUW] of nu.entries()) {
          if (w === v) continue;
          const eVW = nv.get(w);
          if (eVW !== undefined && weightOf(e) <= Math.min(weightOf(eUW), weightOf(eVW)) * 1.05) {
            redundant = true;
            break;
          }
        }
        if (redundant) removeEdge(e);
      }

      // 3. Iteratively prune non-anchor degree-1 dead-end twigs
      const queue = [];
      for (const [node, nbrs] of adj.entries()) {
        if (nbrs.size === 1 && !anchors.has(node)) queue.push(node);
      }
      while (queue.length > 0) {
        const u = queue.pop();
        if (anchors.has(u)) continue;
        const nu = adj.get(u);
        if (!nu || nu.size !== 1) continue;
        const [[v, eid]] = nu.entries();
        removeEdge(eid);
        const nv = adj.get(v);
        if (nv && nv.size === 1 && !anchors.has(v)) queue.push(v);
      }

      for (const e of activeEdges) {
        const u = edgeU[e];
        const v = edgeV[e];
        if (this.wrapX && Math.abs(gPosX[v] - gPosX[u]) > this.W * 0.5) continue;
        if (this.wrapY && Math.abs(gPosY[v] - gPosY[u]) > this.H * 0.5) continue;
        out.push(gPosX[u], gPosY[u], gPosX[v], gPosY[v], empIdx, modeArr[e], D[e], Q[e]);
      }
    }
    return new Float32Array(out);
  }

  getRenderSnapshot(wantPheromone = false, fullSync = false) {
    const newEvents = this._pendingEvents.length ? this._pendingEvents.splice(0) : null;
    const includeHistory = fullSync || this._historyDirty;
    const includeNames = fullSync || this._namesDirty;
    this._historyDirty = false;
    this._namesDirty = false;
    const empires = this.empires.map((e) => ({
      id: e.id,
      entityId: e.entityId,
      name: e.name,
      color: e.color,
      rgb: e.rgb,
      temperament: e.temperament,
      governance: e.governance || "chiefdom",
      ethos: (e.ethos || []).slice(),
      ruler: e.ruler ? { ...e.ruler, traits: (e.ruler.traits || []).slice() } : null,
      reignHistory: (e.reignHistory || []).slice(-12),
      capital: { ...e.capital },
      techTier: e.techTier,
      stats: { ...e.stats },
      relations: this.listRelations(e.id),
      pheromone: wantPheromone ? new Float32Array(e.pheromone) : null,
    }));
    const transfer = [];
    const roadSegments = this.exportRoadSegments();
    transfer.push(roadSegments.buffer);
    if (wantPheromone) {
      for (const e of empires) {
        if (e.pheromone) transfer.push(e.pheromone.buffer);
      }
    }
    const payload = {
      year: this.year,
      tickCount: this.tickCount,
      W: this.W,
      H: this.H,
      GX: this.GX,
      GY: this.GY,
      spanKm: this.spanKm,
      cellKm: this.cellKm,
      bounds: this.bounds,
      wrapX: this.wrapX,
      wrapY: this.wrapY,
      projection: this.projection,
      empires,
      settlements: this.settlements,
      ruins: this.ruins,
      nodes: this.nodes,
      armies: this.armies.map((a) => ({
        ...a,
        pathPts: (a.path && a.pathIdx < a.path.length)
          ? a.path.slice(a.pathIdx).map((gi) => {
              const p = this.toPixelCoords(gi);
              return [p.x, p.y];
            })
          : [],
        path: undefined,
      })),
      migrations: this.migrations.map((m) => ({
        ...m,
        pathPts: (m.path && m.pathIdx < m.path.length)
          ? m.path.slice(m.pathIdx).map((gi) => {
              const p = this.toPixelCoords(gi);
              return [p.x, p.y];
            })
          : [],
        path: undefined,
      })),
      pressures: this.pressures,
      pressureConfig: this.pressureConfig,
      organizations: this.organizations.map((o) => {
        const dur = o.durationYears || 32;
        const exp = o.expiresYear ?? (o.formedYear + dur);
        return {
          ...o,
          durationYears: dur,
          expiresYear: exp,
          yearsLeft: Math.max(0, exp - this.year),
          autoDecision: this.evaluateOrgDecision(o),
          memberTowns: (o.memberTownGis || []).map((gi) => {
            const p = this.toPixelCoords(gi);
            return {
              gi,
              entityId: `set-${gi}`,
              name: this.getEntityName(`set-${gi}`, this._genTownName(gi)),
              x: p.x,
              y: p.y,
            };
          }),
        };
      }),
      pois: this.pois,
      topSecessionCandidate: this.topSecessionCandidate
        ? (() => {
            const c = this.topSecessionCandidate;
            const timer = this.secessionTimers.get(`${c.empireId}:${c.gi}`);
            const dur = timer?.durationYears || 28;
            const exp = timer?.expiresYear ?? (this.year + dur);
            return {
              ...c,
              secession: c.secession
                ? {
                    ...c.secession,
                    durationYears: dur,
                    expiresYear: exp,
                    yearsLeft: Math.max(0, exp - this.year),
                    autoDecision: this.evaluateSecessionDecision(c),
                  }
                : null,
            };
          })()
        : null,
      chronicle: fullSync ? this.getFormattedChronicle() : null,
      newEvents,
      historySeries: includeHistory ? this.historySeries : null,
      nameOverrides: includeNames ? Object.fromEntries(this.nameRegistry) : null,
      fullSync,
      areaDirty: this.areaResourcesDirty,
      areaFields: this.areaResourcesDirty
        ? {
            gFood: new Float32Array(this.gFood),
            gTimber: new Float32Array(this.gTimber),
            gFish: new Float32Array(this.gFish),
            gWilderness: new Float32Array(this.gWilderness),
          }
        : null,
      roadSegments,
    };
    if (payload.areaFields) {
      transfer.push(
        payload.areaFields.gFood.buffer,
        payload.areaFields.gTimber.buffer,
        payload.areaFields.gFish.buffer,
        payload.areaFields.gWilderness.buffer,
      );
      this.areaResourcesDirty = false;
    }
    return { payload, transfer };
  }
}

function hasAny(a, b) {
  return Boolean(a || b);
}
