/* One bounded editing timeline for a Render Studio document. */
(function (root, factory) {
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasRenderCommandHistory = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  /* Marks a copy that is shared between snapshots and never edited: a
     store may keep it as it is. The mark is a symbol, so JSON never sees it. */
  const SHARED = Symbol.for('cartovox.shared-copy');
  /* A copy of JSON data that shares its strings: a composition's artwork is
     megabytes of text that never changes in place. Like JSON, it leaves out
     keys whose value is undefined. */
  function copy(value, keepShared = false) {
    if (value === null || typeof value !== 'object' || (keepShared && value[SHARED])) return value;
    if (Array.isArray(value)) {
      const result = new Array(value.length);
      for (let i = 0; i < value.length; i++) result[i] = value[i] === undefined ? null : copy(value[i], keepShared);
      return result;
    }
    const result = {};
    for (const key in value) {
      if (!Object.hasOwn(value, key)) continue;
      const child = value[key];
      if (child !== undefined && typeof child !== 'function') result[key] = copy(child, keepShared);
    }
    return result;
  }
  /* Equal JSON values, whatever order their keys were written in. Plain
     values are compared in the loop, not by a call each: a crowded sheet
     is hundreds of thousands of them. */
  function same(a, b) {
    if (a === b) return true;
    if (!a || !b || typeof a !== 'object' || typeof b !== 'object') return false;
    const list = Array.isArray(a);
    if (list !== Array.isArray(b)) return false;
    if (list) {
      if (a.length !== b.length) return false;
      for (let i = 0; i < a.length; i++) {
        const x = a[i], y = b[i];
        if (x !== y && (typeof x !== 'object' || typeof y !== 'object' || !same(x, y))) return false;
      }
      return true;
    }
    let count = 0;
    for (const key in a) {
      const x = a[key];
      if (x === undefined || !Object.hasOwn(a, key)) continue;
      count += 1;
      const y = b[key];
      if (x !== y && (typeof x !== 'object' || typeof y !== 'object' || !same(x, y))) return false;
    }
    for (const key in b) if (b[key] !== undefined && Object.hasOwn(b, key)) count -= 1;
    return count === 0;
  }
  /* `next`, with every part equal to the same part of `previous` replaced by
     that part: an edit to one object of five thousand stores one object, not
     a second copy of the sheet. Rows that carry ids are matched by id, so an
     insertion does not unshare everything after it. Returns `previous`
     itself when the two are equal. */
  function share(previous, next) {
    if (previous === next || next === null || typeof next !== 'object' || previous === null || typeof previous !== 'object'
        || Array.isArray(previous) !== Array.isArray(next)) return next;
    // The editor made this row immutable. Reconstructing its keys
    // strips the non-enumerable marker and forces a deep copy on every
    // later undo, even when that step only moved a different stamp.
    if (next[SHARED]) return same(previous, next) ? previous : next;
    if (Array.isArray(next)) {
      const keyed = next.length > 0 && next.every(row => row && typeof row === 'object' && typeof row.id === 'string');
      // In-place ordering is by far the common case (moving a stamp).
      // It needs no auxiliary index for the other 49,999 objects.
      const reordered = keyed && next.some((row, i) => row.id !== previous[i]?.id);
      const byId = reordered ? new Map(previous.filter(row => row && typeof row === 'object').map(row => [row.id, row])) : null;
      let all = previous.length === next.length;
      const result = next.map((row, i) => {
        const shared = share(byId ? byId.get(row.id) : previous[i], row);
        if (shared !== previous[i]) all = false;
        return shared;
      });
      return all ? previous : result;
    }
    let all = true, count = 0;
    const result = {};
    for (const key in next) {
      if (!Object.hasOwn(next, key) || next[key] === undefined) continue;
      count += 1;
      const shared = share(previous[key], next[key]);
      result[key] = shared;
      if (shared !== previous[key]) all = false;
    }
    if (all) for (const key in previous) if (Object.hasOwn(previous, key) && previous[key] !== undefined) count -= 1;
    return all && count === 0 ? previous : result;
  }

  function create({apply, limit = 40} = {}) {
    if (typeof apply !== 'function') throw Error('Command history needs an apply function.');
    const undo = [], redo = [], listeners = new Set();
    // What the last undo, redo or jump did, as words and as a step the
    // interface can say in its own language (`lastStep`).
    let lastAction = '', lastStep = null;
    const cleanLabel = label => String(label || 'document edit').trim().slice(0, 80) || 'document edit';
    const state = () => ({
      undoCount: undo.length,
      redoCount: redo.length,
      undoLabel: undo.at(-1)?.label || '',
      redoLabel: redo.at(-1)?.label || '',
      // Every step, oldest first: the ones done, then the ones that can be
      // done again, nearest first.
      undoLabels: undo.map(entry => entry.label),
      redoLabels: redo.map(entry => entry.label).reverse(),
      lastAction,
      lastStep,
    });
    function notify() {
      const value = state();
      for (const listener of listeners) listener(value);
      return value;
    }
    /* Entries share every unchanged part with their neighbours, so forty
       steps of a crowded sheet cost forty edits, not forty sheets. They are
       never handed out to be edited: undo and redo apply copies. */
    function record(label, before, after, context = {}) {
      if (before == null || after == null) return false;
      const last = undo.at(-1);
      before = share(last ? last.after : null, before);
      after = share(before, after);
      if (before === after) return false;
      undo.push({label: cleanLabel(label), before, after,
        beforeContext: context.before, afterContext: context.after});
      if (undo.length > limit) undo.shift();
      redo.length = 0;
      lastAction = ''; lastStep = null;
      notify();
      return true;
    }
    function step(from, to, direction) {
      const entry = from.pop();
      if (!entry) return false;
      // Shared object copies are handed over as they are: the editor makes
      // its own objects from them (or keeps the equal ones it holds).
      apply(copy(direction === 'undo' ? entry.before : entry.after, true),
        direction === 'undo' ? entry.beforeContext : entry.afterContext);
      to.push(entry);
      lastAction = `${direction === 'undo' ? 'Undid' : 'Redid'} ${entry.label}.`;
      lastStep = {kind: direction === 'undo' ? 'undid' : 'redid', label: entry.label};
      notify();
      return true;
    }
    /* Go straight to the state after the first `undoCount` steps, as a
       History panel does: one apply however far it goes, and the steps
       passed over stay to be redone or undone. */
    function jump(undoCount) {
      const target = Math.max(0, Math.min(undo.length + redo.length, Math.trunc(Number(undoCount) || 0)));
      if (target === undo.length) return false;
      if (target < undo.length) {
        const moved = undo.splice(target);
        const first = moved[0];
        apply(copy(first.before, true), first.beforeContext);
        redo.push(...moved.reverse());
        lastAction = `Went back to before ${first.label}.`;
        lastStep = {kind: 'back', label: first.label};
      } else {
        const moved = redo.splice(redo.length - (target - undo.length)).reverse();
        const last = moved.at(-1);
        apply(copy(last.after, true), last.afterContext);
        undo.push(...moved);
        lastAction = `Went forward to after ${last.label}.`;
        lastStep = {kind: 'forward', label: last.label};
      }
      notify();
      return true;
    }
    /* The last `count` steps become one, under the first one's name: a
       ready-made scene lays its objects, sets its time of day and lights its
       fires, and one Undo takes all of it back. */
    function fold(count) {
      const n = Math.min(undo.length, Math.trunc(Number(count) || 0));
      if (n < 2) return false;
      const parts = undo.splice(undo.length - n);
      const first = parts[0], last = parts.at(-1);
      undo.push({label: first.label, before: first.before, after: last.after,
        beforeContext: first.beforeContext, afterContext: last.afterContext});
      notify();
      return true;
    }
    function reset() {
      undo.length = 0;
      redo.length = 0;
      lastAction = ''; lastStep = null;
      notify();
    }
    function subscribe(listener) {
      listeners.add(listener);
      listener(state());
      return () => listeners.delete(listener);
    }
    /* The steps as they stand, to be kept between sessions. The entries are
       the history's own (they are never edited in place), so a store that
       keeps shared parts once keeps each object once. */
    function entries() {
      const plain = entry => ({label: entry.label, before: entry.before, after: entry.after,
        beforeContext: entry.beforeContext, afterContext: entry.afterContext});
      return {undo: undo.map(plain), redo: redo.map(plain)};
    }
    /* Steps kept from an earlier session replace whatever is held. Rows that
       are not steps are left out rather than failing the rest. */
    function load(saved = {}) {
      const usable = row => row && typeof row === 'object' && row.before != null && row.after != null;
      const read = rows => (Array.isArray(rows) ? rows : []).filter(usable).map(row => ({
        label: cleanLabel(row.label), before: row.before, after: row.after,
        beforeContext: row.beforeContext, afterContext: row.afterContext,
      }));
      undo.splice(0, undo.length, ...read(saved.undo).slice(-limit));
      redo.splice(0, redo.length, ...read(saved.redo).slice(-limit));
      lastAction = ''; lastStep = null;
      notify();
      return undo.length + redo.length;
    }
    return Object.freeze({
      record,
      undo: () => step(undo, redo, 'undo'),
      redo: () => step(redo, undo, 'redo'),
      jump,
      fold,
      reset,
      subscribe,
      state,
      entries,
      load,
    });
  }

  return {create, copy, same, share, SHARED};
}));
