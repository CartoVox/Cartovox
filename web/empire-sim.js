/**
 * Interactive UI controller & Canvas renderer for CartoVox Regional Empire Builder.
 */

import {
  ARCHETYPE_META,
  EmpireSlimeSim,
  GOVERNANCE_TYPES,
  MAX_EMPIRES,
  ORG_TYPES,
  POI_TYPES,
  TECH_TIERS,
  uiText,
} from "./empire-sim-engine.js";

const $ = (id) => document.getElementById(id);
/** The interface language the page speaks (web/interface-language.js). */
const interfaceLanguage = () => globalThis.__atlasInterfaceLanguage?.language?.() || "en";
/** A number in the reader's figures. */
const fmt = (value, options) => Number(value).toLocaleString(globalThis.AtlasInterfaceLanguage?.locale?.() || undefined, options);
/** A number with a fixed count of decimals, in the reader's figures. */
const fixed = (value, digits = 1) => fmt(Number(value) || 0, { minimumFractionDigits: digits, maximumFractionDigits: digits });
/** A chronicle event kind as the reader sees it. */
function kindLabel(kind) {
  switch (kind) {
    case "war": return uiText("War");
    case "diplomacy": return uiText("Diplomacy");
    case "governance": return uiText("Government");
    case "organization": return uiText("Organisation");
    case "poi": return uiText("Great work");
    case "migration": return uiText("Migration");
    case "conquest": return uiText("Conquest");
    case "plague": return uiText("Plague");
    case "drought": return uiText("Drought");
    case "disaster": return uiText("Disaster");
    default: return String(kind || "");
  }
}
const PREFS_KEY = "cartovox.empire_sim.prefs.v1";

function loadSavedPrefs() {
  try {
    const raw = localStorage.getItem(PREFS_KEY);
    return raw ? JSON.parse(raw) : null;
  } catch {
    return null;
  }
}

let savePrefsTimer = null;
function savePrefsSoon() {
  clearTimeout(savePrefsTimer);
  savePrefsTimer = setTimeout(() => {
    try {
      const payload = {
        worldId: state.worldId,
        regionId: state.regionId,
        spanKm: state.spanKm,
        offscreenMult: state.offscreenMult,
        boundShape: state.boundShape,
        center: state.center,
        speed: state.speed,
        techMode: $("tech-select")?.value || "auto",
        mapStyle: state.mapStyle,
        epoch: state.epoch,
        layers: state.layers,
        view: {
          zoom: state.view.zoom,
          panX: state.view.panX,
          panY: state.view.panY,
        },
      };
      localStorage.setItem(PREFS_KEY, JSON.stringify(payload));
    } catch {}
  }, 180);
}

const state = {
  worlds: [],
  worldId: null,
  regionId: "",        // "" = auto/world, "world" = force world map, "<N>" = high-res continent/region N
  regions: [],
  overview: null,
  sim: null,
  running: true,
  speed: 0.4,
  stepCarry: 0,
  tool: "inspect", // capital | rival | planned | shrine | infra | inspect
  tinkerMode: false,
  tinkerSub: "nodes",  // "nodes" | "rivers" | "terrain" | "disasters"
  tinkerKind: "metal",
  tinkerDisasterKind: "plague",
  tinkerRiverQ: 220,
  tinkerTerrainMult: 4.0,
  tinkerBrushRadius: 20,
  paintingTerrain: false,
  penaltyCanvas: null,
  penaltyDirty: false,
  drawingRiver: null,  // active river reach being drawn
  draggingRiverPts: null, // [{ rv, idx }, ...] welded junction vertices moving together
  riverSnapTarget: null,  // { x, y, targetRv, insertAt } live magnetic snap preview
  draggingNode: null,
  draggingCapital: null,
  boxResize: null,     // { corner: 'tl'|'tr'|'br'|'bl', x0, y0, x1, y1 }
  undoStack: [],
  redoStack: [],
  selectedTown: null,
  selectedNode: null,
  selectedPoi: null,
  areaCard: null,
  cameraAnim: null,
  collapsedEmpires: new Set(),
  inspectorCollapsed: false,
  inspectorHasTarget: false,
  epoch: { calendarName: "Custom", eraAbbr: "AE", offset: 0 },
  calendars: [],
  pinnedEventKeys: new Set(),
  vaultMeta: { vaults: [], existing_pins: 0, max_pins: 200, regional_maps: {} },
  chronicleCache: [],
  historySeriesCache: [],
  nameOverrides: {},
  runId: `run-${Date.now().toString(36)}`,
  worker: null,
  roadsCanvas: null,
  roadSegments: null,
  canUndo: false,
  canRedo: false,
  lastTelemetryMs: 0,
  cellInspectReq: 0,
  lastCellInspectPx: null,
  explorer: {
    open: false,
    tab: "log",
    kindFilter: "all",
    empFilter: "all",
    yrMin: "",
    yrMax: "",
    search: "",
    metric: "econIndex",
  },
  spanKm: 800,         // Visible base viewport span (auto-set from main map zoom)
  offscreenMult: 2,    // 1..16, "1km", or "whole"
  boundShape: "square", // "square" | "circle"
  simSpanKm: 1600,     // Actual simulated domain span (spanKm * offscreenMult, capped)
  center: { lat: 45, lon: 10 },
  layers: {
    resources: true,
    farmland: true,
    forests: true,
    fisheries: true,
    pheromone: false,
    trunks: true,
    towns: true,
    pressures: true,
  },
  mapStyle: "relief",
  mapStyleSeq: 0,
  mapImageCache: new Map(),
  mapImage: null,
  backdropImage: null,
  simRectNorm: null,
  rivers: [],
  terrainCanvas: null,
  farmlandCanvas: null,
  forestCanvas: null,
  fisheriesCanvas: null,
  wildernessCanvas: null,
  pheromoneCanvas: null,
  pheromoneCtx: null,
  pheromoneImg: null,
  loadSeq: 0,
  selectSeq: 0,
  switching: false,
  runPlace: null,
  spanTimer: null,
  view: {
    zoom: 1.0,
    panX: 0,
    panY: 0,
    dragging: false,
    didDrag: false,
    dragStartX: 0,
    dragStartY: 0,
    panStartX: 0,
    panStartY: 0,
  },
};

const mainCanvas = $("sim-canvas");
const mainCtx = mainCanvas.getContext("2d");
const miniCanvas = $("minimap-canvas");
const miniCtx = miniCanvas.getContext("2d");

function resizeCanvas() {
  const parent = mainCanvas.parentElement;
  if (!parent) return;
  const w = Math.max(320, parent.clientWidth);
  const h = Math.max(240, parent.clientHeight);
  if (mainCanvas.width !== w || mainCanvas.height !== h) {
    mainCanvas.width = w;
    mainCanvas.height = h;
    requestDraw();
    if (state.sim) clampPan();
  }
}

function decodeB64(b64, Ctor) {
  const bin = atob(b64);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  return new Ctor(bytes.buffer);
}

async function fetchJson(url) {
  const res = await fetch(url);
  if (!res.ok) throw new Error(uiText("HTTP {status} from {url}", { status: res.status, url }));
  return res.json();
}

function setStatus(msg) {
  $("status-line").textContent = msg;
}

function syncPlayButton() {
  const btn = $("btn-play");
  if (btn) btn.textContent = state.running ? uiText("Pause") : uiText("Play");
}

function syncTinkerButton() {
  const btn = $("btn-tinker");
  if (btn) btn.textContent = state.tinkerMode ? uiText("Tinker mode: on") : uiText("Tinker mode: off");
}

/** The line under the area controls that says how much ground is simulated. */
function domainReadoutText() {
  const isWhole = state.offscreenMult === "whole";
  const isOneKm = state.offscreenMult === "1km";
  if (isWhole) return uiText("Simulated area: the whole map");
  const span = isOneKm ? 768 : Math.min(14000, state.spanKm * state.offscreenMult);
  const simSize = isOneKm ? 768 : Math.min(1024, Math.max(512, Math.round(span)));
  const digits = isOneKm ? 1 : 2;
  return uiText("Simulated area: {span} km ({cell} km per cell)", {
    span: fmt(span),
    cell: fmt(isOneKm ? 1 : span / simSize, { minimumFractionDigits: digits, maximumFractionDigits: digits }),
  });
}

// The page's own words that the markup leaves empty: written at start-up and
// again whenever the interface language changes.
function syncStaticLabels() {
  syncPlayButton();
  syncTinkerButton();
  const domEl = $("sim-domain-readout");
  if (domEl) domEl.textContent = domainReadoutText();
  const sim = state.sim;
  const yearEl = $("year-readout");
  if (yearEl && !sim) yearEl.textContent = uiText("Year {year} · towns: {count}", { year: fmt(0), count: fmt(0) });
  const inspBtn = $("btn-inspector-toggle");
  if (inspBtn) inspBtn.textContent = state.inspectorCollapsed ? uiText("Expand") : uiText("Collapse");
  const allBtn = $("btn-toggle-all-emps");
  if (allBtn && !sim?.empires?.length) allBtn.textContent = uiText("Collapse all");
  const pill = $("exp-summary-pill");
  if (pill && !sim) pill.textContent = uiText("Events: {shown} / {total} · ★ {pinned}", { shown: fmt(0), total: fmt(0), pinned: fmt(0) });
  if (sim) {
    refreshCommitModalCounts();
  } else {
    const zero = { count: 0 };
    if ($("lbl-pin-capitals")) $("lbl-pin-capitals").textContent = uiText("Capitals ★ ({count})", zero);
    if ($("lbl-pin-prov")) $("lbl-pin-prov").textContent = uiText("Provincial capitals ◈ ({count})", zero);
    if ($("lbl-pin-pois")) $("lbl-pin-pois").textContent = uiText("Finished great works ✦ ({count})", zero);
    if ($("lbl-pin-ruins")) $("lbl-pin-ruins").textContent = uiText("Notable ruins ☠ ({count})", zero);
    if ($("lbl-pin-towns")) $("lbl-pin-towns").textContent = uiText("Towns of {min} people or more ({count})", { min: fmt(5000), count: 0 });
    if ($("commit-ev-pinned-lbl")) $("commit-ev-pinned-lbl").textContent = uiText("Pinned events only ({count} ★)", zero);
    if ($("commit-ev-all-lbl")) $("commit-ev-all-lbl").textContent = uiText("Every event the chronicle filter shows ({count})", zero);
    const budgetEl = $("commit-pin-budget");
    if (budgetEl) {
      budgetEl.textContent = uiText("Pins: +{count} · {total} of {max}", {
        count: 0,
        total: state.vaultMeta?.existing_pins || 0,
        max: state.vaultMeta?.max_pins || 200,
      });
    }
  }
}

function sessionToken() {
  return document.querySelector('meta[name="atlas-session-token"]')?.content || "";
}

function calendarReckoning() {
  const eras = state.vaultMeta?.calendar_eras;
  return Array.isArray(eras) ? eras : [];
}

function worldEraFor(simYr = 0) {
  const eras = calendarReckoning();
  if (!eras.length) return null;
  let chosen = eras[0];
  const year = Math.round(Number(simYr) || 0);
  for (const era of eras) if (Number(era.start) <= year) chosen = era;
  return chosen;
}

function worldYear(simYr = 0) {
  const year = Math.round(Number(simYr) || 0);
  const era = worldEraFor(year);
  if (era) return Math.round(Number(era.first) || 0) + year - Math.round(Number(era.start) || 0);
  return (Math.round(Number(state.epoch?.offset) || 0)) + year;
}

function worldEraAbbr(simYr = 0) {
  const era = worldEraFor(simYr);
  if (era) return String(era.short || era.name || "").trim();
  return String(state.epoch?.eraAbbr || "").trim();
}

function formatWorldYear(simYr, { includeSim = false } = {}) {
  const wy = worldYear(simYr);
  const era = worldEraAbbr(simYr);
  const base = era ? `${fmt(wy)} ${era}` : fmt(wy);
  const eras = calendarReckoning();
  const offset = eras.length
    ? (Math.round(Number(eras[0].first) || 0) - Math.round(Number(eras[0].start) || 0))
    : Math.round(Number(state.epoch?.offset) || 0);
  if (includeSim && offset !== 0) {
    return uiText("{year} (simulation year {sim})", { year: base, sim: fmt(Math.round(simYr || 0)) });
  }
  return base;
}

function calendarEpoch() {
  const eras = calendarReckoning();
  if (eras.length) {
    const first = eras[0];
    return {
      calendar_name: first.name || "World Era",
      era_abbr: first.short || first.name || "AE",
      year_zero_offset: Math.round(Number(first.first) || 0) - Math.round(Number(first.start) || 0),
    };
  }
  return {
    calendar_name: state.epoch.calendarName || "Custom",
    era_abbr: state.epoch.eraAbbr ?? "AE",
    year_zero_offset: Math.round(Number(state.epoch.offset) || 0),
  };
}

function eventPinKey(ev) {
  if (!ev) return "";
  return String(ev.id || `${ev.year}:${ev.kind}:${ev.title}`);
}

function formatEventTitle(ev, overrides = state.nameOverrides) {
  if (!ev) return "";
  const tpl = ev.template || ev.title || "";
  if (!ev.refs || !overrides) return tpl;
  return tpl.replace(/\{([a-zA-Z0-9_]+)\}/g, (m, k) => {
    const refId = ev.refs[k];
    if (!refId) return m;
    const rec = overrides[refId];
    return typeof rec === "string" ? rec : (rec?.name || m);
  });
}

// A new run starts a new chronicle. Nothing is written to the world until
// the author saves the run (post_empire_lore).
function resetEmpireRunJournal() {
  state.runId = `run-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 6)}`;
  state.chronicleCache = [];
  state.historySeriesCache = [];
  // Its own name too: saved under the last run's, it replaced that run's pages.
  $("commit-title-input").value = "";
}

function getEligiblePriorLandmarks() {
  const sim = state.sim;
  const vaults = state.vaultMeta?.vaults || [];
  if (!sim || !sim.bounds || vaults.length === 0) return [];
  const off = worldYear(0);
  const b = sim.bounds;
  const minLat = Math.min(b.lat_s, b.lat_n);
  const maxLat = Math.max(b.lat_s, b.lat_n);
  const minLon = Math.min(b.lon_w, b.lon_e);
  const maxLon = Math.max(b.lon_w, b.lon_e);

  const out = [];
  const seen = new Set();
  for (const v of vaults) {
    if (Number(v.world_start ?? 0) > off) continue;
    for (const lm of v.landmarks || []) {
      const lat = Number(lm.lat);
      const lon = Number(lm.lon);
      if (!Number.isFinite(lat) || !Number.isFinite(lon)) continue;
      if (lat < minLat || lat > maxLat || lon < minLon || lon > maxLon) continue;
      const key = `${lat.toFixed(3)}:${lon.toFixed(3)}:${lm.name}`;
      if (seen.has(key)) continue;
      seen.add(key);
      const priorStart = Number(lm.world_year_start);
      out.push(Number.isFinite(priorStart) ? { ...lm, world_year_start: priorStart - off } : { ...lm });
    }
  }
  return out;
}

function updatePriorVaultsBanner() {
  const row = $("prior-vaults-row");
  const sum = $("prior-vaults-summary");
  if (!row || !sum) return;
  const matches = getEligiblePriorLandmarks();
  if (matches.length === 0) {
    row.style.display = "none";
    return;
  }
  const caps = matches.filter((m) => m.kind === "capital" || m.archetype === "planned_capital").length;
  row.style.display = "block";
  sum.textContent = caps
    ? uiText("Earlier landmarks in view: {count} (up to {year}) · capitals: {capitals}", { count: fmt(matches.length), year: formatWorldYear(0), capitals: fmt(caps) })
    : uiText("Earlier landmarks in view: {count} (up to {year})", { count: fmt(matches.length), year: formatWorldYear(0) });
}

async function loadWorldCalendarAndVaults(worldId) {
  if (!worldId) return;
  const calSel = $("epoch-calendar-select");
  if (calSel) {
    calSel.innerHTML = `<option value="custom">${escapeHtml(uiText("Custom era"))}</option>`;
  }
  state.calendars = [];
  try {
    const res = await fetch(`/api/worlds/${encodeURIComponent(worldId)}/calendars`);
    if (res.ok) {
      const data = await res.json();
      if (state.worldId !== worldId) return;
      const cals = Array.isArray(data.calendars) ? data.calendars : [];
      state.calendars = cals;
      if (calSel) {
        for (const c of cals) {
          const cname = c.name || c.culture_name || c.id || "World Calendar";
          const abbr = c.era?.abbr || c.era?.abbrev || c.era?.name?.split(/\s+/).map((w) => w[0]).join("").toUpperCase() || "AE";
          const sy = Number(c.era?.start_year ?? 0) || 0;
          const opt = document.createElement("option");
          opt.value = String(c.id || cname);
          opt.textContent = uiText("{name} ({era}, year {year})", { name: cname, era: abbr, year: sy });
          opt.dataset.calName = cname;
          opt.dataset.eraAbbr = abbr;
          opt.dataset.startYear = String(sy);
          calSel.appendChild(opt);
        }
        const match = Array.from(calSel.options).find((o) => o.dataset.calName === state.epoch.calendarName);
        if (match) calSel.value = match.value;
      }
    }
  } catch {}

  try {
    const lore = await fetchJson(`/api/worlds/${encodeURIComponent(worldId)}/empire-lore`);
    if (state.worldId !== worldId) return;
    state.vaultMeta = lore || { vaults: [], existing_pins: 0, max_pins: 200, regional_maps: {}, calendar_eras: [] };
    const eras = Array.isArray(lore?.calendar_eras) ? lore.calendar_eras : [];
    if (eras.length > 0) {
      if (calSel) {
        for (const era of eras) {
          const ename = era.name || "World Era";
          const abbr = era.short || era.name?.split(/\s+/).map((w) => w[0]).join("").toUpperCase() || "AE";
          const offset = (Number(era.first) || 0) - (Number(era.start) || 0);
          const opt = document.createElement("option");
          opt.value = `era:${ename}`;
          opt.textContent = uiText("{name} ({era}, offset {offset})", { name: ename, era: abbr, offset });
          opt.dataset.calName = ename;
          opt.dataset.eraAbbr = abbr;
          opt.dataset.startYear = String(offset);
          calSel.appendChild(opt);
        }
      }
      const savedEpoch = loadSavedPrefs()?.epoch;
      const e0 = (savedEpoch && eras.find((era) => (era.name || "World Era") === savedEpoch.calendarName))
        || eras[0];
      state.epoch = {
        calendarName: e0.name || "World Era",
        eraAbbr: e0.short || e0.name || "AE",
        offset: (Number(e0.first) || 0) - (Number(e0.start) || 0),
      };
      if ($("epoch-offset-input")) $("epoch-offset-input").value = String(state.epoch.offset);
      if ($("epoch-era-input")) $("epoch-era-input").value = state.epoch.eraAbbr;
      if (calSel) calSel.value = `era:${state.epoch.calendarName}`;
    }
  } catch {
    state.vaultMeta = { vaults: [], existing_pins: 0, max_pins: 200, regional_maps: {}, calendar_eras: [] };
  }
  updatePriorVaultsBanner();
}

async function init() {
  resizeCanvas();
  window.addEventListener("resize", resizeCanvas);
  bindUI();
  // Coalesce changes made by the controls and map gestures into one paint.
  for (const event of ["click", "change", "input", "keydown"]) {
    window.addEventListener(event, requestDraw, true);
  }
  for (const event of ["wheel", "pointerdown", "pointerup"]) {
    mainCanvas.addEventListener(event, requestDraw, { capture: true, passive: true });
  }
  mainCanvas.addEventListener("pointermove", event => {
    if (event.buttons) requestDraw();
  });
  setStatus(uiText("Starting…"));
  syncStaticLabels();
  window.addEventListener("atlas:interface-language-changed", () => {
    state.worker?.postMessage({ type: "language", language: interfaceLanguage() });
    requestDraw();
    syncStaticLabels();
    updatePressureSliderLabels();
    if (!state.sim) return;
    updateTelemetry();
    if (state.explorer.open) renderExplorer();
    if (state.areaCard) renderAreaInfoCard();
    if (state.selectedTown) renderInspector(state.selectedTown);
    else if (state.selectedNode) renderNodeInspector(state.selectedNode);
    else if (state.selectedPoi) renderPoiInspector(state.selectedPoi);
  });
  const saved = loadSavedPrefs();
  const params = new URLSearchParams(window.location.search);
  const qWorld = params.get("world") || params.get("world_id");
  const qRegion = params.get("region") || "";
  const qLat = parseFloat(params.get("lat"));
  const qLon = parseFloat(params.get("lon"));
  const qSpan = parseFloat(params.get("span_km"));
  const qOff = parseInt(params.get("offscreen"), 10);

  // Restore persisted UI preferences first (explicit URL params override)
  if (saved) {
    if (Number.isFinite(saved.spanKm)) {
      state.spanKm = saved.spanKm;
      $("span-slider").value = String(Math.min(2400, Math.max(200, Math.round(saved.spanKm / 100) * 100)));
      $("span-val").textContent = `${state.spanKm} km`;
    }
    if (saved.offscreenMult != null) {
      state.offscreenMult = saved.offscreenMult;
      $("offscreen-select").value = String(saved.offscreenMult);
    }
    if (saved.boundShape) {
      state.boundShape = saved.boundShape;
      $("bound-shape-select").value = saved.boundShape;
    }
    if (Number.isFinite(saved.speed)) {
      state.speed = saved.speed;
      $("speed-select").value = String(saved.speed);
    }
    if (saved.techMode) {
      $("tech-select").value = String(saved.techMode);
    }
    if (saved.mapStyle) {
      state.mapStyle = saved.mapStyle;
      $("map-style-select").value = saved.mapStyle;
    }
    if (saved.epoch && (!qWorld || qWorld === saved.worldId)) {
      state.epoch = {
        calendarName: saved.epoch.calendarName || "Custom",
        eraAbbr: saved.epoch.eraAbbr ?? "AE",
        offset: Number(saved.epoch.offset) || 0,
      };
      if ($("epoch-offset-input")) $("epoch-offset-input").value = String(state.epoch.offset);
      if ($("epoch-era-input")) $("epoch-era-input").value = state.epoch.eraAbbr;
    }
    if (saved.layers && typeof saved.layers === "object") {
      for (const k of Object.keys(state.layers)) {
        if (typeof saved.layers[k] === "boolean") {
          state.layers[k] = saved.layers[k];
          const el = $(`layer-${k}`);
          if (el) el.checked = saved.layers[k];
        }
      }
    }
  }

  if (Number.isFinite(qSpan) && qSpan >= 200 && qSpan <= 2400) {
    state.spanKm = Math.round(qSpan / 50) * 50;
    $("span-slider").value = String(Math.min(2400, Math.max(200, Math.round(state.spanKm / 100) * 100)));
    $("span-val").textContent = `${state.spanKm} km`;
  }
  if ([1, 2, 4, 8, 16].includes(qOff)) {
    state.offscreenMult = qOff;
    $("offscreen-select").value = String(qOff);
  }
  const hasUrlCenter = Number.isFinite(qLat) && Number.isFinite(qLon);
  const initialCenter = hasUrlCenter
    ? { lat: Math.max(-75, Math.min(75, qLat)), lon: qLon }
    : (saved?.center && (!qWorld || qWorld === saved.worldId) ? saved.center : null);
  state.pendingSavedView = (!hasUrlCenter && saved?.view && (!qWorld || qWorld === saved.worldId)) ? saved.view : null;

  setStatus(uiText("Loading saved worlds…"));
  try {
    const data = await fetchJson("/api/worlds");
    const list = Array.isArray(data) ? data : (data.worlds || []);
    state.worlds = list;
    const sel = $("world-select");
    sel.innerHTML = "";
    for (const w of list) {
      const id = w.id || w.world_id || w.slug;
      const opt = document.createElement("option");
      opt.value = id;
      opt.textContent = w.name || id;
      sel.appendChild(opt);
    }
    if (list.length > 0) {
      const targetWorldId = qWorld || saved?.worldId || null;
      const byParam = targetWorldId && list.find((w) => (w.id || w.world_id || w.slug) === targetWorldId);
      const preferred = byParam || list.find((w) => /earth/i.test(w.name || w.id || "")) || list[0];
      const firstId = preferred.id || preferred.world_id || preferred.slug;
      sel.value = firstId;
      const initRegion = qRegion || (!qWorld && saved?.regionId ? saved.regionId : "");
      state.regionId = initRegion;
      await selectWorld(firstId, initialCenter, initRegion);
    } else {
      setStatus(uiText("No saved CartoVox worlds found."));
    }
  } catch (err) {
    setStatus(uiText("Could not load the worlds: {message}", { message: err.message }));
  }
  requestDraw();
}

function worldName(id = state.worldId) {
  const row = (state.worlds || []).find(w => (w.id || w.world_id || w.slug) === id);
  return row?.name || id;
}

/* The world and place the run on the map belongs to: a world that cannot be
   read leaves the author there, so the run is never saved into the other. */
function runPlace() {
  const { worldId, regionId, overview, regions, center } = state;
  return { worldId, regionId, overview, regions, center };
}

async function selectWorld(worldId, overrideCenter = null, regionParam = "") {
  const turn = ++state.selectSeq;
  state.loadSeq += 1; // a cut-out of the world before is dropped
  setSwitching(true);
  try {
    await readWorld(turn, worldId, overrideCenter, regionParam);
  } catch (error) {
    if (turn !== state.selectSeq) return;
    if (state.runPlace) {
      Object.assign(state, state.runPlace);
      $("world-select").value = state.worldId;
      fillRegions();
      drawMinimap();
      for (const button of document.querySelectorAll('#btn-seed-cradles, [data-tool="capital"]')) button.disabled = false;
      loadWorldCalendarAndVaults(state.worldId);
    }
    setStatus(uiText("Could not load the worlds: {message}", { message: error.message }));
  } finally {
    if (turn === state.selectSeq) setSwitching(false);
  }
}

async function readWorld(turn, worldId, overrideCenter, regionParam) {
  state.worldId = worldId;
  state.regionId = regionParam;
  setStatus(uiText("Loading the overview of {world}…", { world: worldName(worldId) }));
  const regQ = regionParam ? `?region=${encodeURIComponent(regionParam)}` : "";
  const ov = await fetchJson(`/api/worlds/${encodeURIComponent(worldId)}/empire-overview${regQ}`);
  if (turn !== state.selectSeq) return;
  state.overview = ov;
  state.regions = ov.regions || [];
  state.regionId = ov.active_region != null ? String(ov.active_region) : "world";
  fillRegions();

  state.center = overrideCenter || ov.default_center || { lat: 45, lon: 10, rx: 0.5, ry: 0.5 };
  drawMinimap();
  await loadWorldCalendarAndVaults(worldId);
  if (turn !== state.selectSeq) return;
  await cutRegion(state.center.lat, state.center.lon, state.center.rx, state.center.ry);
}

function fillRegions() {
  const rRow = $("region-row");
  const rSel = $("region-select");
  if (state.regions.length > 0) {
    rRow.style.display = "flex";
    rSel.innerHTML = `<option value="world">${escapeHtml(uiText("World map (global)"))}</option>` +
      state.regions.map((r) => `<option value="${r.number}">${escapeHtml(r.name)} (${r.width}×${r.height})</option>`).join("");
    rSel.value = state.regionId;
  } else {
    rRow.style.display = "none";
    rSel.innerHTML = "";
  }
}

function drawMinimap() {
  const ov = state.overview;
  if (!ov) return;
  const w = ov.width;
  const h = ov.height;
  miniCanvas.width = w;
  miniCanvas.height = h;
  const elev = decodeB64(ov.elevation_i16_b64, Int16Array);
  const land = decodeB64(ov.land_u8_b64, Uint8Array);
  const img = miniCtx.createImageData(w, h);
  for (let i = 0; i < w * h; i++) {
    const o = i * 4;
    if (!land[i]) {
      img.data[o] = 24;
      img.data[o + 1] = 48;
      img.data[o + 2] = 74;
    } else {
      const e = Math.max(0, Math.min(1, elev[i] / 3500));
      img.data[o] = Math.round(76 + e * 120);
      img.data[o + 1] = Math.round(98 + e * 80);
      img.data[o + 2] = Math.round(68 + e * 70);
    }
    img.data[o + 3] = 255;
  }
  // Keep the geographic overview as the background for the live viewport.
  const isReg = ov.active_region != null;
  const cx = isReg && Number.isFinite(state.center.rx) ? state.center.rx * w : ((state.center.lon + 180) / 360) * w;
  const cy = isReg && Number.isFinite(state.center.ry) ? state.center.ry * h : ((90 - state.center.lat) / 180) * h;
  const isWhole = state.offscreenMult === "whole";
  const isOneKm = state.offscreenMult === "1km";
  const simSpan = isOneKm ? 768 : Math.min(14000, state.spanKm * state.offscreenMult);
  const fullWKm = isReg ? (ov.source_shape[1] * (ov.cell_km || 8)) : 40000;
  const fullHKm = isReg ? (ov.source_shape[0] * (ov.cell_km || 8)) : 20000;
  const width = isWhole ? w - 2 : Math.max(8, Math.min(w, (simSpan / fullWKm) * w * (isReg ? 1.0 : 1.4)));
  const height = isWhole ? h - 2 : Math.max(6, Math.min(h, (simSpan / fullHKm) * h));
  state.mini = { img, width, height, x: isWhole ? 1 : cx - width / 2, y: isWhole ? 1 : cy - height / 2 };
  drawExtent();
}

function drawExtent() {
  if (!state.mini) return;
  const { img, x, y, width, height } = state.mini;
  miniCtx.putImageData(img, 0, 0);
  miniCtx.strokeStyle = "#f0b44c";
  miniCtx.lineWidth = 2;
  miniCtx.strokeRect(x, y, width, height);
  if (!state.sim) return;
  const sx = width / (state.sim.W * effectiveScale()), sy = height / (state.sim.H * effectiveScale());
  miniCtx.strokeStyle = "#fff";
  miniCtx.lineWidth = 1;
  miniCtx.strokeRect(x - state.view.panX * sx, y - state.view.panY * sy,
    mainCanvas.width * sx, mainCanvas.height * sy);
}

function ensureWorker() {
  if (state.worker) return state.worker;
  const w = new Worker("./empire-sim-worker.js", { type: "module" });
  w.onmessage = handleWorkerMessage;
  w.onerror = (err) => {
    setStatus(uiText("Simulation worker error: {message}", { message: err.message || err }));
  };
  state.worker = w;
  return w;
}

function postWorker(msg, transfer = undefined) {
  const w = ensureWorker();
  if (transfer && transfer.length) w.postMessage(msg, transfer);
  else w.postMessage(msg);
}

const PRESSURE_SLIDERS = [
  ["press-disease", "disease"],
  ["press-famine", "famine"],
  ["press-civil", "civilWar"],
  ["press-bandit", "banditWar"],
  ["press-rival", "rivalWar"],
  ["press-wilderness", "wilderness"],
  ["press-disasters", "disasters"],
  ["press-ethnogenesis", "ethnogenesis"],
];

function updatePressureSliderLabels() {
  for (const [id] of PRESSURE_SLIDERS) {
    const el = $(id);
    const valEl = $(`${id}-val`);
    if (!el || !valEl) continue;
    const v = Number(el.value) || 0;
    valEl.textContent = v <= 0 ? uiText("Off") : `${v}%`;
    valEl.style.color = v <= 0 ? "var(--es-ink-3)" : v >= 150 ? "var(--es-danger)" : v <= 60 ? "var(--es-ok)" : "var(--es-ink-2)";
  }
}

function readPressureConfigFromUI() {
  const cfg = {
    intensity: $("pressure-intensity")?.value || "historical",
  };
  let anyActive = false;
  for (const [id, key] of PRESSURE_SLIDERS) {
    const raw = Number($(id)?.value ?? 100);
    const scale = Number.isFinite(raw) ? +(Math.max(0, Math.min(200, raw)) / 100).toFixed(2) : 1.0;
    cfg[key] = scale;
    if (scale > 0) anyActive = true;
  }
  if (!anyActive) cfg.intensity = "off";
  return cfg;
}

function syncWorkerPressureConfig() {
  updatePressureSliderLabels();
  postWorker({
    type: "setPressureConfig",
    config: readPressureConfigFromUI(),
  });
}

