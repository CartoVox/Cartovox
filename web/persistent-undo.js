/* Undo histories that outlive the page.

   Every editor keeps its undo and redo steps in memory. This keeps a copy of
   them in IndexedDB, one record per editor and document, so a reload or an
   app restart does not take them away. localStorage holds five megabytes and
   strings only; a crowded map's forty steps are tens of megabytes of objects
   that share most of their parts, which IndexedDB stores once.

   A record names the state of the document its newest step leads to: a saved
   revision, or a digest of a draft. It is handed back only while the
   document is still in that state. A history laid over a document that
   changed elsewhere (a server-side edit, another window, a rebuild) would
   undo edits nobody made here, so a record whose base no longer matches is
   discarded, and the editor says so quietly. */
(function (root, factory) {
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasPersistentUndo = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';
  // A figure from toFixed in the reader's decimal mark (web/formatting.js).
  const decimalText = figure => globalThis.AtlasFormatting?.localDecimal?.(figure) ?? figure;

  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const DB_NAME = 'cartovox-undo';
  const DB_VERSION = 1;
  // Steps and their document live apart from the small description of each
  // record, so measuring or pruning the store never reads a history back.
  const RECORDS = 'records';
  const INDEX = 'index';
  const MiB = 1024 * 1024;
  /* One document's history: as many steps as the editors keep in memory,
     and at most this many bytes; the oldest steps go first. */
  const LIMITS = Object.freeze({ steps: 40, bytes: 48 * MiB });
  /* Every history together. Past this the least recently kept records go
     whole, never the one just written. */
  const TOTAL_BYTES = 384 * MiB;
  const WRITE_DELAY_MS = 500;

  /* Roughly the bytes a value takes once stored. Each object is counted
     once however many steps hold it, which is what a store that keeps
     shared parts once will write. `seen` carries across calls so that
     neighbouring steps can be charged only for what they add. */
  function sizeOf(value, seen = new Set()) {
    let bytes = 0;
    const stack = [value];
    while (stack.length) {
      const item = stack.pop();
      if (item === null || item === undefined) { bytes += 1; continue; }
      const type = typeof item;
      if (type === 'string') { bytes += item.length + 4; continue; }
      if (type === 'number') { bytes += 9; continue; }
      if (type !== 'object') { bytes += 1; continue; }
      if (seen.has(item)) { bytes += 4; continue; }
      seen.add(item);
      if (ArrayBuffer.isView(item)) { bytes += item.byteLength + 16; continue; }
      if (item instanceof ArrayBuffer) { bytes += item.byteLength + 16; continue; }
      if (Array.isArray(item)) {
        bytes += 8;
        for (let i = 0; i < item.length; i++) stack.push(item[i]);
        continue;
      }
      bytes += 8;
      for (const key in item) {
        if (!Object.hasOwn(item, key)) continue;
        bytes += key.length + 2;
        stack.push(item[key]);
      }
    }
    return bytes;
  }

  /* The steps kept within the limits, dropping the oldest undo steps first
     and the farthest redo steps after them. The steps nearest the present
     are measured first, so a part shared along the stack is charged to the
     newest step that holds it and dropping an old step saves exactly what
     it was charged. `extra` is kept whatever happens (the document a
     history is replayed onto, say) and counts towards the bytes. */
  function trim(stacks = {}, limits = {}) {
    const steps = Math.max(0, Number(limits.steps ?? LIMITS.steps));
    const most = Math.max(0, Number(limits.bytes ?? LIMITS.bytes));
    const undo = Array.isArray(stacks.undo) ? stacks.undo.slice() : [];
    const redo = Array.isArray(stacks.redo) ? stacks.redo.slice() : [];
    const seen = new Set();
    let bytes = stacks.extra === undefined ? 0 : sizeOf(stacks.extra, seen);
    const undoCost = new Array(undo.length), redoCost = new Array(redo.length);
    for (let i = undo.length - 1; i >= 0; i--) { undoCost[i] = sizeOf(undo[i], seen); bytes += undoCost[i]; }
    for (let i = redo.length - 1; i >= 0; i--) { redoCost[i] = sizeOf(redo[i], seen); bytes += redoCost[i]; }
    let dropped = 0;
    while (undo.length && (undo.length + redo.length > steps || bytes > most)) {
      bytes -= undoCost.shift(); undo.shift(); dropped += 1;
    }
    while (redo.length && (redo.length > steps || bytes > most)) {
      bytes -= redoCost.shift(); redo.shift(); dropped += 1;
    }
    return { undo, redo, bytes, dropped };
  }

  /* A short, stable name for a text (a saved draft, a scene) that tells two
     different texts apart without keeping either. */
  function hashText(text) {
    const value = String(text ?? '');
    let a = 0x811c9dc5, b = 5381;
    for (let i = 0; i < value.length; i++) {
      const code = value.charCodeAt(i);
      a = Math.imul(a ^ code, 0x01000193) >>> 0;
      b = (Math.imul(b, 33) + code) >>> 0;
    }
    return `${a.toString(16).padStart(8, '0')}${b.toString(16).padStart(8, '0')}:${value.length}`;
  }

  /* What turns `from` into `to`, for two typed arrays: the runs where they
     differ and the new values. A brush stroke changes a few thousand cells
     of half a million, so a stack of whole surfaces keeps one surface and a
     few thousand cells a step. Arrays of different shapes, or ones that
     differ nearly everywhere, keep `to` whole. */
  function arrayDelta(from, to) {
    if (!to || !ArrayBuffer.isView(to)) return null;
    const whole = () => ({ length: to.length, full: to.slice() });
    if (!from || from.constructor !== to.constructor || from.length !== to.length) return whole();
    const runs = [];
    let changed = 0;
    for (let i = 0; i < to.length;) {
      if (from[i] === to[i]) { i += 1; continue; }
      let j = i + 1;
      while (j < to.length && from[j] !== to[j]) j += 1;
      runs.push(i, j - i);
      changed += j - i;
      i = j;
    }
    if (changed * to.BYTES_PER_ELEMENT + runs.length * 4 >= to.byteLength) return whole();
    const values = new to.constructor(changed);
    let at = 0;
    for (let r = 0; r < runs.length; r += 2) {
      values.set(to.subarray(runs[r], runs[r] + runs[r + 1]), at);
      at += runs[r + 1];
    }
    return { length: to.length, runs: Uint32Array.from(runs), values };
  }

  function applyDelta(from, delta) {
    if (!delta) return null;
    if (delta.full) return delta.full.slice();
    if (!from || from.length !== delta.length) throw new Error(t('A kept undo step does not fit this document.'));
    const result = from.slice();
    let at = 0;
    for (let r = 0; r < delta.runs.length; r += 2) {
      const start = delta.runs[r], length = delta.runs[r + 1];
      result.set(delta.values.subarray(at, at + length), start);
      at += length;
    }
    return result;
  }

  /* A stack of whole arrays as deltas: each one against the array after it,
     the last against `tip` (the present). Decoding walks back from the
     present, so the stack must be read top to bottom. */
  function encodeChain(tip, arrays) {
    const result = new Array(arrays.length);
    let next = tip;
    for (let i = arrays.length - 1; i >= 0; i--) {
      result[i] = arrays[i] ? arrayDelta(next, arrays[i]) : null;
      if (arrays[i]) next = arrays[i];
    }
    return result;
  }

  function decodeChain(tip, deltas) {
    const result = new Array(deltas.length);
    let next = tip;
    for (let i = deltas.length - 1; i >= 0; i--) {
      result[i] = deltas[i] ? applyDelta(next, deltas[i]) : null;
      if (result[i]) next = result[i];
    }
    return result;
  }

  /* ---- storage ------------------------------------------------------- */

  const done = request => new Promise((resolve, reject) => {
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });

  function indexedDbBackend(factory) {
    let opening = null;
    function open() {
      if (!factory) return Promise.reject(new Error(t('IndexedDB is unavailable.')));
      opening ||= new Promise((resolve, reject) => {
        const request = factory.open(DB_NAME, DB_VERSION);
        request.onupgradeneeded = () => {
          const db = request.result;
          if (!db.objectStoreNames.contains(RECORDS)) db.createObjectStore(RECORDS, { keyPath: 'key' });
          if (!db.objectStoreNames.contains(INDEX)) db.createObjectStore(INDEX, { keyPath: 'key' });
        };
        request.onsuccess = () => {
          const db = request.result;
          // Another window upgrading the store closes this connection
          // rather than blocking it; the next call opens a fresh one.
          db.onversionchange = () => { db.close(); opening = null; };
          resolve(db);
        };
        request.onerror = () => { opening = null; reject(request.error); };
        request.onblocked = () => { opening = null; reject(new Error(t('The undo store is held open by another window.'))); };
      });
      return opening;
    }
    async function run(mode, body) {
      const db = await open();
      return new Promise((resolve, reject) => {
        const tx = db.transaction([RECORDS, INDEX], mode);
        let result;
        Promise.resolve(body(tx.objectStore(RECORDS), tx.objectStore(INDEX)))
          .then(value => { result = value; }, reject);
        tx.oncomplete = () => resolve(result);
        tx.onerror = () => reject(tx.error);
        tx.onabort = () => reject(tx.error || new Error(t('The undo store write was abandoned.')));
      });
    }
    return {
      put: (meta, data) => run('readwrite', (records, index) => {
        records.put({ key: meta.key, data });
        index.put(meta);
      }),
      get: key => run('readonly', async (records, index) => {
        const [meta, record] = await Promise.all([done(index.get(key)), done(records.get(key))]);
        return meta && record ? { meta, data: record.data } : null;
      }),
      remove: keys => run('readwrite', (records, index) => {
        for (const key of keys) { records.delete(key); index.delete(key); }
      }),
      list: () => run('readonly', (_records, index) => done(index.getAll())),
    };
  }

  /* The same four calls over a Map, for tests and for a page with no
     IndexedDB (histories then last as long as the page). */
  function memoryBackend() {
    const rows = new Map();
    return {
      async put(meta, data) { rows.set(meta.key, { meta: { ...meta }, data }); },
      async get(key) { const row = rows.get(key); return row ? { meta: { ...row.meta }, data: row.data } : null; },
      async remove(keys) { for (const key of keys) rows.delete(key); },
      async list() { return [...rows.values()].map(row => ({ ...row.meta })); },
    };
  }

  function create(options = {}) {
    const backend = options.backend
      || (options.indexedDB || globalThis.indexedDB
        ? indexedDbBackend(options.indexedDB || globalThis.indexedDB) : memoryBackend());
    const totalBytes = Number(options.totalBytes) || TOTAL_BYTES;
    const now = options.now || (() => Date.now());
    const schedule = options.setTimeout || ((fn, ms) => setTimeout(fn, ms));
    const cancel = options.clearTimeout || (id => clearTimeout(id));
    const pending = new Map();
    const listeners = new Set();
    // Writes to one key happen in the order they were asked for, so a slow
    // write can never land after (and undo) a later one.
    const chains = new Map();
    function serial(key, task) {
      const next = (chains.get(key) || Promise.resolve()).then(task, task);
      const settled = next.catch(() => null);
      chains.set(key, settled);
      settled.then(() => { if (chains.get(key) === settled) chains.delete(key); });
      return next;
    }

    /* Keep `stacks` ({undo, redo, extra}) for `key`, trimmed to `limits`.
       An empty history removes the record. Answers the description kept,
       or null. Failures are swallowed: an editor must never stop because
       its history could not be written. */
    async function keep(key, description, stacks, limits = {}) {
      const depth = globalThis.AtlasUndoDepth;
      const kept = trim(stacks, { steps: depth?.steps?.(LIMITS.steps) ?? LIMITS.steps,
                                  bytes: depth?.bytes?.(LIMITS.bytes) ?? LIMITS.bytes, ...limits });
      if (!kept.undo.length && !kept.redo.length) {
        await remove(key);
        return null;
      }
      const meta = {
        key, editor: String(description.editor || ''), scope: String(description.scope || 'app'),
        world: description.world == null ? '' : String(description.world),
        document: description.document == null ? '' : String(description.document),
        base: String(description.base ?? ''), savedAt: now(), bytes: kept.bytes,
        undo: kept.undo.length, redo: kept.redo.length, dropped: kept.dropped,
      };
      try {
        await serial(key, () => backend.put(meta, { undo: kept.undo, redo: kept.redo, extra: stacks.extra }));
      } catch (_error) {
        return null;
      }
      evict(key).catch(() => null);
      return meta;
    }

    /* The history kept for `key` if it was kept for `base`. A record for a
       different base is removed: `{status: 'stale'}` tells the editor to
       say that the earlier steps were set aside. */
    async function take(key, base) {
      // A write still waiting for its moment is this key's newest history:
      // written now, so coming back within the delay reads it rather than
      // the one before it (which would read as stale and be removed).
      const waiting = pending.get(key);
      if (waiting) {
        cancel(waiting.timer);
        pending.delete(key);
        await write(key, waiting.build);
      }
      await (chains.get(key) || null);
      let row = null;
      try { row = await backend.get(key); } catch (_error) { return { status: 'none' }; }
      if (!row) return { status: 'none' };
      if (row.meta.base !== String(base ?? '')) {
        await remove(key);
        return { status: 'stale', meta: row.meta };
      }
      const data = row.data || {};
      return {
        status: 'ok', meta: row.meta,
        undo: Array.isArray(data.undo) ? data.undo : [],
        redo: Array.isArray(data.redo) ? data.redo : [],
        extra: data.extra,
      };
    }

    async function remove(key) {
      const waiting = pending.get(key);
      if (waiting) { cancel(waiting.timer); pending.delete(key); }
      try { await serial(key, () => backend.remove([key])); } catch (_error) { /* nothing to undo */ }
    }

    async function list() {
      try { return await backend.list(); } catch (_error) { return []; }
    }

    /* Removals go through each key's queue, like writes: a write already
       queued lands first and is then removed, never after the removal. */
    function removeQueued(keys) {
      return Promise.all(keys.map(key => serial(key, () => backend.remove([key])).catch(() => null)));
    }

    async function evict(keepKey) {
      const rows = await list();
      let total = rows.reduce((sum, row) => sum + (Number(row.bytes) || 0), 0);
      if (total <= totalBytes) return;
      // A key with a write waiting or under way is being edited now: it is
      // the newest history there is, whatever the listed row says.
      const oldest = rows.filter(row => row.key !== keepKey && !pending.has(row.key) && !chains.has(row.key))
        .sort((a, b) => a.savedAt - b.savedAt);
      const gone = [];
      for (const row of oldest) {
        if (total <= totalBytes) break;
        gone.push(row.key);
        total -= Number(row.bytes) || 0;
      }
      if (gone.length) await removeQueued(gone);
    }

    /* Write `key` a moment from now with whatever `build()` answers then
       ({description, stacks, limits}, or null to remove it). Edits in quick
       succession cost one write. */
    function later(key, build, delay = WRITE_DELAY_MS) {
      const waiting = pending.get(key);
      if (waiting) cancel(waiting.timer);
      const entry = { build, timer: null };
      entry.timer = schedule(() => { pending.delete(key); write(key, build); }, delay);
      pending.set(key, entry);
    }

    function write(key, build) {
      let plan = null;
      try { plan = build(); } catch (_error) { plan = undefined; }
      if (plan === undefined) return Promise.resolve(null);
      if (!plan) return remove(key).then(() => null);
      return keep(key, plan.description || {}, plan.stacks || {}, plan.limits || {});
    }

    /* Every write still waiting, now: the page is going away. */
    function flush() {
      const rows = [...pending.entries()];
      pending.clear();
      return Promise.all([...chains.values(), ...rows.map(([key, entry]) => {
        cancel(entry.timer);
        return write(key, entry.build);
      })]);
    }

    function notify(detail) {
      for (const listener of listeners) {
        try { listener(detail); } catch (_error) { /* one editor's failure is not another's */ }
      }
    }

    /* Everything kept (the Clear button). Open editors hear about it and
       drop the steps they hold, or the next edit would write them again. */
    async function clear() {
      for (const entry of pending.values()) cancel(entry.timer);
      pending.clear();
      // Writes already under way land before the list is read, and every
      // removal waits behind its key's queue, so none can bring one back.
      await Promise.all([...chains.values()]);
      const rows = await list();
      await removeQueued(rows.map(row => row.key));
      notify({ world: null });
      return rows.length;
    }

    async function forgetWorld(world) {
      // A write under way for this world lands first, so it is listed too.
      await Promise.all([...chains.values()]);
      const rows = (await list()).filter(row => row.scope === 'world' && row.world === String(world));
      for (const row of rows) {
        const waiting = pending.get(row.key);
        if (waiting) { cancel(waiting.timer); pending.delete(row.key); }
      }
      if (rows.length) await removeQueued(rows.map(row => row.key));
      notify({ world: String(world) });
      return rows.length;
    }

    /* A world whose folder followed its name (world/world_move.py) keeps
       its histories: each record moves to the world's new id. */
    async function renameWorld(from, to) {
      if (!from || !to || from === to) return 0;
      await Promise.all([...chains.values()]);
      const rows = (await list()).filter(row => row.scope === 'world' && row.world === String(from));
      for (const row of rows) {
        const key = String(row.key).split(String(from)).join(String(to));
        let found = null;
        try { found = await backend.get(row.key); } catch (_error) { found = null; }
        if (!found) continue;
        try {
          await serial(key, () => backend.put({ ...found.meta, key, world: String(to) }, found.data));
          await serial(row.key, () => backend.remove([row.key]));
        } catch (_error) {
          // Left under the old id rather than lost.
        }
      }
      return rows.length;
    }

    /* Worlds that are neither in the library nor in its trash are gone for
       good; so are their histories. */
    async function keepWorlds(ids) {
      const known = new Set([...ids].map(String));
      const rows = (await list()).filter(row => row.scope === 'world' && !known.has(row.world));
      if (rows.length) await removeQueued(rows.map(row => row.key));
      return rows.length;
    }

    async function usage() {
      const rows = await list();
      return { records: rows.length, bytes: rows.reduce((sum, row) => sum + (Number(row.bytes) || 0), 0) };
    }

    function onCleared(listener) {
      listeners.add(listener);
      return () => listeners.delete(listener);
    }

    return Object.freeze({ keep, take, remove, later, flush, clear, forgetWorld, renameWorld, keepWorlds, usage, list, onCleared });
  }

  let shared = null;
  /* The page's one store. Waiting writes are flushed when the page is
     hidden or unloaded: a reload a moment after an edit keeps that edit. */
  function store() {
    if (shared) return shared;
    shared = create();
    const target = typeof window !== 'undefined' ? window : null;
    if (target?.addEventListener) {
      target.CartoVoxClose?.drain('undo', () => shared.flush());
      target.addEventListener('pagehide', () => { shared.flush(); });
      target.addEventListener('beforeunload', () => { shared.flush(); });
      target.document?.addEventListener?.('visibilitychange', () => {
        if (target.document.visibilityState === 'hidden') shared.flush();
      });
    }
    return shared;
  }

  const formatBytes = bytes => (bytes >= MiB
    ? `${decimalText((bytes / MiB).toFixed(bytes >= 10 * MiB ? 0 : 1))} MB`
    : `${Math.max(1, Math.round(bytes / 1024))} KB`);

  /* Settings → Data & privacy: what is kept, and the button that clears it. */
  const settingsBindings = new WeakMap();
  function bindSettings(doc) {
    const usageLine = doc.getElementById?.('undo-history-usage');
    const button = doc.getElementById?.('btn-clear-undo-history');
    if (!usageLine || !button) return false;
    const previous = settingsBindings.get(doc);
    if (previous?.usageLine === usageLine && previous?.button === button) return true;
    if (previous) {
      previous.button.removeEventListener('click', previous.clear);
      doc.removeEventListener('click', previous.refresh);
    }
    const describe = async () => {
      const { records, bytes } = await store().usage();
      usageLine.textContent = records
        ? (records === 1 ? t('1 undo history kept, about {size}.', { size: formatBytes(bytes) })
          : t('{count} undo histories kept, about {size}.', { count: records, size: formatBytes(bytes) }))
        : t('No undo history kept.');
      button.disabled = !records;
    };
    const clear = async () => {
      const ask = globalThis.requestConfirmation;
      if (typeof ask === 'function' && !await ask({
        title: 'Clear undo history?',
        description: t('Undo steps kept from earlier sessions are forgotten, and the ones in the editors open now go with them. Your maps, drawings and chapters stay exactly as they are.'),
        confirmLabel: 'Clear undo history',
      })) return;
      const count = await store().clear();
      await describe();
      usageLine.textContent = count
        ? (count === 1 ? t('Cleared 1 undo history. Undo starts again from your next edit.')
          : t('Cleared {count} undo histories. Undo starts again from your next edit.', { count }))
        : usageLine.textContent;
    };
    button.addEventListener('click', clear);
    // Measured when the Data & privacy section is shown, not on every edit.
    const refresh = event => {
      if (event.target?.closest?.('[data-settings-section="data"], [data-app-settings-launcher]')) describe();
    };
    doc.addEventListener('click', refresh);
    settingsBindings.set(doc, {usageLine, button, clear, refresh});
    describe();
    return true;
  }
  if (typeof document !== 'undefined' && document.addEventListener) {
    const bind = () => bindSettings(document);
    if (typeof window !== 'undefined') window.addEventListener?.('atlas:settings-mounted', bind);
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', bind);
    else bind();
  }

  return {
    create, store, sizeOf, trim, hashText, arrayDelta, applyDelta, encodeChain, decodeChain,
    memoryBackend, bindSettings, LIMITS, TOTAL_BYTES, DB_NAME,
  };
}));
