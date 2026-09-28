/* A chapter's undo history, written down so it can outlive the page.

   ProseMirror's history cannot be saved as it is, so this keeps what made
   it: the chapter as it read before the oldest step kept, and every undo
   group as the steps it applied, in order. Replaying those groups into a
   fresh history, one group at a time, gives back the same Undo and Redo.
   The replayed chapter must read exactly as the chapter does now, or none
   of it is used: a history never lands on a chapter that changed elsewhere.

   The log follows the editor rather than guessing at its rules: a
   transaction that raised or lowered the history's depth began a new
   group, one that left it alone joined the last group, and the history's
   own undo and redo move a group between the two stacks. */
(function (root, factory) {
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasManuscriptUndo = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  // ProseMirror marks its own undo and redo with this plugin key's meta.
  const HISTORY_META = 'history$';
  /* Past this many bytes of steps the oldest groups are folded into the
     starting chapter: they can no longer be undone after a reload, but the
     newer ones still can. */
  const MAX_STEP_BYTES = 4 * 1024 * 1024;

  function createLog(kit, options = {}) {
    const maxBytes = Number(options.maxBytes) || MAX_STEP_BYTES;
    let base = null;
    let done = [];
    let undone = [];
    let bytes = 0;

    const groupBytes = group => group.bytes || 0;
    function reset(state) {
      base = state.doc.toJSON();
      done = [];
      undone = [];
      bytes = 0;
    }

    /* The oldest group becomes part of the starting chapter. */
    function foldOldest(schema) {
      const group = done.shift();
      if (!group) return;
      let doc = kit.Node.fromJSON(schema, base);
      for (const json of group.steps) {
        const result = kit.Step.fromJSON(schema, json).apply(doc);
        if (result.failed) throw new Error(result.failed);
        doc = result.doc;
      }
      base = doc.toJSON();
      bytes -= groupBytes(group);
    }

    /* After `tr` took `before` to `after`. */
    function track(tr, before, after) {
      if (!tr.docChanged || !base) return;
      const schema = after.schema;
      const meta = tr.getMeta(HISTORY_META);
      if (meta) {
        const [from, to] = meta.redo ? [undone, done] : [done, undone];
        const group = from.pop();
        if (group) to.push(group);
        else reset(after);
        return;
      }
      if (tr.getMeta('addToHistory') === false) {
        // A change the history steps round cannot be replayed in order:
        // what is kept starts again from here.
        reset(after);
        return;
      }
      const steps = tr.steps.map(step => step.toJSON());
      const size = JSON.stringify(steps).length;
      const depthBefore = kit.undoDepth(before);
      const depthAfter = kit.undoDepth(after);
      if (depthAfter !== depthBefore || !done.length) {
        done.push({ steps, selection: before.selection.toJSON(), bytes: size });
      } else {
        const last = done[done.length - 1];
        last.steps.push(...steps);
        last.bytes += size;
      }
      bytes += size;
      for (const group of undone) bytes -= groupBytes(group);
      undone = [];
      try {
        // The editor drops its oldest groups past its depth; so does this.
        while (done.length > Math.max(1, depthAfter)) foldOldest(schema);
        while (bytes > maxBytes && done.length > 1) foldOldest(schema);
      } catch (_error) {
        reset(after);
      }
    }

    /* What to keep: copies, so later typing cannot reach into a record on
       its way to storage. */
    function snapshot() {
      const copy = group => ({ steps: group.steps.slice(), selection: group.selection, bytes: group.bytes });
      return { base, done: done.map(copy), undone: undone.map(copy) };
    }

    /* Carry on from a replayed record. */
    function adopt(record) {
      base = record.base;
      done = record.done.map(group => ({ ...group, steps: group.steps.slice() }));
      undone = record.undone.map(group => ({ ...group, steps: group.steps.slice() }));
      bytes = [...done, ...undone].reduce((sum, group) => sum + groupBytes(group), 0);
    }

    return {
      reset, track, snapshot, adopt,
      depth: () => done.length + undone.length,
    };
  }

  /* The editor state the record leads to, with its history rebuilt, or null
     when it cannot be replayed. `plugins` must include the history plugin. */
  function replay(kit, record, plugins, schema) {
    if (!record || !record.base || !Array.isArray(record.done) || !Array.isArray(record.undone)) return null;
    try {
      let state = kit.EditorState.create({ doc: kit.Node.fromJSON(schema, record.base), plugins });
      // Each group lands long after the last, so the history cannot merge
      // two of them into one.
      let time = 1;
      const applyGroup = group => {
        try {
          const selection = kit.Selection.fromJSON(state.doc, group.selection);
          state = state.apply(state.tr.setSelection(selection));
        } catch (_error) { /* the selection was only a courtesy */ }
        const tr = state.tr;
        for (const json of group.steps) {
          const result = tr.maybeStep(kit.Step.fromJSON(schema, json));
          if (result.failed) throw new Error(result.failed);
        }
        time += 1e6;
        tr.setTime(time);
        state = state.apply(tr);
      };
      record.done.forEach(applyGroup);
      // The redo stack holds the most recently undone group last; it was
      // the earliest of them to be written.
      [...record.undone].reverse().forEach(applyGroup);
      for (let i = 0; i < record.undone.length; i++) {
        if (!kit.undo(state, tr => { state = state.apply(tr); })) return null;
      }
      if (kit.undoDepth(state) !== record.done.length || kit.redoDepth(state) !== record.undone.length) return null;
      return state.apply(state.tr.setSelection(kit.Selection.atStart(state.doc)));
    } catch (_error) {
      return null;
    }
  }

  return { createLog, replay, MAX_STEP_BYTES };
}));