function buildRoadsCache() {
  const sim = state.sim;
  const segs = state.roadSegments;
  if (!sim || !segs) return;
  const scale = sim.W <= 768 ? 2 : 1.5;
  const cw = Math.round(sim.W * scale);
  const ch = Math.round(sim.H * scale);
  if (!state.roadsCanvas || state.roadsCanvas.width !== cw || state.roadsCanvas.height !== ch) {
    state.roadsCanvas = document.createElement("canvas");
    state.roadsCanvas.width = cw;
    state.roadsCanvas.height = ch;
  }
  const ctx = state.roadsCanvas.getContext("2d");
  ctx.setTransform(scale, 0, 0, scale, 0, 0);
  ctx.clearRect(0, 0, sim.W, sim.H);
  ctx.lineCap = "round";
  ctx.lineJoin = "round";

  const nSeg = segs.length / 8;
  // Two-pass layering: draw minor feeders first, then major trunks/rail/shipping cleanly on top
  for (let pass = 0; pass < 2; pass++) {
    for (let i = 0; i < nSeg; i++) {
      const o = i * 8;
      const d = segs[o + 6];
      const q = segs[o + 7];
      const isMajor = d >= 0.58 && q >= 0.04;
      if ((pass === 0 && isMajor) || (pass === 1 && !isMajor)) continue;

      const x0 = segs[o];
      const y0 = segs[o + 1];
      const x1 = segs[o + 2];
      const y1 = segs[o + 3];
      const empIdx = Math.round(segs[o + 4]);
      const mode = Math.round(segs[o + 5]);
      const emp = sim.empires[empIdx];
      const empCol = emp ? emp.color : "#f0b44c";

      ctx.beginPath();
      ctx.moveTo(x0, y0);
      ctx.lineTo(x1, y1);

      if (mode === 3) {
        const rw = Math.max(1.2, Math.min(2.6, 0.8 + d * 1.1));
        ctx.globalAlpha = 0.94;
        ctx.setLineDash([]);
        ctx.strokeStyle = "#181c24";
        ctx.lineWidth = rw + 0.9;
        ctx.stroke();
        ctx.strokeStyle = "#f4f6fa";
        ctx.lineWidth = rw * 0.68;
        ctx.setLineDash([3.5, 2.5]);
        ctx.stroke();
      } else if (mode === 2) {
        ctx.globalAlpha = Math.min(0.86, 0.36 + d * 0.35);
        ctx.strokeStyle = "#4ea8de";
        ctx.lineWidth = Math.max(0.95, Math.min(2.2, 0.6 + d * 1.0));
        ctx.setLineDash([5, 3.5]);
        ctx.stroke();
      } else if (mode === 1) {
        ctx.globalAlpha = Math.min(0.90, 0.42 + d * 0.36);
        ctx.strokeStyle = "#72efdd";
        ctx.lineWidth = Math.max(1.0, Math.min(2.4, 0.7 + d * 1.05));
        ctx.setLineDash([4.5, 2.2]);
        ctx.stroke();
      } else if (!isMajor) {
        const rw = Math.max(0.85, Math.min(1.45, 0.6 + d * 1.1));
        ctx.globalAlpha = Math.min(0.76, 0.34 + d * 0.65);
        ctx.setLineDash([]);
        ctx.strokeStyle = empCol;
        ctx.lineWidth = rw;
        ctx.stroke();
      } else {
        const rw = Math.max(1.25, Math.min(2.6, 0.85 + d * 1.05));
        ctx.globalAlpha = 0.95;
        ctx.setLineDash([]);
        ctx.strokeStyle = "rgba(12, 15, 21, 0.82)";
        ctx.lineWidth = rw + 0.9;
        ctx.stroke();
        ctx.strokeStyle = empCol;
        ctx.lineWidth = rw;
        ctx.stroke();
      }
    }
  }
  ctx.setLineDash([]);
  ctx.globalAlpha = 1.0;
}

function handleWorkerMessage(e) {
  const msg = e.data;
  if (!msg) return;
  if (msg.type === "workerError") {
    setStatus(uiText("The simulation stopped: {reason}", { reason: msg.message || "" }));
    return;
  }
  if (msg.type === "inspectCellResult") {
    if (msg.reqId === state.cellInspectReq && msg.info) {
      renderCellInspectorData(msg.info);
    }
    return;
  }
  if (msg.type !== "stateFrame" || !state.sim) return;
  requestDraw();
  const f = msg.payload;
  const sim = state.sim;
  if (f.W !== sim.W || f.H !== sim.H) return; // stale region frame

  sim.year = f.year;
  sim.tickCount = f.tickCount;
  sim.empires = f.empires || [];
  syncRun(Boolean(sim.empires.length || f.tickCount));
  sim.settlements = f.settlements || [];
  sim.ruins = f.ruins || [];
  sim.nodes = f.nodes || [];
  sim.armies = f.armies || [];
  sim.migrations = f.migrations || [];
  sim.pressures = f.pressures || { droughts: [], wars: [], plagues: [], disasters: [] };
  sim.pressureConfig = f.pressureConfig || sim.pressureConfig;
  sim.organizations = f.organizations || [];
  sim.pois = f.pois || [];
  sim.topSecessionCandidate = f.topSecessionCandidate || null;
  sim.wrapX = Boolean(f.wrapX);
  sim.wrapY = Boolean(f.wrapY);
  if (f.projection) sim.projection = f.projection;
  if (f.nameOverrides) {
    state.nameOverrides = f.nameOverrides;
    for (const ev of state.chronicleCache) {
      if (ev.template && ev.refs) ev.title = formatEventTitle(ev, state.nameOverrides);
    }
  }
  if (f.fullSync && Array.isArray(f.chronicle)) {
    state.chronicleCache = f.chronicle.slice();
  } else if (Array.isArray(f.newEvents) && f.newEvents.length > 0) {
    for (const ev of f.newEvents) {
      state.chronicleCache.unshift(ev);
    }
  }
  if (Array.isArray(f.historySeries)) {
    state.historySeriesCache = f.historySeries;
  }
  sim.chronicle = state.chronicleCache;
  sim.historySeries = state.historySeriesCache;

  if (f.areaFields) {
    sim.gFood = f.areaFields.gFood;
    sim.gTimber = f.areaFields.gTimber;
    sim.gFish = f.areaFields.gFish;
    sim.gWilderness = f.areaFields.gWilderness;
    sim.areaResourcesDirty = true;
  }
  if (f.terrainPenalty && !state.paintingTerrain) {
    sim.terrainPenalty = f.terrainPenalty;
    state.penaltyDirty = true;
  }
  if (Array.isArray(f.resetRivers)) {
    state.rivers = f.resetRivers;
  }
  if (f.roadSegments) {
    state.roadSegments = f.roadSegments;
    buildRoadsCache();
  }

  state.canUndo = Boolean(f.canUndo);
  state.canRedo = Boolean(f.canRedo);
  updateUndoButtons();

  // Preserve drag handle reference if actively dragging a node or capital
  if (state.draggingNode) {
    const live = sim.nodes.find((n) => n.id === state.draggingNode.id);
    if (live) {
      live.x = state.draggingNode.x;
      live.y = state.draggingNode.y;
      state.draggingNode = live;
    }
  }
  if (state.draggingCapital) {
    const liveCap = sim.settlements.find((t) => t.archetype === "planned_capital" && t.empireId === state.draggingCapital.empId);
    if (liveCap) {
      liveCap.x = state.draggingCapital.x;
      liveCap.y = state.draggingCapital.y;
      state.draggingCapital.town = liveCap;
    }
    const liveEmp = sim.empires.find((em) => em.id === state.draggingCapital.empId);
    if (liveEmp?.capital) {
      liveEmp.capital.x = state.draggingCapital.x;
      liveEmp.capital.y = state.draggingCapital.y;
    }
  }
  if (f.actionResult?.cmd === "moveCapital" && state.areaCard && state.areaCard.empId === f.actionResult.empId) {
    state.areaCard.gi = f.actionResult.newGi;
  }
  if (f.selectedNodeId != null) {
    const picked = sim.nodes.find((n) => n.id === f.selectedNodeId) || null;
    state.selectedNode = picked;
    state.selectedTown = null;
    state.selectedPoi = null;
    renderNodeInspector(picked);
  } else if (state.selectedNode) {
    const updatedNode = sim.nodes.find((n) => n.id === state.selectedNode.id) || null;
    state.selectedNode = updatedNode;
    if (f.statusMsg) renderNodeInspector(updatedNode);
  }
  if (state.selectedTown) {
    const updatedTown = sim.settlements.find((t) =>
      (state.selectedTown.archetype === "planned_capital" && t.archetype === "planned_capital" && t.empireId === state.selectedTown.empireId) ||
      (state.selectedTown.gi != null && t.gi === state.selectedTown.gi) ||
      t.id === state.selectedTown.id
    ) || null;
    state.selectedTown = updatedTown;
    if (f.statusMsg) renderInspector(updatedTown);
  }
  if (state.selectedPoi) {
    const updatedPoi = sim.pois.find((p) => p.id === state.selectedPoi.id) || null;
    state.selectedPoi = updatedPoi;
    if (f.statusMsg && updatedPoi) renderPoiInspector(updatedPoi);
  }
  if (f.actionResult?.clearSelection) {
    state.selectedTown = null;
    state.selectedNode = null;
    state.selectedPoi = null;
    closeAreaInfoCard();
    renderInspector(null);
  }
  if (f.actionResult?.cmd === "addEmpire") {
    const ar = f.actionResult;
    setStatus(ar.empName
      ? uiText("Placed the capital of {empire}. Scouts are looking for resources…", { empire: ar.empName })
      : (sim.empires.length >= MAX_EMPIRES
        ? uiText("All {count} empires are placed. Inspect a capital to unite empires into a federation and free a place.", { count: MAX_EMPIRES })
        : uiText("Place the capital on land, not on sea or a lake.")));
  }
  if (f.statusMsg) setStatus(f.statusMsg);

  const now = performance.now();
  if (f.statusMsg || f.actionResult || now - state.lastTelemetryMs >= 180) {
    state.lastTelemetryMs = now;
    if (!document.getElementById("inline-rename-wrap")) {
      updateTelemetry();
      if (state.areaCard) renderAreaInfoCard();
    } else {
      renderChronicle();
    }
    if (state.explorer.open) renderExplorer();
  }
}

function buildRegionApiUrl(lat, lon, mapStyle) {
  const isWhole = state.offscreenMult === "whole";
  const isOneKm = state.offscreenMult === "1km";
  const simSize = isWhole ? 768 : isOneKm ? 768 : Math.min(1024, Math.max(512, Math.round(state.simSpanKm)));
  const mapPx = isWhole ? 2880 : 2048;
  const maxPerKind = isWhole ? 22 : isOneKm ? 12 : state.offscreenMult >= 8 ? 18 : state.offscreenMult >= 4 ? 14 : 10;
  const regPart = state.regionId && state.regionId !== "world"
    ? `&region=${encodeURIComponent(state.regionId)}&rx=${state.center.rx}&ry=${state.center.ry}`
    : "";
  const wholePart = isWhole ? "&whole_map=1" : "";
  return `/api/worlds/${encodeURIComponent(state.worldId)}/empire-region?lat=${lat}&lon=${lon}&span_km=${state.simSpanKm}&size=${simSize}&map_px=${mapPx}&max_per_kind=${maxPerKind}&map_style=${encodeURIComponent(mapStyle)}${regPart}${wholePart}`;
}

async function refreshMapStyleOnly() {
  if (!state.worldId || !state.sim) return;
  const style = state.mapStyle;
  const styleSeq = ++state.mapStyleSeq;
  const regionSeq = state.loadSeq;
  if (style === "none") {
    state.mapImage = null;
    state.backdropImage = null;
    setStatus(uiText("The base map is now the simulation's terrain grid. The empires and the chronicle are kept."));
    return;
  }
  const cached = state.mapImageCache.get(style);
  if (cached) {
    state.mapImage = cached.mapImage;
    state.backdropImage = cached.backdropImage;
    setStatus(uiText("The base map is now {style}. The empires and the chronicle are kept.", { style: mapStyleLabel(style) }));
    return;
  }
  setStatus(uiText("Loading the {style} base map. The simulation keeps running…", { style: mapStyleLabel(style) }));
  try {
    const url = buildRegionApiUrl(state.center.lat, state.center.lon, style);
    const payload = await fetchJson(url);
    if (styleSeq !== state.mapStyleSeq || regionSeq !== state.loadSeq) return;
    const entry = { mapImage: null, backdropImage: null };
    const loads = [];
    if (payload.map_image_data_url) {
      loads.push(new Promise((resolve) => {
        const img = new Image();
        img.onload = () => { entry.mapImage = img; resolve(); };
        img.onerror = resolve;
        img.src = payload.map_image_data_url;
      }));
    }
    if (payload.backdrop_image_data_url) {
      loads.push(new Promise((resolve) => {
        const bimg = new Image();
        bimg.onload = () => { entry.backdropImage = bimg; resolve(); };
        bimg.onerror = resolve;
        bimg.src = payload.backdrop_image_data_url;
      }));
    }
    await Promise.all(loads);
    if (styleSeq !== state.mapStyleSeq || regionSeq !== state.loadSeq) return;
    state.mapImageCache.set(style, entry);
    requestDraw();
    state.mapImage = entry.mapImage;
    state.backdropImage = entry.backdropImage;
    setStatus(uiText("The base map is now {style}. The empires and the chronicle are kept.", { style: mapStyleLabel(style) }));
  } catch (err) {
    setStatus(uiText("Could not load the {style} base map: {message}", { style: mapStyleLabel(style), message: err.message }));
  }
}

/** The base-map style's name as its menu shows it. */
function mapStyleLabel(style) {
  const opt = Array.from($("map-style-select")?.options || []).find((o) => o.value === style);
  return opt?.textContent?.trim() || style;
}

async function loadRegion(lat, lon, rx = null, ry = null) {
  try {
    await cutRegion(lat, lon, rx, ry);
  } catch (error) {
    // The run on the map stays where it was cut out.
    if (state.runPlace?.worldId === state.worldId) state.center = state.runPlace.center;
    drawMinimap();
    setStatus(uiText("Could not load the worlds: {message}", { message: error.message }));
  }
}

async function cutRegion(lat, lon, rx = null, ry = null) {
  const seq = ++state.loadSeq;
  // Until init is posted, clicks would go to the previous region or no worker at all.
  const starters = document.querySelectorAll('#btn-seed-cradles, [data-tool="capital"]');
  for (const button of starters) button.disabled = true;
  state.mapStyleSeq++;
  state.mapImageCache.clear();
  state.center = { lat, lon, rx: rx ?? state.center.rx ?? 0.5, ry: ry ?? state.center.ry ?? 0.5 };
  const isWhole = state.offscreenMult === "whole";
  const isOneKm = state.offscreenMult === "1km";
  state.simSpanKm = isWhole ? 40000 : isOneKm ? 768 : Math.min(14000, state.spanKm * state.offscreenMult);
  // Automatically lock to exact 1.0 km/cell whenever simSpanKm <= 1024 km (or in 1km mode)
  const simSize = isWhole ? 768 : isOneKm ? 768 : Math.min(1024, Math.max(512, Math.round(state.simSpanKm)));
  const domEl = $("sim-domain-readout");
  if (domEl) domEl.textContent = domainReadoutText();
  drawMinimap();
  setStatus(isWhole
    ? uiText("Loading the whole map…")
    : uiText("Cutting out {span} km ({size}×{size} cells)…", { span: fmt(state.simSpanKm), size: simSize }));
  const url = buildRegionApiUrl(lat, lon, state.mapStyle);
  let payload;
  try {
    payload = await fetchJson(url);
  } catch (error) {
    if (seq !== state.loadSeq) return;
    if (state.sim) for (const button of starters) button.disabled = false;
    throw error;
  }
  if (seq !== state.loadSeq) return; // drop stale response if slider moved again

  resizeCanvas();
  state.sim = new EmpireSlimeSim(payload);
  state.runPlace = runPlace();
  state.sim.setBoundShape(state.boundShape);
  state.sim.setTechMode($("tech-select")?.value || "auto");
  state.rivers = Array.isArray(payload.rivers) ? payload.rivers : [];
  state.penaltyCanvas = null;
  state.penaltyDirty = false;
  state.roadsCanvas = null;
  state.roadSegments = null;
  state.canUndo = false;
  state.canRedo = false;
  updateUndoButtons();
  state.simRectNorm = payload.sim_rect_norm || null;
  state.selectedTown = null;
  state.selectedNode = null;
  state.selectedPoi = null;
  closeAreaInfoCard();
  state.mapImage = null;
  state.backdropImage = null;
  const initStyle = state.mapStyle;
  const initCacheEntry = { mapImage: null, backdropImage: null };
  if (payload.map_image_data_url) {
    const img = new Image();
    img.onload = () => {
      if (seq === state.loadSeq) {
        requestDraw();
        initCacheEntry.mapImage = img;
        if (initStyle !== "none") state.mapImageCache.set(initStyle, initCacheEntry);
        if (state.mapStyle === initStyle) state.mapImage = img;
      }
    };
    img.src = payload.map_image_data_url;
  }
  if (payload.backdrop_image_data_url) {
    const bimg = new Image();
    bimg.onload = () => {
      if (seq === state.loadSeq) {
        requestDraw();
        initCacheEntry.backdropImage = bimg;
        if (initStyle !== "none") state.mapImageCache.set(initStyle, initCacheEntry);
        if (state.mapStyle === initStyle) state.backdropImage = bimg;
      }
    };
    bimg.src = payload.backdrop_image_data_url;
  }
  if (state.pendingSavedView && Number.isFinite(state.pendingSavedView.zoom)) {
    state.view.zoom = state.pendingSavedView.zoom;
    state.view.panX = Number(state.pendingSavedView.panX) || 0;
    state.view.panY = Number(state.pendingSavedView.panY) || 0;
    state.pendingSavedView = null;
    clampPan();
  } else {
    const initZoom = (isWhole || isOneKm) ? 1.0 : Math.max(1.0, Math.min(16.0, state.simSpanKm / Math.max(100, state.spanKm)));
    setCenteredZoom(initZoom);
  }
  savePrefsSoon();
  resetEmpireRunJournal();
  postWorker({
    type: "init",
    language: interfaceLanguage(),
    regionPayload: payload,
    rivers: state.rivers,
    boundShape: state.boundShape,
    techMode: $("tech-select")?.value || "auto",
    pressureConfig: readPressureConfigFromUI(),
    wantPheromone: Boolean(state.layers.pheromone),
    running: Boolean(state.running),
    speed: Number(state.speed) || 0.4,
  });
  buildTerrainCache(state.sim);
  buildAreaResourceCaches(state.sim);
  updatePriorVaultsBanner();
  renderInspector(null);
  updateTelemetry();
  if (state.explorer.open) renderExplorer();
  for (const button of starters) button.disabled = false;
  setStatus(uiText("Ready: {span} km · {cell} km per cell · deposits: {count}. Drag to move, scroll to zoom.", {
    span: fmt(payload.span_km),
    cell: fmt(payload.cell_km, { minimumFractionDigits: 2, maximumFractionDigits: 2 }),
    count: fmt(payload.nodes.length),
  }));
}

function buildTerrainCache(sim) {
  const c = document.createElement("canvas");
  c.width = sim.W;
  c.height = sim.H;
  const ctx = c.getContext("2d");
  const img = ctx.createImageData(sim.W, sim.H);
  const W = sim.W;
  const H = sim.H;

  for (let y = 0; y < H; y++) {
    for (let x = 0; x < W; x++) {
      const i = y * W + x;
      const o = i * 4;
      const wv = sim.water[i];
      if (wv === 4) {
        img.data[o] = 18;
        img.data[o + 1] = 38;
        img.data[o + 2] = 62;
      } else if (wv === 3) {
        img.data[o] = 28;
        img.data[o + 1] = 66;
        img.data[o + 2] = 96;
      } else if (wv === 2 || wv === 1) {
        img.data[o] = 44;
        img.data[o + 1] = 104;
        img.data[o + 2] = 148;
      } else {
        // Simple NW hillshade + biome tint
        const e = sim.elevation[i];
        const ex = x < W - 1 ? sim.elevation[i + 1] - e : 0;
        const ey = y < H - 1 ? sim.elevation[i + W] - e : 0;
        const shade = Math.max(0.55, Math.min(1.35, 1.0 - (ex + ey) * 0.0012));
        const food = sim.food[i] / 255;
        const timb = sim.timber[i] / 255;
        const elevN = Math.max(0, Math.min(1, e / 3200));

        let r = 68 - timb * 18 + elevN * 95;
        let g = 82 + food * 28 - elevN * 10 + elevN * 75;
        let b = 56 - food * 10 + elevN * 88;
        if (e > 2600) {
          r += 35; g += 35; b += 40;
        }
        img.data[o] = Math.max(0, Math.min(255, Math.round(r * shade)));
        img.data[o + 1] = Math.max(0, Math.min(255, Math.round(g * shade)));
        img.data[o + 2] = Math.max(0, Math.min(255, Math.round(b * shade)));
      }
      img.data[o + 3] = 255;
    }
  }
  ctx.putImageData(img, 0, 0);
  state.terrainCanvas = c;
}

function buildAreaResourceCaches(sim) {
  const makeGraphOverlay = (fn) => {
    const c = document.createElement("canvas");
    c.width = sim.GX;
    c.height = sim.GY;
    const ctx = c.getContext("2d");
    const img = ctx.createImageData(sim.GX, sim.GY);
    fn(img.data);
    ctx.putImageData(img, 0, 0);
    return c;
  };
  const len = sim.GX * sim.GY;

  // 1. Farmland / Fertile Plains (live gFood >= 0.26)
  state.farmlandCanvas = makeGraphOverlay((d) => {
    for (let i = 0; i < len; i++) {
      if (sim.gWater[i] >= 3) continue;
      const v = sim.gFood[i];
      if (v < 0.26) continue;
      const t = Math.min(1, (v - 0.26) / 0.74);
      const o = i * 4;
      d[o] = Math.round(188 + t * 32);
      d[o + 1] = Math.round(218 + t * 22);
      d[o + 2] = 88;
      d[o + 3] = Math.round(40 + t * 70);
    }
  });

  // 2. Forests (live gTimber >= 0.35 — visibly clears under logging & regrows over decades!)
  state.forestCanvas = makeGraphOverlay((d) => {
    for (let i = 0; i < len; i++) {
      if (sim.gWater[i] >= 3) continue;
      const v = sim.gTimber[i];
      if (v < 0.35) continue;
      const t = Math.min(1, (v - 0.35) / 0.65);
      const o = i * 4;
      d[o] = 34;
      d[o + 1] = Math.round(138 + t * 48);
      d[o + 2] = 76;
      d[o + 3] = Math.round(48 + t * 78);
    }
  });

  // 3. Coastal Fisheries (live gFish >= 0.30)
  state.fisheriesCanvas = makeGraphOverlay((d) => {
    for (let i = 0; i < len; i++) {
      if (sim.gWater[i] !== 4) continue;
      const v = sim.gFish[i];
      if (v < 0.30) continue;
      const t = Math.min(1, (v - 0.30) / 0.70);
      const o = i * 4;
      d[o] = 64;
      d[o + 1] = Math.round(196 + t * 38);
      d[o + 2] = 240;
      d[o + 3] = Math.round(42 + t * 72);
    }
  });

  // 4. Dangerous Wilderness (live gWilderness >= 0.35 — slowly tamed along active roads)
  state.wildernessCanvas = makeGraphOverlay((d) => {
    if (!sim.gWilderness) return;
    for (let i = 0; i < len; i++) {
      if (sim.gWater[i] >= 3) continue;
      const v = sim.gWilderness[i];
      if (v < 0.35) continue;
      const t = Math.min(1, (v - 0.35) / 0.65);
      const o = i * 4;
      d[o] = 175;
      d[o + 1] = 56;
      d[o + 2] = 42;
      d[o + 3] = Math.round(22 + t * 62);
    }
  });
  sim.areaResourcesDirty = false;
}

function fitScale() {
  const sim = state.sim;
  if (!sim) return 1.0;
  return Math.min((mainCanvas.width - 16) / sim.W, (mainCanvas.height - 16) / sim.H);
}

function effectiveScale() {
  return fitScale() * state.view.zoom;
}

function clampPan() {
  const sim = state.sim;
  if (!sim) return;
  const cw = mainCanvas.width;
  const ch = mainCanvas.height;
  const s = effectiveScale();

  // Compute full visual canvas bounds (independent of the active sim box when backdrop exists)
  let minWorldX = 0;
  let maxWorldX = sim.W;
  let minWorldY = 0;
  let maxWorldY = sim.H;
  if (state.backdropImage && state.simRectNorm) {
    const rn = state.simRectNorm;
    const sw = Math.max(1e-4, rn.x1 - rn.x0);
    const sh = Math.max(1e-4, rn.y1 - rn.y0);
    const fullW = sim.W / sw;
    const fullH = sim.H / sh;
    minWorldX = -rn.x0 * fullW;
    maxWorldX = minWorldX + fullW;
    minWorldY = -rn.y0 * fullH;
    maxWorldY = minWorldY + fullH;
  }

  const drawW = (maxWorldX - minWorldX) * s;
  const drawH = (maxWorldY - minWorldY) * s;
  if (drawW <= cw) {
    const padX = cw * 0.25;
    const centerX = (cw - drawW) * 0.5 - minWorldX * s;
    state.view.panX = Math.max(centerX - padX, Math.min(centerX + padX, state.view.panX));
  } else {
    const minPanX = cw - maxWorldX * s;
    const maxPanX = -minWorldX * s;
    state.view.panX = Math.max(minPanX, Math.min(maxPanX, state.view.panX));
  }
  if (drawH <= ch) {
    const padY = ch * 0.25;
    const centerY = (ch - drawH) * 0.5 - minWorldY * s;
    state.view.panY = Math.max(centerY - padY, Math.min(centerY + padY, state.view.panY));
  } else {
    const minPanY = ch - maxWorldY * s;
    const maxPanY = -minWorldY * s;
    state.view.panY = Math.max(minPanY, Math.min(maxPanY, state.view.panY));
  }

  drawExtent();
  const el = $("zoom-readout");
  if (el) el.textContent = `${Math.round(state.view.zoom * 100)}%`;
  savePrefsSoon();
}

function maxZoom() {
  if (state.offscreenMult === "whole") return 24.0;
  if (state.offscreenMult === "1km") return 16.0;
  return Math.max(12.0, (Number(state.offscreenMult) || 2) * 4.0);
}

function minZoom() {
  if (state.backdropImage && state.simRectNorm) {
    const rn = state.simRectNorm;
    return Math.max(0.15, Math.min(1.0, Math.min(rn.x1 - rn.x0, rn.y1 - rn.y0)));
  }
  return 1.0;
}

function setCenteredZoom(z) {
  state.cameraAnim = null;
  const sim = state.sim;
  const cw = mainCanvas.width;
  const ch = mainCanvas.height;
  state.view.zoom = Math.max(minZoom(), Math.min(maxZoom(), Number(z) || 1.0));
  if (sim) {
    const s = effectiveScale();
    state.view.panX = (cw - sim.W * s) * 0.5;
    state.view.panY = (ch - sim.H * s) * 0.5;
  }
  clampPan();
}

function zoomAt(factor, canvasX, canvasY) {
  state.cameraAnim = null;
  const v = state.view;
  const next = Math.max(minZoom(), Math.min(maxZoom(), v.zoom * factor));
  const ratio = next / v.zoom;
  v.panX = canvasX - (canvasX - v.panX) * ratio;
  v.panY = canvasY - (canvasY - v.panY) * ratio;
  v.zoom = next;
  clampPan();
}

function focusCameraOn(px, py, targetZoom = null, offsetForCard = false) {
  const sim = state.sim;
  if (!sim) return;
  const z = Math.max(minZoom(), Math.min(maxZoom(), targetZoom != null ? targetZoom : state.view.zoom));
  const s = fitScale() * z;
  const cw = mainCanvas.width;
  const ch = mainCanvas.height;
  const anchorX = (offsetForCard && cw >= 580) ? (354 + cw) * 0.5 : cw * 0.5;
  const anchorY = ch * 0.5;
  state.cameraAnim = {
    startMs: performance.now(),
    durMs: 260,
    z0: state.view.zoom,
    px0: state.view.panX,
    py0: state.view.panY,
    z1: z,
    px1: anchorX - px * s,
    py1: anchorY - py * s,
  };
}

function stepCameraAnim() {
  const a = state.cameraAnim;
  if (!a || !state.sim) return;
  const t = Math.min(1, Math.max(0, (performance.now() - a.startMs) / a.durMs));
  const e = 1 - Math.pow(1 - t, 3);
  state.view.zoom = a.z0 + (a.z1 - a.z0) * e;
  state.view.panX = a.px0 + (a.px1 - a.px0) * e;
  state.view.panY = a.py0 + (a.py1 - a.py0) * e;
  clampPan();
  if (t >= 1) state.cameraAnim = null;
}

function resetView() {
  setCenteredZoom(1.0);
}

function screenToSim(clientX, clientY) {
  const rect = mainCanvas.getBoundingClientRect();
  const cx = ((clientX - rect.left) / rect.width) * mainCanvas.width;
  const cy = ((clientY - rect.top) / rect.height) * mainCanvas.height;
  const s = effectiveScale();
  return {
    px: (cx - state.view.panX) / s,
    py: (cy - state.view.panY) / s,
  };
}

