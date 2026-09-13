/* One bounded editing timeline for a Render Studio document. */
(function (root, factory) {
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasRenderCommandHistory = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  function create({apply, limit = 40} = {}) {
    if (typeof apply !== 'function') throw Error('Command history needs an apply function.');
    const undo = [], redo = [], listeners = new Set();
    let lastAction = '';
    const cleanLabel = label => String(label || 'document edit').trim().slice(0, 80) || 'document edit';
    const state = () => ({
      undoCount: undo.length,
      redoCount: redo.length,
      undoLabel: undo.at(-1)?.label || '',
      redoLabel: redo.at(-1)?.label || '',
      lastAction,
    });
    function notify() {
      const value = state();
      for (const listener of listeners) listener(value);
      return value;
    }
    function record(label, before, after, context = {}) {
      if (before == null || after == null || JSON.stringify(before) === JSON.stringify(after)) return false;
      undo.push({label: cleanLabel(label), before, after,
        beforeContext: context.before, afterContext: context.after});
      if (undo.length > limit) undo.shift();
      redo.length = 0;
      lastAction = '';
      notify();
      return true;
    }
    function step(from, to, direction) {
      const entry = from.pop();
      if (!entry) return false;
      apply(direction === 'undo' ? entry.before : entry.after,
        direction === 'undo' ? entry.beforeContext : entry.afterContext);
      to.push(entry);
      lastAction = `${direction === 'undo' ? 'Undid' : 'Redid'} ${entry.label}.`;
      notify();
      return true;
    }
    function reset() {
      undo.length = 0;
      redo.length = 0;
      lastAction = '';
      notify();
    }
    function subscribe(listener) {
      listeners.add(listener);
      listener(state());
      return () => listeners.delete(listener);
    }
    return Object.freeze({
      record,
      undo: () => step(undo, redo, 'undo'),
      redo: () => step(redo, undo, 'redo'),
      reset,
      subscribe,
      state,
    });
  }

  return {create};
}));
