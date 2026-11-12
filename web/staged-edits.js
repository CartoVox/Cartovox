/* CartoVox — edits staged while a world is still being built.

   A Full build takes minutes. Its early stages exist long before the world is
   saved: the relief as soon as the plates settle, climate and biomes a little
   later. `build-workbench.js` lets an author start work on those stages; this
   module is the part that has to be right about what that work is.

   Staged edits are a queue, not a change. Nothing here reaches the running
   build: the job keeps computing exactly what it was asked to, and the edits
   wait in the browser until the world is saved, when they are handed to the
   Sculptor as ordinary pending edits -- the same review, the same Apply &
   re-simulate. A build that is cancelled or fails does not take them with
   it: the queue belongs to the author, not to the job, and the next build
   takes it over. A build that finishes keeps its queue for that world alone.

   What can be staged is deliberately narrow. Terrain edits and story pins are
   records made of a position and a few numbers, so they mean the same thing
   on the relief tectonics left as on the saved world. Towns, realms, rivers,
   names and lore are not: they do not exist until the end of the build, and
   an editor for something that does not exist yet would be an editor full of
   controls that fail. `availability()` says so in words.

   Pure functions and a small queue over a Storage-like object, so the rules
   can be tested without a browser. */
(function attachAtlasStagedEdits(root, factory) {
  'use strict';
  const api = Object.freeze(factory(root));
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasStagedEdits = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function stagedEdits(root) {
  'use strict';
  // A figure from toFixed in the reader's decimal mark (web/formatting.js).
  const decimalText = figure => globalThis.AtlasFormatting?.localDecimal?.(figure) ?? figure;

  const STORAGE_KEY = 'cartovox.stagedEdits.v1';
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const SCHEMA_VERSION = 2;
  /* The two kinds of edit whose meaning does not depend on anything the
     build has yet to decide. */
  const BUCKETS = Object.freeze(['elevation_nudges', 'custom_pois']);
  /* The painted-stroke cap: a queue is re-applied by every later rebuild,
     so it stays a list an author can read. */
  const MAX_STAGED = 160;

  /* The stages a build reports, in the order it reaches them. */
  const STAGES = Object.freeze(['relief', 'biomes']);

  function finite(value) {
    const number = Number(value);
    return Number.isFinite(number) ? number : null;
  }

  function plural(count, one, many = `${one}s`) {
    return `${count} ${count === 1 ? one : many}`;
  }

  function newId() {
    const random = Math.random().toString(36).slice(2, 10).padEnd(8, '0');
    return `edit_staged_${Date.now().toString(36)}_${random}`;
  }

  /** Check one edit before it is queued; answers the reason it cannot be. */
  function problem(bucket, value) {
    if (!BUCKETS.includes(bucket)) {
      return 'Only terrain edits and story pins can be staged while a world builds.';
    }
    if (!value || typeof value !== 'object') return 'An edit must be a record.';
    const lat = finite(value.lat);
    const lon = finite(value.lon);
    if (lat === null || lon === null || Math.abs(lat) > 90 || Math.abs(lon) > 180) {
      return 'An edit needs a place on the map.';
    }
    if (bucket === 'custom_pois' && !String(value.name || '').trim()) {
      return 'A story pin needs a name.';
    }
    if (bucket === 'elevation_nudges') {
      const radius = finite(value.radius_km);
      if (radius === null || radius <= 0) return 'A terrain edit needs a size.';
    }
    return null;
  }

  /** A short plain description of one staged edit, for the list. */
  function describe(edit) {
    const value = edit?.value || {};
    const where = `${decimalText(Math.abs(Number(value.lat)).toFixed(1))}°${Number(value.lat) >= 0 ? 'N' : 'S'} `
      + `${decimalText(Math.abs(Number(value.lon)).toFixed(1))}°${Number(value.lon) >= 0 ? 'E' : 'W'}`;
    if (edit?.bucket === 'custom_pois') return `Story pin “${value.name}” at ${where}`;
    const kind = edit?.label || value.mode || 'terrain edit';
    const size = finite(value.radius_km);
    const change = finite(value.delta_m);
    return `${kind[0].toUpperCase()}${kind.slice(1)} at ${where}`
      + (size ? `, ${Math.round(size)} km across` : '')
      + (change ? `, ${Math.round(Math.abs(change)) ? (change > 0 ? '+' : '−') : ''}${Math.round(Math.abs(change))} m` : '');
  }

  /* How the queue will be applied once the world is saved, in the words the
     rebuild planner (world/edit_plan.py) uses. A story pin is read after the
     simulation (world/stage_checkpoint.py leaves `custom_pois` out of the
     simulation's inputs), so a batch of pins alone can resume from the saved
     simulation; any terrain edit changes the ground everything downstream
     reads, so the simulation runs again. The Sculptor's own review measures
     the real batch before anything starts; this is the promise made before
     that review, and tests/test_build_workbench.py holds it to the planner. */
  function plan(edits) {
    const list = Array.isArray(edits) ? edits : [];
    const terrain = list.filter(edit => edit.bucket === 'elevation_nudges').length;
    const pins = list.filter(edit => edit.bucket === 'custom_pois').length;
    const total = terrain + pins;
    if (!total) {
      return { total, terrain, pins, path: 'none',
        text: 'Nothing staged. Edits you stage here wait until the world is saved; the build itself is never changed.' };
    }
    const parts = [];
    if (terrain) parts.push(plural(terrain, 'terrain edit'));
    if (pins) parts.push(plural(pins, 'story pin'));
    const what = parts.join(' and ');
    if (!terrain) {
      return { total, terrain, pins, path: 'resume',
        text: `${what} staged. Pins are read after the simulation, so applying them can resume from the saved simulation rather than run it again.` };
    }
    return { total, terrain, pins, path: 'resimulation',
      text: `${what} staged. Terrain changes what climate, rivers and life are built on, so applying ${total === 1 ? 'it' : 'them'} re-simulates the world once it is saved.` };
  }

  /* What an author can do at each point of the build, and why not when they
     cannot. Every row is shown whether or not it is available: a missing
     control reads as a broken one, a row that says "not yet, because" does
     not. */
  function availability(stages, status = 'running') {
    const have = new Set(Array.isArray(stages) ? stages : []);
    const saved = status === 'completed';
    const relief = saved || have.has('relief');
    const biomes = saved || have.has('biomes');
    const stopped = status === 'failed' || status === 'cancelled';
    const later = saved ? t('The world is saved: use the Sculptor and the editors.')
      : stopped ? t('This build stopped before it got there.') : null;
    return [
      { key: 'terrain', title: t('Shape terrain'), ready: relief && !saved,
        text: saved ? later : relief
          ? t('Raise, lower, plateaus, ridges and islands are staged over the relief the rebuild starts from, and applied once the world is saved.')
          : stopped ? later : t('Waiting for the plates to settle.') },
      { key: 'pins', title: t('Place story pins'), ready: relief && !saved,
        text: saved ? later : relief
          ? t('Staged with the terrain; pins alone apply without running the simulation again.')
          : stopped ? later : t('Waiting for the land to exist.') },
      { key: 'inspect', title: t('Inspect heights and measure distances'), ready: relief,
        text: relief ? t('Heights are as the plates left them: before erosion, ice and any edits.')
          : stopped ? later : t('Waiting for the land to exist.') },
      { key: 'climate', title: t('Read climate and biomes'), ready: biomes,
        text: biomes ? t('Mean temperature, yearly rain and the biome of any cell.')
          : stopped ? later : t('After rainfall and temperature are solved.') },
      { key: 'towns', title: t('Found or move towns, draw realms and roads'), ready: saved,
        text: saved
          ? t('In the Sculptor: Settlement places a town, Realm traces a border, Road draws a road, and Select moves or removes a town, a road or a realm. Realms & settlements on the world dashboard chooses which ones the world invents, roads and sea lanes too, and Clear generated realms (there or at the top of the Realm tool) keeps the towns and leaves the realms to you. Each rebuilds from the peoples onward; the terrain stays as it is.')
          : later || t('Towns, roads and realms are placed near the end of the build. Their editors open when the world is saved.') },
      { key: 'features', title: t('Keep or remove rivers, lakes and other features'), ready: false,
        text: later || t('Features are named and numbered only when the world is saved; there is nothing to point at yet.') },
      { key: 'lore', title: t('Edit names, lore and the dossier'), ready: false,
        text: later || t('Written last. Editing them before they exist is not possible.') },
      { key: 'advisor', title: t('The Planet Advisor’s verdict'), ready: saved,
        text: saved ? t('Open it from the map tools.')
          : t('It checks every system against the others, so it needs the finished world. A partial reading of the stages so far is shown here.') },
    ];
  }

  /* The queue itself, kept in local storage so it outlives the build that
     was running when it was made -- and a reload, and a cancelled run.

     Every queue belongs to one build (`owner`, the world id the build is
     saving). A queue whose build was cancelled or failed is carried to the
     next build that starts, as promised; a queue whose build finished is that
     world's, and is offered only when that world is the one just saved --
     never on the next new world, which never had those edits staged over it.
     A queue made before any build was named (owner null) is carried like a
     cancelled one. All queues live in one record, so a build that is not the
     one on screen keeps its edits without the other leaking into it. */
  const CARRIED = Object.freeze(['cancelled', 'failed']);
  /* Finished-but-unapplied queues of earlier worlds are kept, but not
     forever: the oldest go first. */
  const MAX_QUEUES = 8;

  function createQueue(options = {}) {
    const storage = options.storage || null;
    const prepare = typeof options.prepare === 'function' ? options.prepare : null;
    const now = typeof options.now === 'function' ? options.now : () => Date.now();
    let queues = [];
    let current = null;

    function clean(record) {
      if (!record || typeof record !== 'object' || !Array.isArray(record.edits)) return null;
      const owner = typeof record.owner === 'string' && record.owner ? record.owner : null;
      const origin = record.origin && typeof record.origin === 'object'
        ? { world_id: record.origin.world_id || null, seed: record.origin.seed ?? null } : null;
      return {
        owner, origin,
        outcome: typeof record.outcome === 'string' ? record.outcome : null,
        edits: record.edits.filter(edit => !problem(edit?.bucket, edit?.value)),
      };
    }

    function read() {
      try {
        const saved = storage ? JSON.parse(storage.getItem(STORAGE_KEY) || 'null') : null;
        queues = saved && saved.schema_version === SCHEMA_VERSION && Array.isArray(saved.queues)
          ? saved.queues.map(clean).filter(queue => queue && queue.edits.length) : [];
      } catch (_) {
        // A damaged record is not worth an error: start with no queue.
        queues = [];
      }
      return api;
    }

    function latest(queue) {
      return queue.edits.reduce((top, edit) => Math.max(top, Number(edit.staged_at) || 0), 0);
    }

    function write() {
      queues = queues.filter(queue => queue.edits.length || queue.owner === current);
      const kept = queues.filter(queue => queue.edits.length);
      if (kept.length > MAX_QUEUES) {
        const drop = new Set(kept.filter(queue => queue.owner !== current)
          .sort((a, b) => latest(a) - latest(b))
          .slice(0, kept.length - MAX_QUEUES));
        queues = queues.filter(queue => !drop.has(queue));
      }
      try {
        if (!storage) return;
        const saved = queues.filter(queue => queue.edits.length);
        if (!saved.length) storage.removeItem(STORAGE_KEY);
        else storage.setItem(STORAGE_KEY, JSON.stringify({ schema_version: SCHEMA_VERSION, queues: saved }));
      } catch (_) {
        // Private browsing may refuse storage; the queue still holds in memory.
      }
    }

    function active() { return queues.find(queue => queue.owner === current) || null; }
    function edits() { return active()?.edits || []; }

    function list() { return edits().map(edit => ({ ...edit, value: { ...edit.value } })); }
    function count() { return edits().length; }

    /** The build now running is `origin.world_id`: its queue becomes the one
        shown, and a queue left by a cancelled or failed build (or staged
        before any build was named) joins it. Where the edits began is kept:
        a queue carried from a cancelled build still says where it started. */
    function bind(origin) {
      const worldId = origin && typeof origin === 'object' ? origin.world_id || null : null;
      if (!worldId) return active()?.origin || null;
      current = worldId;
      let mine = active();
      const carried = queues.filter(queue => queue !== mine && queue.edits.length
        && (queue.owner === null || CARRIED.includes(queue.outcome)));
      // The build polls every second; only a change is written.
      if (mine && mine.outcome === null && !carried.length) return mine.origin;
      if (!mine) {
        mine = { owner: worldId,
          origin: carried[0]?.origin || { world_id: worldId, seed: origin.seed ?? null },
          outcome: null, edits: [] };
        queues.push(mine);
      }
      mine.outcome = null;
      if (carried.length) {
        const seen = new Set(mine.edits.map(edit => edit.value.id));
        for (const queue of carried) {
          for (const edit of queue.edits) {
            if (seen.has(edit.value.id) || mine.edits.length >= MAX_STAGED) continue;
            seen.add(edit.value.id);
            mine.edits.push(edit);
          }
        }
        queues = queues.filter(queue => !carried.includes(queue));
      }
      write();
      return mine.origin;
    }

    /** The build `worldId` ended: 'completed' keeps its queue for that world
        alone; 'cancelled' or 'failed' lets the next build take it. */
    function settle(worldId, outcome) {
      if (!worldId) return null;
      current = worldId;
      const mine = active();
      if (mine && mine.outcome !== outcome) {
        mine.outcome = outcome || null;
        write();
      }
      return mine?.outcome || null;
    }

    /** Builds other than the current one whose queues never heard how they
        ended (the page was closed or reloaded before they did). */
    function unsettled() {
      return queues.filter(queue => queue.owner && queue.owner !== current
        && queue.outcome === null && queue.edits.length).map(queue => queue.owner);
    }

    /** Whether `worldId` has edits staged over its own build. */
    function belongsTo(worldId) {
      return Boolean(worldId) && queues.some(queue => queue.owner === worldId && queue.edits.length);
    }

    function add(bucket, value, meta = {}) {
      const reason = problem(bucket, value);
      if (reason) throw new Error(reason);
      if (count() >= MAX_STAGED) {
        throw new Error(t('At most {count} edits can be staged; apply these first.', { count: MAX_STAGED }));
      }
      let record = { ...value };
      if (prepare) record = prepare(bucket, record) || record;
      if (!record.id) record.id = newId();
      const edit = { bucket, value: record, stage: meta.stage || null,
        label: meta.label || null, staged_at: now() };
      let mine = active();
      if (!mine) {
        mine = { owner: current, origin: current ? { world_id: current, seed: null } : null,
          outcome: null, edits: [] };
        queues.push(mine);
      }
      mine.edits.push(edit);
      write();
      return { ...edit, value: { ...record } };
    }

    function remove(id) {
      const mine = active();
      if (!mine) return false;
      const before = mine.edits.length;
      mine.edits = mine.edits.filter(edit => edit.value.id !== id);
      if (mine.edits.length === before) return false;
      if (!mine.edits.length) queues = queues.filter(queue => queue !== mine);
      write();
      return true;
    }

    function clear() {
      const mine = active();
      if (!mine) return;
      queues = queues.filter(queue => queue !== mine);
      write();
    }

    /** Hand every edit over (to the Sculptor) and empty the queue. */
    function take() {
      const taken = list();
      clear();
      return taken;
    }

    /** The world `from` now lives under `to` (its folder took its name,
        world/world_move.py): its queue, and where the edits began, follow. */
    function rename(from, to) {
      if (!from || !to || from === to) return false;
      let changed = false;
      for (const queue of queues) {
        if (queue.owner === from) { queue.owner = to; changed = true; }
        if (queue.origin?.world_id === from) { queue.origin = { ...queue.origin, world_id: to }; changed = true; }
      }
      if (current === from) { current = to; changed = true; }
      if (changed) write();
      return changed;
    }

    const api = { read, list, count, add, remove, clear, take, bind, settle, belongsTo, unsettled, rename,
      owner: () => current, origin: () => active()?.origin || null,
      outcome: () => active()?.outcome || null, plan: () => plan(edits()) };
    return read();
  }

  return { STORAGE_KEY, SCHEMA_VERSION, BUCKETS, MAX_STAGED, STAGES,
    problem, describe, plan, availability, createQueue };
}));