function render() {
  const sim = state.sim;
  if (!sim || !state.terrainCanvas) return;

  const cw = mainCanvas.width;
  const ch = mainCanvas.height;
  const s = effectiveScale();
  // Keep UI strokes, dots & badges legible in screen pixels at any zoom
  const pxUnit = 1 / s;
  const uiScale = pxUnit * Math.pow(state.view.zoom, 0.25);

  mainCtx.setTransform(1, 0, 0, 1, 0, 0);
  mainCtx.clearRect(0, 0, cw, ch);
  mainCtx.save();
  mainCtx.translate(state.view.panX, state.view.panY);
  mainCtx.scale(s, s);

  mainCtx.imageSmoothingEnabled = true;
  // Seamless full-map backdrop extending beyond the active simulation box
  if (state.mapStyle !== "none" && state.backdropImage && state.simRectNorm) {
    const rn = state.simRectNorm;
    const sw = Math.max(1e-4, rn.x1 - rn.x0);
    const sh = Math.max(1e-4, rn.y1 - rn.y0);
    const fullW = sim.W / sw;
    const fullH = sim.H / sh;
    mainCtx.save();
    mainCtx.globalAlpha = 0.52;
    mainCtx.drawImage(state.backdropImage, -rn.x0 * fullW, -rn.y0 * fullH, fullW, fullH);
    mainCtx.restore();
  }

  const isCircle = state.boundShape === "circle" && state.offscreenMult !== "whole";
  if (isCircle) {
    mainCtx.save();
    mainCtx.beginPath();
    mainCtx.arc(sim.W * 0.5, sim.H * 0.5, Math.min(sim.W, sim.H) * 0.5, 0, Math.PI * 2);
    mainCtx.clip();
  }

  if (state.mapStyle !== "none" && state.mapImage) {
    mainCtx.drawImage(state.mapImage, 0, 0, sim.W, sim.H);
  } else {
    mainCtx.drawImage(state.terrainCanvas, 0, 0, sim.W, sim.H);
  }

  // Translucent continuous area-resource overlays (refresh live as forests clear & farmland expands)
  if (sim.areaResourcesDirty) {
    buildAreaResourceCaches(sim);
  }
  if (state.layers.farmland && state.farmlandCanvas) {
    mainCtx.drawImage(state.farmlandCanvas, 0, 0, sim.W, sim.H);
  }
  if (state.layers.forests && state.forestCanvas) {
    mainCtx.drawImage(state.forestCanvas, 0, 0, sim.W, sim.H);
  }
  if (state.layers.fisheries && state.fisheriesCanvas) {
    mainCtx.drawImage(state.fisheriesCanvas, 0, 0, sim.W, sim.H);
  }
  if (state.layers.pressures && state.wildernessCanvas && sim.pressureConfig?.wilderness && sim.pressureConfig?.intensity !== "off") {
    mainCtx.drawImage(state.wildernessCanvas, 0, 0, sim.W, sim.H);
  }

  // Painted Difficult Terrain multiplicative friction overlay
  if (state.penaltyDirty) {
    if (!state.penaltyCanvas || state.penaltyCanvas.width !== sim.W || state.penaltyCanvas.height !== sim.H) {
      state.penaltyCanvas = document.createElement("canvas");
      state.penaltyCanvas.width = sim.W;
      state.penaltyCanvas.height = sim.H;
    }
    const pctx = state.penaltyCanvas.getContext("2d");
    const img = pctx.createImageData(sim.W, sim.H);
    const d = img.data;
    const pen = sim.terrainPenalty;
    for (let i = 0; i < pen.length; i++) {
      const v = pen[i];
      if (v <= 1.05) continue;
      const o = i * 4;
      if (v >= 14) {
        d[o] = 130; d[o + 1] = 22; d[o + 2] = 95; d[o + 3] = 145; // impassable violet-crimson
      } else if (v >= 6) {
        d[o] = 220; d[o + 1] = 45; d[o + 2] = 68; d[o + 3] = 125; // hostile crimson
      } else if (v >= 3.2) {
        d[o] = 225; d[o + 1] = 115; d[o + 2] = 40; d[o + 3] = 105; // mire orange
      } else {
        d[o] = 195; d[o + 1] = 175; d[o + 2] = 52; d[o + 3] = 88; // rough amber
      }
    }
    pctx.putImageData(img, 0, 0);
    state.penaltyDirty = false;
  }
  if (state.penaltyCanvas) {
    mainCtx.drawImage(state.penaltyCanvas, 0, 0, sim.W, sim.H);
  }

  if (isCircle) mainCtx.restore();

  // Subtle boundary frame + draggable handles (square corners or circle cardinal points)
  if (state.backdropImage && state.simRectNorm) {
    mainCtx.save();
    mainCtx.strokeStyle = "rgba(240, 180, 76, 0.85)";
    mainCtx.lineWidth = 1.6 * uiScale;
    mainCtx.setLineDash([8 * uiScale, 5 * uiScale]);
    if (isCircle) {
      mainCtx.beginPath();
      mainCtx.arc(sim.W * 0.5, sim.H * 0.5, Math.min(sim.W, sim.H) * 0.5, 0, Math.PI * 2);
      mainCtx.stroke();
    } else {
      mainCtx.strokeRect(0, 0, sim.W, sim.H);
    }
    mainCtx.setLineDash([]);

    const hs = 6.5 * uiScale;
    const handles = isCircle
      ? [
          [sim.W * 0.5, 0],
          [sim.W, sim.H * 0.5],
          [sim.W * 0.5, sim.H],
          [0, sim.H * 0.5],
        ]
      : [
          [0, 0],
          [sim.W, 0],
          [sim.W, sim.H],
          [0, sim.H],
        ];
    for (const [cx, cy] of handles) {
      mainCtx.fillStyle = "#f0b44c";
      mainCtx.fillRect(cx - hs, cy - hs, hs * 2, hs * 2);
      mainCtx.strokeStyle = "#0b0e14";
      mainCtx.lineWidth = 1.4 * uiScale;
      mainCtx.strokeRect(cx - hs, cy - hs, hs * 2, hs * 2);
    }

    // Dedicated gold origin-move handle centered just above the top rim (never collides with center Capital)
    const mhX = sim.W * 0.5;
    const mhY = -18 * uiScale;
    const mr = 9.5 * uiScale;
    mainCtx.beginPath();
    mainCtx.arc(mhX, mhY, mr, 0, Math.PI * 2);
    mainCtx.fillStyle = "#f0b44c";
    mainCtx.fill();
    mainCtx.strokeStyle = "#0b0e14";
    mainCtx.lineWidth = 1.5 * uiScale;
    mainCtx.stroke();
    mainCtx.font = `bold ${(11 * uiScale).toFixed(2)}px sans-serif`;
    mainCtx.fillStyle = "#0b0e14";
    mainCtx.textAlign = "center";
    mainCtx.textBaseline = "middle";
    mainCtx.fillText("✥", mhX, mhY);
    mainCtx.textBaseline = "alphabetic";

    // Live preview shape while dragging a resize or origin-move handle
    if (state.boxResize) {
      const b = state.boxResize;
      const bw = b.x1 - b.x0;
      const bh = b.y1 - b.y0;
      const mx = 0.5 * (b.x0 + b.x1);
      const my = 0.5 * (b.y0 + b.y1);
      mainCtx.strokeStyle = "#ffffff";
      mainCtx.lineWidth = 2.0 * uiScale;
      mainCtx.setLineDash([6 * uiScale, 4 * uiScale]);
      if (isCircle) {
        mainCtx.beginPath();
        mainCtx.arc(mx, my, Math.max(bw, bh) * 0.5, 0, Math.PI * 2);
        mainCtx.stroke();
      } else {
        mainCtx.strokeRect(b.x0, b.y0, bw, bh);
      }
      mainCtx.setLineDash([]);
      // Center origin crosshair
      mainCtx.beginPath();
      mainCtx.moveTo(mx - 8 * uiScale, my);
      mainCtx.lineTo(mx + 8 * uiScale, my);
      mainCtx.moveTo(mx, my - 8 * uiScale);
      mainCtx.lineTo(mx, my + 8 * uiScale);
      mainCtx.stroke();

      const kmPreview = Math.round(Math.max(bw, bh) * sim.cellKm);
      mainCtx.font = `bold ${(11 * uiScale).toFixed(2)}px monospace`;
      mainCtx.fillStyle = "#ffffff";
      mainCtx.textAlign = "left";
      mainCtx.fillText(
        b.corner === "move" ? uiText("Move the area ({span} km)", { span: fmt(kmPreview) }) : `${fmt(kmPreview)} km`,
        b.x0 + 6 * uiScale,
        b.y0 - 6 * uiScale,
      );
    }
    mainCtx.restore();
  }

  // 0. Crisp Vector Rivers (CartoVox reaches.npz quadratic Bézier splines)
  if (state.rivers.length > 0) {
    mainCtx.lineCap = "round";
    mainCtx.lineJoin = "round";
    for (const rv of state.rivers) {
      const pts = rv.pts;
      if (!pts || pts.length < 2) continue;
      const wBase = Math.min(3.4, 0.55 + Math.log1p(Math.max(0, rv.q)) * 0.34);
      mainCtx.beginPath();
      mainCtx.moveTo(pts[0][0], pts[0][1]);
      if (pts.length === 2) {
        mainCtx.lineTo(pts[1][0], pts[1][1]);
      } else {
        for (let k = 1; k < pts.length - 1; k++) {
          const mx = 0.5 * (pts[k][0] + pts[k + 1][0]);
          const my = 0.5 * (pts[k][1] + pts[k + 1][1]);
          mainCtx.quadraticCurveTo(pts[k][0], pts[k][1], mx, my);
        }
        mainCtx.lineTo(pts[pts.length - 1][0], pts[pts.length - 1][1]);
      }
      // Subtle dark bank casing + crisp river blue stroke
      mainCtx.strokeStyle = "rgba(18, 42, 68, 0.45)";
      mainCtx.lineWidth = (wBase + 0.8) * uiScale;
      mainCtx.stroke();
      mainCtx.strokeStyle = rv === state.drawingRiver ? "#72efdd" : "#3a86b8";
      mainCtx.lineWidth = wBase * uiScale;
      mainCtx.stroke();

      // Show draggable river vertex handles when Tinker Mode -> Rivers is active
      if (state.tinkerMode && state.tinkerSub === "rivers") {
        const vr = 3.6 * uiScale;
        for (let k = 0; k < pts.length; k++) {
          const isDrag = state.draggingRiverPts && state.draggingRiverPts.some((d) => d.rv === rv && d.idx === k);
          mainCtx.beginPath();
          mainCtx.arc(pts[k][0], pts[k][1], isDrag ? vr * 1.4 : vr, 0, Math.PI * 2);
          mainCtx.fillStyle = isDrag ? "#ffffff" : "#72efdd";
          mainCtx.fill();
          mainCtx.strokeStyle = "#0b0e14";
          mainCtx.lineWidth = 1.0 * uiScale;
          mainCtx.stroke();
        }
      }
    }
    // Magnetic confluence snap ring preview
    if (state.riverSnapTarget) {
      const st = state.riverSnapTarget;
      mainCtx.beginPath();
      mainCtx.arc(st.x, st.y, 8.5 * uiScale, 0, Math.PI * 2);
      mainCtx.strokeStyle = "#ffffff";
      mainCtx.lineWidth = 2.0 * uiScale;
      mainCtx.stroke();
    }
  }

  // 1. Pheromone Scout Tendrils (reuse cached offscreen canvas for 60fps at 1024x256 / 768x768)
  if (state.layers.pheromone && sim.empires.length > 0) {
    if (!state.pheromoneCanvas || state.pheromoneCanvas.width !== sim.W || state.pheromoneCanvas.height !== sim.H) {
      state.pheromoneCanvas = document.createElement("canvas");
      state.pheromoneCanvas.width = sim.W;
      state.pheromoneCanvas.height = sim.H;
      state.pheromoneCtx = state.pheromoneCanvas.getContext("2d");
      state.pheromoneImg = state.pheromoneCtx.createImageData(sim.W, sim.H);
    }
    const img = state.pheromoneImg;
    const data = img.data;
    data.fill(0);
    const len = sim.W * sim.H;
    for (let i = 0; i < len; i++) {
      let best = 0;
      let bestEmp = null;
      for (const emp of sim.empires) {
        if (!emp.pheromone) continue;
        const v = emp.pheromone[i];
        if (v > best) {
          best = v;
          bestEmp = emp;
        }
      }
      if (best > 0.04 && bestEmp) {
        const o = i * 4;
        data[o] = bestEmp.rgb[0];
        data[o + 1] = bestEmp.rgb[1];
        data[o + 2] = bestEmp.rgb[2];
        data[o + 3] = Math.min(210, Math.round(Math.pow(best, 0.72) * 215));
      }
    }
    state.pheromoneCtx.putImageData(img, 0, 0);
    mainCtx.save();
    mainCtx.globalCompositeOperation = "screen";
    mainCtx.drawImage(state.pheromoneCanvas, 0, 0, sim.W, sim.H);
    mainCtx.restore();
  }

  // 2. Resource Deposit Halos (8 distinct resource families)
  if (state.layers.resources) {
    const resColors = {
      food: "#80ed99",
      fish: "#4cc9f0",
      timber: "#40916c",
      salt: "#e9ecef",
      metal: "#e07a5f",
      coal: "#495057",
      oil: "#9d4edd",
      precious: "#ffd166",
    };
    for (const n of sim.nodes) {
      const depleted = !n.renewable && n.reserve <= 1;
      const isSelNode = state.selectedNode && state.selectedNode.id === n.id;
      mainCtx.beginPath();
      mainCtx.arc(n.x, n.y, ((depleted ? 3 : 4.5) + (isSelNode ? 2.5 : 0)) * uiScale, 0, Math.PI * 2);
      mainCtx.fillStyle = depleted ? "#555" : (resColors[n.kind] || "#fff");
      mainCtx.fill();
      mainCtx.strokeStyle = isSelNode ? "#ffffff" : (n.kind === "coal" ? "#dee2e6" : "rgba(10,12,16,0.9)");
      mainCtx.lineWidth = (isSelNode ? 2.4 : 1.2) * uiScale;
      mainCtx.stroke();
    }
  }

  // 3. Roads & Trade Routes (cached offscreen layer rebuilt only on worker frames)
  if (state.layers.trunks && state.roadsCanvas) {
    mainCtx.drawImage(state.roadsCanvas, 0, 0, sim.W, sim.H);
  }

  // 4. Abandoned Town Carcasses (Ruins) + Emergent Settlement Archetype Badges
  if (state.layers.towns && sim.ruins && sim.ruins.length > 0) {
    const rs = 5.5 * uiScale;
    mainCtx.save();
    mainCtx.setLineDash([2.5 * uiScale, 2.0 * uiScale]);
    for (const r of sim.ruins) {
      mainCtx.beginPath();
      mainCtx.moveTo(r.x, r.y - rs);
      mainCtx.lineTo(r.x + rs, r.y);
      mainCtx.lineTo(r.x, r.y + rs);
      mainCtx.lineTo(r.x - rs, r.y);
      mainCtx.closePath();
      mainCtx.fillStyle = "rgba(22, 26, 33, 0.72)";
      mainCtx.fill();
      mainCtx.lineWidth = 1.4 * uiScale;
      mainCtx.strokeStyle = "#9aa3ad";
      mainCtx.stroke();
    }
    mainCtx.setLineDash([]);
    mainCtx.font = `bold ${(8.0 * uiScale).toFixed(2)}px monospace`;
    mainCtx.fillStyle = "#b0b8c2";
    mainCtx.textAlign = "center";
    const ruinLabel = uiText("Ruin");
    for (const r of sim.ruins) {
      mainCtx.fillText(ruinLabel, r.x, r.y - rs - 2.5 * uiScale);
    }
    mainCtx.restore();
  }

  // 4b. Active Environmental Pressures & Wars Overlay
  if (state.layers.pressures && sim.pressures && sim.pressureConfig?.intensity !== "off") {
    const pulse = 1 + 0.14 * Math.sin(performance.now() * 0.007);
    mainCtx.save();
    for (const d of sim.pressures.droughts) {
      mainCtx.beginPath();
      mainCtx.arc(d.x, d.y, d.r, 0, Math.PI * 2);
      mainCtx.fillStyle = "rgba(244, 162, 97, 0.14)";
      mainCtx.fill();
      mainCtx.setLineDash([5 * uiScale, 4 * uiScale]);
      mainCtx.strokeStyle = "rgba(244, 162, 97, 0.85)";
      mainCtx.lineWidth = 1.6 * uiScale;
      mainCtx.stroke();
      mainCtx.setLineDash([]);
      mainCtx.font = `bold ${(9 * uiScale).toFixed(2)}px monospace`;
      mainCtx.fillStyle = "#f4a261";
      mainCtx.textAlign = "center";
      mainCtx.fillText(uiText("Drought"), d.x, d.y - d.r - 3 * uiScale);
    }
    for (const w of sim.pressures.wars) {
      const col = w.kind === "civil" ? "#ff758f" : w.kind === "bandit" ? "#f4a261" : "#ef476f";
      const lbl = w.kind === "civil" ? uiText("Civil war") : w.kind === "bandit" ? uiText("Bandits") : uiText("War");
      mainCtx.beginPath();
      mainCtx.arc(w.x, w.y, w.r * pulse, 0, Math.PI * 2);
      mainCtx.fillStyle = "rgba(239, 71, 111, 0.14)";
      mainCtx.fill();
      mainCtx.setLineDash([4 * uiScale, 3 * uiScale]);
      mainCtx.strokeStyle = col;
      mainCtx.lineWidth = 1.8 * uiScale;
      mainCtx.stroke();
      mainCtx.setLineDash([]);
      mainCtx.font = `bold ${(9.5 * uiScale).toFixed(2)}px monospace`;
      mainCtx.fillStyle = col;
      mainCtx.textAlign = "center";
      mainCtx.fillText(lbl, w.x, w.y - w.r - 3 * uiScale);
    }
    for (const pl of sim.pressures.plagues) {
      mainCtx.beginPath();
      mainCtx.arc(pl.x, pl.y, 13 * uiScale * pulse, 0, Math.PI * 2);
      mainCtx.fillStyle = "rgba(155, 229, 100, 0.16)";
      mainCtx.fill();
      mainCtx.strokeStyle = "#a7c957";
      mainCtx.lineWidth = 1.9 * uiScale;
      mainCtx.stroke();
      mainCtx.font = `bold ${(8.5 * uiScale).toFixed(2)}px monospace`;
      mainCtx.fillStyle = "#c9e265";
      mainCtx.textAlign = "center";
      mainCtx.fillText(uiText("Plague"), pl.x, pl.y + 18 * uiScale);
    }
    for (const ds of sim.pressures.disasters) {
      mainCtx.beginPath();
      mainCtx.arc(ds.x, ds.y, ds.r * pulse, 0, Math.PI * 2);
      mainCtx.strokeStyle = "#ff9f1c";
      mainCtx.lineWidth = 2.0 * uiScale;
      mainCtx.stroke();
      mainCtx.font = `bold ${(9 * uiScale).toFixed(2)}px monospace`;
      mainCtx.fillStyle = "#ffbf69";
      mainCtx.textAlign = "center";
      const disasterLabel = ds.subKind === "Flood" ? uiText("Flood")
        : ds.subKind === "Wildfire" ? uiText("Wildfire")
          : ds.subKind === "Quake" ? uiText("Earthquake") : uiText("Disaster");
      mainCtx.fillText(disasterLabel, ds.x, ds.y - ds.r - 3 * uiScale);
    }
    if (sim.armies && sim.armies.length > 0) {
      for (const a of sim.armies) {
        if (a.pathPts && a.pathIdx < a.pathPts.length) {
          mainCtx.beginPath();
          mainCtx.moveTo(a.x, a.y);
          for (let k = a.pathIdx; k < a.pathPts.length; k++) {
            mainCtx.lineTo(a.pathPts[k][0], a.pathPts[k][1]);
          }
          mainCtx.setLineDash([3 * uiScale, 3 * uiScale]);
          mainCtx.strokeStyle = a.color || "#f0b44c";
          mainCtx.globalAlpha = a.state === "returning" ? 0.35 : 0.65;
          mainCtx.lineWidth = 1.4 * uiScale;
          mainCtx.stroke();
          mainCtx.setLineDash([]);
          mainCtx.globalAlpha = 1.0;
        }
        const sz = 5.5 * uiScale;
        if (a.state === "fighting") {
          mainCtx.beginPath();
          mainCtx.arc(a.x, a.y, (sz + 3.5 * uiScale) * pulse, 0, Math.PI * 2);
          mainCtx.strokeStyle = "#ef476f";
          mainCtx.lineWidth = 1.6 * uiScale;
          mainCtx.stroke();
        }
        mainCtx.save();
        mainCtx.translate(a.x, a.y);
        mainCtx.rotate(a.heading || 0);
        mainCtx.beginPath();
        mainCtx.moveTo(sz * 1.25, 0);
        mainCtx.lineTo(-sz * 0.85, -sz * 0.8);
        mainCtx.lineTo(-sz * 0.45, 0);
        mainCtx.lineTo(-sz * 0.85, sz * 0.8);
        mainCtx.closePath();
        mainCtx.fillStyle = a.color || "#f0b44c";
        mainCtx.fill();
        mainCtx.lineWidth = 1.3 * uiScale;
        mainCtx.strokeStyle = "#0b0e14";
        mainCtx.stroke();
        mainCtx.restore();

        const strTxt = a.strength >= 1000 ? `${(a.strength / 1000).toFixed(1)}k` : `${a.strength}`;
        const tag = a.state === "returning" ? `${strTxt} ↩` : strTxt;
        mainCtx.font = `bold ${(8.5 * uiScale).toFixed(2)}px monospace`;
        mainCtx.fillStyle = "#f4f6fa";
        mainCtx.textAlign = "center";
        mainCtx.fillText(tag, a.x, a.y - sz - 3 * uiScale);
      }
    }
    mainCtx.restore();
  }

  // 4c. Pioneer Mass Migration Caravans (visible when towns layer is enabled)
  if (state.layers.towns && sim.migrations && sim.migrations.length > 0) {
    mainCtx.save();
    for (const m of sim.migrations) {
      if (m.pathPts && m.pathIdx < m.pathPts.length) {
        mainCtx.beginPath();
        mainCtx.moveTo(m.x, m.y);
        for (let k = m.pathIdx; k < m.pathPts.length; k++) {
          mainCtx.lineTo(m.pathPts[k][0], m.pathPts[k][1]);
        }
        mainCtx.setLineDash([2.5 * uiScale, 3.5 * uiScale]);
        mainCtx.strokeStyle = "#56cfe1";
        mainCtx.globalAlpha = 0.72;
        mainCtx.lineWidth = 1.4 * uiScale;
        mainCtx.stroke();
        mainCtx.setLineDash([]);
        mainCtx.globalAlpha = 1.0;
      }
      const sz = 5.2 * uiScale;
      mainCtx.beginPath();
      mainCtx.moveTo(m.x, m.y - sz);
      mainCtx.lineTo(m.x + sz, m.y);
      mainCtx.lineTo(m.x, m.y + sz);
      mainCtx.lineTo(m.x - sz, m.y);
      mainCtx.closePath();
      mainCtx.fillStyle = "#56cfe1";
      mainCtx.fill();
      mainCtx.lineWidth = 1.3 * uiScale;
      mainCtx.strokeStyle = "#0b0e14";
      mainCtx.stroke();

      mainCtx.beginPath();
      mainCtx.arc(m.x, m.y, 2.0 * uiScale, 0, Math.PI * 2);
      mainCtx.fillStyle = m.originColor || "#f0b44c";
      mainCtx.fill();

      const migTxt = m.migrants >= 1000 ? `${(m.migrants / 1000).toFixed(1)}k` : `${m.migrants}`;
      mainCtx.font = `bold ${(8.2 * uiScale).toFixed(2)}px monospace`;
      mainCtx.fillStyle = "#90e0ef";
      mainCtx.textAlign = "center";
      mainCtx.fillText(`${migTxt} ⇢`, m.x, m.y - sz - 3 * uiScale);
    }
    mainCtx.restore();
  }

  if (state.layers.towns) {
    for (const t of sim.settlements) {
      const isSel = state.selectedTown && (
        (state.selectedTown.gi != null && state.selectedTown.gi === t.gi) ||
        state.selectedTown.id === t.id
      );
      const r = (t.archetype === "planned_capital" ? 8.5 : t.isProvincialCapital ? 7.2 : 6.0) * uiScale;

      if (t.isProvincialCapital) {
        mainCtx.beginPath();
        mainCtx.arc(t.x, t.y, r + 3.4 * uiScale, 0, Math.PI * 2);
        mainCtx.strokeStyle = "#4cc9f0";
        mainCtx.lineWidth = 1.6 * uiScale;
        mainCtx.stroke();
      }

      if (t.selfSufficient) {
        const pulse = 1 + 0.35 * Math.sin(performance.now() * 0.006);
        mainCtx.beginPath();
        mainCtx.arc(t.x, t.y, (r + 5 * uiScale) * pulse, 0, Math.PI * 2);
        mainCtx.strokeStyle = "#ef476f";
        mainCtx.lineWidth = 1.8 * uiScale;
        mainCtx.stroke();
      }

      mainCtx.beginPath();
      mainCtx.arc(t.x, t.y, r + (isSel ? 3 * uiScale : 0), 0, Math.PI * 2);
      mainCtx.fillStyle = t.meta.color;
      mainCtx.fill();
      mainCtx.lineWidth = (isSel ? 2.5 : 1.5) * uiScale;
      mainCtx.strokeStyle = isSel ? "#fff" : "#0b0e14";
      mainCtx.stroke();

      mainCtx.font = `bold ${(9.5 * uiScale).toFixed(2)}px monospace`;
      mainCtx.fillStyle = t.isProvincialCapital ? "#90e0ef" : "#f4f6fa";
      mainCtx.textAlign = "center";
      const codeTag = t.isProvincialCapital ? "PRV" : t.meta.code;
      mainCtx.fillText(t.name ? `${codeTag} · ${t.name}` : codeTag, t.x, t.y - r - 3 * uiScale);
    }
  }

  // 6. Natural POIs, Vanity Projects & Planned Model Cities
  if (state.layers.towns && sim.pois && sim.pois.length > 0) {
    const poiCodes = {
      grand_harbor: "HRB",
      great_sanctuary: "SAN",
      iron_citadel: "CIT",
      great_aqueduct: "AQU",
      grand_monument: "MON",
      planned_hub: "PLN",
    };
    mainCtx.save();
    for (const poi of sim.pois) {
      const meta = POI_TYPES[poi.type] || { name: "Monument", color: "#f6d365" };
      const code = poiCodes[poi.type] || "POI";
      const done = poi.status === "completed";
      const isSelPoi = state.selectedPoi && state.selectedPoi.id === poi.id;
      const pr = 6.8 * uiScale;
      // Construction progress ring when still being built
      if (!done && poi.progress > 0 && poi.progress < 1) {
        mainCtx.beginPath();
        mainCtx.arc(poi.x, poi.y, pr + 2.5 * uiScale, -Math.PI * 0.5, -Math.PI * 0.5 + Math.PI * 2 * poi.progress);
        mainCtx.strokeStyle = meta.color;
        mainCtx.lineWidth = 1.8 * uiScale;
        mainCtx.stroke();
      }
      // Octagonal/star monument marker
      mainCtx.beginPath();
      const spikes = poi.vanity ? 5 : 4;
      for (let k = 0; k < spikes * 2; k++) {
        const ang = (k * Math.PI) / spikes - Math.PI * 0.5;
        const rad = k % 2 === 0 ? pr : pr * 0.52;
        const vx = poi.x + Math.cos(ang) * rad;
        const vy = poi.y + Math.sin(ang) * rad;
        if (k === 0) mainCtx.moveTo(vx, vy);
        else mainCtx.lineTo(vx, vy);
      }
      mainCtx.closePath();
      mainCtx.fillStyle = done ? meta.color : "rgba(24, 29, 38, 0.88)";
      mainCtx.fill();
      mainCtx.lineWidth = (isSelPoi ? 2.4 : 1.4) * uiScale;
      mainCtx.strokeStyle = isSelPoi ? "#ffffff" : meta.color;
      mainCtx.stroke();

      mainCtx.font = `bold ${(8.2 * uiScale).toFixed(2)}px monospace`;
      mainCtx.fillStyle = meta.color;
      mainCtx.textAlign = "center";
      mainCtx.fillText(done ? poi.name : `${code} ${Math.round((poi.progress || 0) * 100)}%`, poi.x, poi.y + pr + 8 * uiScale);
    }
    mainCtx.restore();
  }

  // 7. Focused City / Movement Area Reticle & Sister-Town Footprint
  if (state.areaCard) {
    const focus = resolveAreaCardFocus();
    if (focus) {
      const pulse = 1 + 0.12 * Math.sin(performance.now() * 0.006);
      mainCtx.save();
      if (focus.sisterPts.length > 0) {
        mainCtx.setLineDash([4 * uiScale, 3 * uiScale]);
        mainCtx.strokeStyle = "rgba(244, 211, 94, 0.72)";
        mainCtx.lineWidth = 1.5 * uiScale;
        for (const sp of focus.sisterPts) {
          mainCtx.beginPath();
          mainCtx.moveTo(focus.x, focus.y);
          mainCtx.lineTo(sp.x, sp.y);
          mainCtx.stroke();
          mainCtx.beginPath();
          mainCtx.arc(sp.x, sp.y, 11 * uiScale, 0, Math.PI * 2);
          mainCtx.stroke();
        }
        mainCtx.setLineDash([]);
      }
      const rr = 14 * uiScale * pulse;
      mainCtx.strokeStyle = "#f4d35e";
      mainCtx.lineWidth = 2.0 * uiScale;
      mainCtx.beginPath();
      mainCtx.arc(focus.x, focus.y, rr, 0, Math.PI * 2);
      mainCtx.stroke();
      const tk = 4.5 * uiScale;
      mainCtx.beginPath();
      mainCtx.moveTo(focus.x - rr - tk, focus.y);
      mainCtx.lineTo(focus.x - rr + tk * 0.5, focus.y);
      mainCtx.moveTo(focus.x + rr - tk * 0.5, focus.y);
      mainCtx.lineTo(focus.x + rr + tk, focus.y);
      mainCtx.moveTo(focus.x, focus.y - rr - tk);
      mainCtx.lineTo(focus.x, focus.y - rr + tk * 0.5);
      mainCtx.moveTo(focus.x, focus.y + rr - tk * 0.5);
      mainCtx.lineTo(focus.x, focus.y + rr + tk);
      mainCtx.stroke();
      mainCtx.restore();
    }
  }

  // 8. Live Capital Relocation Preview while dragging a selected Capital in Inspect mode
  if (state.draggingCapital) {
    const dc = state.draggingCapital;
    mainCtx.save();
    mainCtx.setLineDash([4 * uiScale, 3 * uiScale]);
    mainCtx.strokeStyle = "#f0b44c";
    mainCtx.lineWidth = 1.8 * uiScale;
    mainCtx.beginPath();
    mainCtx.moveTo(dc.origX, dc.origY);
    mainCtx.lineTo(dc.x, dc.y);
    mainCtx.stroke();
    mainCtx.setLineDash([]);
    mainCtx.beginPath();
    mainCtx.arc(dc.x, dc.y, 13 * uiScale, 0, Math.PI * 2);
    mainCtx.strokeStyle = "#ffffff";
    mainCtx.lineWidth = 2.0 * uiScale;
    mainCtx.stroke();
    mainCtx.restore();
  }
  mainCtx.restore();
}

