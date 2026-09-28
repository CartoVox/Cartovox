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
   that finishes offers them again.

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

  const STORAGE_KEY = 'cartovox.stagedEdits.v1';
  const SCHEMA_VERSION = 1;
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
    const where = `${Math.abs(Number(value.lat)).toFixed(1)}°${Number(value.lat) >= 0 ? 'N' : 'S'} `
      + `${Math.abs(Number(value.lon)).toFixed(1)}°${Number(value.lon) >= 0 ? 'E' : 'W'}`;
    if (edit?.bucket === 'custom_pois') return `Story pin “${value.name}” at ${where}`;
    const kind = edit?.label || value.mode || 'terrain edit';
    const size = finite(value.radius_km);
    const change = finite(value.delta_m);
    return `${kind[0].toUpperCase()}${kind.slice(1)} at ${where}`
      + (size ? `, ${Math.round(size)} km across` : '')
      + (change ? `, ${change > 0 ? '+' : '−'}${Math.round(Math.abs(change))} m` : '');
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
    const later = saved ? 'The world is saved: use the Sculptor and the editors.'
      : stopped ? 'This build stopped before it got there.' : null;
    return [
      { key: 'terrain', title: 'Shape terrain', ready: relief && !saved,
        text: saved ? later : relief
          ? 'Raise, lower, plateaus, ridges and islands are staged over the relief the rebuild starts from, and applied once the world is saved.'
          : stopped ? later : 'Waiting for the plates to settle.' },
      { key: 'pins', title: 'Place story pins', ready: relief && !saved,
        text: saved ? later : relief
          ? 'Staged with the terrain; pins alone apply without running the simulation again.'
          : stopped ? later : 'Waiting for the land to exist.' },
      { key: 'inspect', title: 'Inspect heights and measure distances', ready: relief,
        text: relief ? 'Heights are as the plates left them: before erosion, ice and any edits.'
          : stopped ? later : 'Waiting for the land to exist.' },
      { key: 'climate', title: 'Read climate and biomes', ready: biomes,
        text: biomes ? 'Mean temperature, yearly rain and the biome of any cell.'
          : stopped ? later : 'After rainfall and temperature are solved.' },
      { key: 'towns', title: 'Found or move towns, draw realms and roads', ready: false,
        text: later || 'Towns and realms are placed near the end of the build. Their editors open when the world is saved.' },
      { key: 'features', title: 'Keep or remove rivers, lakes and other features', ready: false,
        text: later || 'Features are named and numbered only when the world is saved; there is nothing to point at yet.' },
      { key: 'lore', title: 'Edit names, lore and the dossier', ready: false,
        text: later || 'Written last. Editing them before they exist is not possible.' },
      { key: 'advisor', title: 'The Planet Advisor’s verdict', ready: saved,
        text: saved ? 'Open it from the map tools.'
          : 'It checks every system against the others, so it needs the finished world. A partial reading of the stages so far is shown here.' },
    ];
  }

  /* The queue itself, kept in local storage so it outlives the build that
     was running when it was made -- and a reload, and a cancelled run. */
  function createQueue(options = {}) {
    const storage = options.storage || null;
    const prepare = typeof options.prepare === 'function' ? options.prepare : null;
    const now = typeof options.now === 'function' ? options.now : () => Date.now();
    let state = { schema_version: SCHEMA_VERSION, edits: [], origin: null };

    function read() {
      try {
        const saved = storage ? JSON.parse(storage.getItem(STORAGE_KEY) || 'null') : null;
        if (saved && Array.isArray(saved.edits)) {
          state = {
            schema_version: SCHEMA_VERSION,
            edits: saved.edits.filter(edit => !problem(edit?.bucket, edit?.value)),
            origin: saved.origin && typeof saved.origin === 'object' ? saved.origin : null,
          };
        }
      } catch (_) {
        // A damaged record is not worth an error: start an empty queue.
        state = { schema_version: SCHEMA_VERSION, edits: [], origin: null };
      }
      return api;
    }

    function write() {
      try {
        if (!storage) return;
        if (!state.edits.length) storage.removeItem(STORAGE_KEY);
        else storage.setItem(STORAGE_KEY, JSON.stringify(state));
      } catch (_) {
        // Private browsing may refuse storage; the queue still holds in memory.
      }
    }

    function list() { return state.edits.map(edit => ({ ...edit, value: { ...edit.value } })); }
    function count() { return state.edits.length; }

    /** Remember which build the edits were staged over (the first one wins:
        a queue kept from a cancelled build still says where it began). */
    function bind(origin) {
      if (!state.origin && origin && typeof origin === 'object') {
        state.origin = { world_id: origin.world_id || null, seed: origin.seed ?? null };
        write();
      }
      return state.origin;
    }

    function add(bucket, value, meta = {}) {
      const reason = problem(bucket, value);
      if (reason) throw new Error(reason);
      if (state.edits.length >= MAX_STAGED) {
        throw new Error(`At most ${MAX_STAGED} edits can be staged; apply these first.`);
      }
      let record = { ...value };
      if (prepare) record = prepare(bucket, record) || record;
      if (!record.id) record.id = newId();
      const edit = { bucket, value: record, stage: meta.stage || null,
        label: meta.label || null, staged_at: now() };
      state.edits.push(edit);
      write();
      return { ...edit, value: { ...record } };
    }

    function remove(id) {
      const before = state.edits.length;
      state.edits = state.edits.filter(edit => edit.value.id !== id);
      if (state.edits.length !== before) write();
      if (!state.edits.length) state.origin = null;
      return before !== state.edits.length;
    }

    function clear() {
      state.edits = [];
      state.origin = null;
      write();
    }

    /** Hand every edit over (to the Sculptor) and empty the queue. */
    function take() {
      const edits = list();
      clear();
      return edits;
    }

    const api = { read, list, count, add, remove, clear, take, bind,
      origin: () => state.origin, plan: () => plan(state.edits) };
    return read();
  }

  return { STORAGE_KEY, SCHEMA_VERSION, BUCKETS, MAX_STAGED, STAGES,
    problem, describe, plan, availability, createQueue };
}));
