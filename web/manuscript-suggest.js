/* Suggest mode: edits kept as tracked insertions and deletions.

   While Suggest is on, what the author types is marked as proposed text
   (`suggest_ins`) and what they delete stays on the page struck through
   (`suggest_del`), each under an id so it can be accepted or rejected on
   its own. The marks are written into the chapter's Markdown as
   `<!-- atlas:ins id=… -->…<!-- /atlas:ins -->` and `<!-- atlas:del … -->`
   (tools/atlas-editor/entry.js), so they are saved with the chapter.
   Exports leave every pending suggestion out (the text as written,
   world/manuscript/suggestions.py); Read shows the text as it would be if
   every suggestion were accepted.

   One transaction is tracked at a time, and only when it is one plain
   replacement, which is what typing, deleting, pasting, cutting and a drop
   from elsewhere are. Anything structural (a list wrapped, a paragraph
   split, an undo) goes through as it is. */
(function (root, factory) {
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasManuscriptSuggest = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  /* A transaction that accepts or rejects carries this meta, and is never
     tracked itself. */
  const META = 'atlas-suggest';
  const SUGGESTION_RE = /<!-- atlas:(ins|del) id=([A-Za-z0-9_-]{1,40}) -->([\s\S]*?)<!-- \/atlas:\1 -->/g;
  const OPEN_RE = /<!-- atlas:(?:ins|del) id=([A-Za-z0-9_-]{1,40}) -->/g;

  /* The chapter as it reads with every suggestion accepted. */
  function accepted(markdown) {
    return String(markdown || '').replace(SUGGESTION_RE, (_, kind, _id, body) => (kind === 'ins' ? body : ''));
  }

  /* The chapter as written, every suggestion set aside. */
  function original(markdown) {
    return String(markdown || '').replace(SUGGESTION_RE, (_, kind, _id, body) => (kind === 'del' ? body : ''));
  }

  /* How many suggestions a chapter holds (an id split over two paragraphs
     is one), read from its Markdown: no pass over the document. */
  function count(markdown) {
    const text = String(markdown || '');
    if (!text.includes('<!-- atlas:')) return 0;
    return new Set(Array.from(text.matchAll(OPEN_RE), match => match[1])).size;
  }

  let sequence = 0;
  const freshId = () => `s${Date.now().toString(36)}${(sequence++).toString(36)}`;

  const types = schema => ({ ins: schema.marks.suggest_ins, del: schema.marks.suggest_del });

  /* The id of a suggestion of `type` touching [from, to), so typing on at
     the end of an insertion, or deleting on from a deletion, extends it. */
  function neighbourId(doc, from, to, type) {
    const before = doc.resolve(from).nodeBefore;
    const after = doc.resolve(to).nodeAfter;
    for (const node of [before, after]) {
      const mark = node && type.isInSet(node.marks);
      if (mark) return mark.attrs.id;
    }
    return '';
  }

  /* Removed content as it comes back: struck through under `id`, except
     what was itself only proposed, which goes for good. Text already
     struck keeps its own suggestion. */
  function strike(kit, fragment, marks, id) {
    const nodes = [];
    fragment.forEach(node => {
      if (node.isInline) {
        if (marks.ins.isInSet(node.marks)) return;
        nodes.push(marks.del.isInSet(node.marks) ? node : node.mark(marks.del.create({ id }).addToSet(node.marks)));
      } else if (node.content.size) {
        nodes.push(node.copy(strike(kit, node.content, marks, id)));
      } else {
        nodes.push(node);
      }
    });
    return kit.Fragment.fromArray(nodes);
  }

  /* `tr`, made on `state`, as a suggestion: the same edit, with what it
     inserted marked as proposed and what it removed put back struck
     through. A transaction that is not one plain replacement comes back
     unchanged. */
  function track(kit, tr, state) {
    const marks = types(state.schema);
    if (!marks.ins || !marks.del || !tr.docChanged || tr.getMeta(META) || tr.getMeta('history$')
        || tr.getMeta('addToHistory') === false || tr.steps.length !== 1) return tr;
    const step = tr.steps[0];
    const json = step.toJSON();
    if (json.stepType !== 'replace' || json.structure) return tr;
    const from = json.from ?? 0;
    const to = json.to ?? from;
    const size = step.slice.size;
    const out = state.tr;
    if (out.maybeStep(step).failed) return tr;
    if (size) {
      const id = neighbourId(out.doc, from, from + size, marks.ins) || freshId();
      out.addMark(from, from + size, marks.ins.create({ id }));
    }
    if (to > from) {
      const removed = state.doc.slice(from, to);
      const id = neighbourId(state.doc, from, to, marks.del) || freshId();
      const content = strike(kit, removed.content, marks, id);
      if (content.size || removed.openStart || removed.openEnd) {
        out.replace(from, from, new kit.Slice(content, removed.openStart, removed.openEnd));
      }
    }
    // Backspace leaves the caret before what it struck, so the next one
    // strikes the letter before; Delete and typing leave it after.
    const backspace = !size && state.selection.empty && state.selection.head === to && to > from;
    const after = out.mapping.slice(1).map(from + size, backspace ? -1 : 1);
    out.setSelection(kit.Selection.near(out.doc.resolve(Math.min(after, out.doc.content.size)), backspace ? -1 : 1));
    if (tr.scrolledIntoView) out.scrollIntoView();
    for (const key of ['uiEvent', 'paste', 'pointer']) {
      const value = tr.getMeta(key);
      if (value !== undefined) out.setMeta(key, value);
    }
    if (tr.storedMarksSet) out.setStoredMarks(tr.storedMarks);
    return out;
  }

  /* Every stretch of suggested text, in document order: its id, its kind
     ('ins' or 'del'), where it lies and what it says. */
  function ranges(doc) {
    const rows = [];
    let last = null;
    doc.descendants((node, pos) => {
      if (!node.isInline) return true;
      const mark = node.marks.find(item => item.type.name === 'suggest_ins' || item.type.name === 'suggest_del');
      if (!mark) return false;
      const kind = mark.type.name === 'suggest_ins' ? 'ins' : 'del';
      if (last && last.id === mark.attrs.id && last.kind === kind && last.to === pos) {
        last.to = pos + node.nodeSize;
        last.text += node.text || '';
      } else {
        last = { id: mark.attrs.id, kind, from: pos, to: pos + node.nodeSize, text: node.text || '' };
        rows.push(last);
      }
      return false;
    });
    return rows;
  }

  /* A transaction accepting (or rejecting) the suggestions `ids`, or all
     of them when `ids` is null. Accepting an insertion keeps its text and
     a deletion removes its; rejecting does the opposite. */
  function resolve(state, ids, accept) {
    const marks = types(state.schema);
    const tr = state.tr.setMeta(META, true);
    if (!marks.ins) return tr;
    const rows = ranges(state.doc).filter(row => !ids || ids.includes(row.id));
    for (const row of rows.reverse()) {
      const keep = (row.kind === 'ins') === accept;
      if (keep) tr.removeMark(row.from, row.to, marks[row.kind]);
      else tr.delete(row.from, row.to);
    }
    return tr;
  }

  /* The suggestion at a position, or the first one after it (wrapping),
     or before it when `step` is -1. */
  function near(doc, pos, step = 1) {
    const rows = ranges(doc);
    if (!rows.length) return null;
    const here = rows.find(row => row.from <= pos && pos <= row.to);
    if (here && step === 0) return here;
    if (step < 0) return [...rows].reverse().find(row => row.to < pos) || rows[rows.length - 1];
    return rows.find(row => row.from > pos) || (step === 0 && here) || rows[0];
  }

  return Object.freeze({ META, accepted, original, count, track, ranges, resolve, near });
}));