function escapeHtml(s) {
  return String(s ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function downloadTextFile(filename, content, mime) {
  const blob = new Blob([content], { type: mime });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function openInlineRename(anchorEl, entityId, currentName) {
  if (!entityId || !anchorEl) return;
  const existing = document.getElementById("inline-rename-wrap");
  if (existing) existing.remove();
  const wrap = document.createElement("div");
  wrap.id = "inline-rename-wrap";
  wrap.style.cssText = "display:flex; gap:4px; align-items:center; margin-top:4px;";
  const inp = document.createElement("input");
  inp.id = "inline-rename-input";
  inp.type = "text";
  inp.value = currentName || "";
  inp.maxLength = 48;
  inp.style.cssText = "flex:1; min-width:90px; background:var(--es-ground); color:var(--es-ink); border:1px solid var(--es-accent); border-radius:4px; padding:2px 6px; font-size:11.5px;";
  inp.setAttribute("aria-label", uiText("New name"));
  const okBtn = document.createElement("button");
  okBtn.id = "inline-rename-save";
  okBtn.className = "btn primary";
  okBtn.textContent = uiText("Save");
  okBtn.style.cssText = "padding:2px 7px; font-size:11px;";
  const cancelBtn = document.createElement("button");
  cancelBtn.className = "btn";
  cancelBtn.textContent = "×";
  cancelBtn.title = uiText("Cancel");
  cancelBtn.setAttribute("aria-label", uiText("Cancel"));
  cancelBtn.style.cssText = "padding:2px 6px; font-size:11px;";
  wrap.append(inp, okBtn, cancelBtn);
  const host = anchorEl.closest("#area-info-card") || anchorEl.closest(".emp-card") || anchorEl.parentElement;
  host.insertBefore(wrap, anchorEl.closest(".emp-head")?.nextSibling || anchorEl.nextSibling);
  inp.focus();
  inp.select();
  const commit = () => {
    const val = inp.value.trim();
    wrap.remove();
    if (val && val !== currentName) {
      postWorker({ type: "renameEntity", entityId, newName: val });
    }
  };
  okBtn.onclick = commit;
  cancelBtn.onclick = () => wrap.remove();
  inp.addEventListener("keydown", (ev) => {
    if (ev.key === "Enter") { ev.preventDefault(); commit(); }
    else if (ev.key === "Escape") { ev.preventDefault(); wrap.remove(); }
  });
}

function renderDecisionCountdownHtml(autoDecision, yearsLeft, durationYears, kind = "org") {
  if (!autoDecision || yearsLeft == null) return "";
  const dur = Math.max(1, Number(durationYears) || (kind === "secession" ? 28 : 32));
  const left = Math.max(0, Number(yearsLeft) || 0);
  const pct = Math.max(0, Math.min(100, Math.round((left / dur) * 100)));
  let actLabel = uiText("Suppress");
  let col = "#ff8fa3";
  if (kind === "secession") {
    if (autoDecision.action === "provincial") {
      actLabel = uiText("Provincial capital");
      col = "#4cc9f0";
    } else if (autoDecision.action === "grant") {
      actLabel = uiText("Autonomous state");
      col = "#80ed99";
    }
  } else if (autoDecision.action === "integrate") {
    actLabel = uiText("Integrate");
    col = "#80ed99";
  }
  const factors = Array.isArray(autoDecision.factors) && autoDecision.factors.length
    ? ` (${autoDecision.factors.slice(0, 2).map(escapeHtml).join(" · ")})`
    : "";
  return `
    <div class="decision-timer">
      <div style="display:flex; justify-content:space-between; gap:4px; align-items:baseline;">
        <span>${escapeHtml(autoDecision.bodyName ? uiText(autoDecision.bodyName) : uiText("Council"))} → <strong style="color:${col}">${escapeHtml(actLabel)}</strong>${factors}</span>
        <span style="font-family:monospace; color:var(--es-ink); flex-shrink:0;">${escapeHtml(uiText("{years} y", { years: left }))}</span>
      </div>
      <div class="decision-timer-track">
        <div class="decision-timer-fill" style="width:${pct}%; background:${col};"></div>
      </div>
    </div>
  `;
}

function updateTelemetry() {
  const sim = state.sim;
  if (!sim) return;
  const off = Number(state.epoch?.offset) || 0;
  const yrStr = off !== 0 ? formatWorldYear(sim.year, { includeSim: true }) : fmt(sim.year);
  $("year-readout").textContent = uiText("Year {year} · towns: {count}", { year: yrStr, count: fmt(sim.settlements.length) });
  const box = $("empire-telemetry");
  const toggleAllBtn = $("btn-toggle-all-emps");
  if (sim.empires.length === 0) {
    if (toggleAllBtn) toggleAllBtn.style.display = "none";
    box.innerHTML = `<div class="muted">${escapeHtml(uiText("Click land on the map to place your first capital."))}</div>`;
    renderChronicle();
    return;
  }
  const allCollapsed = sim.empires.every((e) => state.collapsedEmpires.has(e.entityId || `emp-${e.id}`));
  if (toggleAllBtn) {
    toggleAllBtn.style.display = "inline-block";
    toggleAllBtn.textContent = allCollapsed ? uiText("Expand all") : uiText("Collapse all");
  }
  const allOrgs = sim.organizations || [];
  box.innerHTML = sim.empires.map((emp) => {
    const empKey = emp.entityId || `emp-${emp.id}`;
    const isCollapsed = state.collapsedEmpires.has(empKey);
    const s = emp.stats;
    const tier = TECH_TIERS[emp.techTier] || TECH_TIERS[0];
    const gov = GOVERNANCE_TYPES[emp.governance || "chiefdom"] || GOVERNANCE_TYPES.chiefdom;
    const ruler = emp.ruler || null;
    const ethos = Array.isArray(emp.ethos) ? emp.ethos : [];
    const empOrgs = allOrgs.filter((o) => o.empId === emp.id);
    const r = s.ratios || { food: 1, materials: 1, fuel: 1, bottleneck: 1 };
    const sup = s.supply || { food: 0, materials: 0, fuel: 0 };
    const dem = s.demand || { food: 0.5, materials: 0.4, fuel: 0.2 };
    const colorOf = (val) => val >= 1.0 ? "#80ed99" : val >= 0.75 ? "#f4d35e" : "#ef476f";

    if (isCollapsed) {
      const botPct = Math.round((r.bottleneck ?? 1) * 100);
      const urgentOrg = empOrgs.length
        ? empOrgs.slice().sort((a, b) => (a.yearsLeft ?? 99) - (b.yearsLeft ?? 99))[0]
        : null;
      const orgAlertHtml = urgentOrg
        ? `<button type="button" class="city-chip hot" data-focus-org="${escapeHtml(urgentOrg.id)}" title="${escapeHtml(uiText("{name} ({years} years left)", { name: urgentOrg.name, years: urgentOrg.yearsLeft ?? 0 }))}">⚡ ${empOrgs.length} · ${escapeHtml(uiText("{years} y", { years: urgentOrg.yearsLeft ?? 0 }))}</button>`
        : "";
      return `
        <div class="emp-card collapsed" style="border-left: 3px solid ${emp.color}">
          <div class="emp-head">
            <div style="display:flex; flex-wrap:wrap; align-items:center; gap:4px;">
              <button type="button" class="emp-collapse-btn" data-toggle-emp="${escapeHtml(empKey)}" title="${escapeHtml(uiText("Expand {name}", { name: emp.name }))}" aria-label="${escapeHtml(uiText("Expand {name}", { name: emp.name }))}">▸</button>
              <strong style="cursor:pointer;" data-toggle-emp="${escapeHtml(empKey)}">${escapeHtml(emp.name)}</strong>
              <span class="pill" style="font-size:9.8px;">${escapeHtml(uiText(gov.name))}</span>
              ${orgAlertHtml}
            </div>
            <div style="display:flex; gap:4px; align-items:center;">
              <span class="pill" style="color:${colorOf(r.bottleneck ?? 1)}" title="${escapeHtml(uiText("Supply of the scarcest resource"))}">${botPct}%</span>
              <span class="pill" title="${escapeHtml(uiText("Quality of life in the capital"))}">${escapeHtml(uiText("Quality of life {value}×", { value: fixed(s.capitalQoL || 1, 2) }))}</span>
              <button class="btn" data-del-emp="${emp.id}" title="${escapeHtml(uiText("Delete {name}", { name: emp.name }))}" aria-label="${escapeHtml(uiText("Delete {name}", { name: emp.name }))}" style="padding:1px 6px; font-size:11px; color:var(--es-danger);">×</button>
            </div>
          </div>
        </div>
      `;
    }

    const rels = Array.isArray(emp.relations) ? emp.relations : [];
    const relHtml = rels.length
      ? `<div style="margin-top:5px; display:flex; flex-direction:column; gap:2px; font-size:11px; border-top:1px solid var(--es-line); padding-top:4px;">
          ${rels.map((rl) => {
            if (rl.contacted === false || rl.stance === "Unaware") {
              return `<div style="display:flex; justify-content:space-between;">
                <span class="muted">${escapeHtml(uiText("With {name}", { name: rl.name }))}</span>
                <strong style="color:var(--es-ink-3)">${escapeHtml(uiText("Unaware"))}</strong>
              </div>`;
            }
            const rc = rl.warActive ? "#ef476f" : rl.score >= 15 ? "#80ed99" : rl.score <= -25 ? "#ef476f" : "#f4d35e";
            return `<div style="display:flex; justify-content:space-between;">
              <span class="muted">${escapeHtml(uiText("With {name}", { name: rl.name }))}</span>
              <strong style="color:${rc}">${escapeHtml(uiText(rl.stance || "Neutral"))} (${rl.score > 0 ? "+" : ""}${Math.round(rl.score)})</strong>
            </div>`;
          }).join("")}
        </div>`
      : "";
    const rulerHtml = ruler ? `
      <div style="font-size:10.8px; color:var(--es-ink-2); margin:3px 0 4px; padding:3px 5px; background:var(--es-ground); border-radius:4px;">
        <div><strong>${escapeHtml(uiText("{title} {name}", { title: ruler.title ? uiText(ruler.title) : "", name: ruler.name }))}</strong> ${escapeHtml(uiText("({dynasty}) · since year {year}", { dynasty: ruler.dynasty, year: formatWorldYear(ruler.startYear) }))}</div>
        <div class="muted" style="font-size:10px;">${escapeHtml(uiText(gov.bodyName))} · ${(ruler.traits || []).map((tr) => escapeHtml(uiText(tr))).join(", ")}</div>
      </div>
    ` : "";
    const ethosHtml = ethos.length ? `
      <div style="display:flex; flex-wrap:wrap; gap:3px; margin-bottom:4px;">
        ${ethos.map((et) => `<span class="pill" style="font-size:9.5px; color:var(--es-ink-2);">${escapeHtml(uiText(et))}</span>`).join("")}
      </div>
    ` : "";
    const empTowns = sim.settlements.filter((t) => t.empireId === emp.id);
    const capTown = empTowns.find((t) => t.gi === emp.capital.gi) || null;
    const capName = capTown?.name || uiText("Capital");
    const hotspots = empTowns
      .filter((t) => t.gi !== emp.capital.gi && ((t.unrest || 0) >= 0.20 || (t.activePressures && t.activePressures.length > 0) || t.selfSufficient))
      .sort((a, b) => ((b.unrest || 0) + (b.activePressures?.length || 0) * 0.25) - ((a.unrest || 0) + (a.activePressures?.length || 0) * 0.25))
      .slice(0, 3);
    const citiesStripHtml = `
      <div style="display:flex; flex-wrap:wrap; gap:3px; margin-bottom:5px; align-items:center;">
        <button type="button" class="city-chip${state.areaCard?.gi === emp.capital.gi ? " active" : ""}" data-focus-gi="${emp.capital.gi}" data-focus-emp="${emp.id}" title="${escapeHtml(uiText("Zoom to the capital and open its regional card"))}">★ ${escapeHtml(capName)}</button>
        ${hotspots.map((ht) => {
          const badge = (ht.unrest || 0) >= 0.15 ? ` ${Math.round(ht.unrest * 100)}%` : " !";
          return `<button type="button" class="city-chip hot${state.areaCard?.gi === ht.gi ? " active" : ""}" data-focus-gi="${ht.gi}" data-focus-emp="${emp.id}" title="${escapeHtml(uiText("Zoom to {name} and look at its unrest and crises", { name: ht.name }))}">⌖ ${escapeHtml(ht.name)}${badge}</button>`;
        }).join("")}
      </div>
    `;
    const orgsHtml = empOrgs.length ? `
      <div style="margin-top:5px; border-top:1px solid var(--es-line); padding-top:4px; display:flex; flex-direction:column; gap:5px;">
        ${empOrgs.map((o) => {
          const mTowns = Array.isArray(o.memberTowns) ? o.memberTowns : [];
          const sisterChips = mTowns.length > 1
            ? `<div style="display:flex; flex-wrap:wrap; gap:3px; margin-top:2px;">
                ${mTowns.map((mt) => `<button type="button" class="city-chip${state.areaCard?.gi === mt.gi ? " active" : ""}" data-focus-gi="${mt.gi}" data-focus-emp="${emp.id}" data-focus-org-ref="${escapeHtml(o.id)}" title="${escapeHtml(uiText("Zoom to {name}", { name: mt.name }))}">⌖ ${escapeHtml(mt.name)}</button>`).join("")}
              </div>`
            : "";
          return `
            <div>
              <div style="display:flex; justify-content:space-between; align-items:center; gap:4px; font-size:10.5px;">
                <button type="button" class="city-link" data-focus-org="${escapeHtml(o.id)}" title="${escapeHtml(mTowns[0]?.name ? uiText("Zoom to {name} and look at the region", { name: mTowns[0].name }) : uiText("Zoom to the town and look at the region"))}">⌖ ${escapeHtml(o.name)}</button>
                <span style="display:flex; gap:3px; flex-shrink:0;">
                  <button class="btn" data-org-id="${escapeHtml(o.id)}" data-org-act="integrate" style="padding:1px 5px; font-size:10px; color:var(--es-ok);">${escapeHtml(uiText("Integrate"))}</button>
                  <button class="btn" data-org-id="${escapeHtml(o.id)}" data-org-act="suppress" style="padding:1px 5px; font-size:10px; color:var(--es-danger);">${escapeHtml(uiText("Suppress"))}</button>
                </span>
              </div>
              ${sisterChips}
              ${renderDecisionCountdownHtml(o.autoDecision, o.yearsLeft, o.durationYears, "org")}
            </div>
          `;
        }).join("")}
      </div>
    ` : "";
    return `
      <div class="emp-card" style="border-left: 3px solid ${emp.color}">
        <div class="emp-head">
          <div style="display:flex; flex-wrap:wrap; align-items:center; gap:4px;">
            <button type="button" class="emp-collapse-btn" data-toggle-emp="${escapeHtml(empKey)}" title="${escapeHtml(uiText("Collapse {name}", { name: emp.name }))}" aria-label="${escapeHtml(uiText("Collapse {name}", { name: emp.name }))}">▾</button>
            <strong style="cursor:pointer;" data-toggle-emp="${escapeHtml(empKey)}">${escapeHtml(emp.name)}</strong>
            <button class="btn" data-rename-entity="${escapeHtml(emp.entityId)}" data-rename-cur="${escapeHtml(emp.name)}" title="${escapeHtml(uiText("Rename the empire. The chronicle uses the new name."))}" style="padding:0 5px; font-size:10px;">${escapeHtml(uiText("Rename"))}</button>
            <span class="pill" style="font-size:10px;">${escapeHtml(uiText(gov.name))}</span>
            <span class="pill" style="font-size:10px;">${escapeHtml(emp.temperament ? uiText(emp.temperament) : uiText("Neutral"))}</span>
          </div>
          <div style="display:flex; gap:4px; align-items:center;">
            <span class="pill" title="${escapeHtml(uiText("Quality of life in the capital"))}">${escapeHtml(uiText("Quality of life {value}×", { value: fixed(s.capitalQoL || 1, 2) }))}</span>
            <span class="pill">${escapeHtml(uiText(tier.name))}</span>
            <button class="btn" data-del-emp="${emp.id}" title="${escapeHtml(uiText("Delete {name}", { name: emp.name }))}" aria-label="${escapeHtml(uiText("Delete {name}", { name: emp.name }))}" style="padding:1px 6px; font-size:11px; color:var(--es-danger);">×</button>
          </div>
        </div>
        ${rulerHtml}
        ${ethosHtml}
        ${citiesStripHtml}
        <div style="font-size:11px; margin-bottom:6px; display:flex; flex-direction:column; gap:2px;">
          <div style="display:flex; justify-content:space-between;">
            <span class="muted">${escapeHtml(uiText("Food supply / demand"))}</span>
            <strong style="color:${colorOf(r.food)}">${sup.food} / ${dem.food} (${Math.round(r.food * 100)}%)</strong>
          </div>
          <div style="display:flex; justify-content:space-between;">
            <span class="muted">${escapeHtml(uiText("Materials supply / demand"))}</span>
            <strong style="color:${colorOf(r.materials)}">${sup.materials} / ${dem.materials} (${Math.round(r.materials * 100)}%)</strong>
          </div>
          <div style="display:flex; justify-content:space-between;">
            <span class="muted">${escapeHtml(uiText("Fuel supply / demand"))}</span>
            <strong style="color:${colorOf(r.fuel)}">${sup.fuel} / ${dem.fuel} (${Math.round(r.fuel * 100)}%)</strong>
          </div>
          ${s.activeCharters && s.activeCharters.length ? `
            <div style="margin-top:3px; color:#f6d365;">${escapeHtml(uiText("Seeking supplies: {list}", { list: s.activeCharters.join(" · ") }))}</div>
          ` : ""}
          ${s.activeArmies > 0 ? `
            <div style="margin-top:3px; color:#ff8fa3;">${escapeHtml(uiText("Mobilised: {soldiers} · armies: {armies} · {labour}% of the workforce", { soldiers: fmt(s.deployedSoldiers), armies: fmt(s.activeArmies), labour: s.avgLaborPct }))}</div>
          ` : ""}
          ${s.tradePartners && s.tradePartners.length > 0 ? `
            <div style="margin-top:3px; color:#80ed99;">${escapeHtml(uiText("Trade: {list}", { list: s.tradePartners.join(" · ") }))}</div>
          ` : ""}
        </div>
        <div class="emp-grid">
          <span>${escapeHtml(uiText("Grain: {value}", { value: fixed(s.food) }))}</span>
          <span>${escapeHtml(uiText("Fish: {value}", { value: fixed(s.fish) }))}</span>
          <span>${escapeHtml(uiText("Timber: {value}", { value: fixed(s.timber) }))}</span>
          <span>${escapeHtml(uiText("Salt: {value}", { value: fixed(s.salt) }))}</span>
          <span>${escapeHtml(uiText("Metal: {value}", { value: fixed(s.metal) }))}</span>
          <span>${escapeHtml(uiText("Coal: {value}", { value: fixed(s.coal) }))}</span>
          <span>${escapeHtml(uiText("Oil: {value}", { value: fixed(s.oil) }))}</span>
          <span title="${escapeHtml(uiText("Trade value against self-sufficiency ({percent}% self-sufficient)", { percent: Math.round((s.selfSuff ?? 0) * 100) }))}">${escapeHtml(uiText("Gold: {value} ({mult}×)", { value: fixed(s.precious), mult: fixed(s.goldTradeMult ?? 1, 2) }))}</span>
          <span>${escapeHtml(uiText("Upkeep: {value}", { value: fixed(s.upkeep) }))}</span>
          <span>${escapeHtml(uiText("Reach: about {km} km", { km: fmt(s.reachKm) }))}</span>
        </div>
        ${orgsHtml}
        ${relHtml}
      </div>
    `;
  }).join("");
  for (const btn of box.querySelectorAll("[data-toggle-emp]")) {
    btn.onclick = () => {
      const k = btn.dataset.toggleEmp;
      if (!k) return;
      if (state.collapsedEmpires.has(k)) state.collapsedEmpires.delete(k);
      else state.collapsedEmpires.add(k);
      updateTelemetry();
    };
  }
  for (const btn of box.querySelectorAll("[data-del-emp]")) {
    btn.onclick = () => {
      const empId = Number(btn.dataset.delEmp);
      state.selectedTown = null;
      if (state.areaCard && state.areaCard.empId === empId) closeAreaInfoCard();
      renderInspector(null);
      postWorker({ type: "removeEmpire", empId });
    };
  }
  for (const btn of box.querySelectorAll("[data-rename-entity]")) {
    btn.onclick = () => openInlineRename(btn, btn.dataset.renameEntity, btn.dataset.renameCur);
  }
  for (const btn of box.querySelectorAll("[data-focus-org]")) {
    btn.onclick = () => {
      const org = (state.sim?.organizations || []).find((o) => o.id === btn.dataset.focusOrg);
      if (!org) return;
      const gi = org.memberTownGis?.[0] ?? state.sim?.empires?.[org.empId]?.capital?.gi;
      if (gi != null) focusCityArea({ gi, empId: org.empId, orgId: org.id });
    };
  }
  for (const btn of box.querySelectorAll("[data-focus-gi]")) {
    btn.onclick = () => {
      const gi = Number(btn.dataset.focusGi);
      const empId = btn.dataset.focusEmp != null ? Number(btn.dataset.focusEmp) : null;
      const orgId = btn.dataset.focusOrgRef || null;
      if (Number.isFinite(gi)) focusCityArea({ gi, empId, orgId });
    };
  }
  for (const btn of box.querySelectorAll("[data-org-id]")) {
    btn.onclick = () => {
      postWorker({ type: "resolveOrganization", orgId: btn.dataset.orgId, action: btn.dataset.orgAct });
    };
  }
  renderSecessionPrompt();
  renderChronicle();
}

const CHRONICLE_COLORS = {
  plague: "#c9e265",
  drought: "#f4a261",
  war: "#ef476f",
  diplomacy: "#4cc9f0",
  disaster: "#ffbf69",
  governance: "#a0c4ff",
  organization: "#f6d365",
  poi: "#ffd6ff",
  migration: "#56cfe1",
  conquest: "#ff758f",
};

function renderChronicle() {
  const box = $("chronicle-feed");
  const sim = state.sim;
  if (!box || !sim) return;
  const list = sim.chronicle || [];
  if (list.length === 0) {
    box.innerHTML = `<div class="muted">${escapeHtml(uiText("Events, outbreaks and wars appear here as the years pass."))}</div>`;
    return;
  }
  box.innerHTML = list.slice(0, 8).map((ev, idx) => `
    <div data-chron="${idx}" style="cursor:pointer; padding:3px 4px; border-bottom:1px solid var(--es-line); color:${CHRONICLE_COLORS[ev.kind] || "var(--es-ink-2)"};">
      <strong>${escapeHtml(uiText("Year {year}", { year: formatWorldYear(ev.year) }))}</strong> · ${escapeHtml(ev.title)}
    </div>
  `).join("");
  for (const row of box.querySelectorAll("[data-chron]")) {
    row.onclick = () => {
      const ev = list[Number(row.dataset.chron)];
      if (!ev || !state.sim) return;
      focusCameraOn(ev.x, ev.y, Math.max(state.view.zoom, 2.2), Boolean(state.areaCard));
    };
  }
}

function getFilteredChronicle() {
  const sim = state.sim;
  if (!sim || !Array.isArray(sim.chronicle)) return [];
  const ex = state.explorer;
  const yrMin = ex.yrMin !== "" && Number.isFinite(Number(ex.yrMin)) ? Number(ex.yrMin) : null;
  const yrMax = ex.yrMax !== "" && Number.isFinite(Number(ex.yrMax)) ? Number(ex.yrMax) : null;
  const empIdNum = ex.empFilter !== "all" ? Number(ex.empFilter) : null;
  const q = (ex.search || "").trim().toLowerCase();

  return sim.chronicle.filter((ev) => {
    if (ex.kindFilter === "pinned" && !state.pinnedEventKeys.has(eventPinKey(ev))) return false;
    else if (ex.kindFilter !== "all" && ex.kindFilter !== "pinned" && ev.kind !== ex.kindFilter) return false;
    if (empIdNum != null && (!Array.isArray(ev.empireIds) || !ev.empireIds.includes(empIdNum))) return false;
    if (yrMin != null && ev.year < yrMin) return false;
    if (yrMax != null && ev.year > yrMax) return false;
    if (q) {
      const year = uiText("Year {year}", { year: formatWorldYear(ev.year) });
      const hay = `${year} ${kindLabel(ev.kind)} ${ev.title}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });
}

function jumpChronicleToYear(year, { empId = null, windowYrs = 6 } = {}) {
  if (!state.sim || !Number.isFinite(Number(year))) return;
  const yr = Math.max(0, Math.round(Number(year)));
  const minY = Math.max(0, yr - windowYrs);
  const maxY = yr + windowYrs;
  state.explorer.open = true;
  state.explorer.tab = "log";
  state.explorer.kindFilter = "all";
  state.explorer.empFilter = (empId != null && empId !== "") ? String(empId) : "all";
  state.explorer.yrMin = String(minY);
  state.explorer.yrMax = String(maxY);
  state.explorer.search = "";
  state.explorer.focusYear = yr;

  const modal = $("chronicle-explorer");
  if (modal) modal.style.display = "flex";
  for (const b of document.querySelectorAll("[data-exp-kind]")) {
    b.classList.toggle("active", b.dataset.expKind === "all");
  }
  if ($("exp-yr-min")) $("exp-yr-min").value = state.explorer.yrMin;
  if ($("exp-yr-max")) $("exp-yr-max").value = state.explorer.yrMax;
  if ($("exp-search")) $("exp-search").value = "";
  renderExplorer();
  const focusRow = $("exp-log-list")?.querySelector("[data-exp-focus='1']");
  if (focusRow) focusRow.scrollIntoView({ block: "center", behavior: "smooth" });
}

function renderExplorer() {
  const sim = state.sim;
  const modal = $("chronicle-explorer");
  if (!sim || !modal || !state.explorer.open) return;

  // Populate Empire filter dropdown preserving choice
  const empSel = $("exp-emp-filter");
  if (empSel) {
    const curVal = state.explorer.empFilter || "all";
    const opts = [`<option value="all">${escapeHtml(uiText("All empires"))}</option>`];
    for (const emp of sim.empires) {
      opts.push(`<option value="${emp.id}">${escapeHtml(emp.name)}</option>`);
    }
    empSel.innerHTML = opts.join("");
    empSel.value = sim.empires.some((e) => String(e.id) === curVal) ? curVal : "all";
    state.explorer.empFilter = empSel.value;
  }

  const all = sim.chronicle || [];
  const filtered = getFilteredChronicle();
  $("exp-summary-pill").textContent = uiText("Events: {shown} / {total} · ★ {pinned}", { shown: fmt(filtered.length), total: fmt(all.length), pinned: fmt(state.pinnedEventKeys.size) });
  $("exp-era-stats").textContent = uiText("Year {year} · organisations: {orgs} · great works: {works} · samples: {samples}", {
    year: formatWorldYear(sim.year, { includeSim: true }),
    orgs: fmt((sim.organizations || []).length),
    works: fmt((sim.pois || []).length),
    samples: fmt((sim.historySeries || []).length),
  });

  const isLog = state.explorer.tab === "log";
  $("exp-tab-log").classList.toggle("active", isLog);
  $("exp-tab-trends").classList.toggle("active", !isLog);
  $("exp-pane-log").style.display = isLog ? "block" : "none";
  $("exp-pane-trends").style.display = isLog ? "none" : "block";

  if (isLog) {
    const listBox = $("exp-log-list");
    const ex = state.explorer;
    const hasYearFilter = ex.yrMin !== "" || ex.yrMax !== "";
    const focusYr = Number.isFinite(ex.focusYear) ? ex.focusYear : null;
    const filterBanner = hasYearFilter
      ? `<div style="display:flex; justify-content:space-between; align-items:center; gap:6px; padding:5px 8px; background:var(--es-raised); border-bottom:1px solid var(--es-line-strong); font-size:11px;">
          <span style="color:var(--es-accent);">${escapeHtml(focusYr != null
            ? uiText("Around year {year} (years {from} to {to})", { year: formatWorldYear(focusYr), from: formatWorldYear(ex.yrMin || 0), to: formatWorldYear(ex.yrMax || sim.year) })
            : uiText("Years {from} to {to}", { from: formatWorldYear(ex.yrMin || 0), to: formatWorldYear(ex.yrMax || sim.year) }))}</span>
          <span style="display:flex; gap:4px;">
            ${focusYr != null ? `<button class="btn" id="btn-exp-widen-yr" style="padding:1px 6px; font-size:10px;">${escapeHtml(uiText("Widen to ±20 years"))}</button>` : ""}
            <button class="btn" id="btn-exp-clear-yr" style="padding:1px 6px; font-size:10px;">${escapeHtml(uiText("All years"))}</button>
          </span>
        </div>`
      : "";
    if (filtered.length === 0) {
      listBox.innerHTML = `${filterBanner}<div class="muted" style="padding:14px; text-align:center;">${escapeHtml(uiText("No chronicle events in these years."))}</div>`;
    } else {
      listBox.innerHTML = filterBanner + filtered.slice(0, 400).map((ev, idx) => {
        const isFocus = focusYr != null && Math.abs(ev.year - focusYr) <= 1;
        const pKey = eventPinKey(ev);
        const isPinned = state.pinnedEventKeys.has(pKey);
        return `
          <div data-exp-row="${idx}"${isFocus ? ` data-exp-focus="1"` : ""} style="display:flex; gap:8px; align-items:baseline; cursor:pointer; padding:5px 8px; border-bottom:1px solid var(--es-line); font-size:11.5px;${isFocus ? " background:var(--es-raised); border-left:2px solid var(--es-accent);" : ""}">
            <button type="button" data-pin-ev="${idx}" title="${escapeHtml(isPinned ? uiText("Unpin this event") : uiText("Pin this event to save it with the run"))}" aria-label="${escapeHtml(isPinned ? uiText("Unpin this event") : uiText("Pin this event to save it with the run"))}" style="background:none; border:none; cursor:pointer; padding:0 2px; font-size:13px; color:${isPinned ? "#ffd166" : "var(--es-ink-3)"};">${isPinned ? "★" : "☆"}</button>
            <span style="min-width:68px; font-family:monospace; color:${isFocus ? "#f6d365" : "var(--es-ink-3)"};">${escapeHtml(uiText("Year {year}", { year: formatWorldYear(ev.year) }))}</span>
            <span class="pill" style="min-width:74px; text-align:center; color:${CHRONICLE_COLORS[ev.kind] || "var(--es-ink-2)"}; border-color:var(--es-line);">${escapeHtml(kindLabel(ev.kind))}</span>
            <span style="color:${CHRONICLE_COLORS[ev.kind] || "var(--es-ink)"};">${escapeHtml(ev.title)}</span>
          </div>
        `;
      }).join("");
      for (const pBtn of listBox.querySelectorAll("[data-pin-ev]")) {
        pBtn.onclick = (e) => {
          e.stopPropagation();
          const ev = filtered[Number(pBtn.dataset.pinEv)];
          if (!ev) return;
          const k = eventPinKey(ev);
          if (state.pinnedEventKeys.has(k)) state.pinnedEventKeys.delete(k);
          else state.pinnedEventKeys.add(k);
          renderExplorer();
        };
      }
      for (const row of listBox.querySelectorAll("[data-exp-row]")) {
        row.onclick = () => {
          const ev = filtered[Number(row.dataset.expRow)];
          if (!ev || !state.sim) return;
          focusCameraOn(ev.x, ev.y, Math.max(state.view.zoom, 2.2), Boolean(state.areaCard));
        };
      }
    }
    $("btn-exp-widen-yr")?.addEventListener("click", () => {
      if (focusYr != null) jumpChronicleToYear(focusYr, { empId: ex.empFilter !== "all" ? ex.empFilter : null, windowYrs: 20 });
    });
    $("btn-exp-clear-yr")?.addEventListener("click", () => {
      state.explorer.yrMin = "";
      state.explorer.yrMax = "";
      state.explorer.empFilter = "all";
      state.explorer.focusYear = null;
      if ($("exp-yr-min")) $("exp-yr-min").value = "";
      if ($("exp-yr-max")) $("exp-yr-max").value = "";
      renderExplorer();
    });
    return;
  }

  // Empire Market & Trends view
  const series = sim.historySeries || [];
  const tickerStrip = $("exp-ticker-strip");
  const latestPt = series.length >= 1 ? series[series.length - 1] : null;
  const prevPt = series.length >= 2 ? series[series.length - 2] : null;

  if (sim.empires.length === 0) {
    tickerStrip.innerHTML = `<div class="muted">${escapeHtml(uiText("No empires to chart yet."))}</div>`;
    $("exp-chart-wrap").innerHTML = `<div class="muted" style="padding:24px; text-align:center;">${escapeHtml(uiText("Place a capital or seed cradles. The chart records each empire every 10 years."))}</div>`;
    return;
  }

  tickerStrip.innerHTML = sim.empires.map((emp) => {
    const curE = latestPt?.empires?.find((e) => e.id === emp.id || e.entityId === emp.entityId);
    const prevE = prevPt?.empires?.find((e) => e.id === emp.id || e.entityId === emp.entityId);
    const curIdx = curE ? curE.econIndex : 100;
    const prevIdx = prevE ? prevE.econIndex : curIdx;
    const pctDelta = prevIdx > 0 ? ((curIdx - prevIdx) / prevIdx) * 100 : 0;
    const up = pctDelta >= 0;
    const gov = GOVERNANCE_TYPES[emp.governance || "chiefdom"] || GOVERNANCE_TYPES.chiefdom;
    return `
      <div class="ticker-card" style="border-left:3px solid ${emp.color};">
        <div style="display:flex; justify-content:space-between; align-items:center;">
          <strong>${escapeHtml(emp.name)}</strong>
          <span style="font-family:monospace; color:${up ? "#80ed99" : "#ef476f"};">${up ? "▲" : "▼"} ${fixed(Math.abs(pctDelta))}%</span>
        </div>
        <div style="font-size:15px; font-weight:700; font-family:monospace; margin:2px 0;">${fixed(curIdx)} <span class="muted" style="font-size:10px; font-weight:400;">${escapeHtml(uiText("index"))}</span></div>
        <div class="muted" style="font-size:10px;">${escapeHtml(uiText("{government} · population {pop} · towns: {towns}", { government: uiText(gov.name), pop: fmt(curE?.pop || 0), towns: fmt(curE?.towns || 0) }))}</div>
      </div>
    `;
  }).join("");

  const chartWrap = $("exp-chart-wrap");
  if (series.length < 2) {
    chartWrap.innerHTML = `<div class="muted" style="padding:24px; text-align:center;">${escapeHtml(uiText("Markets are sampled in year 0 and every 10 years after that.") + " " + uiText("The chart needs 2 samples and has {count}.", { count: series.length }))}</div>`;
    return;
  }

  const metric = state.explorer.metric || "econIndex";
  const W = 680;
  const H = 260;
  const padL = 48;
  const padR = 16;
  const padT = 16;
  const padB = 26;
  const plotW = W - padL - padR;
  const plotH = H - padT - padB;
  const minYr = series[0].year;
  const maxYr = Math.max(minYr + 1, series[series.length - 1].year);

  const allVals = [];
  for (const pt of series) {
    for (const e of pt.empires || []) {
      const v = Number(e[metric]);
      if (Number.isFinite(v)) allVals.push(v);
    }
  }
  const minVal = 0;
  const maxVal = Math.max(1e-3, ...(allVals.length ? allVals : [1])) * 1.12;

  const linesSvg = sim.empires.map((emp) => {
    const pts = [];
    for (const pt of series) {
      const e = (pt.empires || []).find((x) => x.id === emp.id || x.entityId === emp.entityId);
      if (!e || !Number.isFinite(Number(e[metric]))) continue;
      const x = padL + ((pt.year - minYr) / (maxYr - minYr)) * plotW;
      const y = padT + (1 - (Number(e[metric]) - minVal) / (maxVal - minVal)) * plotH;
      pts.push({ x, y, yr: pt.year, val: Number(e[metric]) });
    }
    if (pts.length === 0) return "";
    const d = pts.map((p, i) => `${i === 0 ? "M" : "L"}${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(" ");
    const dots = pts.map((p) => `<circle class="exp-chart-dot" data-yr="${p.yr}" data-emp="${emp.id}" cx="${p.x.toFixed(1)}" cy="${p.y.toFixed(1)}" r="3.4" fill="${emp.color}" style="cursor:pointer;"><title>${escapeHtml(uiText("{empire} · year {year}: {value}. Click to see the chronicle of that year.", { empire: emp.name, year: p.yr, value: fixed(p.val, 2) }))}</title></circle>`).join("");
    return `<path d="${d}" fill="none" stroke="${emp.color}" stroke-width="2.1" stroke-linejoin="round" stroke-linecap="round" />${dots}`;
  }).join("");

  const gridLines = [0, 0.25, 0.5, 0.75, 1.0].map((t) => {
    const y = padT + (1 - t) * plotH;
    const v = minVal + t * (maxVal - minVal);
    const lbl = v >= 1000 ? `${fixed(v / 1000)}k` : v >= 10 ? fixed(v, 0) : fixed(v, 2);
    return `
      <line x1="${padL}" y1="${y.toFixed(1)}" x2="${W - padR}" y2="${y.toFixed(1)}" stroke="var(--es-line)" stroke-dasharray="3,3" />
      <text x="${padL - 6}" y="${(y + 3).toFixed(1)}" fill="var(--es-ink-3)" font-size="9.5" font-family="monospace" text-anchor="end">${lbl}</text>
    `;
  }).join("");

  chartWrap.innerHTML = `
    <div class="muted" style="font-size:10.5px; margin-bottom:4px;">${escapeHtml(uiText("Click the chart or an empire's dot to see the chronicle events of that year."))}</div>
    <svg id="exp-trends-svg" viewBox="0 0 ${W} ${H}" style="width:100%; height:260px; display:block; cursor:crosshair;">
      ${gridLines}
      ${linesSvg}
      <line id="exp-scrub-line" x1="${padL}" y1="${padT}" x2="${padL}" y2="${padT + plotH}" stroke="#f0b44c" stroke-width="1.2" stroke-dasharray="3,3" style="display:none; pointer-events:none;" />
      <text id="exp-scrub-lbl" x="${padL + 4}" y="${padT + 11}" fill="#f6d365" font-size="10" font-family="monospace" style="display:none; pointer-events:none;"></text>
      <text x="${padL}" y="${H - 6}" fill="var(--es-ink-3)" font-size="9.5" font-family="monospace">${escapeHtml(uiText("Year {year}", { year: minYr }))}</text>
      <text x="${(padL + W - padR) * 0.5}" y="${H - 6}" fill="var(--es-ink-3)" font-size="9.5" font-family="monospace" text-anchor="middle">${escapeHtml(uiText("Year {year}", { year: Math.round((minYr + maxYr) * 0.5) }))}</text>
      <text x="${W - padR}" y="${H - 6}" fill="var(--es-ink-3)" font-size="9.5" font-family="monospace" text-anchor="end">${escapeHtml(uiText("Year {year}", { year: maxYr }))}</text>
    </svg>
  `;

  const svgEl = $("exp-trends-svg");
  const scrubLine = $("exp-scrub-line");
  const scrubLbl = $("exp-scrub-lbl");
  if (svgEl) {
    const clientToChart = (clientX) => {
      const rect = svgEl.getBoundingClientRect();
      const svgX = ((clientX - rect.left) / Math.max(1, rect.width)) * W;
      const clampedX = Math.max(padL, Math.min(W - padR, svgX));
      const t = (clampedX - padL) / Math.max(1, plotW);
      const yr = Math.round(minYr + t * (maxYr - minYr));
      return { clampedX, yr };
    };
    svgEl.addEventListener("pointermove", (ev) => {
      const { clampedX, yr } = clientToChart(ev.clientX);
      if (scrubLine) {
        scrubLine.setAttribute("x1", clampedX.toFixed(1));
        scrubLine.setAttribute("x2", clampedX.toFixed(1));
        scrubLine.style.display = "block";
      }
      if (scrubLbl) {
        const alignRight = clampedX > W - 95;
        scrubLbl.setAttribute("x", (alignRight ? clampedX - 6 : clampedX + 6).toFixed(1));
        scrubLbl.setAttribute("text-anchor", alignRight ? "end" : "start");
        scrubLbl.textContent = uiText("Year {year}", { year: yr });
        scrubLbl.style.display = "block";
      }
    });
    svgEl.addEventListener("pointerleave", () => {
      if (scrubLine) scrubLine.style.display = "none";
      if (scrubLbl) scrubLbl.style.display = "none";
    });
    svgEl.addEventListener("click", (ev) => {
      const dot = ev.target.closest?.(".exp-chart-dot");
      if (dot) {
        const yr = Number(dot.dataset.yr);
        const empId = dot.dataset.emp;
        jumpChronicleToYear(yr, { empId, windowYrs: 6 });
        return;
      }
      const { yr } = clientToChart(ev.clientX);
      jumpChronicleToYear(yr, { empId: null, windowYrs: 6 });
    });
  }
}

function updateUndoButtons() {
  const u = $("btn-undo");
  const r = $("btn-redo");
  if (u) u.disabled = !state.canUndo;
  if (r) r.disabled = !state.canRedo;
}

function performUndo() {
  if (!state.sim || !state.canUndo) return;
  state.selectedTown = null;
  state.selectedNode = null;
  state.selectedPoi = null;
  closeAreaInfoCard();
  renderInspector(null);
  postWorker({ type: "undo" });
}

function performRedo() {
  if (!state.sim || !state.canRedo) return;
  state.selectedTown = null;
  state.selectedNode = null;
  state.selectedPoi = null;
  closeAreaInfoCard();
  renderInspector(null);
  postWorker({ type: "redo" });
}

function renderSecessionPrompt() {
  const sim = state.sim;
  const box = $("secession-prompt");
  if (!box) return;
  const cand = sim?.topSecessionCandidate;
  if (!cand || !cand.secession || sim.empires.length >= MAX_EMPIRES) {
    box.style.display = "none";
    box.innerHTML = "";
    return;
  }
  const s = cand.secession;
  const candLabel = cand.name || (cand.meta?.name ? uiText(cand.meta.name) : uiText("Settlement"));
  const rRel = s.autoDecision?.regionalRelation || s.regionalRelation || null;
  const relCol = !rRel ? "var(--es-ink-2)" : rRel.score >= 35 ? "#4cc9f0" : rRel.score >= 15 ? "#80ed99" : rRel.score >= -15 ? "#f4d35e" : "#ff8fa3";
  const relLine = rRel
    ? `<div style="font-size:11px; margin-bottom:4px;">${escapeHtml(uiText("Relation with the capital:"))} <strong style="color:${relCol}">${escapeHtml(uiText(rRel.stance || "Strained"))} (${rRel.score >= 0 ? "+" : ""}${rRel.score})</strong>${rRel.factors?.length ? ` · <span class="muted">${rRel.factors.slice(0, 2).map(escapeHtml).join(", ")}</span>` : ""}</div>`
    : "";
  box.style.display = "block";
  box.innerHTML = `
    <div class="secession-card">
      <div><strong>${escapeHtml(uiText("A region asks for autonomy"))}</strong></div>
      <div style="margin:4px 0 5px;">
        <button type="button" class="city-link" id="btn-secede-focus" title="${escapeHtml(uiText("Zoom to {name} and look at the region", { name: candLabel }))}" style="color:#ff8fa3; font-weight:700;">⌖ ${escapeHtml(candLabel)}</button>
        <div>${escapeHtml(uiText("Population {pop}, {km} km from the capital of {empire}. It can support its own network with {count} resource sites downstream: food, fish and salt {food}, timber and metal {materials}, coal and oil {fuel}, gold {gold}.", {
          pop: fmt(cand.population || 0),
          km: fmt(s.distanceKm || 0),
          empire: s.parentName,
          count: s.count,
          food: s.sustenance,
          materials: s.materials,
          fuel: s.fuel,
          gold: s.wealth,
        }))}</div>
      </div>
      ${relLine}
      ${renderDecisionCountdownHtml(s.autoDecision, s.yearsLeft, s.durationYears, "secession")}
      <div style="display:grid; grid-template-columns:1fr 1fr; gap:5px; margin-top:6px;">
        <button class="btn" id="btn-secede-provincial" title="${escapeHtml(uiText("Keep it in the empire as a loyal provincial capital: a 35-year charter, +12% satisfaction, and it extends the empire's reach nearby."))}" style="grid-column:1 / -1; border-color:#4cc9f0; color:#90e0ef; font-weight:600;">${escapeHtml(uiText("Make it a provincial capital"))}</button>
        <button class="btn primary" id="btn-secede-accept" title="${escapeHtml(uiText("Grant full independence. The new state starts cordial (+22)."))}">${escapeHtml(uiText("Autonomous state"))}</button>
        <button class="btn" id="btn-secede-dismiss" title="${escapeHtml(uiText("Suppress the demand. This raises the risk of civil war."))}">${escapeHtml(uiText("Suppress"))}</button>
      </div>
    </div>
  `;
  $("btn-secede-focus").onclick = () => {
    focusCityArea({ gi: cand.gi, empId: cand.empireId });
  };
  $("btn-secede-provincial").onclick = () => {
    postWorker({ type: "charterProvincialCapital", town: cand });
  };
  $("btn-secede-accept").onclick = () => {
    state.selectedTown = null;
    closeAreaInfoCard();
    renderInspector(null);
    postWorker({ type: "secedeTown", townId: cand.id });
  };
  $("btn-secede-dismiss").onclick = () => {
    postWorker({ type: "dismissSecession", town: cand });
  };
}

function closeAreaInfoCard() {
  state.areaCard = null;
  const card = $("area-info-card");
  if (card) {
    card.classList.remove("open");
    card.innerHTML = "";
  }
}

function giToFallbackPixel(sim, gi) {
  const gx = gi % sim.GX;
  const gy = Math.floor(gi / sim.GX);
  return {
    x: Math.min(sim.W - 1, gx * 2 + 1),
    y: Math.min(sim.H - 1, gy * 2 + 1),
  };
}

function resolveAreaCardFocus() {
  const sim = state.sim;
  const ac = state.areaCard;
  if (!sim || !ac || ac.gi == null) return null;
  const town = sim.settlements.find((t) => t.gi === ac.gi) || null;
  const ruin = !town ? (sim.ruins || []).find((r) => r.gi === ac.gi) || null : null;
  const org = (sim.organizations || []).find((o) =>
    (ac.orgId && o.id === ac.orgId) || (Array.isArray(o.memberTownGis) && o.memberTownGis.includes(ac.gi))
  ) || null;
  const orgMember = org?.memberTowns?.find((m) => m.gi === ac.gi) || null;
  const fb = giToFallbackPixel(sim, ac.gi);
  const x = town ? town.x : ruin ? ruin.x : orgMember ? orgMember.x : fb.x;
  const y = town ? town.y : ruin ? ruin.y : orgMember ? orgMember.y : fb.y;
  const sisterPts = (org?.memberTowns || []).filter((m) => m.gi !== ac.gi);
  return { town, ruin, org, orgMember, x, y, sisterPts };
}

function focusCityArea({ gi, empId = null, orgId = null }) {
  const sim = state.sim;
  if (!sim || gi == null) return;
  state.areaCard = { gi, empId, orgId };
  const focus = resolveAreaCardFocus();
  if (!focus) return;
  if (focus.town) {
    state.inspectorCollapsed = false;
    state.selectedTown = focus.town;
    state.selectedNode = null;
    state.selectedPoi = null;
    renderInspector(focus.town);
  } else if (focus.ruin) {
    state.selectedTown = null;
    state.selectedNode = null;
    state.selectedPoi = null;
    renderRuinInspector(focus.ruin);
  }
  const minCityZoom = state.offscreenMult === "whole" ? 4.4 : 3.2;
  focusCameraOn(focus.x, focus.y, Math.max(state.view.zoom, minCityZoom), true);
  renderAreaInfoCard();
  updateTelemetry();
}

function renderAreaInfoCard() {
  const card = $("area-info-card");
  const sim = state.sim;
  const ac = state.areaCard;
  if (!card || !sim || !ac) {
    if (card) { card.classList.remove("open"); card.innerHTML = ""; }
    return;
  }
  const focus = resolveAreaCardFocus();
  if (!focus) {
    closeAreaInfoCard();
    return;
  }
  const { town, ruin, x, y } = focus;
  const gi = ac.gi;
  const emp = sim.empires.find((e) => e.id === (town?.empireId ?? ac.empId)) || null;
  const gov = emp ? (GOVERNANCE_TYPES[emp.governance || "chiefdom"] || GOVERNANCE_TYPES.chiefdom) : null;
  const capTown = emp ? sim.settlements.find((t) => t.gi === emp.capital.gi) : null;
  const capName = capTown?.name || uiText("Capital");
  const distCapKm = emp ? Math.round(Math.hypot(x - emp.capital.x, y - emp.capital.y) * sim.cellKm) : 0;

  const entityId = town?.entityId || ruin?.entityId || `set-${gi}`;
  const cityName = town?.name || ruin?.name || focus.orgMember?.name || uiText("Settlement {number}", { number: gi });
  const badgeColor = town ? town.meta.color : "#5c6570";
  const badgeCode = town ? town.meta.code : uiText("Ruin");
  const archName = town
    ? uiText(town.meta.name)
    : (ruin
      ? uiText("Abandoned: {kind}", { kind: ARCHETYPE_META[ruin.archetype]?.name ? uiText(ARCHETYPE_META[ruin.archetype].name) : uiText("Town") })
      : uiText("Frontier district"));
  // One line of the area card: a bold label and a plain sentence, both said whole.
  const driver = (label, text, color = "") => `<strong${color ? ` style="color:${color};"` : ""}>${escapeHtml(label)}</strong> ${escapeHtml(text)}`;

  // Local organizations involving this town (or explicitly selected org)
  const localOrgs = (sim.organizations || []).filter((o) =>
    (Array.isArray(o.memberTownGis) && o.memberTownGis.includes(gi)) || (ac.orgId && o.id === ac.orgId)
  );
  const localPois = (sim.pois || []).filter((p) => p.gi === gi);

  // Diagnose live regional conditions & root drivers within ~75 px neighborhood
  const drivers = [];
  const nearPx = 75;
  if (town) {
    const satPct = Math.round((town.satisfaction ?? 1) * 100);
    const localFood = town.localFoodRatio ?? 1;
    const conn = town.connFactor ?? 1;
    const empFood = emp?.stats?.ratios?.food ?? 1;
    if (satPct < 80) {
      if (localFood < 0.72 && conn < 0.55) {
        drivers.push(driver(uiText("Isolated and short of food:"), uiText("the local harvest covers {food}% of demand, and weak roads ({link}% connected) limit relief.", { food: Math.round(localFood * 100), link: Math.round(conn * 100) })));
      } else if (localFood < 0.75) {
        drivers.push(driver(uiText("Poor local harvest:"), uiText("local food covers {food}% of the settlement's demand.", { food: Math.round(localFood * 100) })));
      } else if (empFood < 0.85) {
        drivers.push(driver(uiText("Food short across the empire:"), uiText("the empire's food supply covers {food}% of demand.", { food: Math.round(empFood * 100) })));
      }
    } else {
      drivers.push(driver(uiText("Well supplied:"), uiText("{percent}% of local living and food needs are met.", { percent: satPct })));
    }
    if (town.mobilizedPop > 0) {
      const awayPct = Math.round((1 - (town.laborMult ?? 1)) * 100);
      drivers.push(driver(uiText("Drained by conscription:"), uiText("{soldiers} citizens are at war ({percent}% of the workforce is away).", { soldiers: fmt(town.mobilizedPop), percent: awayPct })));
    }
    if ((town.casualties || 0) > 0) {
      drivers.push(driver(uiText("War losses:"), uiText("the town mourns about {count} soldiers lost recently.", { count: fmt(town.casualties) })));
    }
    if ((town.suppressedCount || 0) > 0) {
      drivers.push(driver(uiText("Remembers crackdowns:"), uiText("suppressed {count}× before, which makes militant backlash likelier.", { count: town.suppressedCount })));
    }
    if (town.isProvincialCapital) {
      drivers.push(driver(uiText("Provincial capital:"), uiText("runs the region, which lowers the cost of overextension and adds 12% to local satisfaction."), "#4cc9f0"));
    }
    if ((town.pacifiedUntil || 0) > sim.year) {
      drivers.push(driver(uiText("Town charter in force:"), uiText("calm for {years} more years (until year {year}).", { years: town.pacifiedUntil - sim.year, year: formatWorldYear(town.pacifiedUntil) })));
    }
    if ((town.wilderness || 0) >= 0.45) {
      drivers.push(driver(uiText("Untamed frontier:"), uiText("{percent}% wilderness danger along the roads around it.", { percent: Math.round(town.wilderness * 100) })));
    }
  } else if (ruin) {
    drivers.push(driver(uiText("Abandoned town:"), uiText("collapsed in year {year} (peak population {pop}). Its old roads make resettling 38% easier.", { year: formatWorldYear(ruin.diedYear || sim.year), pop: fmt(Math.round(ruin.peakPop || 0)) })));
  }

  // Nearby active wars, droughts, plagues, disasters & marching armies
  const pr = sim.pressures || {};
  for (const w of pr.wars || []) {
    const d = Math.hypot(w.x - x, w.y - y);
    if (d <= Math.max(nearPx, (w.r || 30) * 1.4)) {
      const km = Math.round(d * sim.cellKm);
      const lbl = w.kind === "civil" ? uiText("Civil war:") : w.kind === "bandit" ? uiText("Bandit raids:") : uiText("War with a rival:");
      const until = w.untilYear || sim.year;
      drivers.push(driver(lbl, km <= 8
        ? uiText("fighting in this district (until about year {year}).", { year: formatWorldYear(until) })
        : uiText("{km} km away (until about year {year}).", { km: fmt(km), year: formatWorldYear(until) }), "#ff8fa3"));
    }
  }
  for (const dr of pr.droughts || []) {
    const d = Math.hypot(dr.x - x, dr.y - y);
    if (d <= Math.max(nearPx, dr.r || 35)) {
      drivers.push(driver(uiText("Drought:"), d <= (dr.r || 35)
        ? uiText("harvests are falling here, inside the drought.")
        : uiText("harvests are falling {km} km away.", { km: fmt(Math.round(d * sim.cellKm)) }), "#f4a261"));
    }
  }
  for (const pl of pr.plagues || []) {
    const d = Math.hypot(pl.x - x, pl.y - y);
    if (d <= nearPx) {
      drivers.push(driver(uiText("Plague:"), d <= 15
        ? uiText("spreading in the town.")
        : uiText("spreading {km} km away.", { km: fmt(Math.round(d * sim.cellKm)) }), "#c9e265"));
    }
  }
  for (const ds of pr.disasters || []) {
    const d = Math.hypot(ds.x - x, ds.y - y);
    if (d <= Math.max(nearPx, ds.r || 30)) {
      const dsLabel = ds.subKind === "Flood" ? uiText("Flood:")
        : ds.subKind === "Wildfire" ? uiText("Wildfire:")
          : ds.subKind === "Quake" ? uiText("Earthquake:") : uiText("Natural disaster:");
      drivers.push(driver(dsLabel, uiText("roads and works in the region are disrupted."), "#ffbf69"));
    }
  }
  const nearArmies = (sim.armies || []).filter((a) => a.homeGi === gi || Math.hypot(a.x - x, a.y - y) <= nearPx);
  if (nearArmies.length > 0) {
    const fighting = nearArmies.filter((a) => a.state === "fighting").length;
    const totalTroops = nearArmies.reduce((s, a) => s + (a.strength || 0), 0);
    drivers.push(driver(uiText("Armies nearby:"), fighting
      ? uiText("forces: {count}, troops: {troops}, in combat: {fighting}.", { count: nearArmies.length, troops: fmt(totalTroops), fighting })
      : uiText("forces: {count}, troops: {troops}.", { count: nearArmies.length, troops: fmt(totalTroops) })));
  }
  const activeMigs = (sim.migrations || []).filter((m) => m.originGi === gi || Math.hypot(m.x - x, m.y - y) <= nearPx || Math.hypot(m.targetX - x, m.targetY - y) <= 25);
  if (activeMigs.length > 0) {
    const sumM = activeMigs.reduce((s, m) => s + (m.migrants || 0), 0);
    drivers.push(driver(uiText("Migration:"), uiText("pioneer caravans: {count}, carrying {migrants} people, leaving or settling in this region.", { count: activeMigs.length, migrants: fmt(sumM) }), "#56cfe1"));
  } else if (town && town.archetype !== "planned_capital") {
    const crowdR = Math.max(22, 115 / Math.max(0.5, sim.cellKm));
    let nearbyTowns = 0;
    for (const ot of sim.settlements) {
      if (ot.gi !== town.gi && Math.hypot(ot.x - town.x, ot.y - town.y) <= crowdR) nearbyTowns++;
    }
    if (nearbyTowns >= 3 && ((town.satisfaction ?? 1) < 0.78 || (town.unrest || 0) >= 0.35)) {
      drivers.push(driver(uiText("Crowded:"), uiText("{count} towns nearby and unrest in the region. People may leave for emptier frontiers.", { count: nearbyTowns }), "#56cfe1"));
    }
  }
  for (const p of localPois) {
    if (p.status === "building") {
      const strained = p.vanity && (emp?.stats?.ratios?.bottleneck ?? 1) < 0.88;
      const progress = Math.round((p.progress || 0) * 100);
      drivers.push(driver(uiText("Great work being built:"), strained
        ? uiText("{name} ({percent}%). It strains local labour and raises unrest.", { name: p.name, percent: progress })
        : uiText("{name} ({percent}%).", { name: p.name, percent: progress })));
    } else {
      drivers.push(driver(uiText("Great work finished:"), uiText("{name} (+8% local satisfaction).", { name: p.name })));
    }
  }

  // Stats grid
  const satVal = town ? Math.round((town.satisfaction ?? 1) * 100) : 0;
  const unrVal = town ? Math.round((town.unrest || 0) * 100) : 0;
  const satCol = satVal >= 85 ? "#80ed99" : satVal >= 65 ? "#f4d35e" : "#ef476f";
  const unrCol = unrVal >= 65 ? "#ef476f" : unrVal >= 25 ? "#f4a261" : "#80ed99";
  const pacLeft = town && (town.pacifiedUntil || 0) > sim.year ? town.pacifiedUntil - sim.year : 0;
  const supCnt = town?.suppressedCount || 0;
  const standTxt = pacLeft > 0
    ? uiText("Charter ({years} y)", { years: pacLeft })
    : supCnt > 0 ? uiText("Suppressed {count}×", { count: supCnt }) : uiText("Normal");
  const standCol = pacLeft > 0 ? "#80ed99" : supCnt > 0 ? "#ff8fa3" : "var(--es-ink-2)";

  // Build Suppression vs Integration Decision Forecasts
  const orgCardsHtml = localOrgs.map((o) => {
    const oMeta = ORG_TYPES[o.type] || { name: "Movement", desc: o.desc || "" };
    const mTowns = Array.isArray(o.memberTowns) && o.memberTowns.length
      ? o.memberTowns
      : (o.memberTownGis || []).map((mGi) => {
          const st = sim.settlements.find((t) => t.gi === mGi);
          const fb = giToFallbackPixel(sim, mGi);
          return { gi: mGi, name: st?.name || uiText("Town {number}", { number: mGi }), x: st?.x ?? fb.x, y: st?.y ?? fb.y };
        });

    const govName = gov?.name ? uiText(gov.name) : "—";
    let intEffect = escapeHtml(uiText("Clears unrest to 0% and grants a 25-year charter in the member towns ({count}).", { count: mTowns.length }));
    if (o.type === "reformist_assembly" && emp?.governance === "autocracy") {
      intEffect += ` ${escapeHtml(uiText("The government reforms from autocracy to a federal commonwealth (−35% overextension cost, +12% trade)."))}`;
    } else if (o.type === "free_guild" && emp?.governance === "chiefdom") {
      intEffect += ` ${escapeHtml(uiText("The chiefdom becomes a merchant republic (+25% trade, elected doges)."))}`;
    } else if (o.type === "free_guild") {
      intEffect += ` ${escapeHtml(uiText("Keeps the government ({government}) and absorbs the guild. The guild's own +14% quality of life ends once it is calm.", { government: govName }))}`;
    } else if (o.type === "peasant_commune") {
      intEffect += ` ${escapeHtml(uiText("Keeps the government ({government}) and absorbs the commune. This removes its −22% resistance to the draft and its −40% famine buffer.", { government: govName }))}`;
    } else {
      intEffect += ` ${escapeHtml(uiText("Keeps the government ({government}) and disarms the movement peacefully.", { government: govName }))}`;
    }

    const memberLive = mTowns.map((mt) => {
      const st = sim.settlements.find((t) => t.gi === mt.gi);
      const curU = st ? (st.unrest || 0) : 0.35;
      const dKm = emp ? Math.round(Math.hypot(mt.x - emp.capital.x, mt.y - emp.capital.y) * sim.cellKm) : 120;
      return { name: mt.name, curPct: Math.round(curU * 100), nextPct: Math.min(100, Math.round((curU + 0.45) * 100)), dKm };
    });
    const flashpoints = memberLive.filter((m) => m.nextPct >= 100 && m.dKm >= 95);
    const topJump = memberLive.slice().sort((a, b) => b.nextPct - a.nextPct)[0];
    let supEffect = escapeHtml(uiText("Adds 45% unrest and one more grudge in the member towns ({count}). Grudges breed militant brotherhoods later.", { count: mTowns.length }));
    if (o.type === "militant_brotherhood" && sim.pressureConfig?.civilWar && sim.pressureConfig?.intensity !== "off") {
      supEffect += ` <strong style="color:#ff758f;">${escapeHtml(uiText("Starts a civil war at once in {town} (+25% rebel strength).", { town: mTowns[0]?.name || cityName }))}</strong>`;
    } else if (flashpoints.length > 0) {
      supEffect += ` <strong style="color:#ff758f;">${escapeHtml(uiText("High risk of civil war: {towns} would reach 100% unrest.", { towns: flashpoints.map((f) => f.name).join(", ") }))}</strong>`;
    } else if (topJump) {
      supEffect += ` ${escapeHtml(uiText("Unrest in {town} rises from {from}% to {to}%.", { town: topJump.name, from: topJump.curPct, to: topJump.nextPct }))}`;
    }

    return `
      <div class="decision-box">
        <div style="display:flex; justify-content:space-between; align-items:baseline; gap:6px;">
          <strong style="color:#f4d35e;">${escapeHtml(o.name)}</strong>
          <span class="muted" style="font-size:10px;">${escapeHtml(uiText("Since year {year}", { year: formatWorldYear(o.formedYear) }))}</span>
        </div>
        <div class="muted" style="font-size:10.8px; margin-top:2px;">${escapeHtml(oMeta.desc ? uiText(oMeta.desc) : (o.desc || ""))}</div>
        <div style="display:flex; flex-wrap:wrap; gap:3px; margin-top:5px;">
          ${mTowns.map((mt) => `<button type="button" class="city-chip${mt.gi === gi ? " active" : ""}" data-area-hop-gi="${mt.gi}" data-area-hop-org="${escapeHtml(o.id)}">⌖ ${escapeHtml(mt.name)}</button>`).join("")}
        </div>
        ${renderDecisionCountdownHtml(o.autoDecision, o.yearsLeft, o.durationYears, "org")}
        <div class="forecast-row forecast-int">
          <strong style="color:#80ed99;">${escapeHtml(uiText("Integrate:"))}</strong> ${intEffect}
        </div>
        <div class="forecast-row forecast-sup">
          <strong style="color:#ff8fa3;">${escapeHtml(uiText("Suppress:"))}</strong> ${supEffect}
        </div>
        <div class="tool-grid" style="margin-top:6px;">
          <button class="btn" data-area-org="${escapeHtml(o.id)}" data-area-act="integrate" style="border-color:#80ed99; color:#80ed99; font-weight:600;">${escapeHtml(uiText("Integrate"))}</button>
          <button class="btn" data-area-org="${escapeHtml(o.id)}" data-area-act="suppress" style="border-color:#ef476f; color:#ff8fa3; font-weight:600;">${escapeHtml(uiText("Suppress"))}</button>
        </div>
      </div>
    `;
  }).join("");

  const reliefHtml = (town && localOrgs.length === 0 && (town.unrest || 0) >= 0.15)
    ? `
      <div class="decision-box">
        <div style="font-size:11px; color:var(--es-ink-2);">${escapeHtml(uiText("Unrest here is at {percent}%, with no organised movement yet. Early relief lowers unrest by 55% and keeps the town calm for 20 years.", { percent: unrVal }))}</div>
        <button class="btn full" id="btn-area-relief" style="margin-top:6px; border-color:#80ed99; color:#80ed99;">${escapeHtml(uiText("Grant relief and a charter"))}</button>
      </div>
    `
    : "";

  const secedeHtml = (town && town.selfSufficient && town.secession && sim.empires.length < MAX_EMPIRES)
    ? (() => {
        const activeSec = (sim.topSecessionCandidate && sim.topSecessionCandidate.gi === town.gi)
          ? sim.topSecessionCandidate.secession
          : town.secession;
        const rRel = activeSec?.autoDecision?.regionalRelation || activeSec?.regionalRelation || null;
        const relCol = !rRel ? "var(--es-ink-2)" : rRel.score >= 35 ? "#4cc9f0" : rRel.score >= 15 ? "#80ed99" : rRel.score >= -15 ? "#f4d35e" : "#ff8fa3";
        return `
          <div class="decision-box" style="border-color:#ef476f;">
            <div style="font-size:11px; color:#ffb3c1;">${driver(uiText("Could stand alone:"), uiText("it controls {count} self-sufficient resource sites downstream, {km} km from the capital.", { count: town.secession.count, km: fmt(town.secession.distanceKm || 0) }))}</div>
            ${rRel ? `<div style="font-size:11px; margin-top:3px;">${escapeHtml(uiText("Relation with the capital:"))} <strong style="color:${relCol}">${escapeHtml(uiText(rRel.stance || "Strained"))} (${rRel.score >= 0 ? "+" : ""}${rRel.score})</strong></div>` : ""}
            ${renderDecisionCountdownHtml(activeSec?.autoDecision, activeSec?.yearsLeft, activeSec?.durationYears, "secession")}
            <div style="display:grid; grid-template-columns:1fr 1fr; gap:5px; margin-top:6px;">
              <button class="btn" id="btn-area-sec-prov" style="grid-column:1 / -1; border-color:#4cc9f0; color:#90e0ef; font-weight:600;">${escapeHtml(uiText("Make it a provincial capital"))}</button>
              <button class="btn primary" id="btn-area-sec-grant">${escapeHtml(uiText("Autonomous state"))}</button>
              <button class="btn" id="btn-area-sec-sup" style="color:#ff8fa3; border-color:#ef476f;">${escapeHtml(uiText("Suppress the bid"))}</button>
            </div>
          </div>
        `;
      })()
    : "";

  const defectHtml = (town && town.archetype !== "planned_capital" && town.defectionTarget && (town.unrest >= 0.35 || (town.satisfaction ?? 1) < 0.75))
    ? (() => {
        const dt = town.defectionTarget;
        return `
          <div class="decision-box" style="border-color:#ff9f1c;">
            <div style="font-size:11px; color:#ffd166;">
              ${driver(uiText("A rival tempts it:"), uiText("an unhappy frontier settlement within reach of {empire} ({km} km).", { empire: dt.empName || dt.name || uiText("a rival empire"), km: fmt(dt.distKm || 0) }))}
            </div>
            <button class="btn full" id="btn-area-defect" style="margin-top:6px; border-color:#ff9f1c; color:#ffd166;">${escapeHtml(uiText("Join {empire}", { empire: dt.empName || dt.name || uiText("a rival empire") }))}</button>
          </div>
        `;
      })()
    : "";

  const unionHtml = (town && town.archetype === "planned_capital" && emp && sim.empires.length >= 2)
    ? (() => {
        const relMap = new Map((emp.relations || []).map((r) => [r.id, r]));
        const candidates = sim.empires
          .filter((o) => o.id !== emp.id)
          .map((o) => ({ emp: o, rel: relMap.get(o.id) || null }))
          .sort((a, b) => (b.rel?.score ?? -999) - (a.rel?.score ?? -999));
        const optsHtml = candidates.map(({ emp: o, rel }) => {
          const st = rel ? (rel.contacted ? `${uiText(rel.stance || "Neutral")} (${rel.score >= 0 ? "+" : ""}${rel.score})` : uiText("Unaware")) : uiText("Neutral");
          return `<option value="${o.id}">${escapeHtml(o.name)} · ${escapeHtml(st)}</option>`;
        }).join("");
        return `
          <div class="decision-box" style="border-color:#4cc9f0;">
            <div style="font-size:11px; color:#90e0ef;">
              ${driver(uiText("Unite empires ({count} of {max} places used):", { count: sim.empires.length, max: MAX_EMPIRES }), uiText("join a neighbour's capital to {empire} as a provincial capital. The empire becomes a federation and a place is freed.", { empire: emp.name }))}
            </div>
            <div style="display:flex; gap:5px; margin-top:6px;">
              <select id="sel-area-unify" aria-label="${escapeHtml(uiText("Empire to unite with"))}" style="flex:1; min-width:0; background:var(--es-ground); color:var(--es-ink); border:1px solid var(--es-line-strong); border-radius:4px; padding:4px 6px; font-size:11px;">
                ${optsHtml}
              </select>
              <button class="btn" id="btn-area-unify" style="border-color:#4cc9f0; color:#90e0ef; white-space:nowrap;">${escapeHtml(uiText("Unite"))}</button>
            </div>
          </div>
        `;
      })()
    : "";

  // Recent Chronicle events tied to this city, local movements/POIs, or immediate ~55 px area
  const refIds = new Set([entityId, ...localOrgs.map((o) => o.id), ...localPois.map((p) => p.id)]);
  const areaEvents = (sim.chronicle || []).filter((ev) => {
    if (ev.refs && Object.values(ev.refs).some((rid) => refIds.has(rid))) return true;
    return Math.hypot((ev.x || 0) - x, (ev.y || 0) - y) <= 55;
  }).slice(0, 6);

  const histHtml = areaEvents.length
    ? areaEvents.map((ev, i) => `
        <div data-area-ev="${i}" style="cursor:pointer; padding:3px 0; border-bottom:1px solid var(--es-line); font-size:11px; color:${CHRONICLE_COLORS[ev.kind] || "var(--es-ink-2)"};">
          <strong>${escapeHtml(uiText("Year {year}", { year: formatWorldYear(ev.year) }))}</strong> · ${escapeHtml(ev.title)}
        </div>
      `).join("")
    : `<div class="muted" style="font-size:11px;">${escapeHtml(uiText("Nothing of note has happened in this district yet."))}</div>`;

  card.style.borderColor = emp?.color || "var(--es-accent)";
  card.classList.add("open");
  card.innerHTML = `
    <div style="display:flex; align-items:center; gap:6px;">
      <span class="badge" style="background:${badgeColor}">${escapeHtml(badgeCode)}</span>
      <strong style="font-size:13.5px; color:var(--es-ink);">${escapeHtml(cityName)}</strong>
      <button class="btn" id="btn-area-rename" style="padding:1px 6px; font-size:10px; margin-left:auto;">${escapeHtml(uiText("Rename"))}</button>
      <button class="btn" id="btn-area-close" title="${escapeHtml(uiText("Close the regional card (Esc)"))}" aria-label="${escapeHtml(uiText("Close the regional card (Esc)"))}" style="padding:1px 7px; font-size:12px;">×</button>
    </div>
    <div class="muted" style="font-size:10.8px; margin-top:2px;">
      ${emp ? `<strong style="color:${emp.color}">${escapeHtml(emp.name)}</strong> · ` : ""}${escapeHtml(archName)}
      ${town ? ` · ${escapeHtml(uiText("population {pop} (peak {peak})", { pop: fmt(town.population), peak: fmt(Math.round(town.peakPop || town.population)) }))}` : ""}
      ${emp && town?.gi !== emp.capital.gi ? ` · ${escapeHtml(uiText("{km} km from {capital}", { km: fmt(distCapKm), capital: capName }))}` : ""}
    </div>

    ${town ? `
      <div class="area-stat-grid">
        <div class="area-stat"><span class="muted">${escapeHtml(uiText("Needs met"))}</span><strong style="color:${satCol}">${satVal}%</strong></div>
        <div class="area-stat"><span class="muted">${escapeHtml(uiText("Unrest"))}</span><strong style="color:${unrCol}">${unrVal}%</strong></div>
        <div class="area-stat"><span class="muted">${escapeHtml(uiText("Workforce"))}</span><strong>${Math.round((town.laborMult ?? 1) * 100)}%</strong></div>
        <div class="area-stat"><span class="muted">${escapeHtml(uiText("Standing"))}</span><strong style="color:${standCol}">${escapeHtml(standTxt)}</strong></div>
      </div>
    ` : ""}

    <div class="area-sec">
      <div class="area-sec-title">${escapeHtml(uiText("What is happening here"))}</div>
      <ul class="area-bullets">
        ${drivers.map((d) => `<li>${d}</li>`).join("")}
      </ul>
    </div>

    ${(orgCardsHtml || reliefHtml || secedeHtml || defectHtml || unionHtml) ? `
      <div class="area-sec">
        <div class="area-sec-title">${escapeHtml(uiText("Integrate or suppress: what would happen"))}</div>
        ${orgCardsHtml}
        ${reliefHtml}
        ${secedeHtml}
        ${defectHtml}
        ${unionHtml}
      </div>
    ` : ""}

    <div class="area-sec">
      <div class="area-sec-title">${escapeHtml(uiText("Recent events in the region"))}</div>
      <div>${histHtml}</div>
    </div>
  `;

  $("btn-area-close")?.addEventListener("click", () => {
    closeAreaInfoCard();
    updateTelemetry();
  });
  $("btn-area-rename")?.addEventListener("click", (ev) => {
    openInlineRename(ev.currentTarget, entityId, cityName);
  });
  for (const chip of card.querySelectorAll("[data-area-hop-gi]")) {
    chip.onclick = () => {
      const nextGi = Number(chip.dataset.areaHopGi);
      if (Number.isFinite(nextGi)) {
        focusCityArea({ gi: nextGi, empId: emp?.id ?? ac.empId, orgId: chip.dataset.areaHopOrg || ac.orgId });
      }
    };
  }
  for (const btn of card.querySelectorAll("[data-area-org]")) {
    btn.onclick = () => {
      postWorker({ type: "resolveOrganization", orgId: btn.dataset.areaOrg, action: btn.dataset.areaAct });
    };
  }
  $("btn-area-relief")?.addEventListener("click", () => {
    if (town) postWorker({ type: "negotiateTownRelief", empId: town.empireId, gi: town.gi });
  });
  $("btn-area-sec-prov")?.addEventListener("click", () => {
    if (town) postWorker({ type: "charterProvincialCapital", town });
  });
  $("btn-area-sec-grant")?.addEventListener("click", () => {
    if (!town) return;
    state.selectedTown = null;
    closeAreaInfoCard();
    renderInspector(null);
    postWorker({ type: "secedeTown", townId: town.id });
  });
  $("btn-area-sec-sup")?.addEventListener("click", () => {
    if (town) postWorker({ type: "dismissSecession", town });
  });
  $("btn-area-defect")?.addEventListener("click", () => {
    if (town && town.defectionTarget) {
      postWorker({ type: "defectTown", town, targetEmpId: town.defectionTarget.empId });
    }
  });
  $("btn-area-unify")?.addEventListener("click", () => {
    const sel = $("sel-area-unify");
    const juniorId = sel ? Number(sel.value) : NaN;
    if (emp && Number.isFinite(juniorId) && juniorId !== emp.id) {
      closeAreaInfoCard();
      postWorker({ type: "mergeEmpires", seniorId: emp.id, juniorId });
    }
  });
  for (const row of card.querySelectorAll("[data-area-ev]")) {
    row.onclick = () => {
      const ev = areaEvents[Number(row.dataset.areaEv)];
      if (ev) focusCameraOn(ev.x, ev.y, Math.max(state.view.zoom, 3.2), true);
    };
  }
}

function renderPopHistorySvg(history, peakPop, empId = null) {
  const pts = Array.isArray(history) && history.length ? history : null;
  if (!pts) return "";
  const W = 240;
  const H = 68;
  const padX = 6;
  const padT = 8;
  const padB = 14;
  const plotW = W - padX * 2;
  const plotH = H - padT - padB;
  const maxPop = Math.max(peakPop || 1, ...pts.map((p) => p.pop), 1);
  const minYear = pts[0].year;
  const maxYear = Math.max(minYear + 1, pts[pts.length - 1].year);

  const coords = pts.map((p, idx) => {
    const tx = pts.length === 1 ? 0.5 : (p.year - minYear) / (maxYear - minYear);
    const x = padX + tx * plotW;
    const y = padT + (1.0 - p.pop / maxPop) * plotH;
    return [x, y, p, idx];
  });

  const lineD = coords.length === 1
    ? `M${padX},${coords[0][1].toFixed(1)} L${W - padX},${coords[0][1].toFixed(1)}`
    : coords.map(([x, y], i) => `${i === 0 ? "M" : "L"}${x.toFixed(1)},${y.toFixed(1)}`).join(" ");
  const firstX = coords.length === 1 ? padX : coords[0][0];
  const lastX = coords.length === 1 ? W - padX : coords[coords.length - 1][0];
  const baseY = H - padB;
  const areaD = `${lineD} L${lastX.toFixed(1)},${baseY} L${firstX.toFixed(1)},${baseY} Z`;
  const lastPop = pts[pts.length - 1].pop;

  return `
    <div class="insp-note" style="margin:6px 0;">
      <div style="display:flex; justify-content:space-between; font-size:11px; margin-bottom:3px;">
        <strong>${escapeHtml(uiText("Population over time"))}</strong>
        <span class="muted">${escapeHtml(uiText("Peak {pop}", { pop: fmt(Math.round(maxPop)) }))}</span>
      </div>
      <svg class="pop-hist-svg" data-min-yr="${minYear}" data-max-yr="${maxYear}" data-emp-id="${empId != null ? empId : ""}" viewBox="0 0 ${W} ${H}" style="width:100%; height:68px; display:block; cursor:crosshair; background:var(--es-ground); border:1px solid var(--es-line); border-radius:4px;" role="img" aria-label="${escapeHtml(uiText("Click a year to see the chronicle events around it."))}">
        <title>${escapeHtml(uiText("Click a year to see the chronicle events around it."))}</title>
        <path d="${areaD}" fill="rgba(76, 201, 240, 0.16)" />
        <path d="${lineD}" fill="none" stroke="#4cc9f0" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round" />
        <circle cx="${coords[coords.length - 1][0].toFixed(1)}" cy="${coords[coords.length - 1][1].toFixed(1)}" r="2.6" fill="#ffd166" />
        <line class="pop-scrub-line" x1="${padX}" y1="${padT}" x2="${padX}" y2="${baseY}" stroke="#f0b44c" stroke-width="1.1" stroke-dasharray="2,2" style="display:none; pointer-events:none;" />
        <text class="pop-scrub-lbl" x="${padX + 4}" y="${padT + 9}" fill="#f6d365" font-size="8.5" font-family="monospace" style="display:none; pointer-events:none;"></text>
        <text x="${padX}" y="${H - 3}" fill="var(--es-ink-3)" font-size="9" font-family="monospace">${escapeHtml(uiText("Year {year}", { year: minYear }))}</text>
        <text x="${W - padX}" y="${H - 3}" fill="var(--es-ink-3)" font-size="9" font-family="monospace" text-anchor="end">${escapeHtml(uiText("Year {year} ({pop})", { year: pts[pts.length - 1].year, pop: fmt(lastPop) }))}</text>
      </svg>
    </div>
  `;
}

function bindPopHistoryInteraction(container) {
  if (!container) return;
  const svg = container.querySelector(".pop-hist-svg");
  if (!svg) return;
  const minYr = Number(svg.dataset.minYr) || 0;
  const maxYr = Math.max(minYr + 1, Number(svg.dataset.maxYr) || (minYr + 1));
  const empId = svg.dataset.empId !== "" ? svg.dataset.empId : null;
  const W = 240;
  const padX = 6;
  const plotW = W - padX * 2;
  const scrubLine = svg.querySelector(".pop-scrub-line");
  const scrubLbl = svg.querySelector(".pop-scrub-lbl");
  const toYear = (clientX) => {
    const rect = svg.getBoundingClientRect();
    const sx = ((clientX - rect.left) / Math.max(1, rect.width)) * W;
    const cx = Math.max(padX, Math.min(W - padX, sx));
    const t = (cx - padX) / Math.max(1, plotW);
    return { cx, yr: Math.round(minYr + t * (maxYr - minYr)) };
  };
  svg.addEventListener("pointermove", (ev) => {
    const { cx, yr } = toYear(ev.clientX);
    if (scrubLine) {
      scrubLine.setAttribute("x1", cx.toFixed(1));
      scrubLine.setAttribute("x2", cx.toFixed(1));
      scrubLine.style.display = "block";
    }
    if (scrubLbl) {
      const right = cx > W - 56;
      scrubLbl.setAttribute("x", (right ? cx - 4 : cx + 4).toFixed(1));
      scrubLbl.setAttribute("text-anchor", right ? "end" : "start");
      scrubLbl.textContent = uiText("Year {year}", { year: yr });
      scrubLbl.style.display = "block";
    }
  });
  svg.addEventListener("pointerleave", () => {
    if (scrubLine) scrubLine.style.display = "none";
    if (scrubLbl) scrubLbl.style.display = "none";
  });
  svg.addEventListener("click", (ev) => {
    const { yr } = toYear(ev.clientX);
    jumpChronicleToYear(yr, { empId, windowYrs: 6 });
  });
}

function syncInspectorCollapseUI(hasTarget, expandOnSelect = false) {
  state.inspectorHasTarget = Boolean(hasTarget);
  if (expandOnSelect && hasTarget) state.inspectorCollapsed = false;
  if (!hasTarget) state.inspectorCollapsed = false;
  const box = $("town-inspector");
  const btn = $("btn-inspector-toggle");
  if (btn) {
    btn.style.display = hasTarget ? "inline-block" : "none";
    btn.textContent = state.inspectorCollapsed ? uiText("Expand") : uiText("Collapse");
  }
  if (box) {
    box.style.display = (hasTarget && state.inspectorCollapsed) ? "none" : "block";
  }
}

function renderRuinInspector(ruin) {
  const box = $("town-inspector");
  if (!ruin || !box) return;
  syncInspectorCollapseUI(true, true);
  const kindName = ARCHETYPE_META[ruin.archetype]?.name ? uiText(ARCHETYPE_META[ruin.archetype].name) : uiText("Town");
  const titleName = ruin.name
    ? uiText("{name} (abandoned: {kind})", { name: ruin.name, kind: kindName })
    : uiText("Abandoned: {kind}", { kind: kindName });
  box.innerHTML = `
    <div class="insp-title">
      <span class="badge" style="background:#5c6570">${escapeHtml(uiText("Ruin"))}</span>
      <strong>${escapeHtml(titleName)}</strong>
    </div>
    <p class="insp-reason">${escapeHtml(uiText("Ruins: the standing walls, cleared wells and old roads make resettling 38% easier, and settlers who reclaim it start with 35% more people."))}</p>
    <div class="insp-kv"><span>${escapeHtml(uiText("Peak population"))}</span><strong>${fmt(Math.round(ruin.peakPop || 0))}</strong></div>
    <div class="insp-kv"><span>${escapeHtml(uiText("Lifespan|settlement"))}</span><strong>${escapeHtml(uiText("Year {from} → year {to}", { from: formatWorldYear(ruin.foundedYear || 0), to: formatWorldYear(ruin.diedYear || 0) }))}</strong></div>
    <div class="insp-kv"><span>${escapeHtml(uiText("Coordinates"))}</span><strong>${ruin.lat}°, ${ruin.lon}°</strong></div>
    ${renderPopHistorySvg(ruin.popHistory, ruin.peakPop, null)}
  `;
  bindPopHistoryInteraction(box);
}

function syncPressures() {
  if (!state.sim) return;
  syncWorkerPressureConfig();
}

function renderPoiInspector(poi) {
  const box = $("town-inspector");
  if (!poi || !box) return;
  syncInspectorCollapseUI(true, true);
  const meta = POI_TYPES[poi.type] || { name: "Monument", ethos: "Civic", color: "#f6d365" };
  const owner = state.sim?.empires?.[poi.empId];
  const statusStr = poi.status === "completed"
    ? uiText("Finished in year {year}", { year: formatWorldYear(poi.completedYear) })
    : uiText("Being built ({percent}%)", { percent: Math.round((poi.progress || 0) * 100) });
  box.innerHTML = `
    <div class="insp-title">
      <span class="badge" style="background:${meta.color}; color:#0b0e14;">★</span>
      <strong>${escapeHtml(poi.name)}</strong>
      <button class="btn" id="btn-poi-rename" style="padding:1px 6px; font-size:10px; margin-left:auto;">${escapeHtml(uiText("Rename"))}</button>
    </div>
    <p class="insp-reason">${escapeHtml(poi.vanity
      ? uiText("{kind} ({tradition} tradition · vanity project).", { kind: uiText(meta.name), tradition: uiText(meta.ethos) })
      : uiText("{kind} ({tradition} tradition).", { kind: uiText(meta.name), tradition: uiText(meta.ethos) }))}</p>
    <div class="insp-kv"><span>${escapeHtml(uiText("Patron"))}</span><strong>${escapeHtml(owner ? owner.name : uiText("Local"))}</strong></div>
    <div class="insp-kv"><span>${escapeHtml(uiText("Status"))}</span><strong>${escapeHtml(statusStr)}</strong></div>
    <div class="insp-kv"><span>${escapeHtml(uiText("Begun"))}</span><strong>${escapeHtml(uiText("Year {year}", { year: formatWorldYear(poi.startedYear || 0) }))}</strong></div>
  `;
  $("btn-poi-rename")?.addEventListener("click", (ev) => {
    openInlineRename(ev.currentTarget, poi.id, poi.name);
  });
}

function renderInspector(town) {
  const box = $("town-inspector");
  if (!town) {
    syncInspectorCollapseUI(false, false);
    box.innerHTML = `<div class="muted">${escapeHtml(uiText("Choose the Inspect tool and click a settlement, a resource site, a great work or any ground to see its details."))}</div>`;
    return;
  }
  syncInspectorCollapseUI(true, !state.inspectorHasTarget);
  const modeNames = [uiText("Road"), uiText("River"), uiText("Sea"), uiText("Rail")];
  const bearingsHtml = town.bearings.length
    ? town.bearings.map((b) => `<span class="pill">${escapeHtml(modeNames[b.mode] || "")} ${b.deg}°</span>`).join(" ")
    : `<span class="muted">${escapeHtml(uiText("Local road only"))}</span>`;

  // A simulated town is no place of the world: the builder takes its name and people.
  const cbUrl = "/city-builder.html?" + new URLSearchParams({ world_id: state.worldId, name: town.name || uiText(town.meta.name),
    population: String(Math.max(1, Math.round(town.population))) });
  const sup = town.supply || { mix: {}, diversity: 0, totalQty: 0, capabilities: [], capMult: 1 };
  const capsHtml = sup.capabilities.length
    ? sup.capabilities.map((c) => `<span class="pill" style="border-color:#f0b44c; color:#f6d365;">${escapeHtml(c)}</span>`).join(" ")
    : `<span class="muted">${escapeHtml(uiText("Basic settlement. It needs a wider mix of resources."))}</span>`;
  const m = sup.mix || {};
  const resBadges = [
    [uiText("Grain: {value}", { value: fixed(m.grain || 0, 2) }), m.grain, "#b5e48c"],
    [uiText("Fish: {value}", { value: fixed(m.fish || 0, 2) }), m.fish, "#4cc9f0"],
    [uiText("Timber: {value}", { value: fixed(m.timber || 0, 2) }), m.timber, "#40916c"],
    [uiText("Salt: {value}", { value: fixed(m.salt || 0, 2) }), m.salt, "#e9ecef"],
    [uiText("Metal: {value}", { value: fixed(m.metal || 0, 2) }), m.metal, "#e07a5f"],
    [uiText("Coal: {value}", { value: fixed(m.coal || 0, 2) }), m.coal, "#adb5bd"],
    [uiText("Oil: {value}", { value: fixed(m.oil || 0, 2) }), m.oil, "#c77dff"],
    [uiText("Gold: {value}", { value: fixed(m.gold || 0, 2) }), m.gold, "#ffd166"],
  ].map(([text, val, col]) =>
    `<span style="opacity:${val >= 0.04 ? 1 : 0.35};"><i class="dot" style="background:${col}"></i>${escapeHtml(text)}</span>`
  ).join("");

  const entityId = town.entityId || `set-${town.gi}`;
  const displayName = town.name || uiText(town.meta.name);
  const localOrgs = (state.sim?.organizations || []).filter((o) => Array.isArray(o.memberTownGis) && o.memberTownGis.includes(town.gi));
  const localPois = (state.sim?.pois || []).filter((p) => p.gi === town.gi);

  box.innerHTML = `
    <div class="insp-title">
      <span class="badge" style="background:${town.meta.color}">${escapeHtml(town.meta.code)}</span>
      <strong>${escapeHtml(displayName)}</strong>
      <button class="btn" id="btn-town-rename" style="padding:1px 6px; font-size:10px; margin-left:auto;">${escapeHtml(uiText("Rename"))}</button>
    </div>
    <p class="insp-reason">${escapeHtml(uiText(town.meta.name))} · ${escapeHtml(town.reason || "")}</p>
    <div class="insp-kv"><span>${escapeHtml(uiText("Population"))}</span><strong>${fmt(town.population)}</strong></div>
    ${town.mobilizedPop > 0 ? `
      <div class="insp-kv"><span>${escapeHtml(uiText("At war"))}</span><strong style="color:#ff8fa3">${escapeHtml(uiText("{soldiers} ({percent}% away)", { soldiers: fmt(town.mobilizedPop), percent: Math.round((1 - (town.laborMult ?? 1)) * 100) }))}</strong></div>
      <div class="insp-kv"><span>${escapeHtml(uiText("Workforce output"))}</span><strong style="color:#f4a261">${Math.round((town.laborMult ?? 1) * 100)}%</strong></div>
    ` : ""}
    <div class="insp-kv"><span>${escapeHtml(uiText("Coordinates"))}</span><strong>${town.lat}°, ${town.lon}°</strong></div>
    <div class="insp-kv"><span>${escapeHtml(uiText("Technology"))}</span><strong>${escapeHtml(uiText(town.techTier.name))}</strong></div>
    ${town.isProvincialCapital ? `<div class="insp-kv"><span>${escapeHtml(uiText("Role"))}</span><strong style="color:#4cc9f0">${escapeHtml(uiText("Provincial capital (+12% satisfaction, extends reach)"))}</strong></div>` : ""}
    ${town.lifecycle ? `<div class="insp-kv"><span>${escapeHtml(uiText("Status"))}</span><strong>${escapeHtml(pressureLabel(town.lifecycle))}</strong></div>` : ""}
    ${town.activePressures && town.activePressures.length ? `<div class="insp-kv"><span>${escapeHtml(uiText("Crises"))}</span><strong style="color:#ef476f">${escapeHtml(town.activePressures.map(pressureLabel).join(", "))}</strong></div>` : ""}
    <div class="insp-kv"><span>${escapeHtml(uiText("Wilderness danger"))}</span><strong>${Math.round((town.wilderness || 0) * 100)}%</strong></div>
    <div class="insp-kv"><span>${escapeHtml(uiText("Local needs met"))}</span><strong style="color:${(town.satisfaction ?? 1) >= 0.85 ? "#80ed99" : (town.satisfaction ?? 1) >= 0.65 ? "#f4d35e" : "#ef476f"}">${Math.round((town.satisfaction ?? 1) * 100)}%</strong></div>
    ${(town.unrest || 0) >= 0.05 ? `<div class="insp-kv"><span>${escapeHtml(uiText("Unrest"))}</span><strong style="color:${town.unrest >= 0.65 ? "#ef476f" : "#f4a261"}">${Math.round(town.unrest * 100)}%</strong></div>` : ""}
    ${(town.unrest || 0) >= 0.15 ? `<button class="btn full" id="btn-insp-relief" style="margin:4px 0; border-color:#80ed99; color:#80ed99;">${escapeHtml(uiText("Grant relief and a charter"))}</button>` : ""}
    ${localOrgs.length ? `
      <div class="insp-note">${escapeHtml(uiText("Local movements: {list}", { list: localOrgs.map((o) => o.name).join(", ") }))}</div>
    ` : ""}
    ${localPois.length ? `
      <div class="insp-note">${escapeHtml(uiText("Great works: {list}", { list: localPois.map((p) => (p.status === "completed"
        ? uiText("{name} (year {year})", { name: p.name, year: formatWorldYear(p.completedYear) })
        : uiText("{name} ({percent}%)", { name: p.name, percent: Math.round((p.progress || 0) * 100) }))).join(", ") }))}</div>
    ` : ""}
    ${renderPopHistorySvg(town.popHistory, town.peakPop || town.population, town.empireId)}
    <div class="insp-kv"><span>${escapeHtml(uiText("Living standard / demand"))}</span><strong>${escapeHtml(uiText("{value}× (from the capital's quality of life)", { value: fixed(town.qolDemandMult || 1, 2) }))}</strong></div>
    <div class="insp-kv"><span>${escapeHtml(uiText("Resource variety"))}</span><strong>${sup.diversity} / 8 (${fixed(sup.capMult, 2)}×)</strong></div>
    <div class="insp-note">
      <div style="margin-bottom:4px;"><strong>${escapeHtml(uiText("Supply from the local network (amount {amount}):", { amount: fixed(sup.totalQty, 2) }))}</strong></div>
      <div class="emp-grid">${resBadges}</div>
    </div>
    <div class="insp-bearings"><strong>${escapeHtml(uiText("Unlocked trades:"))}</strong><div style="display:flex; flex-wrap:wrap; gap:4px;">${capsHtml}</div></div>
    <div class="insp-note">${escapeHtml(town.railNote || "")}</div>
    <div class="insp-bearings"><strong>${escapeHtml(uiText("Main routes in:"))}</strong><div>${bearingsHtml}</div></div>
    ${town.archetype === "planned_capital" && state.sim ? `
      <button class="btn danger full" id="btn-insp-del-cap">${escapeHtml(uiText("Delete the capital"))}</button>
    ` : ""}
    ${town.selfSufficient && state.sim && state.sim.empires.length < MAX_EMPIRES ? `
      <button class="btn full" id="btn-insp-provincial" style="border-color:#4cc9f0; color:#90e0ef;">${escapeHtml(uiText("Make it a provincial capital"))}</button>
      <button class="btn danger full" id="btn-insp-secede">${escapeHtml(uiText("Grant autonomy (resource sites: {count})", { count: town.secession.count }))}</button>
    ` : ""}
    <a class="btn primary full" href="${escapeHtml(cbUrl)}" target="_blank" rel="noopener">${escapeHtml(uiText("Open in the City Builder ↗"))}</a>
  `;
  bindPopHistoryInteraction(box);
  $("btn-town-rename")?.addEventListener("click", (ev) => {
    openInlineRename(ev.currentTarget, entityId, displayName);
  });
  $("btn-insp-relief")?.addEventListener("click", () => {
    postWorker({ type: "negotiateTownRelief", empId: town.empireId, gi: town.gi });
  });
  const delCapBtn = $("btn-insp-del-cap");
  if (delCapBtn) {
    delCapBtn.onclick = () => {
      state.selectedTown = null;
      renderInspector(null);
      postWorker({ type: "removeEmpire", empId: town.empireId });
    };
  }
  const provBtn = $("btn-insp-provincial");
  if (provBtn) {
    provBtn.onclick = () => {
      postWorker({ type: "charterProvincialCapital", town });
    };
  }
  const secBtn = $("btn-insp-secede");
  if (secBtn) {
    secBtn.onclick = () => {
      state.selectedTown = null;
      state.selectedNode = null;
      renderInspector(null);
      postWorker({ type: "secedeTown", townId: town.id });
    };
  }
}

/** A resource kind's badge, colour, name and role, in the reader's language. */
function resMeta(kind) {
  switch (kind) {
    case "food": return { code: "GRN", color: "#80ed99", name: uiText("Grain|resource"), role: uiText("Renewable food that also pays for the network's upkeep") };
    case "fish": return { code: "FSH", color: "#4cc9f0", name: uiText("Fish"), role: uiText("Renewable food from the coast") };
    case "timber": return { code: "TMB", color: "#40916c", name: uiText("Timber"), role: uiText("Renewable early fuel, and wood for ships and building") };
    case "salt": return { code: "SLT", color: "#e9ecef", name: uiText("Salt"), role: uiText("Keeps food from spoiling, so settlers reach further") };
    case "metal": return { code: "MTL", color: "#e07a5f", name: uiText("Metal"), role: uiText("Tools, rails and the backbone of industry") };
    case "coal": return { code: "COL", color: "#6c757d", name: uiText("Coal"), role: uiText("Steam fuel. It unlocks industrial railways") };
    case "oil": return { code: "OIL", color: "#9d4edd", name: uiText("Oil"), role: uiText("Engine fuel. It unlocks modern highways") };
    case "precious": return { code: "GLD", color: "#ffd166", name: uiText("Gold|resource"), role: uiText("Pays for the network's upkeep and drives boomtowns") };
    default: return { code: "RES", color: "#ccc", name: String(kind || ""), role: uiText("Regional deposit") };
  }
}

/** A crisis or lifecycle word from the engine, as the reader sees it. */
function pressureLabel(word) {
  if (word === "Quake") return uiText("Earthquake");
  return uiText(String(word || ""));
}

function renderNodeInspector(node) {
  const sim = state.sim;
  const box = $("town-inspector");
  if (!node || !sim) return;
  syncInspectorCollapseUI(true, true);
  const meta = resMeta(node.kind);
  const idx = node.y * sim.W + node.x;
  const elev = sim.elevation[idx];
  const slopePct = fixed(sim.slope[idx] / 10, 1);
  const { lat, lon } = sim.pixelToLatLon(node.x, node.y);
  const ownerEmp = node.owner >= 0 ? sim.empires[node.owner] : null;
  const pctLeft = node.renewable
    ? uiText("Renewable (∞)")
    : `${Math.round((node.reserve / Math.max(1, node.max_reserve)) * 100)}% (${fmt(Math.round(node.reserve))} / ${fmt(Math.round(node.max_reserve))})`;

  box.innerHTML = `
    <div class="insp-title">
      <span class="badge" style="background:${meta.color}">${escapeHtml(meta.code)}</span>
      <strong>${escapeHtml(node.label || "")}</strong>
    </div>
    <p class="insp-reason">${escapeHtml(meta.role)}</p>
    <div class="insp-kv"><span>${escapeHtml(uiText("Resource"))}</span><strong>${escapeHtml(meta.name)}</strong></div>
    <div class="insp-kv"><span>${escapeHtml(uiText("Richness"))}</span><strong>${Math.round(node.richness * 100)}%</strong></div>
    <div class="insp-kv"><span>${escapeHtml(uiText("Reserve"))}</span><strong>${escapeHtml(pctLeft)}</strong></div>
    <div class="insp-kv"><span>${escapeHtml(uiText("Held by"))}</span><strong>${escapeHtml(ownerEmp ? ownerEmp.name : uiText("Untapped"))}</strong></div>
    <div class="insp-kv"><span>${escapeHtml(uiText("Extraction"))}</span><strong>${fixed(node.recentFlux || 0, 2)}</strong></div>
    <div class="insp-kv"><span>${escapeHtml(uiText("Elevation / slope"))}</span><strong>${fmt(elev)} m · ${slopePct}%</strong></div>
    <div class="insp-kv"><span>${escapeHtml(uiText("Coordinates"))}</span><strong>${lat.toFixed(3)}°, ${lon.toFixed(3)}°</strong></div>
  `;
}

function renderCellInspector(px, py) {
  if (!state.sim) return;
  const reqId = ++state.cellInspectReq;
  postWorker({ type: "inspectCell", px, py, reqId });
}

function renderCellInspectorData(info) {
  const box = $("town-inspector");
  if (!info || !box) return;
  syncInspectorCollapseUI(true, true);
  const waterNames = [uiText("Land"), uiText("Small river"), uiText("Navigable river"), uiText("Lake"), uiText("Sea or ocean")];
  const sup = info.supply || null;
  const m = sup ? sup.mix : null;
  const flowHtml = sup ? `
    <div class="insp-note">
      <div style="margin-bottom:4px;"><strong>${escapeHtml(uiText("Network flow here ({variety}/8 · amount {amount}):", { variety: sup.diversity, amount: fixed(sup.totalQty, 2) }))}</strong></div>
      <div class="emp-grid">
        <span>${escapeHtml(uiText("Grain: {value}", { value: fixed(m.grain, 2) }))}</span><span>${escapeHtml(uiText("Fish: {value}", { value: fixed(m.fish, 2) }))}</span>
        <span>${escapeHtml(uiText("Timber: {value}", { value: fixed(m.timber, 2) }))}</span><span>${escapeHtml(uiText("Salt: {value}", { value: fixed(m.salt, 2) }))}</span>
        <span>${escapeHtml(uiText("Metal: {value}", { value: fixed(m.metal, 2) }))}</span><span>${escapeHtml(uiText("Coal: {value}", { value: fixed(m.coal, 2) }))}</span>
        <span>${escapeHtml(uiText("Oil: {value}", { value: fixed(m.oil, 2) }))}</span><span>${escapeHtml(uiText("Gold: {value}", { value: fixed(m.gold, 2) }))}</span>
      </div>
    </div>
  ` : "";

  box.innerHTML = `
    <div class="insp-title">
      <span class="badge" style="background:var(--es-ink-3)">⌖</span>
      <strong>${escapeHtml(waterNames[info.waterCode] || uiText("Terrain"))}</strong>
    </div>
    <div class="insp-kv"><span>${escapeHtml(uiText("Elevation / slope"))}</span><strong>${fmt(info.elev)} m · ${info.slopePct}%</strong></div>
    <div class="insp-kv"><span>${escapeHtml(uiText("Coordinates"))}</span><strong>${info.lat.toFixed(3)}°, ${info.lon.toFixed(3)}°</strong></div>
    <div class="insp-kv"><span>${escapeHtml(uiText("Farmland / forest"))}</span><strong>${info.foodPct}% / ${info.timberPct}%</strong></div>
    <div class="insp-kv"><span>${escapeHtml(uiText("Wilderness danger"))}</span><strong>${info.wildPct}%</strong></div>
    <div class="insp-kv"><span>${escapeHtml(uiText("Network"))}</span><strong>${info.ctrlEmp ? `${escapeHtml(info.ctrlEmp)} · ${escapeHtml(info.activeMode || "")}` : escapeHtml(uiText("None"))}</strong></div>
    ${flowHtml}
  `;
}

// Set by the hidden-frame check at the end of this file.
let pausedWhileHidden = false;
let frameIsHidden = false;
let _fpsSince = performance.now();
let _fpsFrames = 0;
let _fpsShown = false;
window.addEventListener("keydown", (e) => {
  if (e.key === "F8" && !e.ctrlKey && !e.altKey && !e.metaKey && !e.shiftKey) {
    e.preventDefault();
    _fpsShown = !_fpsShown;
    const el = document.getElementById("sim-fps-readout");
    if (el) el.hidden = !_fpsShown;
  }
});

let drawPending = false;
function requestDraw() {
  if (drawPending || frameIsHidden) return;
  drawPending = true;
  requestAnimationFrame(loop);
}

function loop() {
  drawPending = false;
  if (frameIsHidden || document.hidden) return;
  const t0 = performance.now();
  stepCameraAnim();
  render();
  _fpsFrames += 1;
  const elapsed = t0 - _fpsSince;
  if (elapsed >= 500) {
    if (_fpsShown) {
      const el = document.getElementById("sim-fps-readout");
      if (el) {
        const fps = Math.round((_fpsFrames * 1000) / elapsed);
        const avgMs = elapsed / Math.max(1, _fpsFrames);
        el.textContent = uiText("{fps} FPS · {ms} ms", { fps, ms: fixed(avgMs, 2) });
      }
    }
    _fpsSince = t0;
    _fpsFrames = 0;
  }
  // Worker snapshots drive the simulation. Only the camera interpolates
  // between changes, including when the author is inspecting a paused run.
  if (state.cameraAnim && state.sim) requestDraw();
}

function findRiverSnap(px, py, excludeReaches) {
  const snapR = 16 / effectiveScale();
  let best = null;
  let bestD = snapR;

  // 1. Prefer snapping to an existing vertex on another river
  for (const rv of state.rivers) {
    if (excludeReaches.has(rv)) continue;
    for (let k = 0; k < rv.pts.length; k++) {
      const d = Math.hypot(rv.pts[k][0] - px, rv.pts[k][1] - py);
      if (d < bestD) {
        bestD = d;
        best = { x: rv.pts[k][0], y: rv.pts[k][1], targetRv: rv, insertAt: -1 };
      }
    }
  }
  if (best) return best;

  // 2. Otherwise snap to any segment on another river (will insert a shared confluence vertex)
  for (const rv of state.rivers) {
    if (excludeReaches.has(rv)) continue;
    for (let k = 0; k < rv.pts.length - 1; k++) {
      const ax = rv.pts[k][0], ay = rv.pts[k][1];
      const bx = rv.pts[k + 1][0], by = rv.pts[k + 1][1];
      const vx = bx - ax, vy = by - ay;
      const len2 = vx * vx + vy * vy || 1;
      const t = Math.max(0.05, Math.min(0.95, ((px - ax) * vx + (py - ay) * vy) / len2));
      const sx = ax + t * vx;
      const sy = ay + t * vy;
      const d = Math.hypot(px - sx, py - sy);
      if (d < bestD) {
        bestD = d;
        best = { x: sx, y: sy, targetRv: rv, insertAt: k + 1 };
      }
    }
  }
  return best;
}

function commitRiverSnap(snap, movedItems) {
  if (!snap) return false;
  if (snap.insertAt > 0 && snap.targetRv) {
    snap.targetRv.pts.splice(snap.insertAt, 0, [snap.x, snap.y]);
  }
  for (const item of movedItems) {
    item.rv.pts[item.idx][0] = snap.x;
    item.rv.pts[item.idx][1] = snap.y;
    // Aggregate discharge into the receiving river network at the confluence
    if (snap.targetRv && snap.targetRv !== item.rv) {
      snap.targetRv.q = Math.min(2500, Math.round((snap.targetRv.q || 40) + (item.rv.q || 40) * 0.45));
      snap.targetRv.o = Math.max(snap.targetRv.o || 1, item.rv.o || 1);
    }
  }
  return true;
}

function setSwitching(on) {
  state.switching = on;
  $("btn-commit-lore").disabled = on || !state.hasRun;
}

function syncRun(active) {
  if (state.hasRun === active) return;
  state.hasRun = active;
  document.body.classList.toggle("has-run", active);
  $("btn-commit-lore").disabled = !active || state.switching;
  document.querySelector(active ? '[data-tool="inspect"]' : '[data-tool="capital"]').click();
}

// Pages and pins are a record, not a resumable simulation. The worker
// remains live behind a cancelled navigation or a cancelled region change.
function confirmRun(leaving = false) {
  if (!state.hasRun) return Promise.resolve(true);
  const dialog = $("run-confirm");
  if (dialog.open) return Promise.resolve(false);
  $("run-question").textContent = leaving
    ? uiText("Leave this unsaved run?") : uiText("Discard this run and start again?");
  dialog.returnValue = "";
  return new Promise(resolve => {
    dialog.addEventListener("close", () => resolve(dialog.returnValue === "continue"), { once: true });
    dialog.showModal();
  });
}

function bindRunControls() {
  for (const button of document.querySelectorAll("button[data-emp-tab]")) {
    button.addEventListener("click", () => {
      document.body.dataset.empTab = button.dataset.empTab;
      for (const tab of document.querySelectorAll("button[data-emp-tab]")) {
        tab.classList.toggle("active", tab === button);
        tab.setAttribute("aria-pressed", String(tab === button));
      }
    });
  }
  for (const link of document.querySelectorAll("header a")) {
    let allowed = false;
    link.addEventListener("click", async event => {
      if (allowed || !state.hasRun) return;
      event.preventDefault();
      event.stopPropagation();
      if (!await confirmRun(true)) return;
      allowed = true;
      try { link.click(); } finally { allowed = false; }
    });
  }
  // Restore the control immediately so Escape leaves both the selection
  // and the worker on the original region.
  for (const [id, key] of [["world-select", "worldId"], ["region-select", "regionId"],
    ["offscreen-select", "offscreenMult"], ["span-slider", "spanKm"]]) {
    let approved = false;
    $(id).addEventListener("change", async event => {
      if (approved || !state.hasRun) return;
      event.stopImmediatePropagation();
      const field = event.target, value = field.value;
      field.value = state[key];
      if (id === "span-slider") $("span-val").textContent = state.spanKm + " km";
      if (value === String(state[key]) || !await confirmRun()) return;
      approved = true;
      field.value = value;
      try { field.dispatchEvent(new Event("change")); } finally { approved = false; }
    }, true);
  }
}

function bindUI() {
  bindRunControls();
  $("world-select").addEventListener("change", (e) => selectWorld(e.target.value));
  $("region-select").addEventListener("change", (e) => selectWorld(state.worldId, null, e.target.value));
  $("span-slider").addEventListener("input", (e) => {
    if (state.hasRun) {
      $("span-val").textContent = e.target.value + " km";
      return;
    }
    state.spanKm = Number(e.target.value);
    $("span-val").textContent = `${state.spanKm} km`;
    drawMinimap();
    clearTimeout(state.spanTimer);
    state.spanTimer = setTimeout(() => {
      if (state.worldId) loadRegion(state.center.lat, state.center.lon);
    }, 220);
  });
  $("span-slider").addEventListener("change", event => {
    state.spanKm = Number(event.target.value);
    $("span-val").textContent = state.spanKm + " km";
    clearTimeout(state.spanTimer);
    if (state.worldId) loadRegion(state.center.lat, state.center.lon);
  });
  $("offscreen-select").addEventListener("change", (e) => {
    const val = e.target.value;
    state.offscreenMult = (val === "whole" || val === "1km") ? val : Number(val);
    if (state.worldId) loadRegion(state.center.lat, state.center.lon);
  });
  $("bound-shape-select").addEventListener("change", (e) => {
    state.boundShape = e.target.value;
    if (state.sim) state.sim.setBoundShape(state.boundShape);
    postWorker({ type: "setBoundShape", shape: state.boundShape });
    savePrefsSoon();
  });

  miniCanvas.addEventListener("click", async (e) => {
    if (!state.overview || !await confirmRun()) return;
    const rect = miniCanvas.getBoundingClientRect();
    const u = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
    const v = Math.max(0, Math.min(1, (e.clientY - rect.top) / rect.height));
    const lon = u * 360 - 180;
    const lat = 90 - v * 180;
    loadRegion(Math.max(-75, Math.min(75, lat)), lon, u, v);
  });

  for (const btn of document.querySelectorAll("[data-tool]")) {
    btn.addEventListener("click", () => {
      state.tool = btn.dataset.tool;
      state.tinkerMode = false;
      $("btn-tinker").classList.remove("tinker-on");
      syncTinkerButton();
      $("tinker-box").classList.remove("open");
      for (const b of document.querySelectorAll("[data-tool]")) b.classList.toggle("active", b === btn);
    });
  }

  $("btn-tinker").addEventListener("click", () => {
    state.tinkerMode = !state.tinkerMode;
    $("btn-tinker").classList.toggle("tinker-on", state.tinkerMode);
    syncTinkerButton();
    $("tinker-box").classList.toggle("open", state.tinkerMode);
    if (state.tinkerMode) {
      for (const b of document.querySelectorAll("[data-tool]")) b.classList.remove("active");
      setStatus(uiText("Tinker mode is on: drag deposits to move them, click the map to place one, right-click one to delete it."));
    } else {
      const activeBtn = document.querySelector(`[data-tool="${state.tool}"]`);
      if (activeBtn) activeBtn.classList.add("active");
      setStatus(uiText("Tinker mode is off."));
    }
  });
  $("tinker-kind").addEventListener("change", (e) => {
    state.tinkerKind = e.target.value;
  });

  const setTinkerSub = (sub) => {
    state.tinkerSub = sub;
    state.drawingRiver = null;
    state.paintingTerrain = false;
    $("btn-finish-river").disabled = true;
    $("tinker-tab-nodes").classList.toggle("active", sub === "nodes");
    $("tinker-tab-rivers").classList.toggle("active", sub === "rivers");
    $("tinker-tab-terrain").classList.toggle("active", sub === "terrain");
    $("tinker-tab-disasters").classList.toggle("active", sub === "disasters");
    $("tinker-nodes-pane").style.display = sub === "nodes" ? "block" : "none";
    $("tinker-rivers-pane").style.display = sub === "rivers" ? "block" : "none";
    $("tinker-terrain-pane").style.display = sub === "terrain" ? "block" : "none";
    $("tinker-disasters-pane").style.display = sub === "disasters" ? "block" : "none";
    setStatus(sub === "rivers"
      ? uiText("Rivers: drag the blue dots to bend a river, click a river to add a bend, right-click a dot to delete it.")
      : sub === "terrain"
        ? uiText("Terrain: drag to paint ground that is harder to cross. Right-drag or use WASD to move the map.")
        : sub === "disasters"
          ? uiText("Crises: click a town or a region to start the chosen crisis there.")
          : uiText("Deposits: drag a deposit to move it, click the map to place one, right-click one to delete it."));
  };
  $("tinker-tab-nodes").addEventListener("click", () => setTinkerSub("nodes"));
  $("tinker-tab-rivers").addEventListener("click", () => setTinkerSub("rivers"));
  $("tinker-tab-terrain").addEventListener("click", () => setTinkerSub("terrain"));
  $("tinker-tab-disasters").addEventListener("click", () => setTinkerSub("disasters"));
  $("tinker-disaster-kind").addEventListener("change", (e) => {
    state.tinkerDisasterKind = e.target.value;
  });
  $("tinker-terrain-mult").addEventListener("change", (e) => {
    state.tinkerTerrainMult = Number(e.target.value);
  });
  $("tinker-brush-size").addEventListener("input", (e) => {
    state.tinkerBrushRadius = Number(e.target.value);
    $("tinker-brush-val").textContent = `${state.tinkerBrushRadius} px`;
  });
  $("tinker-river-size").addEventListener("change", (e) => {
    state.tinkerRiverQ = Number(e.target.value);
  });
  $("btn-new-river").addEventListener("click", () => {
    const q = state.tinkerRiverQ;
    const rv = { pts: [], q, o: q >= 800 ? 5 : q >= 150 ? 4 : 2 };
    state.rivers.push(rv);
    state.drawingRiver = rv;
    $("btn-finish-river").disabled = false;
    setStatus(uiText("Click along the map to draw the new river. Click Finish river when it is done."));
  });
  $("btn-finish-river").addEventListener("click", () => {
    if (state.drawingRiver && state.drawingRiver.pts.length < 2) {
      const idx = state.rivers.indexOf(state.drawingRiver);
      if (idx >= 0) state.rivers.splice(idx, 1);
    }
    state.drawingRiver = null;
    $("btn-finish-river").disabled = true;
    if (state.sim) postWorker({ type: "rasterizeVectorRivers", rivers: state.rivers, recordUndo: true });
    setStatus(uiText("Rivers updated, and the simulation's water with them."));
  });

  syncRun(false);
  $("btn-play").addEventListener("click", () => {
    state.running = !state.running;
    syncPlayButton();
    postWorker({ type: "setRunning", running: state.running });
  });
  $("btn-step").addEventListener("click", () => {
    if (!state.sim) return;
    state.running = false;
    syncPlayButton();
    // Six ticks make a year (EmpireSlimeSim.step): the button steps eight years.
    postWorker({ type: "stepN", n: 48 });
  });
  $("btn-undo").addEventListener("click", performUndo);
  $("btn-redo").addEventListener("click", performRedo);
  $("btn-reset").addEventListener("click", async event => {
    const menu = event.currentTarget.closest("details");
    menu.open = false;
    menu.querySelector("summary").focus();
    if (!state.sim || !await confirmRun()) return;
    state.selectedTown = null;
    state.selectedNode = null;
    state.selectedPoi = null;
    closeAreaInfoCard();
    renderInspector(null);
    resetEmpireRunJournal();
    postWorker({ type: "reset" });
  });
  $("btn-seed-cradles")?.addEventListener("click", () => {
    if (!state.sim) return;
    state.selectedTown = null;
    state.selectedNode = null;
    state.selectedPoi = null;
    closeAreaInfoCard();
    renderInspector(null);
    postWorker({ type: "seedNaturalCradles", count: null, resetIfFull: false });
  });
  $("tech-select").addEventListener("change", (e) => {
    if (state.sim) postWorker({ type: "setTechMode", mode: e.target.value });
    savePrefsSoon();
  });
  $("speed-select").addEventListener("change", (e) => {
    state.speed = Number(e.target.value);
    postWorker({ type: "setSpeed", speed: state.speed });
    savePrefsSoon();
  });

  $("map-style-select").addEventListener("change", (e) => {
    state.mapStyle = e.target.value;
    savePrefsSoon();
    if (state.worldId) {
      if (state.sim) refreshMapStyleOnly();
      else loadRegion(state.center.lat, state.center.lon);
    }
  });

  $("pressure-intensity")?.addEventListener("change", (e) => {
    const presetVals = { off: 0, mild: 55, historical: 100, harsh: 165 };
    const val = presetVals[e.target.value];
    if (val !== undefined) {
      for (const [id] of PRESSURE_SLIDERS) {
        const el = $(id);
        if (el) el.value = String(val);
      }
    }
    syncPressures();
  });
  for (const [id] of PRESSURE_SLIDERS) {
    $(id)?.addEventListener("input", () => {
      const sel = $("pressure-intensity");
      if (sel) {
        const vals = PRESSURE_SLIDERS.map(([sid]) => Number($(sid)?.value ?? 100));
        if (vals.every((v) => v === 0)) sel.value = "off";
        else if (vals.every((v) => v === 55)) sel.value = "mild";
        else if (vals.every((v) => v === 100)) sel.value = "historical";
        else if (vals.every((v) => v === 165)) sel.value = "harsh";
        else sel.value = "custom";
      }
      syncPressures();
    });
  }
  updatePressureSliderLabels();

  for (const key of ["resources", "farmland", "forests", "fisheries", "pheromone", "trunks", "towns", "pressures"]) {
    $(`layer-${key}`).addEventListener("change", (e) => {
      state.layers[key] = e.target.checked;
      if (key === "pheromone") postWorker({ type: "setWantPheromone", wantPheromone: state.layers.pheromone });
      savePrefsSoon();
    });
  }

  // Collapsible Inspector & Empire Logistics cards
  $("btn-inspector-toggle")?.addEventListener("click", () => {
    state.inspectorCollapsed = !state.inspectorCollapsed;
    syncInspectorCollapseUI(state.inspectorHasTarget, false);
  });
  $("btn-toggle-all-emps")?.addEventListener("click", () => {
    if (!state.sim || state.sim.empires.length === 0) return;
    const keys = state.sim.empires.map((e) => e.entityId || `emp-${e.id}`);
    const allCollapsed = keys.every((k) => state.collapsedEmpires.has(k));
    if (allCollapsed) {
      for (const k of keys) state.collapsedEmpires.delete(k);
    } else {
      for (const k of keys) state.collapsedEmpires.add(k);
    }
    updateTelemetry();
  });

  // Pop-Out Chronicle & Empire Market Explorer handlers
  $("btn-chronicle-popout")?.addEventListener("click", () => {
    state.explorer.open = !state.explorer.open;
    const modal = $("chronicle-explorer");
    if (modal) modal.style.display = state.explorer.open ? "flex" : "none";
    if (state.explorer.open) renderExplorer();
  });
  $("btn-exp-close")?.addEventListener("click", () => {
    state.explorer.open = false;
    const modal = $("chronicle-explorer");
    if (modal) modal.style.display = "none";
  });
  $("exp-tab-log")?.addEventListener("click", () => {
    state.explorer.tab = "log";
    renderExplorer();
  });
  $("exp-tab-trends")?.addEventListener("click", () => {
    state.explorer.tab = "trends";
    renderExplorer();
  });
  for (const b of document.querySelectorAll("[data-exp-kind]")) {
    b.addEventListener("click", () => {
      state.explorer.kindFilter = b.dataset.expKind || "all";
      for (const x of document.querySelectorAll("[data-exp-kind]")) x.classList.toggle("active", x === b);
      renderExplorer();
    });
  }
  $("exp-emp-filter")?.addEventListener("change", (e) => {
    state.explorer.empFilter = e.target.value;
    renderExplorer();
  });
  $("exp-yr-min")?.addEventListener("input", (e) => {
    state.explorer.yrMin = e.target.value;
    renderExplorer();
  });
  $("exp-yr-max")?.addEventListener("input", (e) => {
    state.explorer.yrMax = e.target.value;
    renderExplorer();
  });
  $("exp-search")?.addEventListener("input", (e) => {
    state.explorer.search = e.target.value;
    renderExplorer();
  });
  $("exp-metric-select")?.addEventListener("change", (e) => {
    state.explorer.metric = e.target.value;
    renderExplorer();
  });
  $("btn-exp-commit")?.addEventListener("click", () => openCommitLoreModal());
  $("btn-exp-csv")?.addEventListener("click", () => {
    const rows = getFilteredChronicle();
    const quote = value => `"${String(value).replace(/"/g, '""')}"`;
    const lines = [[uiText("Year"), uiText("Kind"), uiText("Title"), uiText("Map X"),
      uiText("Map Y"), uiText("Empire IDs")].map(quote).join(",")];
    for (const ev of rows) {
      lines.push([ev.year, quote(kindLabel(ev.kind)), quote(ev.title || ""), Math.round(ev.x || 0),
        Math.round(ev.y || 0), quote((ev.empireIds || []).join(";"))].join(","));
    }
    downloadTextFile(`cartovox-chronicle-yr${state.sim?.year || 0}.csv`, lines.join("\n"), "text/csv;charset=utf-8");
  });
  $("btn-exp-json")?.addEventListener("click", () => {
    const payload = {
      worldId: state.worldId,
      year: state.sim?.year || 0,
      events: getFilteredChronicle(),
      historySeries: state.sim?.historySeries || [],
    };
    downloadTextFile(`cartovox-history-yr${state.sim?.year || 0}.json`, JSON.stringify(payload, null, 2), "application/json");
  });
  const expDrag = $("chronicle-exp-drag");
  if (expDrag) {
    const modal = $("chronicle-explorer");
    let dragState = null;
    // Keep the close and export buttons reachable after a move, a resize
    // or a change to the size of the host workspace.
    function placeExplorer(left, top) {
      modal.style.left = `${Math.max(8, Math.min(innerWidth - modal.offsetWidth - 8, left))}px`;
      modal.style.top = `${Math.max(8, Math.min(innerHeight - modal.offsetHeight - 8, top))}px`;
    }
    function fitExplorer() {
      const rect = modal.getBoundingClientRect();
      if (rect.width && (rect.right > innerWidth || rect.bottom > innerHeight)) {
        placeExplorer(rect.left, rect.top);
      }
    }
    new ResizeObserver(fitExplorer).observe(modal);
    window.addEventListener("resize", fitExplorer);
    expDrag.addEventListener("pointerdown", (e) => {
      if (e.target.closest("button")) return;
      const rect = modal.getBoundingClientRect();
      dragState = { dx: e.clientX - rect.left, dy: e.clientY - rect.top };
      expDrag.setPointerCapture(e.pointerId);
    });
    expDrag.addEventListener("pointermove", (e) => {
      if (dragState) placeExplorer(e.clientX - dragState.dx, e.clientY - dragState.dy);
    });
    expDrag.addEventListener("pointerup", (e) => {
      if (!dragState) return;
      dragState = null;
      try { expDrag.releasePointerCapture(e.pointerId); } catch {}
    });
  }

  $("btn-zoom-in").addEventListener("click", () => zoomAt(1.35, mainCanvas.width / 2, mainCanvas.height / 2));
  $("btn-zoom-out").addEventListener("click", () => zoomAt(1 / 1.35, mainCanvas.width / 2, mainCanvas.height / 2));
  $("btn-zoom-reset").addEventListener("click", resetView);

  $("epoch-calendar-select")?.addEventListener("change", (e) => {
    const opt = e.target.selectedOptions?.[0];
    if (opt && e.target.value !== "custom") {
      state.epoch.calendarName = opt.dataset.calName || opt.textContent || uiText("World calendar");
      state.epoch.eraAbbr = opt.dataset.eraAbbr || "AE";
      state.epoch.offset = Number(opt.dataset.startYear) || 0;
      if ($("epoch-offset-input")) $("epoch-offset-input").value = String(state.epoch.offset);
      if ($("epoch-era-input")) $("epoch-era-input").value = state.epoch.eraAbbr;
    } else {
      state.epoch.calendarName = "Custom";
    }
    savePrefsSoon();
    updateTelemetry();
    renderChronicle();
    if (state.explorer.open) renderExplorer();
    updatePriorVaultsBanner();
  });
  $("epoch-offset-input")?.addEventListener("input", (e) => {
    const v = Number(e.target.value);
    state.epoch.offset = Number.isFinite(v) ? Math.round(v) : 0;
    savePrefsSoon();
    updateTelemetry();
    renderChronicle();
    if (state.explorer.open) renderExplorer();
    updatePriorVaultsBanner();
  });
  $("epoch-era-input")?.addEventListener("input", (e) => {
    state.epoch.eraAbbr = String(e.target.value || "").trim();
    savePrefsSoon();
    updateTelemetry();
    renderChronicle();
    if (state.explorer.open) renderExplorer();
    updatePriorVaultsBanner();
  });
  $("btn-import-vaults")?.addEventListener("click", () => {
    const landmarks = getEligiblePriorLandmarks();
    if (landmarks.length === 0) return;
    const mode = $("import-vault-mode")?.value || "ruins";
    postWorker({ type: "importVaultLandmarks", landmarks, mode });
  });
  $("btn-commit-lore")?.addEventListener("click", () => openCommitLoreModal());
  $("btn-commit-close")?.addEventListener("click", () => closeCommitLoreModal());
  $("btn-commit-cancel")?.addEventListener("click", () => closeCommitLoreModal());
  $("commit-lore-modal")?.addEventListener("keydown", event => {
    if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      closeCommitLoreModal();
    }
  });
  $("btn-commit-confirm")?.addEventListener("click", () => executeCommitToWorld());
  $("commit-title-input")?.addEventListener("input", () => refreshCommitModalCounts());
  for (const cbId of ["pin-cat-capitals", "pin-cat-prov", "pin-cat-pois", "pin-cat-ruins", "pin-cat-towns"]) {
    $(cbId)?.addEventListener("change", () => refreshCommitModalCounts());
  }

  mainCanvas.addEventListener("wheel", (e) => {
    e.preventDefault();
    const rect = mainCanvas.getBoundingClientRect();
    const cx = ((e.clientX - rect.left) / rect.width) * mainCanvas.width;
    const cy = ((e.clientY - rect.top) / rect.height) * mainCanvas.height;
    const factor = e.deltaY < 0 ? 1.18 : 1 / 1.18;
    zoomAt(factor, cx, cy);
  }, { passive: false });

  mainCanvas.addEventListener("contextmenu", (e) => {
    e.preventDefault();
    if (!state.tinkerMode || !state.sim) return;
    const { px, py } = screenToSim(e.clientX, e.clientY);
    const hitR = 12 / effectiveScale();

    if (state.tinkerSub === "rivers") {
      let bestHit = null;
      let bestD = hitR;
      for (const rv of state.rivers) {
        for (let k = 0; k < rv.pts.length; k++) {
          const d = Math.hypot(rv.pts[k][0] - px, rv.pts[k][1] - py);
          if (d < bestD) { bestD = d; bestHit = { rv, idx: k }; }
        }
      }
      if (bestHit) {
        bestHit.rv.pts.splice(bestHit.idx, 1);
        if (bestHit.rv.pts.length < 2) {
          const ri = state.rivers.indexOf(bestHit.rv);
          if (ri >= 0) state.rivers.splice(ri, 1);
          if (state.drawingRiver === bestHit.rv) {
            state.drawingRiver = null;
            $("btn-finish-river").disabled = true;
          }
        }
        postWorker({ type: "rasterizeVectorRivers", rivers: state.rivers, recordUndo: true });
        setStatus(uiText("River point deleted, and the simulation's water updated."));
      }
      return;
    }

    let hitNode = null;
    let bestD = hitR;
    for (const n of state.sim.nodes) {
      const d = Math.hypot(n.x - px, n.y - py);
      if (d < bestD) { bestD = d; hitNode = n; }
    }
    if (hitNode) {
      if (state.selectedNode && state.selectedNode.id === hitNode.id) {
        state.selectedNode = null;
        renderInspector(null);
      }
      postWorker({ type: "removeResourceNode", nodeId: hitNode.id });
    }
  });

  mainCanvas.addEventListener("pointerdown", (e) => {
    // 1. Check draggable origin-move & resize handles on the active sim area box/circle first
    if (e.button === 0 && state.sim && state.backdropImage && state.simRectNorm) {
      const { px, py } = screenToSim(e.clientX, e.clientY);
      const s = effectiveScale();
      const uiScale = (1 / s) * Math.pow(state.view.zoom, 0.25);
      const hitH = 14 / s;
      // Top-rim ✥ Move Origin handle
      const mhX = state.sim.W * 0.5;
      const mhY = -18 * uiScale;
      if (Math.hypot(px - mhX, py - mhY) <= 16 / s) {
        state.boxResize = {
          corner: "move",
          startPx: px,
          startPy: py,
          x0: 0,
          y0: 0,
          x1: state.sim.W,
          y1: state.sim.H,
        };
        state.view.didDrag = true;
        mainCanvas.classList.add("grabbing");
        mainCanvas.setPointerCapture(e.pointerId);
        return;
      }
      const isCircle = state.boundShape === "circle" && state.offscreenMult !== "whole";
      const handles = isCircle
        ? [
            { id: "c", x: state.sim.W * 0.5, y: 0 },
            { id: "c", x: state.sim.W, y: state.sim.H * 0.5 },
            { id: "c", x: state.sim.W * 0.5, y: state.sim.H },
            { id: "c", x: 0, y: state.sim.H * 0.5 },
          ]
        : [
            { id: "tl", x: 0, y: 0 },
            { id: "tr", x: state.sim.W, y: 0 },
            { id: "br", x: state.sim.W, y: state.sim.H },
            { id: "bl", x: 0, y: state.sim.H },
          ];
      for (const c of handles) {
        if (Math.hypot(px - c.x, py - c.y) <= hitH) {
          state.boxResize = { corner: c.id, x0: 0, y0: 0, x1: state.sim.W, y1: state.sim.H };
          state.view.didDrag = true;
          mainCanvas.setPointerCapture(e.pointerId);
          return;
        }
      }
    }
    if (state.tinkerMode && e.button === 0 && state.sim) {
      const { px, py } = screenToSim(e.clientX, e.clientY);
      const hitR = 12 / effectiveScale();

      if (state.tinkerSub === "terrain") {
        state.paintingTerrain = true;
        state.view.didDrag = true;
        state.lastCellInspectPx = { px, py };
        state.sim.paintTerrainPenalty(px, py, state.tinkerBrushRadius, state.tinkerTerrainMult);
        state.penaltyDirty = true;
        postWorker({
          type: "paintTerrainPenalty",
          px,
          py,
          radiusPx: state.tinkerBrushRadius,
          mult: state.tinkerTerrainMult,
          recordUndo: true,
          emit: false,
        });
        mainCanvas.setPointerCapture(e.pointerId);
        return;
      }

      if (state.tinkerSub === "rivers" && !state.drawingRiver) {
        let bestHit = null;
        let bestD = hitR;
        for (const rv of state.rivers) {
          for (let k = 0; k < rv.pts.length; k++) {
            const d = Math.hypot(rv.pts[k][0] - px, rv.pts[k][1] - py);
            if (d < bestD) { bestD = d; bestHit = { rv, idx: k }; }
          }
        }
        if (bestHit) {
          // Grab ALL welded vertices sharing this confluence so connected rivers move as one network
          const hx = bestHit.rv.pts[bestHit.idx][0];
          const hy = bestHit.rv.pts[bestHit.idx][1];
          const welded = [];
          for (const rv of state.rivers) {
            for (let k = 0; k < rv.pts.length; k++) {
              if (Math.hypot(rv.pts[k][0] - hx, rv.pts[k][1] - hy) <= 1.5) {
                welded.push({ rv, idx: k });
              }
            }
          }
          state.draggingRiverPts = welded.length ? welded : [bestHit];
          state.riverSnapTarget = null;
          state.view.didDrag = false;
          mainCanvas.classList.add("grabbing");
          mainCanvas.setPointerCapture(e.pointerId);
          return;
        }
      } else if (state.tinkerSub === "nodes") {
        let hitNode = null;
        let bestD = hitR;
        for (const n of state.sim.nodes) {
          const d = Math.hypot(n.x - px, n.y - py);
          if (d < bestD) { bestD = d; hitNode = n; }
        }
        if (hitNode) {
          state.draggingNode = hitNode;
          state.selectedNode = hitNode;
          state.selectedTown = null;
          state.selectedPoi = null;
          state.view.didDrag = false;
          mainCanvas.classList.add("grabbing");
          mainCanvas.setPointerCapture(e.pointerId);
          renderNodeInspector(hitNode);
          return;
        }
      }
    }
    if (!state.tinkerMode && state.tool === "inspect" && e.button === 0 && state.sim && state.selectedTown && state.selectedTown.archetype === "planned_capital") {
      const { px, py } = screenToSim(e.clientX, e.clientY);
      const hitR = 14 / effectiveScale();
      const cap = state.selectedTown;
      if (Math.hypot(cap.x - px, cap.y - py) <= hitR) {
        state.cameraAnim = null;
        state.draggingCapital = {
          empId: cap.empireId,
          town: cap,
          origX: cap.x,
          origY: cap.y,
          x: cap.x,
          y: cap.y,
        };
        state.view.didDrag = false;
        mainCanvas.classList.add("grabbing");
        mainCanvas.setPointerCapture(e.pointerId);
        return;
      }
    }
    if (e.button === 0 || e.button === 1 || e.button === 2) {
      state.cameraAnim = null;
      state.view.dragging = true;
      state.view.didDrag = false;
      state.view.dragStartX = e.clientX;
      state.view.dragStartY = e.clientY;
      state.view.panStartX = state.view.panX;
      state.view.panStartY = state.view.panY;
      mainCanvas.classList.add("grabbing");
      mainCanvas.setPointerCapture(e.pointerId);
    }
  });

  mainCanvas.addEventListener("pointermove", (e) => {
    if (state.paintingTerrain && state.sim) {
      const { px, py } = screenToSim(e.clientX, e.clientY);
      state.lastCellInspectPx = { px, py };
      state.sim.paintTerrainPenalty(px, py, state.tinkerBrushRadius, state.tinkerTerrainMult);
      state.penaltyDirty = true;
      postWorker({
        type: "paintTerrainPenalty",
        px,
        py,
        radiusPx: state.tinkerBrushRadius,
        mult: state.tinkerTerrainMult,
        recordUndo: false,
        emit: false,
      });
      return;
    }
    if (state.boxResize && state.sim) {
      const { px, py } = screenToSim(e.clientX, e.clientY);
      const b = state.boxResize;
      const minPx = Math.max(40, 200 / Math.max(0.2, state.sim.cellKm));
      // Move entire sim box/circle origin, or resize keeping opposite corner/center anchored
      if (b.corner === "move") {
        const dx = px - b.startPx;
        const dy = py - b.startPy;
        b.x0 = dx;
        b.x1 = state.sim.W + dx;
        b.y0 = dy;
        b.y1 = state.sim.H + dy;
      } else if (b.corner === "c") {
        const cx = state.sim.W * 0.5;
        const cy = state.sim.H * 0.5;
        const r = Math.max(minPx * 0.5, Math.hypot(px - cx, py - cy));
        b.x0 = cx - r;
        b.x1 = cx + r;
        b.y0 = cy - r;
        b.y1 = cy + r;
      } else if (b.corner === "br") {
        const span = Math.max(minPx, Math.max(px - b.x0, py - b.y0));
        b.x1 = b.x0 + span;
        b.y1 = b.y0 + span;
      } else if (b.corner === "tl") {
        const span = Math.max(minPx, Math.max(b.x1 - px, b.y1 - py));
        b.x0 = b.x1 - span;
        b.y0 = b.y1 - span;
      } else if (b.corner === "tr") {
        const span = Math.max(minPx, Math.max(px - b.x0, b.y1 - py));
        b.x1 = b.x0 + span;
        b.y0 = b.y1 - span;
      } else if (b.corner === "bl") {
        const span = Math.max(minPx, Math.max(b.x1 - px, py - b.y0));
        b.x0 = b.x1 - span;
        b.y1 = b.y0 + span;
      }
      state.view.didDrag = true;
      return;
    }
    if (state.draggingRiverPts && state.sim) {
      const { px, py } = screenToSim(e.clientX, e.clientY);
      const cx = Math.max(0, Math.min(state.sim.W - 1, px));
      const cy = Math.max(0, Math.min(state.sim.H - 1, py));
      const exclude = new Set(state.draggingRiverPts.map((d) => d.rv));
      const snap = findRiverSnap(cx, cy, exclude);
      state.riverSnapTarget = snap;
      const nx = snap ? snap.x : cx;
      const ny = snap ? snap.y : cy;
      for (const item of state.draggingRiverPts) {
        item.rv.pts[item.idx][0] = nx;
        item.rv.pts[item.idx][1] = ny;
      }
      state.view.didDrag = true;
      return;
    }
    if (state.draggingCapital && state.sim) {
      const { px, py } = screenToSim(e.clientX, e.clientY);
      const nx = Math.max(4, Math.min(state.sim.W - 5, Math.round(px)));
      const ny = Math.max(4, Math.min(state.sim.H - 5, Math.round(py)));
      state.draggingCapital.x = nx;
      state.draggingCapital.y = ny;
      state.draggingCapital.town.x = nx;
      state.draggingCapital.town.y = ny;
      const emp = state.sim.empires.find((em) => em.id === state.draggingCapital.empId);
      if (emp?.capital) {
        emp.capital.x = nx;
        emp.capital.y = ny;
      }
      state.view.didDrag = true;
      return;
    }
    if (state.draggingNode && state.sim) {
      const { px, py } = screenToSim(e.clientX, e.clientY);
      state.draggingNode.x = Math.max(3, Math.min(state.sim.W - 4, Math.round(px)));
      state.draggingNode.y = Math.max(3, Math.min(state.sim.H - 4, Math.round(py)));
      state.view.didDrag = true;
      return;
    }
    if (!state.view.dragging) return;
    const dx = e.clientX - state.view.dragStartX;
    const dy = e.clientY - state.view.dragStartY;
    if (Math.hypot(dx, dy) > 4) state.view.didDrag = true;
    const rect = mainCanvas.getBoundingClientRect();
    state.view.panX = state.view.panStartX + (dx / rect.width) * mainCanvas.width;
    state.view.panY = state.view.panStartY + (dy / rect.height) * mainCanvas.height;
    clampPan();
  });

  mainCanvas.addEventListener("pointerup", async (e) => {
    if (state.paintingTerrain) {
      state.paintingTerrain = false;
      try { mainCanvas.releasePointerCapture(e.pointerId); } catch {}
      const lastPt = state.lastCellInspectPx || screenToSim(e.clientX, e.clientY);
      postWorker({
        type: "paintTerrainPenalty",
        px: lastPt.px,
        py: lastPt.py,
        radiusPx: state.tinkerBrushRadius,
        mult: state.tinkerTerrainMult,
        recordUndo: false,
        emit: true,
      });
      return;
    }
    if (state.boxResize && state.sim) {
      const b = state.boxResize;
      const sim = state.sim;
      const rn = state.simRectNorm;
      state.boxResize = null;
      mainCanvas.classList.remove("grabbing");
      try { mainCanvas.releasePointerCapture(e.pointerId); } catch {}

      const newSpanKm = Math.max(200, Math.min(12000, Math.round((b.x1 - b.x0) * sim.cellKm / 50) * 50));
      const midX = 0.5 * (b.x0 + b.x1);
      const midY = 0.5 * (b.y0 + b.y1);
      // Map new center back to full-map normalized coords (rx, ry) and (lat, lon)
      const sw = Math.max(1e-4, rn.x1 - rn.x0);
      const sh = Math.max(1e-4, rn.y1 - rn.y0);
      const newRx = Math.max(0.02, Math.min(0.98, rn.x0 + (midX / sim.W) * sw));
      const newRy = Math.max(0.02, Math.min(0.98, rn.y0 + (midY / sim.H) * sh));
      const { lat, lon } = sim.pixelToLatLon(midX, midY);

      if (!await confirmRun()) return;
      state.offscreenMult = 1;
      $("offscreen-select").value = "1";
      state.spanKm = newSpanKm;
      $("span-slider").value = String(Math.min(2400, Math.max(200, newSpanKm)));
      $("span-val").textContent = `${newSpanKm} km`;
      loadRegion(Math.max(-75, Math.min(75, lat)), lon, newRx, newRy);
      return;
    }
    if (state.draggingRiverPts && state.sim) {
      const moved = state.draggingRiverPts;
      const snap = state.riverSnapTarget;
      state.draggingRiverPts = null;
      state.riverSnapTarget = null;
      mainCanvas.classList.remove("grabbing");
      try { mainCanvas.releasePointerCapture(e.pointerId); } catch {}
      const joined = commitRiverSnap(snap, moved);
      postWorker({ type: "rasterizeVectorRivers", rivers: state.rivers, recordUndo: true });
      setStatus(joined
        ? uiText("The rivers now meet, and the simulation's water is updated.")
        : uiText("River reshaped, and the simulation's water updated."));
      return;
    }
    if (state.draggingCapital && state.sim) {
      const dc = state.draggingCapital;
      state.draggingCapital = null;
      mainCanvas.classList.remove("grabbing");
      try { mainCanvas.releasePointerCapture(e.pointerId); } catch {}
      if (dc.x !== dc.origX || dc.y !== dc.origY) {
        postWorker({ type: "moveCapital", empId: dc.empId, px: dc.x, py: dc.y, recordUndo: true });
      }
      return;
    }
    if (state.draggingNode && state.sim) {
      const node = state.draggingNode;
      state.draggingNode = null;
      mainCanvas.classList.remove("grabbing");
      try { mainCanvas.releasePointerCapture(e.pointerId); } catch {}
      postWorker({ type: "moveResourceNode", nodeId: node.id, px: node.x, py: node.y, recordUndo: true });
      renderNodeInspector(node);
      setStatus(uiText("Moved {name}.", { name: node.label || "" }));
      return;
    }
    if (state.view.dragging) {
      state.view.dragging = false;
      mainCanvas.classList.remove("grabbing");
      try { mainCanvas.releasePointerCapture(e.pointerId); } catch {}
    }
  });

  window.addEventListener("keydown", (e) => {
    if (e.target && ["INPUT", "SELECT", "TEXTAREA"].includes(e.target.tagName)) return;
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z") {
      e.preventDefault();
      if (e.shiftKey) performRedo();
      else performUndo();
      return;
    }
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "y") {
      e.preventDefault();
      performRedo();
      return;
    }
    if (e.key === "Escape" && state.areaCard) {
      closeAreaInfoCard();
      updateTelemetry();
      return;
    }
    const step = 48;
    if (e.key === "ArrowLeft" || e.key === "a" || e.key === "A") { state.cameraAnim = null; state.view.panX += step; clampPan(); }
    else if (e.key === "ArrowRight" || e.key === "d" || e.key === "D") { state.cameraAnim = null; state.view.panX -= step; clampPan(); }
    else if (e.key === "ArrowUp" || e.key === "w" || e.key === "W") { state.cameraAnim = null; state.view.panY += step; clampPan(); }
    else if (e.key === "ArrowDown" || e.key === "s" || e.key === "S") { state.cameraAnim = null; state.view.panY -= step; clampPan(); }
  });

  mainCanvas.addEventListener("click", (e) => {
    const sim = state.sim;
    if (!sim) return;
    if (state.view.didDrag) {
      state.view.didDrag = false;
      return;
    }
    const { px, py } = screenToSim(e.clientX, e.clientY);

    if (state.tinkerMode) {
      if (state.tinkerSub === "terrain") return;
      if (state.tinkerSub === "disasters") {
        postWorker({ type: "triggerDisaster", kind: state.tinkerDisasterKind, px, py });
        return;
      }
      if (state.tinkerSub === "rivers") {
        if (state.drawingRiver) {
          const snap = findRiverSnap(px, py, new Set([state.drawingRiver]));
          const pt = snap ? [snap.x, snap.y] : [px, py];
          state.drawingRiver.pts.push(pt);
          if (snap) {
            commitRiverSnap(snap, [{ rv: state.drawingRiver, idx: state.drawingRiver.pts.length - 1 }]);
          }
          if (state.drawingRiver.pts.length >= 2) {
            postWorker({ type: "rasterizeVectorRivers", rivers: state.rivers, recordUndo: false });
          }
          setStatus(snap
            ? uiText("The new river joins another (points: {count}). Click Finish river when it is done.", { count: state.drawingRiver.pts.length })
            : uiText("Drawing a river (points: {count}). Click Finish river when it is done.", { count: state.drawingRiver.pts.length }));
          return;
        }
        // Click near any existing river segment to insert a new bend vertex
        const hitSeg = 10 / effectiveScale();
        let best = null;
        let bestD = hitSeg;
        for (const rv of state.rivers) {
          for (let k = 0; k < rv.pts.length - 1; k++) {
            const ax = rv.pts[k][0], ay = rv.pts[k][1];
            const bx = rv.pts[k + 1][0], by = rv.pts[k + 1][1];
            const vx = bx - ax, vy = by - ay;
            const len2 = vx * vx + vy * vy || 1;
            const t = Math.max(0, Math.min(1, ((px - ax) * vx + (py - ay) * vy) / len2));
            const d = Math.hypot(px - (ax + t * vx), py - (ay + t * vy));
            if (d < bestD) { bestD = d; best = { rv, insertAt: k + 1 }; }
          }
        }
        if (best) {
          best.rv.pts.splice(best.insertAt, 0, [px, py]);
          postWorker({ type: "rasterizeVectorRivers", rivers: state.rivers, recordUndo: true });
          setStatus(uiText("Added a bend to the river."));
        }
        return;
      }
      postWorker({ type: "addResourceNode", px, py, kind: state.tinkerKind });
      return;
    }

    // Check if user clicked an existing POI, town badge, resource node, or ruin
    const hitR = 12 / effectiveScale();
    let hitPoi = null;
    let bestPD = hitR;
    if (sim.pois) {
      for (const p of sim.pois) {
        const d = Math.hypot(p.x - px, p.y - py);
        if (d < bestPD) { bestPD = d; hitPoi = p; }
      }
    }
    let hitTown = null;
    let bestD = hitR;
    for (const t of sim.settlements) {
      const d = Math.hypot(t.x - px, t.y - py);
      if (d < bestD) {
        bestD = d;
        hitTown = t;
      }
    }
    let hitNode = null;
    let bestND = hitR * 0.85;
    for (const n of sim.nodes) {
      const d = Math.hypot(n.x - px, n.y - py);
      if (d < bestND) {
        bestND = d;
        hitNode = n;
      }
    }

    let hitRuin = null;
    let bestRD = hitR;
    if (sim.ruins) {
      for (const r of sim.ruins) {
        const d = Math.hypot(r.x - px, r.y - py);
        if (d < bestRD) {
          bestRD = d;
          hitRuin = r;
        }
      }
    }

    if (state.tool === "inspect") {
      if (hitPoi && (!hitTown || bestPD < bestD * 0.85)) {
        state.selectedPoi = hitPoi;
        state.selectedTown = null;
        state.selectedNode = null;
        renderPoiInspector(hitPoi);
      } else if (hitTown) {
        state.inspectorCollapsed = false;
        state.selectedTown = hitTown;
        state.selectedNode = null;
        state.selectedPoi = null;
        renderInspector(hitTown);
      } else if (hitNode) {
        state.selectedTown = null;
        state.selectedNode = hitNode;
        state.selectedPoi = null;
        renderNodeInspector(hitNode);
      } else if (hitRuin) {
        state.selectedTown = null;
        state.selectedNode = null;
        state.selectedPoi = null;
        renderRuinInspector(hitRuin);
      } else {
        state.selectedTown = null;
        state.selectedNode = null;
        state.selectedPoi = null;
        renderCellInspector(px, py);
      }
      return;
    }

    if (hitTown && state.tool === "capital" && sim.empires.length > 0) {
      state.inspectorCollapsed = false;
      state.selectedTown = hitTown;
      state.selectedNode = null;
      state.selectedPoi = null;
      renderInspector(hitTown);
      return;
    }

    if (state.tool === "capital" || state.tool === "rival") {
      postWorker({ type: "addEmpire", px, py });
    } else if (state.tool === "planned") {
      postWorker({ type: "stampSite", px, py, kind: "planned" });
      setStatus(uiText("Placed a planned city."));
    } else if (state.tool === "shrine") {
      postWorker({ type: "stampSite", px, py, kind: "shrine" });
      setStatus(uiText("Placed a pilgrimage shrine."));
    } else if (state.tool === "infra") {
      postWorker({ type: "addInfraCut", px, py });
      setStatus(uiText("Built a bridge or pass. The ground here is easier to cross."));
    } else if (hitTown) {
      state.selectedTown = hitTown;
      state.selectedPoi = null;
      renderInspector(hitTown);
    } else if (hitPoi) {
      state.selectedPoi = hitPoi;
      state.selectedTown = null;
      renderPoiInspector(hitPoi);
    }
  });
}

