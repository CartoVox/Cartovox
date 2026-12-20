/**
 * Web Worker simulation loop for CartoVox Regional Empire Builder.
 * Keeps Physarum conductance & geopolitics decoupled from the 60fps canvas UI thread.
 */
import "./interface-language.js";
import { EmpireSlimeSim, setEngineMessages, uiText } from "./empire-sim-engine.js";

// The interface language the page speaks, loaded here once so the chronicle
// the engine writes reads in it (web/interface-language.js catalog()).
let loadedLanguage = "en";
async function loadLanguage(language) {
  const api = globalThis.AtlasInterfaceLanguage;
  const chosen = api ? api.normalize(language) : "en";
  if (chosen === loadedLanguage) return;
  if (chosen === "en" || !api) {
    setEngineMessages(null);
    loadedLanguage = "en";
    return;
  }
  try {
    const response = await fetch(`/locales/${chosen}.json`);
    if (!response.ok) throw new TypeError();
    const source = await response.text();
    if (source.length > 8 * 1024 * 1024) throw new RangeError();
    setEngineMessages(api.catalog(JSON.parse(source), chosen));
    loadedLanguage = chosen;
  } catch {
    setEngineMessages(null);
    loadedLanguage = "en";
  }
}

// The status line after a crisis from the Tinker, one whole sentence each.
function crisisStarted(kind) {
  if (kind === "plague") return uiText("Started a plague.");
  if (kind === "drought") return uiText("Started a drought.");
  if (kind === "bandit") return uiText("Started bandit raids.");
  if (kind === "civil") return uiText("Started a civil war.");
  if (kind === "rival") return uiText("Started a war between rivals.");
  return uiText("Started a natural disaster.");
}

let sim = null;
let rivers = [];
let running = true;
let speed = 0.4;
let stepCarry = 0;
let wantPheromone = false;
let lastEmitMs = 0;
const undoStack = [];
const redoStack = [];

// Undo keeps up to 25 steps within a memory budget: a snapshot holds two
// full-grid float layers (8 MB at 1024 x 1024), and the worker shares the
// author's memory with the rest of CartoVox on 8 GB machines.
const UNDO_STEPS = 25;
const UNDO_BYTES = 96 * 1024 * 1024;
const snapshotBytes = (snap) => (snap.infraMods?.byteLength || 0) + (snap.terrainPenalty?.byteLength || 0)
  + 256 * ((snap.chronicle?.length || 0) + (snap.historySeries?.length || 0));
function keepWithinBudget(stack) {
  let total = stack.reduce((sum, snap) => sum + snapshotBytes(snap), 0);
  while (stack.length > 1 && (stack.length > UNDO_STEPS || total > UNDO_BYTES)) {
    total -= snapshotBytes(stack.shift());
  }
}

function pushUndo() {
  if (!sim) return;
  undoStack.push(sim.captureSnapshot(rivers));
  keepWithinBudget(undoStack);
  redoStack.length = 0;
}

function emitFrame(extra = null, extraTransfer = null, fullSync = false) {
  if (!sim) return;
  const { payload, transfer } = sim.getRenderSnapshot(wantPheromone, fullSync);
  payload.canUndo = undoStack.length > 0;
  payload.canRedo = redoStack.length > 0;
  if (extra) Object.assign(payload, extra);
  if (extraTransfer) transfer.push(...extraTransfer);
  lastEmitMs = performance.now();
  self.postMessage({ type: "stateFrame", payload }, transfer);
}

// Messages are handled one after another, so an init that waits for its
// language still comes before the commands sent after it.
let clock = null;
function syncClock() {
  const active = running && sim?.empires.length;
  if (active && clock === null) clock = setInterval(tick, 16);
  if (!active && clock !== null) {
    clearInterval(clock);
    clock = null;
  }
}

let queue = Promise.resolve();
self.onmessage = (e) => {
  const msg = e.data || {};
  queue = queue.then(() => handle(msg)).catch((err) => {
    self.postMessage({ type: "workerError", message: String(err?.message || err) });
  }).finally(syncClock);
};

