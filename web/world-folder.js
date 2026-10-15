/* A world's folder follows its name (world/world_move.py), and this page
   follows the world.

   When a rename moves a world's folder, its id changes: everything this
   browser keeps by id would be stranded under the old one -- unsaved sculpt
   edits, chapter drafts, the open world, the map each world was left on,
   measurements, edits staged while it built. `moved(from, to)` carries all
   of it across in both stores, then tells the page (`cartovox:world-moved`)
   so the open world, the editor and the manuscript switch to the new id
   without a reload. A request still naming the old id is sent to the new
   one (`rewriteUrl`), and the server answers an old id too, so a save that
   was in flight lands where the world is.

   Nothing is ever deleted that has not been written under its new key
   first, and when both keys hold different text (a draft saved under the
   old id while the move happened) the newer one is kept under the new key
   and the other is left where it is. */
(function attachAtlasWorldFolder(root, factory) {
  const api = factory(root);
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasWorldFolder = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function worldFolderModule(root) {
  'use strict';

  /* Where each moved world went, kept so a later visit (or a second pass
     after a slow save) can carry what an old id still holds. */
  const RECORD_KEY = 'cartovox.movedWorlds.v1';
  const ID = /^[A-Za-z0-9_-]{1,80}$/;
  const RECORD_LIMIT = 200;
  /* Passes after the move, for a record written by a request already in
     flight when it happened. */
  const LATER_PASSES_MS = [2000, 10000];

  function escapeRegExp(text) {
    return String(text).replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  }

  function tokenPattern(id) {
    return new RegExp(`(^|[^A-Za-z0-9_-])${escapeRegExp(id)}(?![A-Za-z0-9_-])`, 'g');
  }

  function routePattern(id) {
    return new RegExp(`/api/worlds/${escapeRegExp(id)}(?=[/?#]|$)`, 'g');
  }

  /* A stored value with the old id moved: a string that is the id, a
     route that names it, and an object key that is it. Anything else --
     an author's own text -- is left exactly as it was. */
  function moveValue(value, from, to) {
    if (typeof value === 'string') {
      if (value === from) return to;
      return value.replace(routePattern(from), `/api/worlds/${to}`);
    }
    if (Array.isArray(value)) return value.map(item => moveValue(item, from, to));
    if (value && typeof value === 'object') {
      const out = {};
      for (const [key, item] of Object.entries(value)) {
        const moved = key === from && !Object.prototype.hasOwnProperty.call(value, to) ? to : key;
        out[moved] = moveValue(item, from, to);
      }
      return out;
    }
    return value;
  }

  function movedText(raw, from, to) {
    if (raw === from) return to;
    try {
      const parsed = JSON.parse(raw);
      if (parsed && typeof parsed === 'object') return JSON.stringify(moveValue(parsed, from, to));
    } catch (_error) {
      // Not JSON: a plain string value.
    }
    return raw.replace(routePattern(from), `/api/worlds/${to}`);
  }

  function stamp(raw) {
    try {
      const value = JSON.parse(raw);
      const at = Number(value?.at ?? value?.updated_at ?? value?.saved_at);
      return Number.isFinite(at) ? at : null;
    } catch (_error) {
      return null;
    }
  }

  function keysOf(storage) {
    const keys = [];
    try {
      for (let index = 0; index < storage.length; index += 1) {
        const key = storage.key(index);
        if (key !== null && key !== undefined) keys.push(key);
      }
    } catch (_error) {
      return [];
    }
    return keys;
  }

  /** Carry one store's records from `from` to `to`. Returns what moved. */
  function migrateStorage(storage, from, to) {
    const report = { moved: [], rewritten: [], kept: [] };
    if (!storage || !ID.test(String(from)) || !ID.test(String(to)) || from === to) return report;
    const keyPattern = tokenPattern(from);
    for (const key of keysOf(storage)) {
      if (key === RECORD_KEY) continue;
      let raw;
      try { raw = storage.getItem(key); } catch (_error) { continue; }
      if (raw === null || raw === undefined) continue;
      const newKey = key.replace(keyPattern, (_match, lead) => `${lead}${to}`);
      const newRaw = (raw.includes(from)) ? movedText(raw, from, to) : raw;
      try {
        if (newKey === key) {
          if (newRaw !== raw) {
            storage.setItem(key, newRaw);
            report.rewritten.push(key);
          }
          continue;
        }
        const existing = storage.getItem(newKey);
        if (existing === null || existing === undefined || existing === newRaw) {
          if (existing !== newRaw) storage.setItem(newKey, newRaw);
          storage.removeItem(key);
          report.moved.push(key);
          continue;
        }
        // Both hold something different: the newer record wins the new
        // key; the other is left where it is rather than thrown away.
        const mine = stamp(newRaw);
        const theirs = stamp(existing);
        if (mine !== null && theirs !== null && mine > theirs) {
          storage.setItem(newKey, newRaw);
          storage.removeItem(key);
          report.moved.push(key);
        } else {
          report.kept.push(key);
        }
      } catch (_error) {
        // A full or blocked store: the old record stays, nothing is lost.
        report.kept.push(key);
      }
    }
    return report;
  }

  function stores() {
    const out = [];
    for (const name of ['localStorage', 'sessionStorage']) {
      try { if (root?.[name]) out.push(root[name]); } catch (_error) { /* blocked */ }
    }
    return out;
  }

  function persistent() {
    try { return root?.localStorage || null; } catch (_error) { return null; }
  }

  function readRecord() {
    const store = persistent();
    if (!store) return {};
    try {
      const value = JSON.parse(store.getItem(RECORD_KEY) || '{}');
      return value && typeof value === 'object' && !Array.isArray(value) ? value : {};
    } catch (_error) {
      return {};
    }
  }

  function writeRecord(record) {
    const entries = Object.entries(record).filter(([from, to]) => ID.test(from) && ID.test(to) && from !== to);
    const store = persistent();
    if (!store) return;
    try {
      store.setItem(RECORD_KEY, JSON.stringify(Object.fromEntries(entries.slice(-RECORD_LIMIT))));
    } catch (_error) {
      // The move still happened; only a later visit's second pass is lost.
    }
  }

  /** Where a world once called `id` is now (itself when it never moved). */
  function current(id) {
    const record = readRecord();
    let at = id;
    const seen = new Set();
    while (record[at] && !seen.has(at)) {
      seen.add(at);
      at = record[at];
    }
    return at;
  }

  /** A request URL naming an old id, sent to where the world is now. */
  function rewriteUrl(url) {
    if (typeof url !== 'string' || !url.includes('/api/worlds/')) return url;
    return url.replace(/\/api\/worlds\/([A-Za-z0-9_-]{1,80})(?=[/?#]|$)/,
      (match, id) => {
        const now = current(id);
        return now === id ? match : `/api/worlds/${now}`;
      });
  }

  function migrateAll(from, to) {
    return stores().map(storage => migrateStorage(storage, from, to));
  }

  const timers = [];

  /** The world `from` is now `to`: carry this page's records and tell it. */
  function moved(from, to, detail = {}) {
    if (!ID.test(String(from)) || !ID.test(String(to)) || from === to) return false;
    const record = readRecord();
    for (const [old, target] of Object.entries(record)) {
      if (target === from) record[old] = to;
    }
    delete record[to];
    record[from] = to;
    writeRecord(record);
    const reports = migrateAll(from, to);
    for (const wait of LATER_PASSES_MS) {
      if (typeof root?.setTimeout === 'function') {
        timers.push(root.setTimeout(() => migrateAll(from, to), wait));
      }
    }
    const doc = root?.document;
    const Event = root?.CustomEvent;
    if (doc?.dispatchEvent && typeof Event === 'function') {
      doc.dispatchEvent(new Event('cartovox:world-moved', { detail: { ...detail, from, to } }));
    }
    return reports;
  }

  /** At start-up: carry anything an old id still holds from an earlier visit. */
  function reconcile() {
    const record = readRecord();
    for (const from of Object.keys(record)) {
      const to = current(from);
      if (to !== from) migrateAll(from, to);
    }
    return record;
  }

  /** Every id a world here was once called. */
  function formerIds() {
    return Object.keys(readRecord());
  }

  return Object.freeze({
    RECORD_KEY, migrateStorage, moved, current, rewriteUrl, reconcile, moveValue, formerIds,
  });
}));