function buildCommitPinBuckets() {
  const sim = state.sim;
  if (!sim) return { capitals: [], prov: [], pois: [], ruins: [], towns: [] };
  const empNameById = new Map((sim.empires || []).map((e) => [e.id, e.name]));

  const capitals = (sim.settlements || [])
    .filter((t) => t.archetype === "planned_capital")
    .map((t) => {
      const en = empNameById.get(t.empireId) || uiText("Empire");
      return {
        name: t.name,
        kind: "capital",
        archetype: t.archetype,
        empire_name: en,
        lat: t.lat,
        lon: t.lon,
        pop: t.population || 0,
        peak_pop: t.peakPop || t.population || 0,
        founded_sim_year: t.foundedYear ?? 0,
        note: uiText("Capital of {empire} · population {pop}", { empire: en, pop: fmt(t.population || 0) }),
        gi: t.gi,
      };
    });

  const prov = (sim.settlements || [])
    .filter((t) => t.isProvincialCapital && t.archetype !== "planned_capital")
    .map((t) => {
      const en = empNameById.get(t.empireId) || uiText("Empire");
      return {
        name: t.name,
        kind: "provincial_capital",
        archetype: t.archetype,
        empire_name: en,
        lat: t.lat,
        lon: t.lon,
        pop: t.population || 0,
        peak_pop: t.peakPop || t.population || 0,
        founded_sim_year: t.foundedYear ?? 0,
        note: uiText("Provincial capital of {empire} · population {pop}", { empire: en, pop: fmt(t.population || 0) }),
        gi: t.gi,
      };
    });

  const pois = (sim.pois || [])
    .filter((p) => p.status === "completed")
    .map((p) => {
      const en = empNameById.get(p.empId) || uiText("Empire");
      const ll = (Number.isFinite(p.lat) && Number.isFinite(p.lon)) ? { lat: p.lat, lon: p.lon } : sim.pixelToLatLon(p.x, p.y);
      const pMeta = POI_TYPES[p.type] || { name: p.type || "Wonder" };
      return {
        name: p.name,
        kind: "poi",
        archetype: p.type || "poi",
        empire_name: en,
        lat: ll.lat,
        lon: ll.lon,
        pop: 0,
        peak_pop: 0,
        founded_sim_year: p.startedYear ?? 0,
        note: uiText("{kind} ({empire}, built in {year})", { kind: pMeta.name ? uiText(pMeta.name) : uiText("Wonder"), empire: en, year: formatWorldYear(p.completedYear ?? p.startedYear ?? 0) }),
        gi: `poi:${p.id}`,
      };
    });

  const ruins = (sim.ruins || [])
    .filter((r) => (r.peakPop || 0) >= 2000)
    .map((r) => {
      const ll = (Number.isFinite(r.lat) && Number.isFinite(r.lon)) ? { lat: r.lat, lon: r.lon } : sim.pixelToLatLon(r.x, r.y);
      return {
        name: r.name || uiText("Ancient ruins"),
        kind: "ruin",
        archetype: r.archetype || "ruin",
        empire_name: "",
        lat: ll.lat,
        lon: ll.lon,
        pop: 0,
        peak_pop: Math.round(r.peakPop || 0),
        founded_sim_year: r.foundedYear ?? 0,
        died_sim_year: r.diedYear ?? sim.year,
        note: uiText("Ruins (peak population {pop}, fell in {year})", { pop: fmt(Math.round(r.peakPop || 0)), year: formatWorldYear(r.diedYear ?? sim.year) }),
        gi: `ruin:${r.id}`,
      };
    });

  const towns = (sim.settlements || [])
    .filter((t) => t.archetype !== "planned_capital" && !t.isProvincialCapital && (t.population || 0) >= 5000)
    .map((t) => {
      const en = empNameById.get(t.empireId) || uiText("Empire");
      const archName = ARCHETYPE_META[t.archetype]?.name ? uiText(ARCHETYPE_META[t.archetype].name) : (t.archetype || uiText("Town"));
      return {
        name: t.name,
        kind: "settlement",
        archetype: t.archetype,
        empire_name: en,
        lat: t.lat,
        lon: t.lon,
        pop: t.population || 0,
        peak_pop: t.peakPop || t.population || 0,
        founded_sim_year: t.foundedYear ?? 0,
        note: uiText("{kind} in {empire} · population {pop}", { kind: archName, empire: en, pop: fmt(t.population || 0) }),
        gi: t.gi,
      };
    });

  return { capitals, prov, pois, ruins, towns };
}