async function handle(msg) {
  const cmd = msg.type;

  if (cmd === "init" || cmd === "language") {
    // Don't advance the simulation in the previous language during a fetch.
    clearInterval(clock);
    clock = null;
    await loadLanguage(msg.language);
    if (cmd === "language") return;
    sim = new EmpireSlimeSim(msg.regionPayload);
    rivers = Array.isArray(msg.rivers) ? msg.rivers : [];
    if (rivers.length > 0) sim.rasterizeVectorRivers(rivers);
    if (msg.boundShape) sim.setBoundShape(msg.boundShape);
    if (msg.techMode != null) sim.setTechMode(msg.techMode);
    if (msg.pressureConfig) sim.setPressureConfig(msg.pressureConfig);
    wantPheromone = Boolean(msg.wantPheromone);
    running = msg.running !== undefined ? Boolean(msg.running) : true;
    if (Number.isFinite(msg.speed)) speed = msg.speed;
    stepCarry = 0;
    undoStack.length = 0;
    redoStack.length = 0;
    sim.areaResourcesDirty = true;
    emitFrame({ resetRivers: rivers }, null, true);
    return;
  }

  if (!sim) return;

  switch (cmd) {
    case "setRunning":
      running = Boolean(msg.running);
      emitFrame();
      break;
    case "setSpeed":
      if (Number.isFinite(msg.speed)) speed = msg.speed;
      break;
    case "setWantPheromone":
      wantPheromone = Boolean(msg.wantPheromone);
      emitFrame();
      break;
    case "setBoundShape":
      sim.setBoundShape(msg.shape);
      emitFrame();
      break;
    case "setTechMode":
      sim.setTechMode(msg.mode);
      emitFrame();
      break;
    case "setPressureConfig":
      sim.setPressureConfig(msg.config);
      emitFrame();
      break;
    case "stepN": {
      const n = Math.max(1, Math.min(64, Number(msg.n) || 8));
      running = false;
      for (let i = 0; i < n; i++) sim.step();
      sim.classifySettlements();
      emitFrame();
      break;
    }
    case "reset": {
      pushUndo();
      sim.reset();
      const tp = new Float32Array(sim.terrainPenalty);
      emitFrame({ terrainPenalty: tp, statusMsg: uiText("Simulation reset. Click land to place a capital.") }, [tp.buffer], true);
      break;
    }
    case "undo": {
      if (undoStack.length === 0) break;
      redoStack.push(sim.captureSnapshot(rivers));
      keepWithinBudget(redoStack);
      const snap = undoStack.pop();
      rivers = sim.restoreSnapshot(snap);
      sim.areaResourcesDirty = true;
      const tp = new Float32Array(sim.terrainPenalty);
      emitFrame({ resetRivers: rivers, terrainPenalty: tp, statusMsg: uiText("Undid the last action.") }, [tp.buffer], true);
      break;
    }
    case "redo": {
      if (redoStack.length === 0) break;
      undoStack.push(sim.captureSnapshot(rivers));
      keepWithinBudget(undoStack);
      const snap = redoStack.pop();
      rivers = sim.restoreSnapshot(snap);
      sim.areaResourcesDirty = true;
      const tp = new Float32Array(sim.terrainPenalty);
      emitFrame({ resetRivers: rivers, terrainPenalty: tp, statusMsg: uiText("Redid the action.") }, [tp.buffer], true);
      break;
    }
    case "addEmpire": {
      pushUndo();
      const emp = sim.addEmpire(msg.px, msg.py);
      if (!emp) undoStack.pop();
      emitFrame({ actionResult: { cmd, empId: emp ? emp.id : null, empName: emp ? emp.name : null } });
      break;
    }
    case "removeEmpire":
      pushUndo();
      sim.removeEmpire(msg.empId);
      emitFrame({ statusMsg: uiText("Deleted the capital and removed its empire.") });
      break;
    case "seedNaturalCradles": {
      pushUndo();
      if (msg.resetIfFull && sim.empires.length >= 6) sim.reset();
      const seeded = sim.seedNaturalCradles(msg.count ?? null);
      emitFrame({ statusMsg: uiText("Natural civilization cradles seeded: {count}", { count: seeded.length }) });
      break;
    }
    case "importVaultLandmarks": {
      pushUndo();
      const res = sim.importVaultLandmarks(msg.landmarks || [], msg.mode || "ruins");
      emitFrame({
        statusMsg: uiText("Imported sites from earlier eras (capitals: {capitals}, ruins: {ruins}).", { capitals: res.capitalsAdded, ruins: res.ruinsAdded }),
      });
      break;
    }
    case "stampSite":
      pushUndo();
      sim.stampSite(msg.px, msg.py, msg.kind);
      emitFrame();
      break;
    case "addInfraCut":
      pushUndo();
      sim.addInfraCut(msg.px, msg.py);
      emitFrame();
      break;
    case "addResourceNode": {
      pushUndo();
      const node = sim.addResourceNode(msg.px, msg.py, msg.kind);
      emitFrame({ selectedNodeId: node ? node.id : null, statusMsg: node ? uiText("Placed {resource}.", { resource: node.label }) : "" });
      break;
    }
    case "moveResourceNode":
      if (msg.recordUndo) pushUndo();
      sim.moveResourceNode(msg.nodeId, msg.px, msg.py);
      emitFrame();
      break;
    case "moveCapital": {
      const prevSnap = msg.recordUndo ? sim.captureSnapshot(rivers) : null;
      const ok = sim.moveCapital(msg.empId, msg.px, msg.py);
      if (ok && prevSnap) {
        undoStack.push(prevSnap);
        keepWithinBudget(undoStack);
        redoStack.length = 0;
      }
      const emp = sim.empires.find((e) => e.id === msg.empId);
      const capTown = ok && emp ? sim.settlements.find((t) => t.gi === emp.capital.gi && t.empireId === emp.id) : null;
      emitFrame({
        actionResult: ok && capTown ? { cmd: "moveCapital", empId: msg.empId, newGi: capTown.gi } : null,
        statusMsg: ok
          ? (capTown?.name
            ? uiText("Moved the capital of {empire} to {town}.", { empire: emp?.name || uiText("Empire"), town: capTown.name })
            : uiText("Moved the capital of {empire}.", { empire: emp?.name || uiText("Empire") }))
          : uiText("A capital must be placed on land, not on sea or a lake."),
      });
      break;
    }
    case "removeResourceNode":
      pushUndo();
      sim.removeResourceNode(msg.nodeId);
      emitFrame({ statusMsg: uiText("Deleted the resource node.") });
      break;
    case "rasterizeVectorRivers":
      if (msg.recordUndo) pushUndo();
      rivers = Array.isArray(msg.rivers) ? msg.rivers : [];
      sim.rasterizeVectorRivers(rivers);
      emitFrame();
      break;
    case "paintTerrainPenalty":
      if (msg.recordUndo) pushUndo();
      sim.paintTerrainPenalty(msg.px, msg.py, msg.radiusPx, msg.mult);
      if (msg.emit) emitFrame();
      break;
    case "triggerDisaster": {
      pushUndo();
      const started = sim.triggerDisaster(msg.kind, msg.px, msg.py);
      emitFrame({ statusMsg: crisisStarted(started) });
      break;
    }
    case "secedeTown": {
      pushUndo();
      const emp = sim.secedeTown(msg.townId, msg.opts || {});
      emitFrame({ statusMsg: emp ? uiText("Secession created {empire}.", { empire: emp.name }) : "" });
      break;
    }
    case "dismissSecession":
      if (msg.town) sim.dismissSecession(msg.town);
      emitFrame();
      break;
    case "charterProvincialCapital":
      pushUndo();
      sim.charterProvincialCapital(msg.town || msg.townId);
      emitFrame({ statusMsg: uiText("Chartered a provincial capital (regional unrest and overextension reduced).") });
      break;
    case "defectTown": {
      pushUndo();
      const dest = sim.defectTownToEmpire(msg.town || msg.townId, msg.targetEmpId, { reason: uiText("seceded to a rival") });
      emitFrame({ statusMsg: dest ? uiText("Town defected to {empire}.", { empire: dest.name }) : uiText("No neighboring rival empire is in reach to defect to.") });
      break;
    }
    case "mergeEmpires": {
      pushUndo();
      const merged = sim.mergeEmpires(msg.seniorId, msg.juniorId, { reason: uiText("provincial federation") });
      emitFrame({
        statusMsg: merged
          ? uiText("Unified into {empire} (provincial capital chartered, empire slot freed).", { empire: merged.name })
          : uiText("Unable to unify those empires."),
      });
      break;
    }
    case "negotiateTownRelief":
      pushUndo();
      sim.negotiateTownRelief(msg.empId, msg.gi);
      emitFrame({ statusMsg: uiText("Granted a charter and relief; regional unrest lowered.") });
      break;
    case "resolveOrganization":
      pushUndo();
      sim.resolveOrganization(msg.orgId, msg.action);
      emitFrame();
      break;
    case "renameEntity":
      sim.renameEntity(msg.entityId, msg.newName);
      emitFrame({ statusMsg: uiText("Renamed to {name}.", { name: msg.newName }) }, null, true);
      break;
    case "inspectCell": {
      const info = sim.inspectCell(msg.px, msg.py);
      self.postMessage({ type: "inspectCellResult", reqId: msg.reqId, info });
      break;
    }
  }
}

function tick() {
  if (!sim || !running || sim.empires.length === 0) return syncClock();
  stepCarry += speed;
  let stepped = false;
  const tStart = performance.now();
  while (stepCarry >= 1.0) {
    sim.step();
    stepCarry -= 1.0;
    stepped = true;
    if (performance.now() - tStart >= 14.0) {
      stepCarry = Math.min(stepCarry, 4.0);
      break;
    }
  }
  if (stepped && performance.now() - lastEmitMs >= 50.0) {
    emitFrame();
  }
}