function getSelectedCommitPins() {
  const b = buildCommitPinBuckets();
  const out = [];
  const seen = new Set();
  const addList = (arr) => {
    for (const item of arr) {
      const k = `${item.kind}:${item.gi}`;
      if (seen.has(k)) continue;
      seen.add(k);
      out.push(item);
    }
  };
  if ($("pin-cat-capitals")?.checked) addList(b.capitals);
  if ($("pin-cat-prov")?.checked) addList(b.prov);
  if ($("pin-cat-pois")?.checked) addList(b.pois);
  if ($("pin-cat-ruins")?.checked) addList(b.ruins);
  if ($("pin-cat-towns")?.checked) addList(b.towns);
  return { buckets: b, selected: out };
}

function refreshCommitModalCounts() {
  const sim = state.sim;
  if (!sim) return;
  const { buckets, selected } = getSelectedCommitPins();
  // The run has one Chronicle plus a page for each empire and each
  // distinct pinned place. The shared vault index is outside this run.
  const pages = 1 + (sim.empires || []).length + selected.length;
  $("commit-page-count").textContent = uiText("{count} pages", { count: pages });
  if ($("lbl-pin-capitals")) $("lbl-pin-capitals").textContent = uiText("Capitals ★ ({count})", { count: buckets.capitals.length });
  if ($("lbl-pin-prov")) $("lbl-pin-prov").textContent = uiText("Provincial capitals ◈ ({count})", { count: buckets.prov.length });
  if ($("lbl-pin-pois")) $("lbl-pin-pois").textContent = uiText("Finished great works ✦ ({count})", { count: buckets.pois.length });
  if ($("lbl-pin-ruins")) $("lbl-pin-ruins").textContent = uiText("Notable ruins ☠ ({count})", { count: buckets.ruins.length });
  if ($("lbl-pin-towns")) $("lbl-pin-towns").textContent = uiText("Towns of {min} people or more ({count})", { min: fmt(5000), count: buckets.towns.length });

  const existing = state.vaultMeta?.existing_pins || 0;
  const maxPins = state.vaultMeta?.max_pins || 200;
  // Match the Compendium's Unicode slug. The original title also covers
  // device names and other stems the server makes safe for Windows.
  const title = String($("commit-title-input")?.value || "").trim().normalize("NFC");
  const stem = title.toLowerCase().normalize("NFC")
    .replace(/[^\p{L}\p{N}_-]+/gu, "-").replace(/-+/g, "-").replace(/^[-_]+|[-_]+$/g, "");
  const slug = Array.from(stem).slice(0, 56).join("").replace(/[-_]+$/g, "");
  const existingVault = (state.vaultMeta?.vaults || []).find(v =>
    v.run_slug === slug || v.run_title?.normalize("NFC") === title);
  const replacedPins = existingVault ? (Number(existingVault.pin_count) || 0) : 0;
  const totalAfter = Math.max(0, existing - replacedPins) + selected.length;
  const budgetEl = $("commit-pin-budget");
  if (budgetEl) {
    budgetEl.textContent = existingVault
      ? uiText("Pins: ↻ {count} · {total} of {max}", { count: selected.length, total: totalAfter, max: maxPins })
      : uiText("Pins: +{count} · {total} of {max}", { count: selected.length, total: totalAfter, max: maxPins });
    budgetEl.style.color = totalAfter > maxPins ? "var(--es-danger)" : "var(--es-ok)";
    budgetEl.style.borderColor = totalAfter > maxPins ? "var(--es-danger)" : "var(--es-line-strong)";
  }

  const allEvents = getFilteredChronicle();
  const pinnedEvents = (sim.chronicle || []).filter((ev) => state.pinnedEventKeys.has(eventPinKey(ev)));
  if ($("commit-ev-pinned-lbl")) $("commit-ev-pinned-lbl").textContent = uiText("Pinned events only ({count} ★)", { count: pinnedEvents.length });
  if ($("commit-ev-all-lbl")) $("commit-ev-all-lbl").textContent = uiText("Every event the chronicle filter shows ({count})", { count: allEvents.length });

  if ($("commit-span-preview")) {
    const calName = !state.epoch.calendarName || state.epoch.calendarName === "Custom" ? uiText("Custom era") : state.epoch.calendarName;
    $("commit-span-preview").textContent = uiText("Simulation year 0 is {start} ({calendar}). The run covers {start} to {end} ({years} simulated years).", {
      start: formatWorldYear(0),
      calendar: calName,
      end: formatWorldYear(sim.year),
      years: fmt(sim.year),
    });
  }
}

let commitOpener;
async function openCommitLoreModal() {
  if (!state.sim || !state.worldId) {
    setStatus(uiText("Load a world and run the simulation before saving it to the world."));
    return;
  }
  const modal = $("commit-lore-modal");
  if (!modal) return;
  commitOpener = document.activeElement;
  if (state.running) {
    state.running = false;
    syncPlayButton();
    postWorker({ type: "setRunning", running: false });
  }
  if ($("commit-result-msg")) {
    $("commit-result-msg").style.display = "none";
    $("commit-result-msg").textContent = "";
  }
  try {
    const lore = await fetchJson(`/api/worlds/${encodeURIComponent(state.worldId)}/empire-lore`);
    state.vaultMeta = lore || state.vaultMeta;
  } catch {}

  const mapSel = $("commit-map-select");
  if (mapSel) {
    const rMaps = state.vaultMeta?.regional_maps || {};
    mapSel.innerHTML = `<option value="">${escapeHtml(uiText("The world map and every regional map"))}</option>`;
    for (const [mid, mtitle] of Object.entries(rMaps)) {
      const opt = document.createElement("option");
      opt.value = mid;
      opt.textContent = uiText("Regional map: {name}", { name: mtitle });
      mapSel.appendChild(opt);
    }
  }

  const regionObj = state.regions.find((r) => String(r.number) === String(state.regionId));
  const regLabel = regionObj ? regionObj.name : (worldName() || uiText("Region"));
  const titleEl = $("commit-title-input");
  if (titleEl && !titleEl.value.trim()) {
    const title = uiText("Empires of {region} ({from} to {to})", { region: regLabel, from: formatWorldYear(0), to: formatWorldYear(state.sim.year) });
    const taken = new Set((state.vaultMeta?.vaults || []).map(v => v.run_title));
    let number = 1;
    while (taken.has(number > 1 ? `${title} ${number}` : title)) number += 1;
    titleEl.value = number > 1 ? `${title} ${number}` : title;
  }
  refreshCommitModalCounts();
  modal.style.display = "flex";
  $("commit-title-input").focus();
}

function closeCommitLoreModal() {
  const modal = $("commit-lore-modal");
  if (modal) modal.style.display = "none";
  commitOpener?.focus();
  commitOpener = null;
}

async function executeCommitToWorld() {
  const sim = state.sim;
  if (!sim || !state.worldId) return;
  const msgEl = $("commit-result-msg");
  const btn = $("btn-commit-confirm");
  const runTitle = String($("commit-title-input")?.value || "").trim() || uiText("Empires of {region}", { region: worldName() });
  const scopeRadio = document.querySelector('input[name="commit-ev-scope"]:checked')?.value || "filtered";
  const eventsRaw = scopeRadio === "pinned"
    ? (sim.chronicle || []).filter((ev) => state.pinnedEventKeys.has(eventPinKey(ev)))
    : getFilteredChronicle();

  const { selected: selectedPins } = getSelectedCommitPins();
  const regionObj = state.regions.find((r) => String(r.number) === String(state.regionId));
  const regionLabel = regionObj ? regionObj.name : `${state.center.lat.toFixed(1)}°, ${state.center.lon.toFixed(1)}° (${state.simSpanKm} km)`;
  const mapId = $("commit-map-select")?.value || "";

  const empires = (sim.empires || []).map((e) => {
    const ownTowns = (sim.settlements || []).filter((t) => t.empireId === e.id);
    const capTown = ownTowns.find((t) => t.archetype === "planned_capital");
    const totPop = ownTowns.reduce((s, t) => s + (t.population || 0), 0);
    const govMeta = GOVERNANCE_TYPES[e.governance || "chiefdom"] || GOVERNANCE_TYPES.chiefdom;
    const tierMeta = TECH_TIERS[e.techTier || 0] || TECH_TIERS[0];
    return {
      id: e.id,
      name: e.name,
      governance: e.governance || "chiefdom",
      governance_name: govMeta.name,
      temperament: e.temperament || "Neutral",
      tech_tier: e.techTier || 0,
      tech_name: tierMeta.name,
      ethos: e.ethos || [],
      ruler: e.ruler || null,
      reign_history: e.reignHistory || [],
      pop: totPop,
      towns: ownTowns.length,
      capital_name: capTown?.name || uiText("Capital"),
    };
  });

  const events = eventsRaw.map((ev) => {
    const ll = sim.pixelToLatLon(ev.x, ev.y);
    return {
      sim_year: Math.round(ev.year || 0),
      world_year: worldYear(ev.year || 0),
      kind: ev.kind || "event",
      title: ev.title || "",
      lat: ll.lat,
      lon: ll.lon,
    };
  });

  const payload = {
    language: interfaceLanguage(),
    run_title: runTitle,
    region_label: regionLabel,
    map_id: mapId,
    epoch: {
      ...calendarEpoch(),
      sim_year: Math.round(sim.year || 0),
    },
    empires,
    events,
    pins: selectedPins.map(pin => ({
      ...pin,
      archetype_name: (pin.kind === "poi" ? POI_TYPES : ARCHETYPE_META)[pin.archetype]?.name,
    })),
  };

  if (btn) btn.disabled = true;
  try {
    const res = await fetch(`/api/worlds/${encodeURIComponent(state.worldId)}/empire-lore`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Atlas-Session": sessionToken(),
      },
      body: JSON.stringify(payload),
    });
    const out = await res.json();
    if (!res.ok) throw new Error(out.error || `HTTP ${res.status}`);
    if (msgEl) {
      msgEl.style.display = "block";
      msgEl.style.borderColor = "var(--es-ok)";
      msgEl.style.background = "var(--es-raised)";
      msgEl.style.color = "var(--es-ok)";
      msgEl.textContent = uiText("Saved: empire pages {empires}, place pages {places}, new pins {pins} ({total} of {max} in the world). The chronicle is in {path}.", {
        empires: out.empires_written,
        places: out.locations_written,
        pins: out.pins_added,
        total: out.pins_total,
        max: out.max_pins,
        path: out.chronicle_path,
      });
      if (Array.isArray(out.pages_left) && out.pages_left.length) {
        msgEl.textContent += " " + uiText("These empire pages were left because they were edited: {pages}.", {
          pages: out.pages_left.join(", "),
        });
      }
    }
    setStatus(uiText("Saved {title} to the world, with its Compendium pages. New pins: {pins}.", { title: runTitle, pins: out.pins_added }));
    await loadWorldCalendarAndVaults(state.worldId);
    refreshCommitModalCounts();
  } catch (err) {
    if (msgEl) {
      msgEl.style.display = "block";
      msgEl.style.borderColor = "var(--es-danger)";
      msgEl.style.background = "var(--es-raised)";
      msgEl.style.color = "var(--es-danger)";
      msgEl.textContent = uiText("Could not save to the world: {message}", { message: err.message });
    }
  } finally {
    if (btn) btn.disabled = false;
  }
}

init();

// The page stays loaded while the author works elsewhere in CartoVox
// (web/embedded-pages.js keepAlive), so a running simulation pauses while its
// frame is hidden and carries on when it is shown again.
function frameHidden() {
  if (document.hidden) return true;
  try {
    const host = window.frameElement;
    return Boolean(host && host.getClientRects().length === 0);
  } catch {
    return false;
  }
}
setInterval(() => {
  const hidden = frameHidden();
  const resumed = frameIsHidden && !hidden;
  frameIsHidden = hidden;
  if (resumed) requestDraw();
  if (hidden && state.running && !pausedWhileHidden && state.worker) {
    pausedWhileHidden = true;
    postWorker({ type: "setRunning", running: false });
  } else if (!hidden && pausedWhileHidden) {
    pausedWhileHidden = false;
    if (state.running) postWorker({ type: "setRunning", running: true });
  }
}, 1000);
